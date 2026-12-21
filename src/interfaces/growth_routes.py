"""Public funnel and owner-only growth controls."""

import base64
import re
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.core.owner_auth import require_owner
from src.models import Decision
from src.services.narjis_os import demo_register, growth, leads
from src.services.narjis_os import growth_content as content

router = APIRouter()


def attribution(src, idea):
    if src not in growth.CHANNELS:
        return {"source": "direct", "idea": None}
    return {
        "source": src,
        "idea": int(idea) if str(idea) in map(str, range(len(content.SCENES))) else None,
    }


@router.get("/try-demo", include_in_schema=False)
async def page(request: Request, src: str = "", idea: str = ""):
    from src.main import templates

    from src.services.saas_offer import PUBLIC_WHATSAPP

    data = attribution(src, idea)
    data.update(
        whatsapp=PUBLIC_WHATSAPP, phone="0" + PUBLIC_WHATSAPP.rsplit("/", 1)[1].removeprefix("966")
    )
    return templates.TemplateResponse(
        request, "try_demo.html", data, headers={"Cache-Control": "no-store"}
    )


class Project(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    activity: str = Field(min_length=2, max_length=100)
    site: str = Field(default="", max_length=300)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    src: str = ""
    idea: int | None = None


@router.post("/api/try-demo/click")
async def click(request: Request, src: str = "", idea: str = ""):
    demo_register.rate_limit(request)
    async with request.app.state.session_factory() as s:
        s.add(growth.event("click", attribution(src, idea)))
        await s.commit()
    return Response(status_code=204)


@router.post("/api/try-demo")
async def build(request: Request, body: Project):
    demo_register.rate_limit(request)
    data = attribution(body.src, body.idea)
    if any(
        len(x.strip()) < 2
        or re.search(r"[<>@]|https?://|karma[\s_-]*ai|مجانا|مجاني[ةً]|خصم", x, re.I)
        for x in (body.name, body.activity)
    ):
        raise HTTPException(422, "بيانات غير صالحة")
    if body.site and not demo_register._canon(body.site):
        raise HTTPException(422, "رابط غير صالح")
    demo_register._limit_build()
    try:
        async with request.app.state.session_factory() as s:
            path = await growth.capture(
                s,
                body.name.strip(),
                body.activity.strip(),
                body.site,
                data["source"],
                color=body.color,
                inbound=True,
                idea=data["idea"],
            )
            await s.commit()
    except IntegrityError:
        raise HTTPException(409, "أعد المحاولة") from None
    except ValueError:
        raise HTTPException(422, "تعذّر إنشاء الديمو") from None
    return JSONResponse({"path": path}, headers={"Cache-Control": "no-store"})


@router.get("/growth-media/{asset_id}.mp4", include_in_schema=False)
async def media(request: Request, asset_id: UUID):
    async with request.app.state.session_factory() as s:
        row = await s.get(Decision, asset_id)
        if not row or row.actor != growth.ACTOR or row.status != "clip":
            raise HTTPException(404)
        return Response(
            base64.b64decode(row.evidence["data"]),
            media_type="video/mp4",
            headers={"Cache-Control": "public,max-age=3600"},
        )


async def dashboard(s):
    now = datetime.now(leads.RIYADH)
    counts, _ = await content.metrics(s, now)
    channels = content.connected()
    settings = await s.get(Decision, growth.key("settings"))
    posts = await s.scalars(
        select(Decision.evidence)
        .where(Decision.actor == growth.ACTOR, Decision.status == "post")
        .order_by(Decision.created_at.desc())
        .limit(15)
    )
    return {
        "config": settings.evidence if settings else {},
        "posts": list(posts),
        "cards": [c for c in await leads.all_cards(s, 300) if c.evidence.get("growth")],
        "metrics": [
            (
                src,
                channels.get(src, {}).get("configured"),
                *(counts[src, k] for k in ("click", "demo", "lead")),
            )
            for src in (*growth.CHANNELS, "direct")
        ],
    }


class Switches(BaseModel):
    hunt: bool
    publish: bool


@router.put("/api/owner/os/growth", dependencies=[Depends(require_owner)])
async def configure(request: Request, body: Switches):
    async with request.app.state.session_factory() as s:
        await s.merge(growth.event("settings", body.model_dump(), "settings"))
        await s.commit()
    return {"ok": True}


@router.put("/api/owner/os/growth/{card_id}/consent", dependencies=[Depends(require_owner)])
async def permit(request: Request, card_id: UUID):
    async with request.app.state.session_factory() as s:
        card = await s.get(Decision, card_id, with_for_update=True)
        if not card or card.actor != leads.ACTOR or not await growth.authorize(s, card):
            raise HTTPException(409)
        await s.commit()
    return {"ok": True}

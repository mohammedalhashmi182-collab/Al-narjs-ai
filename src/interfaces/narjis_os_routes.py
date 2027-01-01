"""Al-Narjis OS routes: the owner's team page and APIs, public proposal pages, bot demos.

Owner-only: ``/api/owner/os/*`` (owner session cookie); ``/owner/os`` redirects to ``/owner``.
Public, noindex, unguessable links: ``/proposal/<token>`` (+ ``.pdf``) only
after the critic passed it and no money decision is pending, the labelled
``/proposal/sample``, and ``/demo/bot/<slug>`` demo bots.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from src.core.owner_auth import check_owner, require_owner

router = APIRouter()
NOINDEX = {"X-Robots-Tag": "noindex, nofollow, noarchive", "Cache-Control": "private, no-store"}
NO_STORE = {"Cache-Control": "no-store"}
SELF_DEMO_SLUG = "alnarjis"
_self_demo_lock = asyncio.Lock()
_BG: set = set()


def _factory(request: Request):
    return request.app.state.session_factory


def _provider(request: Request):
    return getattr(request.app.state, "model_provider", None)


def _templates():
    from src.main import templates

    return templates


# ------------------------------------------------------------------ owner page + APIs
@router.get("/owner/os", response_class=HTMLResponse, include_in_schema=False)
async def owner_os_page(request: Request):
    if not check_owner(request):
        return RedirectResponse("/login", headers={"Cache-Control": "no-store"})
    # One owner panel: this address only forwards to it.
    return RedirectResponse("/owner", status_code=302, headers=NO_STORE)


@router.get("/api/owner/os/overview", dependencies=[Depends(require_owner)])
async def owner_os_overview(request: Request):
    from src.services.narjis_os import (audit, autopilot, bot_factory, funnel, hunter, llm, marketplace_services,
                                        memory, money_gate, offers, opportunity_filter, orchestrator,
                                        pricing_minimums, team)

    async with _factory(request)() as session:
        await marketplace_services.close_answered_price_asks(session)
        await session.commit()
        opportunities = await opportunity_filter.client_opportunities(session)
        today = await autopilot.today(session)
        # Same rule for today's list: no rupees, no jobs or news, no repeats.
        today["leads"], _ = opportunity_filter.clean_items(today.get("leads") or [])
        if isinstance(today.get("counts"), dict):
            today["counts"]["leads"] = len(today["leads"])
        data = {
            "team": team.team(),
            "teams": team.teams(),
            "lessons": await memory.recall(session),
            "runs": await orchestrator.runs(session),
            "approvals": await money_gate.queue(session),
            "decided": [a for a in await money_gate.queue(session, include_decided=True, limit=20)
                        if a["status"] != money_gate.PENDING][:10],
            "audit": await audit.recent(session, limit=40),
            "leads": opportunities["items"],
            "opportunity_counts": opportunities["counts"],
            "demos": await bot_factory.list_demos(session, limit=12),
            "today": today,
            "sales": {**await funnel.funnel(session), "offer_table": offers.table()},
            "pricing_minimums": pricing_minimums.table(),
            "config": {"model_ready": llm.ready(_provider(request)), "hunter_sources": hunter.enabled_sources(),
                       "pass_score": 90, "money_kinds": money_gate.MONEY_KINDS},
        }
    from src.services.memory_release import release_memory

    release_memory()
    return JSONResponse(data, headers=NO_STORE)


class RoiIn(BaseModel):
    monthly_inquiries: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    minutes_per_inquiry: Optional[float] = Field(default=None, ge=0, le=600)
    automatable_percent: Optional[float] = Field(default=None, ge=0, le=100)
    hourly_cost: Optional[float] = Field(default=None, ge=0, le=100_000)
    currency: Optional[str] = Field(default=None, max_length=3)


class RunIn(BaseModel):
    url: str = Field(min_length=3, max_length=300)
    company_name: str = Field(default="", max_length=80)
    need: str = Field(default="", max_length=600)
    roi: Optional[RoiIn] = None
    discount_percent: float = Field(default=0, ge=0, le=100)
    opportunity_id: Optional[str] = Field(default=None, max_length=40)


@router.post("/api/owner/os/run", dependencies=[Depends(require_owner)])
async def owner_os_run(body: RunIn, request: Request):
    from src.services import client_brand
    from src.services.narjis_os import orchestrator

    try:
        client_brand.normalize_url(body.url)
    except client_brand.BrandFetchError:
        raise HTTPException(422, "رابط غير صالح")
    run_id = await orchestrator.start(
        _factory(request), _provider(request), url=body.url, company_name=body.company_name, need=body.need,
        roi_inputs=body.roi.model_dump(exclude_none=True) if body.roi else None,
        discount_percent=body.discount_percent, opportunity_id=body.opportunity_id)
    return JSONResponse({"run_id": run_id, "status": "running"}, status_code=202, headers=NO_STORE)


@router.get("/api/owner/os/runs/{run_id}", dependencies=[Depends(require_owner)])
async def owner_os_run_detail(run_id: str, request: Request):
    from src.services.narjis_os import orchestrator

    async with _factory(request)() as session:
        data = await orchestrator.run_detail(session, run_id)
    if data is None:
        raise HTTPException(404, "Not found")
    return JSONResponse(data, headers=NO_STORE)


@router.post("/api/owner/os/hunt", dependencies=[Depends(require_owner)])
async def owner_os_hunt(request: Request):
    from src.services.narjis_os import hunter

    async with _factory(request)() as session:
        report = await hunter.hunt(session)
        await session.commit()
    return JSONResponse(report, headers=NO_STORE)


class CycleIn(BaseModel):
    force_hunt: bool = False


@router.post("/api/owner/os/cycle", dependencies=[Depends(require_owner)])
async def owner_os_cycle(request: Request, body: Optional[CycleIn] = None):
    """Optional: run the hourly cycle now. The team does not need this; it runs on its own."""
    from src.services.narjis_os import autopilot

    task = asyncio.create_task(autopilot.run_cycle(_factory(request), _provider(request),
                                                   force_hunt=bool(body and body.force_hunt)))
    _BG.add(task)
    task.add_done_callback(_BG.discard)
    return JSONResponse({"status": "started"}, status_code=202, headers=NO_STORE)


@router.api_route("/webhooks/cron/narjis-os", methods=["GET", "POST"], include_in_schema=False)
async def cron_narjis_os(request: Request):
    """Free external trigger (e.g. a GitHub Actions cron) guarded by the existing CRON_SECRET."""
    import hmac

    from src.services.capabilities.config import cron_secret

    secret = cron_secret()
    if not secret:
        raise HTTPException(503, "cron_disabled")
    provided = request.headers.get("x-cron-secret") or ""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        provided = provided or auth.split(" ", 1)[1].strip()
    if not provided or not hmac.compare_digest(provided, secret):
        raise HTTPException(401, "unauthorized")
    from src.services.narjis_os import autopilot

    task = asyncio.create_task(autopilot.run_cycle(_factory(request), _provider(request)))
    _BG.add(task)
    task.add_done_callback(_BG.discard)
    return JSONResponse({"status": "started"}, status_code=202, headers=NO_STORE)


def _cron_ok(request: Request) -> bool:
    import hmac

    from src.services.capabilities.config import cron_secret

    secret = cron_secret()
    provided = request.headers.get("x-cron-secret") or ""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        provided = provided or auth.split(" ", 1)[1].strip()
    return bool(secret and provided and hmac.compare_digest(provided, secret))


class IngestItem(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=10, max_length=500)
    title: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=4000)
    created_ts: Optional[float] = None


class IngestBody(BaseModel):
    source: str = Field(default="x", pattern="^(x|linkedin|rss|mastodon)$")
    items: list[IngestItem] = Field(default_factory=list, max_length=100)


@router.post("/api/owner/os/ingest")
async def ingest_leads(request: Request, body: IngestBody):
    """Leads found outside the app (the assistant's hourly X search). Owner session or CRON_SECRET."""
    if not (_cron_ok(request) or check_owner(request)):
        raise HTTPException(401, "unauthorized")
    from src.services.narjis_os import hunter

    async with _factory(request)() as s:
        try:
            rep = await hunter.ingest(s, [i.model_dump() for i in body.items], source=body.source)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        await s.commit()
    return JSONResponse({"new": rep["new"], "qualified": len(rep["qualified"]),
                         "duplicates": rep["skipped_duplicates"]}, headers=NO_STORE)


@router.get("/api/owner/os/keys", dependencies=[Depends(require_owner)])
async def owner_os_keys():
    """Which channel and lead-source keys are set (yes/no only, never a value) and which sources run."""
    from src.services import automation_keys
    from src.services.narjis_os import hunter

    return JSONResponse({**automation_keys.key_status(), "hunter_sources": hunter.enabled_sources(),
                         "ingest_sources": list(hunter.INGEST_SOURCES)},
                        headers=NO_STORE)


@router.get("/api/owner/os/contact-status", dependencies=[Depends(require_owner)])
async def owner_os_contact_status(request: Request):
    """Show channel configuration and recent activity without contacting providers."""
    from src.services.narjis_os.contact_status import contact_status

    async with _factory(request)() as session:
        data = await contact_status(session)
    return JSONResponse(data, headers=NO_STORE)


class CommandIn(BaseModel):
    text: str = Field(min_length=2, max_length=1200)


@router.post("/api/owner/os/command", dependencies=[Depends(require_owner)])
async def owner_os_command(body: CommandIn, request: Request):
    """The owner's one command box: casual Saudi Arabic in, a complete Arabic answer out."""
    from src.services.narjis_os import command

    try:
        out = await command.run(_factory(request), _provider(request), body.text, background=_BG)
    except ValueError:
        raise HTTPException(422, "اكتب طلبك")
    return JSONResponse(out, headers=NO_STORE)


@router.get("/api/owner/os/commands", dependencies=[Depends(require_owner)])
async def owner_os_commands(request: Request):
    from src.services.narjis_os import command, platform_bridge

    async with _factory(request)() as session:
        rows = await command.history(session, limit=10)
    return JSONResponse({"history": rows, "platform": platform_bridge.status(),
                         "quick": command.quick_commands()}, headers=NO_STORE)


class MemoryIn(BaseModel):
    lesson: str = Field(min_length=3, max_length=240)
    role: str = Field(default="platform", max_length=40)


@router.post("/api/owner/os/memory")
async def owner_os_memory(body: MemoryIn, request: Request):
    """Shared memory write: the owner page, or the outside platform with CRON_SECRET (one memory for both)."""
    if not (_cron_ok(request) or check_owner(request)):
        raise HTTPException(401, "unauthorized")
    from src.services.narjis_os import memory

    async with _factory(request)() as s:
        await memory.remember(s, body.lesson, kind="platform", role=body.role)
        await s.commit()
    return JSONResponse({"saved": True}, headers=NO_STORE)


class OutreachMark(BaseModel):
    action: str = Field(pattern="^(sent|skip)$")


class OutreachAutoIn(BaseModel):
    paused: bool


@router.get("/api/owner/os/outreach-census", dependencies=[Depends(require_owner)])
async def owner_os_outreach_census(request: Request):
    """Read-only counts of contactable opportunities and prospects (no addresses)."""
    from src.services.narjis_os import outreach_census

    async with _factory(request)() as session:
        data = await outreach_census.census(session)
    return JSONResponse(data, headers=NO_STORE)


@router.get("/api/owner/os/contact-finder", dependencies=[Depends(require_owner)])
async def owner_os_contact_finder(request: Request):
    """Read-only diagnostics for published-contact discovery (no addresses)."""
    from src.services.narjis_os import contact_finder

    async with _factory(request)() as session:
        data = await contact_finder.status(session)
    return JSONResponse(data, headers=NO_STORE)


@router.get("/api/owner/os/outreach-auto", dependencies=[Depends(require_owner)])
async def owner_os_outreach_auto_get(request: Request):
    """Is automatic first-contact email on? (env switch, owner panel toggle, email channel)."""
    from src.services.narjis_os import outreach

    async with _factory(request)() as session:
        return JSONResponse(await outreach.sending_state(session), headers=NO_STORE)


@router.post("/api/owner/os/outreach-auto", dependencies=[Depends(require_owner)])
async def owner_os_outreach_auto_set(body: OutreachAutoIn, request: Request):
    """Owner toggle: pause or resume automatic outreach from the Owner Panel. Nothing is deleted."""
    from src.services.narjis_os import outreach

    async with _factory(request)() as session:
        await outreach.set_panel_paused(session, body.paused)
        await session.commit()
        return JSONResponse(await outreach.sending_state(session), headers=NO_STORE)


@router.post("/api/owner/os/outreach/{opp_id}", dependencies=[Depends(require_owner)])
async def owner_os_outreach_mark(opp_id: str, body: OutreachMark, request: Request):
    """The owner sent a ready message himself (or drops it): the lead is never mailed again by the app."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity
    from src.services.narjis_os import audit, leads
    from src.services.opportunity_pipeline import allowed_targets, transition

    async with _factory(request)() as session:
        card = await leads.get(session, opp_id)
        if card is None or (card.evidence or {}).get("outreach") not in ("ready", "queued_offer", "bid_draft", "freelancer_bid"):
            raise HTTPException(409, "not ready")
        from uuid import UUID

        opp = (await session.execute(select(MarketOpportunity).where(
            MarketOpportunity.id == UUID(card.evidence["opp"])))).scalar_one()
        if body.action == "sent":
            leads.update(card, outreach="sent_manual", sent_at=datetime.now(UTC).isoformat(), hold=None)
            if "contacted" in allowed_targets(opp.state):
                await transition(session, opp, "contacted", note="سجّل المالك تقديم العرض عبر قناته")
            await audit.log(session, "owner", f"أرسل العرض بنفسه: {opp.title[:80]}", status="sent")
        else:
            leads.update(card, outreach="skipped", hold="owner_skipped")
            await audit.log(session, "owner", f"أسقط رسالة جاهزة: {opp.title[:80]}", status="skipped")
        await session.commit()
    return JSONResponse({"ok": True}, headers=NO_STORE)


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=500)


@router.post("/api/owner/os/approvals/{task_id}", dependencies=[Depends(require_owner)])
async def owner_os_decide(task_id: str, body: DecisionIn, request: Request):
    from src.services.narjis_os import money_gate, orchestrator

    async with _factory(request)() as session:
        try:
            item = await money_gate.decide(session, task_id, approve=body.approve, note=body.note)
        except money_gate.GateError as exc:
            raise HTTPException(409 if "already" in str(exc) else 404, str(exc))
        await orchestrator.on_money_decision(session, item.get("run_id"))
        await session.commit()
    return JSONResponse(item, headers=NO_STORE)


@router.get("/api/owner/twin/queue", dependencies=[Depends(require_owner)])
async def owner_twin_queue(request: Request):
    """«القرين الرقمي» inside «عبد الكريم»: offers prepared, queued and sent."""
    from src.services import owner_offer

    async with _factory(request)() as session:
        data = await owner_offer.queue(session)
    return JSONResponse(data, headers=NO_STORE)


_TWIN_RUNNING = {"on": False}

# ---------------------------------------------------- desktop «القرين الرقمي» in the cloud
class TwinDesktopDocBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=20000)


class TwinDesktopAskBody(BaseModel):
    text: str = Field(min_length=1, max_length=1200)


@router.get("/api/owner/twin/followups", dependencies=[Depends(require_owner)])
async def owner_twin_followups(request: Request):
    """Per-lead follow-up lines for offer emails: next step, next date, and summary counts."""
    from src.services import offer_followup

    async with _factory(request)() as session:
        data = await offer_followup.summary(session)
        await session.commit()
    return JSONResponse(data, headers=NO_STORE)


@router.get("/api/owner/twin/desktop", dependencies=[Depends(require_owner)])
async def owner_twin_desktop(request: Request):
    """Everything moved from the desktop «القرين الرقمي»: leads, mission, team, memory."""
    from src.services import twin_desktop

    async with _factory(request)() as session:
        await twin_desktop.ensure_seeded(_factory(request))
        data = await twin_desktop.overview(session)
        data["cloud_chat"] = await twin_desktop.cloud_chat(session)
    return JSONResponse(data, headers=NO_STORE)


@router.get("/api/owner/twin/desktop/leads", dependencies=[Depends(require_owner)])
async def owner_twin_desktop_leads(request: Request, status: str = "", q: str = "", limit: int = 50,
                                   offset: int = 0):
    from src.services import twin_desktop

    async with _factory(request)() as session:
        data = await twin_desktop.list_leads(session, status=status[:40], q=q[:100], limit=limit, offset=offset)
    return JSONResponse(data, headers=NO_STORE)


@router.post("/api/owner/twin/desktop/doc", dependencies=[Depends(require_owner)])
async def owner_twin_desktop_doc(request: Request, body: TwinDesktopDocBody):
    from src.services import twin_desktop

    async with _factory(request)() as session:
        try:
            data = await twin_desktop.save_doc(session, body.name, body.content)
        except ValueError:
            raise HTTPException(404, "الملف غير معروف")
    return JSONResponse(data, headers=NO_STORE)


@router.post("/api/owner/twin/desktop/ask", dependencies=[Depends(require_owner)])
async def owner_twin_desktop_ask(request: Request, body: TwinDesktopAskBody):
    """Talk to the twin with the desktop memory and data (same brain as the Telegram commands)."""
    from src.services import twin_desktop

    async with _factory(request)() as session:
        reply = await twin_desktop.answer(session, body.text, _provider(request))
    return JSONResponse({"reply": reply}, headers=NO_STORE)




@router.post("/api/owner/twin/run", dependencies=[Depends(require_owner)])
async def owner_twin_run(request: Request):
    """Run the offer outreach pass in the cloud now (same rules as the automatic cycle)."""
    from src.services import owner_offer

    if _TWIN_RUNNING["on"]:
        return JSONResponse({"started": False, "detail": "التشغيل شغال الحين"}, headers=NO_STORE)
    factory = _factory(request)

    async def _go():
        _TWIN_RUNNING["on"] = True
        try:
            await owner_offer.run(factory)
        finally:
            _TWIN_RUNNING["on"] = False

    task = asyncio.create_task(_go())
    _BG.add(task)
    task.add_done_callback(_BG.discard)
    return JSONResponse({"started": True}, status_code=202, headers=NO_STORE)


@router.get("/api/owner/os/proposal/{token}", response_class=HTMLResponse, dependencies=[Depends(require_owner)])
async def owner_os_proposal_preview(token: str, request: Request):
    from src.services.narjis_os import orchestrator, proposal

    async with _factory(request)() as session:
        p = await orchestrator.find_proposal(session, token, owner=True)
    if p is None:
        raise HTTPException(404, "Not found")
    return HTMLResponse(proposal.render_html(p), headers=NOINDEX)


# ------------------------------------------------------------------ public proposal
async def _public_proposal(request: Request, token: str) -> dict:
    from src.services.narjis_os import orchestrator, proposal

    if token == "sample":
        return proposal.sample()
    async with _factory(request)() as session:
        p = await orchestrator.find_proposal(session, token)
    if p is None:
        raise HTTPException(404, "Not Found")
    return p


@router.get("/proposal/{token}.pdf", include_in_schema=False)
async def proposal_pdf(token: str, request: Request):
    from src.services.narjis_os import proposal

    p = await _public_proposal(request, token)
    try:
        from src.services.heavy_tasks import heavy_task

        async with heavy_task():
            pdf = await asyncio.to_thread(proposal.render_pdf, p)
    except Exception:  # noqa: BLE001 - engine missing: the web page still works
        raise HTTPException(503, "PDF غير متاح الآن، افتح العرض كصفحة واطبعه")
    name = "alnarjis-proposal.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={**NOINDEX, "Content-Disposition": f'inline; filename="{name}"'})


@router.get("/proposal/{token}", response_class=HTMLResponse, include_in_schema=False)
async def proposal_page(token: str, request: Request):
    from src.services.narjis_os import proposal

    p = await _public_proposal(request, token)
    return HTMLResponse(proposal.render_html(p), headers=NOINDEX)


# ------------------------------------------------------------------ bot demos
async def _self_demo(session):
    """Al-Narjis's own site, built by the same factory, as the reference demo."""
    from src.services.narjis_os import bot_factory, crawler

    def fresh(p):
        return p is not None and bot_factory.meta_of(p).get("v") == bot_factory.BUILDER_VERSION

    project = await bot_factory.get_demo(session, SELF_DEMO_SLUG)
    if fresh(project):
        return project
    async with _self_demo_lock:
        project = await bot_factory.get_demo(session, SELF_DEMO_SLUG)
        if fresh(project):
            return project
        from sqlalchemy import delete

        from src.models import ClientProject

        await session.execute(delete(ClientProject).where(ClientProject.email == bot_factory._email(SELF_DEMO_SLUG)))
        pages = await crawler.crawl("https://alnarjisai.com/ar/home", max_pages=8)
        await bot_factory.build(session, company_name="النرجس للذكاء الاصطناعي", source_url="https://alnarjisai.com",
                                pages=pages, slug=SELF_DEMO_SLUG)
        await session.commit()
        return await bot_factory.get_demo(session, SELF_DEMO_SLUG)


async def _demo_project(session, slug: str):
    from src.services.narjis_os import bot_factory

    if slug == SELF_DEMO_SLUG:
        try:
            return await _self_demo(session)
        except Exception:  # noqa: BLE001
            return None
    return await bot_factory.get_demo(session, slug)


@router.get("/demo/bot/{slug}", response_class=HTMLResponse, include_in_schema=False)
async def bot_demo_page(slug: str, request: Request):
    from src.services.narjis_os import bot_factory

    async with _factory(request)() as session:
        project = await _demo_project(session, slug)
        if project is None:
            raise HTTPException(404, "Not Found")
        demo = bot_factory.info(project)
        meta = bot_factory.meta_of(project)
        showcase = meta.get("showcase")
    if showcase is not None:
        from src.services.narjis_os import demo_showcase

        checked = demo_showcase.parse(showcase)  # read back through the same checks it was stored with
        if checked:
            return _templates().TemplateResponse(
                request, "bot_showcase.html", demo_showcase.context(checked, slug), headers=NOINDEX,
            )
    from src.services import client_brand, client_fit

    presentation = meta.get("presentation") or {
        "brand": {"color": meta.get("brand_color"), "logo_url": meta.get("logo_url")}
    }
    segment = presentation.get("segment")
    if slug.startswith("sector-"):
        segment = slug.removeprefix("sector-").replace("-", "_")
    fit = client_fit.FITS[client_fit.sector(segment, demo["company"])]
    demo["brand"] = client_brand.brand_view(presentation, demo["company"], segment)
    demo["growth"] = presentation.get("growth")
    demo["client_budget"] = presentation.get("client_budget")
    demo["fit"] = fit
    demo["slug"] = slug
    return _templates().TemplateResponse(request, "bot_demo.html", {"demo": demo}, headers=NOINDEX)


class DemoChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/api/demo-bot/{slug}/chat")
async def bot_demo_chat(slug: str, body: DemoChatIn, request: Request):
    from src.services import live_demo
    from src.services.narjis_os import bot_factory
    from src.utils.rate_limit import client_ip

    ok, retry = live_demo.check_rate(client_ip(request))
    if not ok:
        raise HTTPException(429, detail={"error": "Too many demo messages", "retry_after_seconds": retry},
                            headers={"Retry-After": str(retry)})
    async with _factory(request)() as session:
        project = await _demo_project(session, slug)
        if project is None:
            raise HTTPException(404, "Not Found")
        result = await bot_factory.chat(session, project, body.text)
        await session.commit()
    return JSONResponse(result, headers=NO_STORE)


@router.post("/api/demo/bot", include_in_schema=False)
async def register_demo_bot(request: Request):
    """External sales systems register one customer demo. Auth: CRON_SECRET."""
    from src.services.capabilities.config import cron_secret
    from src.services.narjis_os.demo_register import rate_limit, register

    rate_limit(request)
    if not cron_secret():
        raise HTTPException(503, "cron_disabled")
    if not _cron_ok(request):
        raise HTTPException(401, "unauthorized")
    return await register(request, _factory(request))


# ------------------------------------------------------------------ sales push (6 Dec 2026): funnel, sequence, unsubscribe
class B2BLead(BaseModel):
    email: str = Field(min_length=5, max_length=160, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    company: str = Field(min_length=2, max_length=160)
    sector: str = Field(default="estore", pattern="^(clinic|accounting|realestate|restaurants|estore)$")
    variant: str = Field(default="formal", pattern="^(formal|dialect|value)$")
    step: int = Field(default=1, ge=1, le=5)
    site: str = Field(default="", max_length=300)
    sent_at: Optional[str] = Field(default=None, max_length=40)
    via: str = Field(default="gmail", max_length=20)


class B2BLeadsIn(BaseModel):
    leads: list[B2BLead] = Field(min_length=1, max_length=50)


class B2BEventIn(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    kind: str = Field(pattern="^(reply|meeting|signed|unsubscribe|closed)$")
    amount_sar: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    note: str = Field(default="", max_length=200)


def _owner_or_cron(request: Request) -> None:
    if not (_cron_ok(request) or check_owner(request)):
        raise HTTPException(401, "unauthorized")


@router.get("/api/owner/os/sales", dependencies=[Depends(require_owner)])
async def owner_os_sales(request: Request):
    """The offer as configured, the funnel numbers (real data only), the three variants and the objection replies."""
    from src.services.narjis_os import funnel, offers, sequence

    async with _factory(request)() as session:
        data = await funnel.funnel(session)
    return JSONResponse({"funnel": data, "offer": offers.table(), "sequence_days": list(sequence.SEQUENCE_DAYS),
                         "variants": [{"key": v, "label_ar": sequence.VARIANT_LABEL_AR[v]} for v in sequence.VARIANTS],
                         "sectors": {k: v["ar"] for k, v in sequence.SECTORS.items()},
                         "objections": sequence.OBJECTIONS}, headers=NO_STORE)


@router.post("/api/owner/os/sales/leads")
async def owner_os_sales_leads(request: Request, body: B2BLeadsIn):
    """Record first emails sent outside the app (the assistant's Gmail): they join the sequence and the funnel."""
    _owner_or_cron(request)
    from datetime import UTC, datetime

    from src.services.narjis_os import funnel

    n = 0
    async with _factory(request)() as session:
        for lead in body.leads:
            try:
                at = datetime.fromisoformat(lead.sent_at) if lead.sent_at else datetime.now(UTC)
            except ValueError:
                raise HTTPException(422, "sent_at") from None
            await funnel.record_sent(session, email=lead.email, company=lead.company, sector=lead.sector,
                                     variant=lead.variant, step=lead.step, site=lead.site, at=at, via=lead.via)
            n += 1
        await session.commit()
    return JSONResponse({"recorded": n}, headers=NO_STORE)


@router.post("/api/owner/os/sales/event")
async def owner_os_sales_event(request: Request, body: B2BEventIn):
    """A reply, meeting, signed deal (with its SAR value) or unsubscribe: stops that company's sequence."""
    _owner_or_cron(request)
    from src.services.narjis_os import funnel

    async with _factory(request)() as session:
        res = await funnel.record_event(session, body.email, body.kind, amount_sar=body.amount_sar, note=body.note)
        await session.commit()
    return JSONResponse(res, headers=NO_STORE)


@router.post("/api/owner/os/sales/followups")
async def owner_os_sales_followups(request: Request):
    """Send today's due follow-ups now (the hourly cycle also does it)."""
    _owner_or_cron(request)
    from src.services.narjis_os import funnel

    rep = await funnel.run_followups(_factory(request))
    return JSONResponse(rep, headers=NO_STORE)


_UNSUB_PAGE = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>إيقاف الرسائل | النرجس للذكاء الاصطناعي</title>
<style>body{{font-family:Cairo,system-ui,sans-serif;background:#ffffff;color:#0f172a;margin:0;display:grid;place-items:center;min-height:100vh}}
main{{max-width:30rem;padding:2rem;text-align:center}}button{{background:#155dfc;color:#fff;border:0;border-radius:12px;padding:.8rem 1.6rem;font:inherit;cursor:pointer}}
p{{line-height:1.9;color:#334155}}a{{color:#155dfc}}</style></head><body><main>{body}</main></body></html>"""


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
async def unsubscribe_page(token: str):
    from src.services.narjis_os import sequence

    if sequence.read_unsub_token(token) is None:
        return HTMLResponse(_UNSUB_PAGE.format(body="<h1>الرابط غير صالح</h1><p>أرسلوا لنا كلمة «إيقاف» على البريد وسنتوقف.</p>"),
                            status_code=404, headers=NOINDEX)
    body = ('<h1>إيقاف رسائل النرجس</h1><p>اضغطوا الزر وسنتوقف عن مراسلتكم فوراً ولن نراسلكم مرة أخرى.</p>'
            '<form method="post"><button type="submit">أوقفوا الرسائل</button></form>')
    return HTMLResponse(_UNSUB_PAGE.format(body=body), headers=NOINDEX)


@router.post("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
async def unsubscribe_do(token: str, request: Request):
    from src.services.narjis_os import funnel, sequence

    email = sequence.read_unsub_token(token)
    if email is None:
        return HTMLResponse(_UNSUB_PAGE.format(body="<h1>الرابط غير صالح</h1>"), status_code=404, headers=NOINDEX)
    async with _factory(request)() as session:
        await funnel.record_event(session, email, "unsubscribe", note="من رابط الإيقاف")
        await session.commit()
    return HTMLResponse(_UNSUB_PAGE.format(
        body="<h1>تم الإيقاف</h1><p>لن نراسلكم بعد الآن. شكراً لوقتكم.</p><p><a href=\"https://alnarjisai.com\">alnarjisai.com</a></p>"),
        headers=NOINDEX)

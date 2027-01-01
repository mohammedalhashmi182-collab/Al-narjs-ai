"""Owner pipeline routes. The suppression upload accepts an owner session only."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from pydantic import BaseModel, Field

from src.core.owner_auth import require_owner, require_pipeline_read_or_insert
from src.services.heavy_tasks import UploadTooLarge, read_upload_limited
from src.services.opportunity_pipeline import TEAM_ORDER_STATES, open_opportunity
from src.services.pipeline_report import daily_report
from src.services.suppression import parse_suppression_csv, store_fingerprints

router = APIRouter(prefix="/api/owner/pipeline", tags=["pipeline"])


async def _session(request: Request):
    factory = request.app.state.session_factory
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@router.post("/suppression")
async def upload_suppression(
    request: Request,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(_session),
):
    require_owner(request)
    try:
        raw = await read_upload_limited(file, 200_000)
    except UploadTooLarge:
        raise HTTPException(status_code=400, detail="file too large")
    try:
        text = raw.decode("utf-8")
        rows = parse_suppression_csv(text)
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid csv")
    inserted, skipped = await store_fingerprints(session, rows)
    return {"inserted": inserted, "skipped": skipped}


@router.get("/daily")
async def pipeline_daily(
    request: Request,
    day: date | None = None,
    session: AsyncSession = Depends(_session),
):
    require_pipeline_read_or_insert(request)
    report = await daily_report(session, day)
    return report


class OpportunityIn(BaseModel):
    dedupe_key: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = None
    url: str | None = None


@router.get("/opportunities")
async def list_opportunities(
    request: Request,
    session: AsyncSession = Depends(_session),
    for_team_order: bool = False,
):
    require_pipeline_read_or_insert(request)
    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity

    query = select(MarketOpportunity)
    if for_team_order:
        from src.services.narjis_os.opportunity_filter import Deduper, reject_reason

        query = query.where(MarketOpportunity.state.in_(TEAM_ORDER_STATES)).order_by(
            MarketOpportunity.updated_at.desc(), MarketOpportunity.id
        ).limit(400)
    else:
        # Every row is still listed, but only the five fields the response returns are read,
        # not whole ORM objects with their summaries.
        listed = (await session.execute(select(
            MarketOpportunity.id, MarketOpportunity.dedupe_key, MarketOpportunity.source,
            MarketOpportunity.title, MarketOpportunity.state,
        ).order_by(MarketOpportunity.created_at))).all()
        return {
            "opportunities": [
                {"id": str(row.id), "dedupe_key": row.dedupe_key, "source": row.source,
                 "title": row.title, "state": row.state}
                for row in listed
            ]
        }
    rows = (await session.scalars(query)).all()
    if for_team_order:
        # The panel's picker shows client requests, not the raw archive.
        seen, kept = Deduper(), []
        for row in rows:
            if (row.source or "").startswith("hunter:") and reject_reason(
                    source=row.source, title=row.title, text=row.summary or "", url=row.url or "", require_currency=False):
                continue
            if not seen.repeated(row.title, row.url or ""):
                kept.append(row)
        rows = kept[:50]
    return {
        "opportunities": [
            {"id": str(row.id), "dedupe_key": row.dedupe_key, "source": row.source,
             "title": row.title, "state": row.state}
            for row in rows
        ]
    }


@router.post("/opportunities", status_code=201)
async def create_opportunity(
    body: OpportunityIn,
    request: Request,
    session: AsyncSession = Depends(_session),
):
    require_pipeline_read_or_insert(request)
    row = await open_opportunity(
        session,
        dedupe_key=body.dedupe_key,
        source=body.source,
        title=body.title,
        summary=body.summary,
        url=body.url,
    )
    return {"id": str(row.id), "state": row.state}

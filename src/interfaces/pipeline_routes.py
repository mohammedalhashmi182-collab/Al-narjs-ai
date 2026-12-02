"""Owner pipeline routes. The suppression upload accepts an owner session only."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.owner_auth import require_owner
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
    raw = await file.read()
    if len(raw) > 200_000:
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
    require_owner(request)
    report = await daily_report(session, day)
    return report

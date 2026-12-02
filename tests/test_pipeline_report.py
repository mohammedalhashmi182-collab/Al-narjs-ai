"""The dated report lists states and pending drafts, not outreach achievements."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models.automation import ReplyDraft
from src.models.orchestration import MarketOpportunity
from src.services.pipeline_report import daily_report

RIYADH = ZoneInfo("Asia/Riyadh")


@pytest.mark.asyncio
async def test_report_counts_states_and_pending_drafts_only():
    from src import models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    when = datetime(2026, 12, 2, 12, 0, tzinfo=RIYADH)
    try:
        async with maker() as session:
            session.add(MarketOpportunity(
                dedupe_key="k", source="manual", title="فرصة", state="new", created_at=when,
            ))
            session.add(ReplyDraft(
                channel="email", recipient="a@example.com", draft_text="مسودة",
                status="pending", created_at=when,
            ))
            await session.commit()
            report = await daily_report(session, when.date())
        assert report["date"] == "2026-12-02"
        assert report["opportunities_by_state"]["new"] == 1
        assert report["opportunities_by_state"]["won"] == "لا بيانات"
        assert report["awaiting_approval"] == 1
        assert "outreach" not in report
        assert "sent" not in report
    finally:
        await engine.dispose()

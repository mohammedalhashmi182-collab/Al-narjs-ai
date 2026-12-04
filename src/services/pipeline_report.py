"""One day's opportunity states and the drafts still waiting for the owner.

Counts are not presented as outreach achievements. An empty bucket is
"لا بيانات".
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.automation import ReplyDraft
from src.models.orchestration import OPPORTUNITY_STATES, MarketOpportunity

RIYADH = ZoneInfo("Asia/Riyadh")


def _cell(count: int) -> int | str:
    return count if count else "لا بيانات"


async def daily_report(session: AsyncSession, day: date | None = None) -> dict:
    day = day or datetime.now(RIYADH).date()
    start = datetime.combine(day, time.min, tzinfo=RIYADH)
    end = start + timedelta(days=1)
    counts = {state: 0 for state in OPPORTUNITY_STATES}
    rows = await session.execute(
        select(MarketOpportunity.state, func.count())
        .where(MarketOpportunity.created_at >= start, MarketOpportunity.created_at < end)
        .group_by(MarketOpportunity.state)
    )
    for state, count in rows.all():
        if state in counts:
            counts[state] = int(count)
    pending = await session.scalar(
        select(func.count()).select_from(ReplyDraft).where(
            ReplyDraft.status == "pending",
            ReplyDraft.created_at >= start,
            ReplyDraft.created_at < end,
        )
    )
    return {
        "date": day.isoformat(),
        "timezone": "Asia/Riyadh",
        "opportunities_by_state": {state: _cell(count) for state, count in counts.items()},
        "awaiting_approval": _cell(int(pending or 0)),
    }

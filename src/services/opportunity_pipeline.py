"""Allowed moves for an external opportunity. Each move is one pipeline_events row.

Nothing here sends a message. Won and lost are terminal.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.orchestration import OPPORTUNITY_STATES, MarketOpportunity, PipelineEvent

TEAM_ORDER_STATES = ("qualified", "contacted", "replied", "demo", "proposal")

_NEXT = {
    "new": frozenset({"qualified", "lost"}),
    "qualified": frozenset({"contacted", "lost"}),
    "contacted": frozenset({"replied", "lost"}),
    "replied": frozenset({"demo", "lost"}),
    "demo": frozenset({"proposal", "lost"}),
    "proposal": frozenset({"won", "lost"}),
    "won": frozenset(),
    "lost": frozenset(),
}


class IllegalTransition(ValueError):
    """The requested state is not a legal next step."""


def allowed_targets(state: str) -> frozenset[str]:
    return _NEXT.get(state, frozenset())


async def open_opportunity(
    session: AsyncSession,
    *,
    dedupe_key: str,
    source: str,
    title: str,
    summary: str | None = None,
    url: str | None = None,
) -> MarketOpportunity:
    """Insert a new opportunity and record the entry into ``new``."""
    row = MarketOpportunity(
        dedupe_key=dedupe_key[:160],
        source=source[:40],
        title=title[:200],
        summary=summary,
        url=(url or None),
        state="new",
    )
    session.add(row)
    await session.flush()
    session.add(PipelineEvent(opportunity_id=row.id, from_state=None, to_state="new"))
    await session.flush()
    return row


async def transition(
    session: AsyncSession,
    opportunity: MarketOpportunity,
    to_state: str,
    note: str | None = None,
) -> PipelineEvent:
    target = (to_state or "").strip()
    if target not in OPPORTUNITY_STATES or target not in allowed_targets(opportunity.state):
        raise IllegalTransition(f"{opportunity.state} -> {target}")
    event = PipelineEvent(
        opportunity_id=opportunity.id,
        from_state=opportunity.state,
        to_state=target,
        note=(note or None) and note[:300],
    )
    opportunity.state = target
    session.add(event)
    await session.flush()
    return event

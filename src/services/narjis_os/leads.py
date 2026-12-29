"""Lead cards: what the team knows about one hunted opportunity.

One row per opportunity in the existing ``company_decisions`` table under the
actor ``narjis-lead`` (not ``narjis-os:*``, so the public-facing audit view never
shows it). It holds the poster's *own published* contact email and site, the
pipeline run, and the outreach state. The card is only visible to the owner.

Card states: ``new`` (waiting for the team) -> ``processing`` -> ``done``
(``ready`` / ``awaiting_owner`` / ``needs_review`` / ``failed`` / ``no_site``).
Outreach states: ``none`` | ``ready`` (finished, waiting to go out by email or contact form) |
``sent`` (email) | ``form_sent`` | ``freelancer_bid`` (queued bid) | ``bid_placed`` | ``sent_manual`` | ``skipped``.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Optional
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select

ACTOR = "narjis-lead"
RIYADH = ZoneInfo("Asia/Riyadh")


def riyadh_day_start(now: Optional[datetime] = None) -> datetime:
    now = (now or datetime.now(UTC)).astimezone(RIYADH)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


async def create(session, opportunity_id, *, email: str = "", site: str = "", reasons: Optional[list] = None,
                 score: Optional[int] = None, budget: Optional[dict] = None):
    from src.models import Decision

    ev = {"opp": str(opportunity_id), "state": "new", "outreach": "none", "email": (email or "")[:120],
          "site": (site or "")[:300], "reasons": list(reasons or [])[:6], "score": score, "budget": budget}
    row = Decision(id=uuid4(), decision=f"lead:{opportunity_id}", reason=None, evidence=ev, actor=ACTOR, status="lead")
    session.add(row)
    await session.flush()
    return row


async def get(session, opportunity_id) -> Optional[Any]:
    from src.models import Decision

    return (await session.execute(select(Decision).where(
        Decision.actor == ACTOR, Decision.decision == f"lead:{opportunity_id}"))).scalar_one_or_none()


def update(card, **changes) -> dict:
    ev = dict(card.evidence or {})
    ev.update(changes)
    card.evidence = ev  # reassign so the JSON column is flushed
    return ev


async def all_cards(session, limit: int = 300) -> list:
    from src.models import Decision

    return list((await session.execute(select(Decision).where(Decision.actor == ACTOR)
                                       .order_by(Decision.created_at.desc()).limit(limit))).scalars().all())


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def is_today(iso_or_dt, now: Optional[datetime] = None) -> bool:
    if not iso_or_dt:
        return False
    try:
        dt = iso_or_dt if isinstance(iso_or_dt, datetime) else datetime.fromisoformat(str(iso_or_dt))
    except ValueError:
        return False
    return _aware(dt) >= riyadh_day_start(now)


SENT_STATES = ("sent", "form_sent", "bid_placed")


async def sent_today(session, now: Optional[datetime] = None) -> int:
    """Everything the team sent today on any channel: emails, contact forms and Freelancer bids."""
    n = sum(1 for c in await all_cards(session, 20000)
            if (c.evidence or {}).get("outreach") in SENT_STATES and is_today((c.evidence or {}).get("sent_at"), now))
    try:  # the CRM autopilot's emails share the same daily cap
        from src.services import crm_autopilot

        n += await crm_autopilot.sent_today(session, now)
    except Exception:  # noqa: BLE001 - a counting problem must not stop the cycle
        pass
    return n


async def email_already_used(session, email: str) -> bool:
    e = (email or "").lower()
    return any((c.evidence or {}).get("email", "").lower() == e and (c.evidence or {}).get("outreach")
               in ("sent", "sent_manual") for c in await all_cards(session, 500))


def _host_of(url: str) -> str:
    m = re.match(r"(?:https?://)?([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower().removeprefix("www.")


async def contact_already_used(session, url: str) -> bool:
    """One message per site, by any channel."""
    host = _host_of(url)
    return bool(host) and any(
        _host_of((c.evidence or {}).get("site") or "") == host
        and (c.evidence or {}).get("outreach") in ("sent", "form_sent", "sent_manual")
        for c in await all_cards(session, 500))

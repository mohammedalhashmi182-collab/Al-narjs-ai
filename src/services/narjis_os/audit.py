"""Audit log: every Al-Narjis OS agent decision is one append-only Decision row.

Rows use ``actor = "narjis-os:<role>"`` so the owner page can show the team's
trail without mixing in the rest of the company log. Evidence is kept short
and never carries secrets, phone numbers or emails.
"""
from __future__ import annotations

import re
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy import select

ACTOR_PREFIX = "narjis-os:"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Not inside ids: a UUID or hex key has letters/hyphens glued to its digit runs.
_PHONE = re.compile(r"(?<![A-Za-z0-9-])\+?\d[\d\s\-]{7,}\d(?![A-Za-z0-9-])")


def scrub(value: Any, limit: int = 400) -> Any:
    """Drop emails/phones and bound sizes before anything is logged."""
    if isinstance(value, str):
        return _PHONE.sub("[رقم]", _EMAIL.sub("[بريد]", value))[:limit]
    if isinstance(value, dict):
        return {str(k)[:60]: scrub(v, limit) for k, v in list(value.items())[:20]}
    if isinstance(value, (list, tuple)):
        return [scrub(v, limit) for v in list(value)[:20]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:limit]


async def log(session, role: str, decision: str, *, reason: str = "", evidence: Optional[dict] = None,
              status: str = "done", run_id: Optional[str] = None) -> None:
    from src.models import Decision

    ev = scrub(evidence or {})
    if run_id:
        ev["run_id"] = run_id
    session.add(Decision(
        id=uuid4(), decision=scrub(decision, 500), reason=scrub(reason, 800) or None, evidence=ev,
        actor=f"{ACTOR_PREFIX}{role}"[:100], status=status[:30],
    ))
    await session.flush()


async def recent(session, limit: int = 50, run_id: Optional[str] = None) -> list[dict]:
    from src.models import Decision

    q = select(Decision).where(Decision.actor.like(f"{ACTOR_PREFIX}%")).order_by(Decision.created_at.desc())
    rows = (await session.execute(q.limit(500 if run_id else limit))).scalars().all()
    out = []
    for d in rows:
        if run_id and (d.evidence or {}).get("run_id") != run_id:
            continue
        item = d.to_dict()
        item["role"] = d.actor[len(ACTOR_PREFIX):]
        out.append(item)
        if len(out) >= limit:
            break
    return out

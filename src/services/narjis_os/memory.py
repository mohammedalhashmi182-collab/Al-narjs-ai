"""Shared team memory: short lessons every role can read before working.

Stored as ``Decision`` rows (actor ``narjis-memory``), no new table. A lesson is
written when the critic holds something or a source fails, and the latest
lessons are fed back into the writers' model feedback and shown on /owner/os.
"""
from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

ACTOR = "narjis-memory"
MAX_LEN = 240


async def remember(session, lesson: str, *, kind: str = "lesson", role: str = "critic") -> None:
    from src.models import Decision

    text = (lesson or "").strip()[:MAX_LEN]
    if not text:
        return
    last = (await session.execute(select(Decision).where(Decision.actor == ACTOR)
                                  .order_by(Decision.created_at.desc()).limit(20))).scalars().all()
    if any((d.reason or "") == text for d in last):
        return  # do not repeat the same lesson
    session.add(Decision(id=uuid4(), decision=f"memory:{kind}", reason=text, evidence={"role": role, "kind": kind},
                         actor=ACTOR, status="done"))
    await session.flush()


async def recall(session, limit: int = 8) -> list[dict]:
    from src.models import Decision

    rows = (await session.execute(select(Decision).where(Decision.actor == ACTOR)
                                  .order_by(Decision.created_at.desc()).limit(limit))).scalars().all()
    return [{"lesson": r.reason, "kind": (r.evidence or {}).get("kind"), "role": (r.evidence or {}).get("role"),
             "at": r.created_at.isoformat() if r.created_at else None} for r in rows]

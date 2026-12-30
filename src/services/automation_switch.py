"""Owner kill switch: one flag that pauses every automated (scheduled) job.

Two sources, either one pauses:

* ``AUTOMATION_PAUSED`` environment variable (``1``/``true``/``yes``/``on``).
  Set on Render and restart; the owner panel cannot clear it.
* The owner panel / API toggle, stored in the existing ``automation_channel_settings``
  table under the reserved key ``_automation`` (no new table, no migration).

Monitoring (``ops_uptime``) and the owner's daily digest are exempt: pausing must
never blind the owner. Messages to customers still need the owner's approval; this
switch only stops the jobs that prepare or push work.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)

SWITCH_KEY = "_automation"
PAUSED = "paused"
RUNNING = "running"
ENV_NAME = "AUTOMATION_PAUSED"
_TRUE = {"1", "true", "yes", "on"}
# Jobs that keep running while paused: they watch and report, they do not act.
EXEMPT_TARGET_TYPES = frozenset({"ops_uptime", "daily_digest", "twin_desktop_check"})


def env_paused() -> bool:
    return os.environ.get(ENV_NAME, "").strip().lower() in _TRUE


async def _row(session):
    from src.models.automation import ChannelSetting

    # populate_existing: ``updated_at`` is server-generated and is expired after a commit.
    return await session.get(ChannelSetting, SWITCH_KEY, populate_existing=True)


async def status(session) -> dict[str, Any]:
    """Current state. ``paused`` is true when either source says so."""
    row = await _row(session)
    panel = row is not None and row.mode == PAUSED
    env = env_paused()
    return {
        "paused": bool(env or panel),
        "env_paused": env,
        "panel_paused": panel,
        "source": "env" if env else ("owner" if panel else "none"),
        "changed_at": row.updated_at.isoformat() if row is not None and row.updated_at else None,
    }


async def is_paused(session) -> bool:
    try:
        return bool((await status(session))["paused"])
    except Exception:  # noqa: BLE001 - a broken read must not stop the env switch
        logger.warning("automation switch read failed")
        return env_paused()


def blocks(target_type: str, paused: bool) -> bool:
    return bool(paused) and (target_type or "") not in EXEMPT_TARGET_TYPES


async def set_paused(session, paused: bool, *, reason: str = "") -> dict[str, Any]:
    """Flip the panel switch and leave an audit line in the append-only decision log."""
    from uuid import uuid4

    from src.models import Decision
    from src.models.automation import ChannelSetting

    mode = PAUSED if paused else RUNNING
    row = await _row(session)
    if row is None:
        session.add(ChannelSetting(channel=SWITCH_KEY, mode=mode))
    else:
        row.mode = mode
    session.add(Decision(
        id=uuid4(),
        decision="automation paused by owner" if paused else "automation resumed by owner",
        reason=(reason or "")[:300] or None,
        evidence={"at": datetime.now(UTC).isoformat(), "env_paused": env_paused()},
        actor="owner",
        status="executed",
    ))
    await session.commit()
    return await status(session)

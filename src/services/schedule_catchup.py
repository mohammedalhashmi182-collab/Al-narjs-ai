"""Run a missed scheduled job once after a restart.

The in-process scheduler re-registers jobs on every boot and computes the next fire
time from "now", so a deploy at 09:29 silently skips the 09:30 CEO run. The
``schedules`` table already stores ``last_run_at`` (stamped by ``execute_schedule``),
so no new storage is needed: on boot, compare the latest cron firing that should
have happened with ``last_run_at`` and run the job once if it was missed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from src.utils.logger import get_logger

logger = get_logger(__name__)

# schedule name -> how late a catch-up is still useful.
CATCHUP_WINDOW: dict[str, timedelta] = {
    "ceo_engine.daily": timedelta(hours=20),
    "ceo_engine.intraday": timedelta(hours=5),
    "owner-daily-digest": timedelta(hours=10),
    "narjis-os-autopilot": timedelta(hours=2),
}
GRACE = timedelta(minutes=2)
_LOOKBACK = timedelta(hours=26)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def last_scheduled_fire(cron: str, tz: str, now: datetime) -> datetime | None:
    """The most recent time ``cron`` should have fired at or before ``now``."""
    from apscheduler.triggers.cron import CronTrigger

    try:
        trigger = CronTrigger.from_crontab(cron, timezone=tz or "UTC")
    except Exception:  # noqa: BLE001 - bad zone name: fall back to UTC like the scheduler does
        trigger = CronTrigger.from_crontab(cron, timezone="UTC")
    last = None
    cursor = now - _LOOKBACK
    nxt = trigger.get_next_fire_time(None, cursor)
    guard = 0
    while nxt is not None and nxt <= now and guard < 400:
        last = nxt
        nxt = trigger.get_next_fire_time(nxt, nxt + timedelta(seconds=1))
        guard += 1
    return last.astimezone(UTC) if last is not None else None


def is_missed(*, cron: str, tz: str, baseline: datetime | None, now: datetime, window: timedelta) -> bool:
    fire = last_scheduled_fire(cron, tz, now)
    if fire is None:
        return False
    if now - fire > window:
        return False
    base = _aware(baseline)
    return base is None or base + GRACE < fire


async def find_missed(session, now: datetime | None = None) -> list[Any]:
    from src.models import Schedule

    now = _aware(now) or datetime.now(UTC)
    rows = (
        await session.execute(
            select(Schedule).where(Schedule.is_active == True, Schedule.name.in_(list(CATCHUP_WINDOW)))  # noqa: E712
        )
    ).scalars().all()
    missed = []
    for sched in rows:
        if not sched.cron_expression:
            continue
        baseline = sched.last_run_at or sched.created_at
        if is_missed(
            cron=sched.cron_expression, tz=sched.timezone or "UTC", baseline=baseline,
            now=now, window=CATCHUP_WINDOW[sched.name],
        ):
            missed.append(sched)
    return missed


async def run_catchup(session_factory, now: datetime | None = None) -> list[dict]:
    """Run each missed job once. Skipped entirely while the kill switch is on."""
    from src.services import automation_switch
    from src.services.schedule_service import execute_schedule

    results: list[dict] = []
    async with session_factory() as session:
        if await automation_switch.is_paused(session):
            logger.info("catch-up skipped: automation paused")
            return results
        missed = await find_missed(session, now)
        ids = [(s.id, s.name) for s in missed]
    for sid, name in ids:
        try:
            async with session_factory() as session:
                outcome = await execute_schedule(session, sid)
            results.append({"name": name, "status": (outcome or {}).get("status")})
            logger.info("catch-up ran %s: %s", name, (outcome or {}).get("status"))
        except Exception as exc:  # noqa: BLE001 - one job must not stop the others
            results.append({"name": name, "status": "error"})
            logger.warning("catch-up failed for %s: %s", name, type(exc).__name__)
    return results

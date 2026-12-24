"""Expired one-shot schedules must not churn APScheduler on every restart."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from src.automation.scheduler import ONESHOT_MISFIRE_GRACE, oneshot_is_expired, oneshot_run_at


def test_past_oneshot_beyond_grace_is_expired():
    schedule = SimpleNamespace(
        cron_expression=None,
        interval_seconds=None,
        run_once_at=datetime(2026, 10, 8, 22, 25, 28, tzinfo=UTC),
        timezone="UTC",
    )
    now = datetime(2026, 12, 24, 15, 10, tzinfo=UTC)
    assert oneshot_is_expired(schedule, now=now)


def test_recent_oneshot_inside_grace_is_kept():
    now = datetime(2026, 12, 24, 15, 10, tzinfo=UTC)
    schedule = SimpleNamespace(
        cron_expression=None,
        interval_seconds=None,
        run_once_at=now - timedelta(hours=1),
        timezone="UTC",
    )
    assert not oneshot_is_expired(schedule, now=now)


def test_future_oneshot_and_recurring_jobs_are_kept():
    now = datetime(2026, 12, 24, 15, 10, tzinfo=UTC)
    future = SimpleNamespace(
        cron_expression=None,
        interval_seconds=None,
        run_once_at=now + timedelta(hours=2),
        timezone="UTC",
    )
    cron = SimpleNamespace(
        cron_expression="7,27,47 * * * *",
        interval_seconds=None,
        run_once_at=datetime(2026, 10, 8, 22, 25, 28, tzinfo=UTC),
        timezone="Asia/Riyadh",
    )
    interval = SimpleNamespace(
        cron_expression=None,
        interval_seconds=300,
        run_once_at=None,
        timezone="UTC",
    )
    assert not oneshot_is_expired(future, now=now)
    assert not oneshot_is_expired(cron, now=now)
    assert not oneshot_is_expired(interval, now=now)
    assert oneshot_run_at(cron) is None


def test_naive_riyadh_oneshot_uses_schedule_timezone():
    # Stored the same way lead follow-ups are written: naive Asia/Riyadh clock.
    schedule = SimpleNamespace(
        cron_expression=None,
        interval_seconds=None,
        run_once_at=datetime(2026, 10, 9, 0, 25, 28),
        timezone="Asia/Riyadh",
    )
    run_at = oneshot_run_at(schedule)
    assert run_at == datetime(2026, 10, 8, 21, 25, 28, tzinfo=UTC)
    now = run_at + ONESHOT_MISFIRE_GRACE + timedelta(minutes=1)
    assert oneshot_is_expired(schedule, now=now)


def test_add_schedule_job_skips_expired_oneshot():
    from src.automation.scheduler import AgentScheduler

    added = []

    class _Fake:
        def add_job(self, *a, **k):
            added.append(k.get("id"))

    s = AgentScheduler.__new__(AgentScheduler)
    s.scheduler = _Fake()
    expired = SimpleNamespace(
        id=uuid4(),
        cron_expression=None,
        interval_seconds=None,
        run_once_at=datetime(2026, 10, 8, 22, 25, 28, tzinfo=UTC),
        timezone="UTC",
    )
    s._add_schedule_job(expired)
    assert added == []

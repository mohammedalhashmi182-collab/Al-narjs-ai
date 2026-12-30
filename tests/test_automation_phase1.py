"""Automation phase 1: catch-up after restart, daily digest + failure alerts,
owner kill switch, and the yes/no channel-key report."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.core.owner_auth import make_session_token
from src.db.session import Base

RIYADH_OFFSET = timedelta(hours=3)


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("AUTOMATION_PAUSED", raising=False)


def _sched(name, target_type, cron, last_run_at=None, created_at=None, active=True):
    from src.models import Schedule

    return Schedule(
        name=name, target_type=target_type, target_id=uuid4(), cron_expression=cron,
        timezone="Asia/Riyadh", is_active=active, last_run_at=last_run_at,
        created_at=created_at or datetime(2026, 1, 1, tzinfo=UTC),
    )


# ------------------------------------------------------------------ catch-up

def test_last_scheduled_fire_is_in_riyadh_time():
    from src.services.schedule_catchup import last_scheduled_fire

    now = datetime(2026, 12, 3, 7, 0, tzinfo=UTC)  # 10:00 Riyadh
    fire = last_scheduled_fire("30 9 * * *", "Asia/Riyadh", now)
    assert fire == datetime(2026, 12, 3, 6, 30, tzinfo=UTC)
    before = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)  # 09:00 Riyadh: today's run not due yet
    assert last_scheduled_fire("30 9 * * *", "Asia/Riyadh", before) == datetime(2026, 12, 2, 6, 30, tzinfo=UTC)


def test_missed_when_never_ran_since_the_firing():
    from src.services.schedule_catchup import is_missed

    now = datetime(2026, 12, 3, 7, 0, tzinfo=UTC)
    kw = dict(cron="30 9 * * *", tz="Asia/Riyadh", now=now, window=timedelta(hours=20))
    assert is_missed(baseline=datetime(2026, 12, 2, 6, 30, 1, tzinfo=UTC), **kw) is True
    assert is_missed(baseline=datetime(2026, 12, 3, 6, 30, 2, tzinfo=UTC), **kw) is False
    assert is_missed(baseline=None, **kw) is True
    naive = datetime(2026, 12, 3, 6, 30, 2)  # SQLite returns naive datetimes
    assert is_missed(baseline=naive, **kw) is False


def test_too_old_a_firing_is_not_replayed():
    from src.services.schedule_catchup import is_missed

    now = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)  # long after the 06:30 firing
    assert is_missed(cron="30 9 * * *", tz="Asia/Riyadh", baseline=datetime(2026, 12, 2, 6, 31, tzinfo=UTC),
                     now=now, window=timedelta(hours=5)) is False


async def test_find_missed_only_returns_known_active_loops(maker):
    now = datetime(2026, 12, 3, 7, 0, tzinfo=UTC)
    async with maker() as s:
        s.add_all([
            _sched("ceo_engine.daily", "ceo_loop", "30 9 * * *", last_run_at=now - timedelta(days=1)),
            _sched("ceo_engine.intraday", "ceo_loop", "0 */6 * * *", last_run_at=now - timedelta(minutes=10)),
            _sched("automation_followups", "automation_followups", "0 * * * *"),
            _sched("owner-daily-digest", "daily_digest", "0 10 * * *", active=False),
        ])
        await s.commit()
    from src.services.schedule_catchup import find_missed

    async with maker() as s:
        names = sorted(x.name for x in await find_missed(s, now))
    # The daily loop missed 09:30; the intraday one ran after its 06:00 Riyadh firing
    # (03:00 UTC); unknown and inactive schedules are never replayed.
    assert names == ["ceo_engine.daily"]


async def test_run_catchup_runs_the_missed_job_once_and_stamps_it(maker, monkeypatch):
    now = datetime.now(UTC)
    async with maker() as s:
        s.add(_sched("owner-daily-digest", "daily_digest", "0 * * * *", last_run_at=now - timedelta(hours=2)))
        await s.commit()
    sent = []

    async def fake_send(session, now=None):
        sent.append(1)
        return {"status": "sent"}

    from src.services import daily_digest, schedule_catchup

    monkeypatch.setattr(daily_digest, "send_digest", fake_send)
    monkeypatch.setitem(schedule_catchup.CATCHUP_WINDOW, "owner-daily-digest", timedelta(hours=3))
    first = await schedule_catchup.run_catchup(maker)
    assert [r["name"] for r in first] == ["owner-daily-digest"] and sent == [1]
    second = await schedule_catchup.run_catchup(maker)
    assert second == [] and sent == [1]  # last_run_at was stamped, nothing is missed now


async def test_catchup_does_nothing_while_paused(maker, monkeypatch):
    monkeypatch.setenv("AUTOMATION_PAUSED", "1")
    async with maker() as s:
        s.add(_sched("ceo_engine.daily", "ceo_loop", "0 * * * *", last_run_at=datetime.now(UTC) - timedelta(hours=2)))
        await s.commit()
    from src.services import schedule_catchup

    assert await schedule_catchup.run_catchup(maker) == []


# --------------------------------------------------------------- kill switch

async def test_switch_env_and_panel_and_exemptions(maker, monkeypatch):
    from src.services import automation_switch as sw

    async with maker() as s:
        assert (await sw.status(s))["paused"] is False
        st = await sw.set_paused(s, True, reason="تجربة")
        assert st["paused"] and st["source"] == "owner" and st["panel_paused"]
        assert await sw.is_paused(s) is True
        st = await sw.set_paused(s, False)
        assert st["paused"] is False
        monkeypatch.setenv("AUTOMATION_PAUSED", "true")
        st = await sw.status(s)
        assert st["paused"] and st["source"] == "env"
        # the panel cannot clear the env switch
        st = await sw.set_paused(s, False)
        assert st["paused"] is True and st["env_paused"] is True
    assert sw.blocks("ceo_loop", True) and sw.blocks("automation_followups", True)
    assert not sw.blocks("ops_uptime", True) and not sw.blocks("daily_digest", True)
    assert not sw.blocks("ceo_loop", False)


async def test_switch_writes_audit_lines(maker):
    from src.models import Decision
    from src.services import automation_switch as sw

    async with maker() as s:
        await sw.set_paused(s, True)
        await sw.set_paused(s, False)
        rows = (await s.execute(select(Decision).where(Decision.actor == "owner"))).scalars().all()
    assert sorted(r.decision for r in rows) == ["automation paused by owner", "automation resumed by owner"]


async def test_paused_schedule_is_skipped_and_not_stamped(maker, monkeypatch):
    from src.models import Schedule
    from src.services.schedule_service import execute_schedule

    ran = []

    async def fake_followups(session):
        ran.append(1)
        return {"status": "ok"}

    import src.services.schedule_service as ss

    monkeypatch.setattr(ss, "_run_automation_followups", fake_followups)
    async with maker() as s:
        row = _sched("automation_followups", "automation_followups", "0 * * * *")
        s.add(row)
        await s.commit()
        sid = row.id
    monkeypatch.setenv("AUTOMATION_PAUSED", "1")
    async with maker() as s:
        out = await execute_schedule(s, sid)
    assert out["status"] == "paused" and ran == []
    async with maker() as s:
        assert (await s.get(Schedule, sid)).last_run_at is None
    monkeypatch.delenv("AUTOMATION_PAUSED")
    async with maker() as s:
        out = await execute_schedule(s, sid)
    assert out["status"] == "ok" and ran == [1]
    async with maker() as s:
        assert (await s.get(Schedule, sid)).last_run_at is not None


async def test_monitoring_keeps_running_while_paused(maker, monkeypatch):
    import src.services.schedule_service as ss
    from src.services.schedule_service import execute_schedule

    seen = []

    async def fake_uptime():
        seen.append(1)
        return {"status": "healthy"}

    monkeypatch.setattr(ss, "_run_ops_uptime", fake_uptime)
    monkeypatch.setenv("AUTOMATION_PAUSED", "1")
    async with maker() as s:
        row = _sched("ops-uptime-self-check", "ops_uptime", "*/5 * * * *")
        s.add(row)
        await s.commit()
        sid = row.id
    async with maker() as s:
        assert (await execute_schedule(s, sid))["status"] == "healthy"
    assert seen == [1]


# ------------------------------------------------------------ digest + alerts

async def _seed_digest_rows(maker):
    from src.models import Decision, Payment, Task
    from src.models.automation import ReplyDraft

    async with maker() as s:
        s.add(Decision(decision="CEO daily operating loop", actor="ceo", status="executed", evidence={}))
        s.add_all([
            Task(key="k1", title="Qualify 3 new/ready leads", owner_agent="sales_closer", status="completed"),
            Task(key="k2", title="Something with no executor", owner_agent="x", status="escalated"),
            Task(key="k3", title="Broken", owner_agent="x", status="failed"),
            Task(key="k4", title="Waiting", owner_agent="x", status="queued"),
        ])
        s.add_all([
            ReplyDraft(channel="email", recipient="a@example.com", draft_text="t", kind="outreach", status="pending"),
            ReplyDraft(channel="email", recipient="b@example.com", draft_text="t", kind="payment_link", status="pending"),
            ReplyDraft(channel="email", recipient="c@example.com", draft_text="t", kind="reply", status="sent"),
        ])
        s.add_all([
            Payment(amount=79000, status="paid", customer_name="x"),
            Payment(amount=149000, status="pending", customer_name="y"),
        ])
        s.add(Decision(decision="escalate budget_spend for sales_closer", actor="governance", status="escalated",
                       evidence={"action": "budget_spend"}))
        await s.commit()


async def test_digest_reports_real_numbers_in_arabic(maker):
    await _seed_digest_rows(maker)
    from src.services import daily_digest

    async with maker() as s:
        text = daily_digest.render(await daily_digest.collect(s))
    assert "تقرير النرجس اليومي" in text
    assert "خلصت: 1" in text and "فشلت: 1" in text and "وقفت وتنتظر قرارك أو منفّذ: 1" in text
    assert "رسائل: 2" in text and "رابط دفع 1" in text
    assert "790 ريال" in text  # paid sum, halalas -> SAR
    assert "1,490 ريال" in text  # unpaid
    assert "رسائل دفع أو فواتير تنتظر موافقتك: 1" in text
    assert "طلبات صرف أو تسعير أو التزام" in text and "نعم، راجع اللوحة" in text
    assert len(text) < 4096


async def test_digest_with_empty_database_makes_no_numbers_up(maker):
    from src.services import daily_digest

    async with maker() as s:
        text = daily_digest.render(await daily_digest.collect(s))
    assert "فاضي، ما ينتظرك شي" in text
    assert "قرار مطلوب منك في الفلوس: ما فيه" in text
    assert "ما سُجّل شي" in text
    assert "ما اشتغلت للحين" not in text or "غير مسجّلة" in text


async def test_digest_says_when_paused(maker, monkeypatch):
    monkeypatch.setenv("AUTOMATION_PAUSED", "1")
    from src.services import daily_digest

    async with maker() as s:
        text = daily_digest.render(await daily_digest.collect(s))
    assert "الأتمتة موقوفة" in text


async def test_send_digest_uses_the_existing_owner_alert_and_reports_failure(maker, monkeypatch):
    from src.services import daily_digest, telegram_sender

    sent = []

    async def ok(text):
        sent.append(text)
        return {"ok": True}

    monkeypatch.setattr(telegram_sender, "send_owner_alert", ok)
    async with maker() as s:
        assert (await daily_digest.send_digest(s))["status"] == "sent"
    assert len(sent) == 1 and "تقرير النرجس" in sent[0]

    async def nope(text):
        return {"ok": False, "error_code": "missing_chat"}

    monkeypatch.setattr(telegram_sender, "send_owner_alert", nope)
    async with maker() as s:
        out = await daily_digest.send_digest(s)
    assert out == {"status": "not_delivered", "reason": "missing_chat", "chars": out["chars"]}


async def test_failed_job_alerts_owner_once_and_logs_decision(maker, monkeypatch):
    import src.services.schedule_service as ss
    from src.models import Decision
    from src.services import ops_monitor, telegram_sender

    ops_monitor._reset_throttle()
    alerts = []

    async def fake_alert(text):
        alerts.append(text)
        return {"ok": True}

    async def boom(session):
        raise RuntimeError("db password=hunter2 refused")

    monkeypatch.setattr(telegram_sender, "send_owner_alert", fake_alert)
    monkeypatch.setattr(ss, "_run_automation_followups", boom)
    async with maker() as s:
        row = _sched("automation_followups", "automation_followups", "0 * * * *")
        s.add(row)
        await s.commit()
        sid = row.id
    for _ in range(2):
        async with maker() as s:
            out = await ss.execute_schedule(s, sid)
        assert out["status"] == "error"
    assert len(alerts) == 1  # throttled per job
    assert "automation_followups" in alerts[0] and "ما أُرسل شي للعملاء" in alerts[0]
    assert "hunter2" not in alerts[0]
    async with maker() as s:
        rows = (await s.execute(select(Decision).where(Decision.actor == "scheduler"))).scalars().all()
    assert len(rows) == 2 and all(r.status == "failed" for r in rows)


async def test_ceo_loop_reports_failed_tasks_as_error(monkeypatch):
    import src.services.schedule_service as ss
    from src.main import app

    class Brain:
        async def run_once(self):
            return {"priorities": [], "promoted": [], "task_runs": {"failed": 2}}

    monkeypatch.setattr(app.state, "company_brain", Brain(), raising=False)
    out = await ss._run_ceo_loop(None)
    assert out["status"] == "error"


async def test_digest_schedule_is_registered_once(maker):
    from src.automation.scheduler import ScheduleConfig
    from src.models import Schedule
    from src.services import daily_digest

    added = []

    class FakeScheduler:
        session_factory = maker

        async def add_schedule(self, cfg: ScheduleConfig):
            async with maker() as s:
                s.add(_sched(cfg.name, cfg.target_type, cfg.cron_expression))
                await s.commit()
            added.append(cfg)

    await daily_digest.ensure_digest_schedule(FakeScheduler())
    await daily_digest.ensure_digest_schedule(FakeScheduler())
    assert len(added) == 1
    assert added[0].cron_expression == "0 10 * * *" and added[0].timezone == "Asia/Riyadh"
    async with maker() as s:
        assert len((await s.execute(select(Schedule))).scalars().all()) == 1


# --------------------------------------------------------------- key report

SECRET_VALUES = {
    "GEMINI_API_KEY": "gem-SECRET-111", "SMTP_USERNAME": "owner@example.com", "SMTP_PASSWORD": "smtp-SECRET-222",
    "TELEGRAM_TOKEN": "tg-SECRET-333", "X_CONSUMER_KEY": "xck-SECRET-444",
}


def test_key_status_is_yes_no_only(monkeypatch):
    from src.services import automation_keys

    for name, value in SECRET_VALUES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TELEGRAM_OWNER_CHAT_ID", raising=False)
    report = automation_keys.key_status()
    blob = json.dumps(report, ensure_ascii=False)
    for value in SECRET_VALUES.values():
        assert value not in blob
    assert report["groups"]["ai_models"]["keys"]["GEMINI_API_KEY"] is True
    assert report["groups"]["ai_models"]["ready"] is True
    assert report["groups"]["email"]["ready"] is True  # username + password
    assert report["groups"]["telegram"]["ready"] is False  # owner chat id missing
    assert report["groups"]["x"]["ready"] is False
    assert all(isinstance(v, bool) for g in report["groups"].values() for v in g["keys"].values())


# ------------------------------------------------------------------ routes

async def _client(maker, owner: bool):
    from src.main import app

    app.state.session_factory = maker
    transport = httpx.ASGITransport(app=app)
    cookies = {"narjis_owner": make_session_token()} if owner else None
    return httpx.AsyncClient(transport=transport, base_url="http://test", cookies=cookies)


async def test_new_endpoints_are_owner_only(maker):
    async with await _client(maker, owner=False) as anon:
        for method, url in (("GET", "/api/owner/automation/keys"), ("GET", "/api/owner/automation/switch"),
                            ("POST", "/api/owner/automation/switch"), ("GET", "/api/owner/automation/digest/preview"),
                            ("POST", "/api/owner/automation/digest/send")):
            r = await anon.request(method, url, json={"paused": True} if method == "POST" else None)
            assert r.status_code in (302, 303, 401, 403), url


async def test_owner_toggles_the_switch_and_reads_keys(maker, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-SECRET-111")
    async with await _client(maker, owner=True) as c:
        r = await c.get("/api/owner/automation/switch")
        assert r.status_code == 200 and r.json()["paused"] is False
        r = await c.post("/api/owner/automation/switch", json={"paused": True, "reason": "اختبار"})
        assert r.json()["paused"] is True and r.json()["source"] == "owner"
        assert (await c.get("/api/owner/automation/switch")).json()["panel_paused"] is True
        r = await c.post("/api/owner/automation/switch", json={"paused": False})
        assert r.json()["paused"] is False
        keys = await c.get("/api/owner/automation/keys")
        assert keys.status_code == 200 and "gem-SECRET-111" not in keys.text
        assert keys.json()["groups"]["ai_models"]["keys"]["GEMINI_API_KEY"] is True
        assert "no-store" in keys.headers["cache-control"]
        prev = await c.get("/api/owner/automation/digest/preview")
        assert prev.status_code == 200 and "تقرير النرجس اليومي" in prev.json()["text"]
        page = await c.get("/owner/automation", follow_redirects=False)
        assert page.status_code == 302 and page.headers["location"] == "/owner#work"


async def test_env_switch_cannot_be_cleared_from_the_panel(maker, monkeypatch):
    monkeypatch.setenv("AUTOMATION_PAUSED", "1")
    async with await _client(maker, owner=True) as c:
        r = await c.post("/api/owner/automation/switch", json={"paused": False})
        assert r.json()["paused"] is True and r.json()["note"]


async def test_approval_behaviour_is_unchanged():
    from src.models.automation import CHANNEL_MODES

    assert CHANNEL_MODES == ("off", "review", "auto")

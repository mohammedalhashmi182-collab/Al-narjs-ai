"""Unified owner outbox: agents and automations only draft; the owner approves every send."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import AcquisitionLead
from src.models.automation import CHANNEL_MODES, ReplyDraft
from src.services import email_service, outbox, smart_reply

ROOT = Path(__file__).resolve().parents[1]
BANNER = "الدفع الإلكتروني قيد التفعيل"


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(maker, owner: bool = True):
    from src.main import app

    app.state.session_factory = maker
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                             cookies={"narjis_owner": make_session_token()} if owner else {})


@pytest.fixture
def mail(monkeypatch):
    calls: list[tuple] = []

    async def _send(to, subject, body, *a, **kw):
        calls.append((to, subject, body))
        return True

    monkeypatch.setattr(email_service, "send_email", _send)
    return calls


def test_auto_mode_is_available():
    assert CHANNEL_MODES == ("off", "review", "auto")


async def test_outbox_api_is_owner_only(maker):
    async with _client(maker, owner=False) as anon:
        for method, path in [("GET", "/api/owner/outbox/channels"), ("GET", "/api/owner/outbox/team"),
                             ("POST", "/api/owner/outbox")]:
            r = await anon.request(method, path, json={"channel": "email", "recipient": "a@b.c", "text": "x"})
            assert r.status_code in (401, 403), path


async def test_channel_status_lists_every_channel_with_what_is_missing(maker, monkeypatch):
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    async with _client(maker) as api:
        r = await api.get("/api/owner/outbox/channels")
    assert r.status_code == 200
    chans = {c["channel"]: c for c in r.json()["channels"]}
    assert set(chans) == {"whatsapp", "email", "telegram", "messenger", "instagram", "x"}
    email = chans["email"]
    assert email["connected"] is False and email["state"] == "غير مربوط"
    assert "SMTP_USERNAME" in email["needs"] and email["label"] == "البريد الإلكتروني"
    assert chans["x"]["connected"] is False and chans["x"]["posts_only"] is True
    # No secret values ever, only names.
    assert "TOKEN=" not in r.text


async def test_team_of_seven_is_on_in_autonomous_mode(maker):
    async with _client(maker) as api:
        r = await api.get("/api/owner/outbox/team")
    body = r.json()
    assert body["auto_send"] is False
    keys = [m["key"] for m in body["team"]]
    assert keys == ["director", "sales", "projects", "execution", "support", "billing", "quality"]
    assert all(m["enabled"] and m["mode"] == "autonomous" and not m["can_send_directly"] for m in body["team"])


async def test_agent_queues_then_owner_approves_email(maker, mail, monkeypatch):
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    async with _client(maker) as api:
        r = await api.post("/api/owner/outbox", json={
            "channel": "email", "recipient": "client@store.example", "text": "مرحبا، هذا عرضنا لمتجرك",
            "source": "sales", "subject": "عرض النرجس"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending" and d["kind"] == "agent" and d["meta"]["source"] == "sales"
        assert mail == []  # queueing never sends
        r = await api.post(f"/api/owner/automation/drafts/{d['id']}/approve", json={"text": "نص معدّل"})
        assert r.status_code == 200 and r.json()["status"] == "sent"
    assert mail == [("client@store.example", "عرض النرجس", "نص معدّل")]


async def test_unconnected_channel_keeps_draft_pending_with_arabic_reason(maker, mail, monkeypatch):
    monkeypatch.setattr(email_service, "is_configured", lambda: False)
    async with _client(maker) as api:
        did = (await api.post("/api/owner/outbox", json={
            "channel": "email", "recipient": "c@x.example", "text": "رسالة تجريبية"})).json()["id"]
        r = await api.post(f"/api/owner/automation/drafts/{did}/approve", json={})
        assert r.status_code == 409 and "غير مربوط" in r.json()["detail"]
    assert mail == []
    async with maker() as s:
        assert (await s.execute(select(ReplyDraft))).scalars().one().status == "pending"


async def test_unknown_channel_and_opted_out_lead_are_refused(maker):
    async with maker() as s:
        lead = AcquisitionLead(company_name="محل", phone="+966550000001", opt_out=True, lead_status="NEW")
        s.add(lead)
        await s.commit()
        lead_id = str(lead.id)
    async with _client(maker) as api:
        r = await api.post("/api/owner/outbox", json={"channel": "x", "recipient": "@a", "text": "هلا"})
        assert r.status_code == 422
        r = await api.post("/api/owner/outbox", json={"channel": "whatsapp", "recipient": "+966550000001",
                                                      "text": "هلا", "lead_id": lead_id})
        assert r.status_code == 409


async def test_queue_or_send_never_sends(maker, monkeypatch):
    async def _never(*a, **k):
        raise AssertionError("must not send without approval")

    monkeypatch.setattr(smart_reply, "deliver", _never)
    async with maker() as s:
        d = await smart_reply.queue_or_send(s, ReplyDraft(channel="whatsapp", recipient="966500000000",
                                                          kind="followup", draft_text="متابعة", status="pending"))
        assert d.status == "pending"


async def test_scheduled_lead_followup_is_drafted_not_sent(maker, mail):
    from src.services import schedule_service

    sched = SimpleNamespace(payload={"step": 2, "email": "lead@x.example", "name": "سارة"})
    async with maker() as s:
        res = await schedule_service._send_lead_followup(s, sched)
        d = (await s.execute(select(ReplyDraft))).scalars().one()
    assert res["status"] == "queued_for_approval" and mail == []
    assert d.channel == "email" and d.kind == "followup" and d.status == "pending"
    assert "سارة" in d.draft_text and d.meta["subject"]


async def test_studio_renders_outbox_in_arabic_without_banner_or_auto(maker):
    async with _client(maker) as api:
        r = await api.get("/", cookies={"narjis_lang": "ar"})
    assert r.status_code == 200
    html = r.text
    assert 'id="queue"' in html and 'id="qChannels"' in html and 'id="qTeam"' in html
    assert "قنوات الإرسال" in html
    # The team status is drawn by the studio script from /api/owner/outbox/team.
    js = (Path(__file__).resolve().parents[1] / "src/web/static/js/narjis-owner-studio.js").read_text(encoding="utf-8")
    assert "تنفيذ تلقائي" in js and "بموافقتك" not in js
    assert "بموافقتك" not in html
    assert 'value="auto"' not in html
    assert BANNER not in html


def test_no_payment_banner_or_auto_option_in_owner_files():
    for rel in ("src/web/templates/owner_studio.html", "src/web/templates/owner_automation.html",
                "src/web/static/js/narjis-owner-studio.js"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert BANNER not in text
    # Auto is an owner choice on the automation page only, never in the studio.
    for rel in ("src/web/templates/owner_studio.html", "src/web/static/js/narjis-owner-studio.js"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert '"auto"' not in text and "value=\"auto\"" not in text
    automation = (ROOT / "src/web/templates/owner_automation.html").read_text(encoding="utf-8")
    assert 'auto: "تلقائي"' in automation

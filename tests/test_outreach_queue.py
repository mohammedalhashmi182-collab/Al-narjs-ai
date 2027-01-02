"""Team prepares outreach, owner approves and sends: nothing leaves without the owner."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import AcquisitionLead
from src.models.automation import ReplyDraft
from src.services import email_service
from src.services import whatsapp_sender as ws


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
def sent(monkeypatch):
    calls: list[dict] = []

    async def _wa(record):
        calls.append({"channel": "whatsapp", "to": record.phone, "text": record.text})
        return {"ok": True, "message_id": "wamid.1", "provider_message_id": "wamid.1"}

    async def _mail(to, subject, body, *a, **kw):
        calls.append({"channel": "email", "to": to, "text": body})
        return True

    monkeypatch.setattr(ws, "_post_message", _wa)
    monkeypatch.setattr(email_service, "send_email", _mail)
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    return calls


async def _lead(maker, **kw) -> str:
    async with maker() as s:
        lead = AcquisitionLead(
            company_name=kw.get("company_name", "متجر العطور"), phone=kw.get("phone", "+966553078789"),
            email=kw.get("email"), lead_status=kw.get("lead_status", "NEW"), segment="ecommerce",
            priority="HIGH", priority_score=kw.get("score", 70), suggested_package="numuw",
            opt_out=kw.get("opt_out", False), source=kw.get("source", "website"),
        )
        s.add(lead)
        await s.commit()
        return str(lead.id)


async def _drafts(maker) -> list[ReplyDraft]:
    async with maker() as s:
        return list((await s.execute(select(ReplyDraft))).scalars())


async def test_outreach_endpoints_are_owner_only(maker):
    lid = await _lead(maker)
    async with _client(maker, owner=False) as anon:
        r1 = await anon.post(f"/api/acquisition/leads/{lid}/queue", json={"text": "مرحبا، عندنا عرض لمتجرك"})
        r2 = await anon.post("/api/owner/outreach/prepare", json={})
    assert r1.status_code in (401, 403) and r2.status_code in (401, 403)
    assert await _drafts(maker) == []


async def test_queued_outreach_never_sends_until_approved(maker, sent):
    lid = await _lead(maker, lead_status="REPLIED")  # WhatsApp only goes to a lead who asked for contact
    async with _client(maker) as api:
        # Even with the channel in auto mode, outreach waits for the owner.
        await api.put("/api/owner/automation/channels/whatsapp", json={"mode": "auto"})
        r = await api.post(f"/api/acquisition/leads/{lid}/queue", json={"text": "عرض تجريبي لمتجرك الكريم، تحبون نرسله لكم؟"})
        assert r.status_code == 200, r.text
        assert sent == []
        drafts = (await api.get("/api/owner/automation/drafts")).json()["drafts"]
        assert len(drafts) == 1 and drafts[0]["kind"] == "outreach" and drafts[0]["status"] == "pending"


async def test_opted_out_lead_is_refused(maker, sent):
    lid = await _lead(maker, opt_out=True)
    async with _client(maker) as api:
        r = await api.post(f"/api/acquisition/leads/{lid}/queue", json={"text": "مرحبا، عندنا عرض لمتجرك"})
    assert r.status_code == 409
    assert await _drafts(maker) == [] and sent == []


async def test_email_outreach_needs_an_address_and_sends_by_email(maker, sent):
    no_mail = await _lead(maker, phone="+966553078780")
    with_mail = await _lead(maker, phone="+966553078781", email="owner@store.example")
    async with _client(maker) as api:
        r = await api.post(f"/api/acquisition/leads/{no_mail}/queue", json={"text": "مرحبا، عندنا عرض لمتجرك", "channel": "email"})
        assert r.status_code == 422
        r = await api.post(f"/api/acquisition/leads/{with_mail}/queue", json={"text": "عرض بالبريد لمتجرك الكريم، يناسبكم؟", "channel": "email"})
        assert r.status_code == 200, r.text
        did = (await api.get("/api/owner/automation/drafts")).json()["drafts"][0]["id"]
        r = await api.post(f"/api/owner/automation/drafts/{did}/approve", json={})
        assert r.status_code == 200, r.text
    assert sent == [{"channel": "email", "to": "owner@store.example", "text": "عرض بالبريد لمتجرك الكريم، يناسبكم؟"}]


async def test_prepare_drafts_eligible_leads_once_and_skips_the_rest(maker, sent):
    by_email = await _lead(maker, phone="+966553078782", email="cold@store.example")  # cold: email only
    asked = await _lead(maker, phone="+966553078785", lead_status="REPLIED")          # asked: WhatsApp ok
    await _lead(maker, phone="+966553078786")                                         # cold, no email: none
    await _lead(maker, phone="+966553078783", opt_out=True)
    await _lead(maker, phone="", company_name="بلا جوال")
    await _lead(maker, phone="+966553078784", lead_status="WON")
    introduced = await _lead(maker, phone="+966553078787", source="excel_import")  # owner-approved list: WhatsApp ok
    async with _client(maker) as api:
        r = await api.post("/api/owner/outreach/prepare", json={"limit": 20})
        assert r.status_code == 200, r.text
        assert r.json()["skipped"]["no_free_channel"] >= 1
        r2 = await api.post("/api/owner/outreach/prepare", json={"limit": 20})
        assert r2.status_code == 200, r2.text
    drafts = await _drafts(maker)
    assert {str(d.lead_id): d.channel for d in drafts} == {
        by_email: "email", asked: "whatsapp", introduced: "whatsapp"}
    assert all(d.status == "pending" and d.draft_text for d in drafts)
    assert sent == []


async def test_cold_lead_never_gets_a_whatsapp_draft(maker, sent):
    lid = await _lead(maker)  # NEW, never replied
    async with _client(maker) as api:
        r = await api.post(f"/api/acquisition/leads/{lid}/queue",
                           json={"text": "عرض تجريبي لمتجرك الكريم، تحبون نرسله لكم؟", "channel": "whatsapp"})
    assert r.status_code == 409
    assert await _drafts(maker) == [] and sent == []


async def test_broken_text_never_reaches_the_queue(maker, sent):
    lid = await _lead(maker, lead_status="REPLIED")
    bad = ("السلام عليكم مؤسسة رواد الدقة للمقاولا، لاحظنا أن مؤسسة رواد الدقة للمقاولا طلبت عرض سعر "
           "سابقاً معنا. نقدر نرسل لكم Demo قصير — يناسبكم؟")
    async with _client(maker) as api:
        r = await api.post(f"/api/acquisition/leads/{lid}/queue", json={"text": bad})
    assert r.status_code == 422
    assert await _drafts(maker) == []


async def test_prepare_imported_lead_without_mobile_falls_back_to_email(maker, sent):
    lid = await _lead(maker, phone="", email="owner@imported-store.example", source="excel_import")
    async with _client(maker) as api:
        r = await api.post("/api/owner/outreach/prepare", json={"limit": 20})
        assert r.status_code == 200, r.text
        assert r.json()["prepared"] == 1
    drafts = await _drafts(maker)
    assert len(drafts) == 1
    assert str(drafts[0].lead_id) == lid
    assert drafts[0].channel == "email" and drafts[0].status == "pending"
    assert sent == []


async def test_prepare_scans_beyond_first_window(maker, sent):
    for i in range(85):
        await _lead(maker, phone=f"+96655308{i:04d}", score=90)  # cold, no email: no free channel
    eligible = await _lead(maker, phone="+966553089999", email="owner@eligible-store.example", score=1)
    async with _client(maker) as api:
        r = await api.post("/api/owner/outreach/prepare", json={"limit": 1})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["prepared"] == 1
        assert body["examined"] > 80
    drafts = await _drafts(maker)
    assert len(drafts) == 1 and str(drafts[0].lead_id) == eligible
    assert drafts[0].channel == "email" and drafts[0].status == "pending"
    assert sent == []

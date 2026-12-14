"""Owner handoffs must honour the current lead and recipient decisions."""

from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import AcquisitionLead, LeadEvent
from src.models.automation import ReplyDraft
from src.models.funnel import FunnelCallback
from src.models.orchestration import SuppressionEntry
from src.services import email_service, smart_reply, suppression

EMAIL = "Sales@shop.example"
PHONE = "0550000001"
MESSAGE = "عرض تجريبي لمتجرك الكريم، تحبون نرسله لكم؟"


@pytest.fixture
async def desk(monkeypatch):
    from src.main import app

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        models = (AcquisitionLead, LeadEvent, ReplyDraft, FunnelCallback, SuppressionEntry)
        await conn.run_sync(Base.metadata.create_all, tables=[model.__table__ for model in models])
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app.state, "session_factory", maker, raising=False)
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    monkeypatch.setattr(
        smart_reply, "_send_draft", AsyncMock(side_effect=AssertionError("unexpected delivery"))
    )
    async with maker() as session:
        lead = AcquisitionLead(
            company_name="متجر العطور", source="introduced", phone_raw=PHONE, email=EMAIL
        )
        session.add(lead)
        await session.commit()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        cookies={"narjis_owner": make_session_token()},
    ) as client:
        yield client, maker, lead.id
    await engine.dispose()


@pytest.mark.parametrize(
    "kind,value,channel",
    [
        ("email", EMAIL.lower(), "email"),
        ("domain", "shop.example", "email"),
        ("phone", PHONE, "whatsapp"),
    ],
)
async def test_suppression_only_blocks_matching_channel(desk, kind, value, channel):
    client, maker, lead_id = desk
    path = f"/api/acquisition/leads/{lead_id}"
    async with maker() as session:
        rows = suppression.parse_suppression_csv(f"kind,value\n{kind},{value}")
        await suppression.store_fingerprints(session, rows)
        await session.commit()
    detail = (await client.get(path)).json()
    assert detail["lead"]["whatsapp_allowed"] is (channel != "whatsapp")
    assert detail["lead"]["email_allowed"] is (channel != "email")
    assert detail["draft"]["lead_mobile"] == "966550000001"
    queued = await client.post(path + "/queue", json={"text": MESSAGE, "channel": channel})
    logged = await client.post(path + "/status", json={"status": "CONTACTED", "channel": channel})
    assert queued.status_code == logged.status_code == 409
    async with maker() as session:
        assert await session.scalar(select(ReplyDraft)) is None
        assert await session.scalar(select(LeadEvent)) is None


@pytest.mark.parametrize("channel", ["whatsapp", "email"])
@pytest.mark.parametrize("stop", ["opt_out", "DO_NOT_CONTACT", "suppression"])
async def test_recheck_permission_before_approval_and_manual_log(desk, channel, stop):
    client, maker, lead_id = desk
    path = f"/api/acquisition/leads/{lead_id}"
    recipient = EMAIL if channel == "email" else "966550000001"
    async with maker() as session:
        draft = ReplyDraft(
            lead_id=lead_id,
            recipient=recipient,
            channel=channel,
            kind="followup",
            draft_text=MESSAGE,
            status="pending",
        )
        session.add(draft)
        await session.commit()
    async with maker() as session:
        lead = await session.get(AcquisitionLead, lead_id)
        if stop == "opt_out":
            lead.opt_out = True
        elif stop == "DO_NOT_CONTACT":
            lead.lead_status = stop
        else:
            await suppression.store_fingerprints(session, suppression.fingerprints_for(recipient))
        await session.commit()
    approval = await client.post(f"/api/owner/automation/drafts/{draft.id}/approve", json={})
    logged = await client.post(path + "/status", json={"status": "CONTACTED", "channel": channel})
    assert approval.status_code == logged.status_code == 409
    if stop != "suppression":
        followup = await client.post(path + "/followup", json={"days": 1})
        assert followup.status_code == 409
    smart_reply._send_draft.assert_not_awaited()
    async with maker() as session:
        assert (await session.get(ReplyDraft, draft.id)).status == "pending"
        lead = await session.get(AcquisitionLead, lead_id)
        assert lead.last_contacted_at is None
        assert lead.next_followup_at is None
        assert lead.lead_status == ("DO_NOT_CONTACT" if stop == "DO_NOT_CONTACT" else "NEW")


async def test_manual_log_rechecks_whatsapp_consent_without_blocking_email(desk):
    client, maker, lead_id = desk
    async with maker() as session:
        lead = await session.get(AcquisitionLead, lead_id)
        lead.source = "website"
        await session.commit()
    path = f"/api/acquisition/leads/{lead_id}/status"
    denied = await client.post(path, json={"status": "CONTACTED", "channel": "whatsapp"})
    accepted = await client.post(path, json={"status": "CONTACTED", "channel": "email"})
    assert denied.status_code == 409
    assert accepted.status_code == 200
    async with maker() as session:
        assert (await session.scalars(select(LeadEvent.channel))).all() == ["email"]

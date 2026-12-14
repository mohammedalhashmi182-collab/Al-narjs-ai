"""Local checks for the owner's read-only channel status."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from src.config.settings import settings
from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import Decision, InboundMessage
from src.services.narjis_os import funnel, sequence
from src.services.narjis_os.contact_status import contact_status

PATH = "/api/owner/os/contact-status"
OAUTH = ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REFRESH_TOKEN")


@pytest.fixture
async def maker(monkeypatch):
    for key in OAUTH:
        monkeypatch.delenv(key, raising=False)
    for key in ("smtp_username", "smtp_password", "brevo_api_key", "whatsapp_token",
                "whatsapp_phone_number_id", "whatsapp_app_secret", "whatsapp_webhook_verify_token"):
        monkeypatch.setattr(settings, key, "")
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def test_owner_only_no_store_and_no_contact_details(maker, monkeypatch):
    from src.main import app

    monkeypatch.setattr(app.state, "session_factory", maker, raising=False)
    for key in OAUTH:
        monkeypatch.setenv(key, "private-value")
    monkeypatch.setattr(settings, "whatsapp_token", "private-value")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "private-id")
    hold = {"hold": "reply_check_unavailable", "email": "private@example.com"}
    async with maker() as session:
        for state in (*sequence.STOP_STATES, "active", None):
            session.add(Decision(actor=funnel.ACTOR, decision="private", evidence={**hold, "status": state}))
        session.add(Decision(actor="other", decision="private", evidence=hold))
        session.add(Decision(actor=funnel.ACTOR, decision="private", evidence={"hold": "send_failed"}))
        await session.commit()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(PATH)).status_code == 401
        client.cookies.set("narjis_owner", make_session_token())
        response = await client.get(PATH)
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    assert response.json() == {
        "gmail_reply_configured": True,
        "gmail_holds": 2,
        "email_send_configured": True,
        "whatsapp_send_configured": True,
        "whatsapp_webhook_configured": False,
        "whatsapp_inbound_7d": 0,
        "whatsapp_last_inbound": None,
    }


async def test_independent_channel_configuration(maker, monkeypatch):
    for key in OAUTH[:2]:
        monkeypatch.setenv(key, "private")
    monkeypatch.setattr(settings, "smtp_username", "office@example.com")
    monkeypatch.setattr(settings, "smtp_password", "private")
    monkeypatch.setattr(settings, "whatsapp_app_secret", "private")
    monkeypatch.setattr(settings, "whatsapp_webhook_verify_token", "private")
    async with maker() as session:
        status = await contact_status(session)
    assert status["email_send_configured"] is True
    assert status["gmail_reply_configured"] is False
    assert status["gmail_holds"] == 0
    assert status["whatsapp_send_configured"] is False
    assert status["whatsapp_webhook_configured"] is True


async def test_inbound_rolling_window_and_last_seen_exclude_tenants_and_other_channels(maker):
    now = datetime(2026, 12, 14, 2, tzinfo=UTC)
    cutoff = now - timedelta(days=7)
    latest = now - timedelta(hours=1)
    async with maker() as session:
        session.add_all([
            InboundMessage(provider_message_id="wamid.old", occurred_at=cutoff - timedelta(seconds=1), created_at=now),
            InboundMessage(provider_message_id="wamid.exact", occurred_at=cutoff),
            InboundMessage(provider_message_id="wamid.fallback", created_at=latest, text="private body"),
            InboundMessage(provider_message_id="wamid.future", occurred_at=now + timedelta(hours=1)),
            InboundMessage(provider_message_id="wamid.tenant", project_id=uuid4(), occurred_at=now),
            InboundMessage(provider_message_id="telegram.123", occurred_at=now),
        ])
        await session.commit()
        status = await contact_status(session, now=now)
        assert status["whatsapp_inbound_7d"] == 2
        assert status["whatsapp_last_inbound"] == latest.isoformat()
        later = await contact_status(session, now=now + timedelta(days=9))
        assert later["whatsapp_inbound_7d"] == 0
        assert later["whatsapp_last_inbound"] == (now + timedelta(hours=1)).isoformat()

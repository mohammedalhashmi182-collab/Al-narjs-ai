"""Consent states for measurement: unset, granted, and denied."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.main import app
from src.models.ops import FunnelEvent
from src.services import funnel
from src.utils.rate_limit import beacon_limiter


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_banner_and_consent_mode_render_on_public_pages(client: TestClient):
    for path in ("/ar/home", "/en/consult", "/ar/privacy"):
        html = client.get(path).text
        assert 'id="cookieConsent"' in html, path
        assert 'id="cookieAccept"' in html and 'id="cookieReject"' in html, path
        assert "gtag('consent', 'default'" in html, path
        assert "fbq('consent', 'grant')" in html, path


def test_privacy_copy_matches_banner_behavior(client: TestClient):
    ar = client.get("/ar/privacy").text
    en = client.get("/en/privacy").text
    assert "قبل أن تختار موافق أو رفض" in ar
    assert "until you choose Accept or Reject" in en
    assert 'id="privacyCookieManage"' in ar and 'id="privacyCookieManage"' in en


def test_conversion_guards_are_present():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "src" / "web" / "templates"
    portal = (root / "portal.html").read_text(encoding="utf-8")
    status = (root / "payment_status.html").read_text(encoding="utf-8")
    consult = (root / "consult.html").read_text(encoding="utf-8")
    landing = (root / "landing.html").read_text(encoding="utf-8")
    assert "begin_checkout" in portal and "__narjsCheckout" in portal
    assert "narjs-purchase-" in status and "sessionStorage" in status
    assert "narjsTrackLead" in consult and "narjsTrackContact" in consult
    assert "narjsTrackContact" in landing
    assert "narjs_consent=denied" in consult


@pytest.fixture
async def api(monkeypatch):
    import src.models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    app.state.session_factory = maker
    monkeypatch.setattr(funnel, "session_factory", maker)
    beacon_limiter.reset()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, maker
    beacon_limiter.reset()
    await engine.dispose()


async def _event_count(maker) -> int:
    async with maker() as session:
        return int((await session.execute(select(func.count()).select_from(FunnelEvent))).scalar_one())


@pytest.mark.parametrize(
    "cookie,stored",
    [(None, 0), ("narjs_consent=denied", 0), ("narjs_consent=granted", 1)],
)
async def test_events_require_granted_consent(api, cookie, stored):
    client, maker = api
    headers = {"Cookie": cookie} if cookie else {}
    response = await client.post("/api/events", json={"event": "landing_view"}, headers=headers)
    assert response.status_code == 204
    assert await _event_count(maker) == stored


async def test_hot_leads_blocked_when_consent_denied(api, monkeypatch):
    from src.services import hot_lead

    client, _maker = api
    seen: list[str] = []

    async def fake(text):
        seen.append(text)
        return {"ok": True, "channel": "telegram"}

    monkeypatch.setattr(hot_lead, "deliver_alert", fake)
    denied = await client.post(
        "/api/hot-leads",
        json={"kind": "whatsapp_click", "page": "/consult", "message": "استشارة"},
        headers={"Cookie": "narjs_consent=denied"},
    )
    assert denied.status_code == 200
    assert denied.json()["alerted"] is False
    assert seen == []

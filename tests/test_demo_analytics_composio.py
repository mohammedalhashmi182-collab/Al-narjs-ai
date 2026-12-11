"""PostHog tracking on /demo/bot/<slug>, and the Composio client's owner-approval gate."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.services import composio_client, demo_analytics

SECRET = "s3cret-for-tests"
PH_KEY = "phc_test_key_7b21"
CO_KEY = "ak_test_composio_4c90"
BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
PAGE = ("Nukhba Dental Clinics in Riyadh offer teeth whitening, orthodontics and implants. "
        "Book a visit with our team from Saturday to Thursday.")


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def app(maker, monkeypatch):
    from src.main import app as fastapi_app

    monkeypatch.setenv("CRON_SECRET", SECRET)
    had = hasattr(fastapi_app.state, "session_factory")
    previous = getattr(fastapi_app.state, "session_factory", None)
    fastapi_app.state.session_factory = maker
    yield fastapi_app
    if had:
        fastapi_app.state.session_factory = previous
    else:
        del fastapi_app.state.session_factory


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from src.services.narjis_os import demo_register

    for name in ("POSTHOG_API_KEY", "COMPOSIO_API_KEY", "COMPOSIO_USER_ID"):
        monkeypatch.delenv(name, raising=False)
    demo_register.reset_limits()
    demo_analytics.reset()
    yield
    demo_register.reset_limits()
    demo_analytics.reset()


@pytest.fixture
def captured(monkeypatch):
    seen = []

    async def capture(slug, event, **props):
        seen.append((slug, event, props))
        return True

    monkeypatch.setattr(demo_analytics, "capture", capture)
    return seen


async def _call(app, method, path, payload=None, ua=BROWSER):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {"user-agent": ua, "x-cron-secret": SECRET}
        if method == "POST":
            return await client.post(path, json=payload, headers=headers)
        return await client.get(path, headers=headers)


async def _demo(app) -> str:
    body = {"company_name": "Nukhba Dental Clinics", "source_url": "https://nukhba.example.sa/",
            "page_text": PAGE, "language": "en"}
    return (await _call(app, "POST", "/api/demo/bot", body)).json()["slug"]


# --------------------------------------------------------------------------- PostHog

async def test_without_a_key_nothing_is_tracked(app, captured):
    slug = await _demo(app)
    page = await _call(app, "GET", f"/demo/bot/{slug}")
    assert page.status_code == 200 and "narjis-demo-track.js" not in page.text
    click = await _call(app, "POST", f"/api/demo-bot/{slug}/event", {"target": "chip"})
    assert click.status_code == 204 and captured == []


async def test_opening_a_demo_is_counted_once_per_visit_but_not_for_link_previews(app, captured, monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", PH_KEY)
    slug = await _demo(app)
    page = await _call(app, "GET", f"/demo/bot/{slug}")
    assert f'src="/static/js/narjis-demo-track.js?v=20261211" data-slug="{slug}"' in page.text
    assert PH_KEY not in page.text
    assert captured == [(slug, "demo_opened", {"page": "bot"})]
    for preview in ("WhatsApp/2.24.1 A", "TelegramBot (like TwitterBot)", "facebookexternalhit/1.1", ""):
        await _call(app, "GET", f"/demo/bot/{slug}", ua=preview)
    assert len(captured) == 1


async def test_clicks_are_forwarded_with_a_fixed_target_only(app, captured, monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", PH_KEY)
    slug = await _demo(app)
    ok = await _call(app, "POST", f"/api/demo-bot/{slug}/event", {"target": "tab:logs"})
    odd = await _call(app, "POST", f"/api/demo-bot/{slug}/event", {"target": "email:someone@example.com"})
    missing = await _call(app, "POST", "/api/demo-bot/no-such-demo/event", {"target": "chip"})
    assert (ok.status_code, odd.status_code, missing.status_code) == (204, 204, 404)
    assert captured == [(slug, "demo_click", {"target": "tab:logs"})]
    monkeypatch.setattr(demo_analytics, "MAX_EVENTS", 2)
    for _ in range(3):
        await _call(app, "POST", f"/api/demo-bot/{slug}/event", {"target": "chip"})
    assert len(captured) == 2  # capped per visitor and demo


async def test_the_event_carries_the_slug_only_and_a_failure_hides_the_key(monkeypatch, caplog):
    monkeypatch.setenv("POSTHOG_API_KEY", PH_KEY)
    sent = []

    def handler(request):
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"status": 1})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await demo_analytics.capture("nukhba-1a2b", "demo_click", target="chip", http=http)
    url, body = sent[0]
    assert url == "https://us.i.posthog.com/i/v0/e/" and demo_analytics.HOST == "https://us.posthog.com"
    assert set(body) == {"api_key", "event", "distinct_id", "properties", "timestamp"}
    assert body["distinct_id"] == "demo:nukhba-1a2b"
    assert body["properties"] == {"slug": "nukhba-1a2b", "target": "chip", "$geoip_disable": True,
                                  "$process_person_profile": False}

    def down(request):
        raise httpx.ConnectError(f"refused {PH_KEY}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as http:
        assert await demo_analytics.capture("nukhba-1a2b", "demo_opened", http=http) is False
    assert "ConnectError" in caplog.text and PH_KEY not in caplog.text
    monkeypatch.delenv("POSTHOG_API_KEY")
    assert await demo_analytics.capture("nukhba-1a2b", "demo_opened") is False


def test_the_page_script_sends_no_text():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "src/web/static/js/narjis-demo-track.js").read_text(encoding="utf-8")
    assert "JSON.stringify({ target: target })" in js and "value" not in js and "innerText" not in js


# --------------------------------------------------------------------------- Composio

def _draft(**over):
    data = {"channel": "email", "recipient": "info@nukhba.example.sa", "status": "pending",
            "draft_text": "Hello, your demo: https://alnarjisai.com/demo/bot/nukhba-1a2b", "final_text": None,
            "meta": {"subject": "Your demo", "owner_approved_at": "2026-12-11T08:00:00+00:00"}}
    data.update(over)
    return SimpleNamespace(**data)


def _never(request):
    raise AssertionError("nothing may be sent")


async def test_without_a_key_composio_sends_nothing():
    async with httpx.AsyncClient(transport=httpx.MockTransport(_never)) as http:
        assert await composio_client.execute("GMAIL_SEND_EMAIL", {}, http=http) == {"ok": False,
                                                                                     "error": "not_configured"}
        assert await composio_client.send_demo_email(_draft(), http=http) == {"ok": False, "error": "not_configured"}
        assert await composio_client.connected_toolkits(http=http) == set()
    assert composio_client.configured() is False


@pytest.mark.parametrize("draft", [
    _draft(meta={"subject": "Your demo"}),  # not approved by the owner
    _draft(status="sent"),
    _draft(channel="whatsapp"),
    _draft(meta=None),
])
async def test_only_an_owner_approved_email_can_be_sent_or_booked(monkeypatch, draft):
    monkeypatch.setenv("COMPOSIO_API_KEY", CO_KEY)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_never)) as http:
        with pytest.raises(composio_client.NotApproved):
            await composio_client.send_demo_email(draft, http=http)
        with pytest.raises(composio_client.NotApproved):
            await composio_client.book_demo_meeting(draft, start=datetime(2026, 12, 14, 10, tzinfo=UTC),
                                                    title="Demo call", http=http)


async def test_an_approved_email_goes_out_through_gmail(monkeypatch):
    monkeypatch.setenv("COMPOSIO_API_KEY", CO_KEY)
    monkeypatch.setenv("COMPOSIO_USER_ID", "alnarjis-owner")
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers["x-api-key"], json.loads(request.content)))
        return httpx.Response(200, json={"successful": True, "data": {"id": "msg-1"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await composio_client.send_demo_email(_draft(final_text="Edited by the owner"), http=http)
    assert result == {"ok": True, "data": {"id": "msg-1"}}
    url, key, body = seen[0]
    assert url == "https://backend.composio.dev/api/v3/tools/execute/GMAIL_SEND_EMAIL" and key == CO_KEY
    assert body == {"user_id": "alnarjis-owner", "arguments": {
        "recipient_email": "info@nukhba.example.sa", "subject": "Your demo", "body": "Edited by the owner"}}


async def test_a_meeting_needs_a_timezone_and_invites_only_the_recipient(monkeypatch):
    monkeypatch.setenv("COMPOSIO_API_KEY", CO_KEY)
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["arguments"])
        return httpx.Response(200, json={"successful": True, "data": {}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(ValueError):
            await composio_client.book_demo_meeting(_draft(), start=datetime(2026, 12, 14, 10), title="x", http=http)
        await composio_client.book_demo_meeting(_draft(), start=datetime(2026, 12, 14, 7, tzinfo=UTC),
                                                title="Al Narjis demo call", minutes=45, http=http)
    assert seen == [{"summary": "Al Narjis demo call", "start_datetime": "2026-12-14T07:00:00+00:00",
                     "timezone": "Asia/Riyadh", "event_duration_hour": 0, "event_duration_minutes": 45,
                     "attendees": ["info@nukhba.example.sa"]}]


async def test_composio_failures_never_show_the_key(monkeypatch, caplog):
    monkeypatch.setenv("COMPOSIO_API_KEY", CO_KEY)

    def handler(request):
        return httpx.Response(500, text=f"bad key {CO_KEY}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await composio_client.send_demo_email(_draft(), http=http) == {"ok": False, "error": "http_500"}
    assert "HTTP 500" in caplog.text and CO_KEY not in caplog.text


async def test_owner_approval_stamps_the_draft_before_it_is_sent(monkeypatch):
    from src.services import outbox, smart_reply

    draft = _draft(meta={"subject": "Your demo"})
    seen = {}

    async def pending(session, draft_id):
        return draft

    async def gate(session, d):
        return None

    async def send(session, d, base_url=None):
        seen["approved"] = composio_client.owner_approved(d)
        return d

    monkeypatch.setattr(smart_reply, "_pending", pending)
    monkeypatch.setattr(outbox, "ensure_sendable", lambda channel: None)
    monkeypatch.setattr(smart_reply, "_outreach_gate_or_raise", gate)
    monkeypatch.setattr(smart_reply, "_send_draft", send)
    assert composio_client.owner_approved(draft) is False
    await smart_reply.approve(None, uuid.uuid4())
    assert seen["approved"] is True and draft.meta["subject"] == "Your demo"

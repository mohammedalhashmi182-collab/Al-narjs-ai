from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.session import Base
from src.models import Decision
from src.models.orchestration import MarketOpportunity
from src.services import lead_demo
from src.services.narjis_os import (
    growth,
    growth_content as content,
    leads,
    sequence,
    demo_register,
    outreach,
    funnel,
)


@pytest.fixture
async def factory():
    db = create_async_engine("sqlite+aiosqlite://")
    async with db.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    demo_register.reset_limits()
    yield async_sessionmaker(db, expire_on_commit=False)
    demo_register.reset_limits()
    await db.dispose()


async def test_funnel(factory, monkeypatch):
    from src.main import app

    monkeypatch.setattr(app.state, "session_factory", factory, raising=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/try-demo?src=x&idea=2")
        assert page.status_code == 200 and "شوف ديمو" in page.text
        assert (
            await client.put("/api/owner/os/growth", json={"hunt": True, "publish": True})
        ).status_code in (401, 403)
        assert (await client.post("/api/try-demo/click?src=x&idea=2")).status_code == 204
        data = dict(name="مشروع الاختبار", activity="مطعم", color="#4477AA", src="x", idea=2)
        assert (
            await client.post("/api/try-demo", json={**data, "site": "http://127.0.0.1"})
        ).status_code == 422
        for _ in range(2):
            res = await client.post("/api/try-demo", json=data)
            assert res.status_code == 200, res.text
            live = await client.get(res.json()["path"])
            assert "مشروع الاختبار" in live.text and "#4477aa" in live.text.lower()
            assert "nbdText" in live.text and "/ar/pricing" in live.text
        async with factory() as s:
            assert len(await leads.all_cards(s)) == 1
            counts, scores = await content.metrics(s, datetime.now(UTC))
            assert [counts["x", k] for k in ("click", "demo", "lead")] == [1, 2, 1]
            assert scores["x", 2] == 17


async def test_consent_and_cadence(factory, monkeypatch):
    now = datetime(2026, 1, 5, 10, tzinfo=UTC)
    async with factory() as s:
        args = ("اختبار العيادة", "عيادة", "", "osm", "office@example.org")
        assert await growth.capture(s, *args)
        assert not await growth.capture(s, *args)
        (card,) = await leads.all_cards(s)
        opp = await s.scalar(select(MarketOpportunity))
        sender = AsyncMock(return_value=True)
        assert await outreach.attempt(s, card, opp, sender=sender) == "held"
        sender.assert_not_awaited()
        assert await growth.authorize(s, card)
        monkeypatch.setattr(lead_demo, "demo_alive", AsyncMock(return_value=True))
        monkeypatch.setattr(outreach, "enabled", lambda: True)
        monkeypatch.setattr(outreach, "daily_cap", lambda now: 10)
        assert await outreach.attempt(s, card, opp, sender=sender, now=now) == "sent"
        sender.assert_awaited_once()
        await s.commit()
        row = await funnel.get(s, args[-1])
        assert sequence.next_step_due(row.evidence, now + timedelta(days=2)) is None
        assert sequence.next_step_due(row.evidence, now + timedelta(days=3)) == 2
        assert sequence.next_step_due({**row.evidence, "step": 2}, now + timedelta(days=7)) == 3
        assert sequence.next_step_due({**row.evidence, "step": 3}, now + timedelta(days=12)) is None
        assert (
            sequence.next_step_due(
                {**row.evidence, "status": "unsubscribed"}, now + timedelta(days=7)
            )
            is None
        )
    for days in (3, 7):
        result = await funnel.run_followups(
            factory,
            sender=sender,
            now=now + timedelta(days=days),
            reply_checker=AsyncMock(return_value=False),
        )
        assert result["sent"] == 1, result
    assert sender.await_count == 3


async def test_calendar_once(factory, monkeypatch):
    now = datetime.now(leads.RIYADH).replace(hour=9)
    mocked = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(content, "publish", mocked)
    monkeypatch.setattr(
        content, "connected", lambda: {p: {"configured": True} for p in growth.CHANNELS}
    )
    await content.tick(factory, now)
    mocked.assert_not_awaited()
    async with factory() as s:
        posts = (await s.scalars(select(Decision).where(Decision.status == "post"))).all()
        assert len(posts) == 5
        assert {p.evidence["part"] for p in posts} == {4}
        s.add(growth.event("settings", {"publish": True}, "settings"))
        await s.commit()
    for _ in range(2):
        await content.tick(factory, now)
    # Every 3-hour part goes out on all connected platforms in the same slot.
    assert mocked.await_count == 5


def test_sources():
    rows = [{"tags": {"website": "https://salla.sa/shop", "name": "متجر الاختبار"}}]
    assert list(growth.listings(rows))[0][1] == "متجر إلكتروني"
    assert growth.website("www.example.org/a?q=b") == "https://example.org"
    job = {"position": "Digital Marketing", "company": "اختبار", "location": "Riyadh"}
    assert len(list(growth.vacancies([job, {**job, "location": "Paris"}]))) == 1


@pytest.mark.parametrize("source", growth.CHANNELS)
def test_formats(source):
    day = datetime.now(UTC).date()
    post = content.plan(day, source, Counter())
    assert f"/try-demo?src={source}" in post["text"]
    assert len(post["frames"]) == 4
    if source == "x":
        assert content.x_weight(post["text"]) <= 280  # X counts links as 23
    assert post["text"] != content.plan(day + timedelta(days=1), source, Counter())["text"]


async def test_discovery_public_contact_and_same_email(factory, monkeypatch):
    from src.services.narjis_os import contacts
    from src.services import client_brand
    from src.services.narjis_os import crawler

    monkeypatch.setattr(contacts, "discover", AsyncMock(return_value={"email": "desk@example.org"}))
    monkeypatch.setattr(client_brand, "discover", AsyncMock(return_value={"color": "#336699"}))
    monkeypatch.setattr(crawler, "crawl", AsyncMock(return_value=[]))
    async with factory() as s:
        path = await growth.capture(s, "مكتب الاختبار", "عقارات", "https://example.org", "osm")
        assert path.startswith("/demo/bot/")
        assert not await growth.capture(s, "مكتب آخر", "عقارات", "https://other.example.org", "osm")
        (card,) = await leads.all_cards(s)
        assert card.evidence["email"] == "desk@example.org"
        assert card.evidence["hold"] == "consent"
        monkeypatch.setattr(growth.suppression, "is_suppressed", AsyncMock(return_value=True))
        assert not await growth.authorize(s, card)


async def test_hunter_once_per_hour(factory, monkeypatch):
    hunt = AsyncMock()
    monkeypatch.setattr(growth, "discover", hunt)
    async with factory() as s:
        s.add(growth.event("settings", {"hunt": True}, "settings"))
        await s.commit()
    now = datetime.now(leads.RIYADH)
    await content.tick(factory, now)
    await content.tick(factory, now)
    hunt.assert_awaited_once()


async def test_x_replies_only_to_successful_post(monkeypatch):
    x = AsyncMock(return_value={"success": True, "url": "https://x.com/i/web/status/123"})
    monkeypatch.setattr(content.social, "publish_to_twitter", x)
    post = {"text": "نص الاختبار", "reply": "متابعة", "source": "x"}
    await content.publish(post, None)
    x.assert_awaited_with("متابعة", reply_to="123")
    x.reset_mock()
    x.return_value = {"success": False}
    await content.publish(post, None)
    x.assert_awaited_once_with(post["text"])


@pytest.mark.parametrize("source", ["youtube", "tiktok", "instagram", "facebook"])
async def test_platform_adapter(source, monkeypatch):
    publisher = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(
        content.social if source == "facebook" else content.video, "publish_to_" + source, publisher
    )
    post = content.plan(datetime.now(UTC).date(), source, Counter())
    assert (await content.publish(post, "clip"))["success"]
    publisher.assert_awaited_once()
    if source != "facebook":
        assert "clip" in publisher.await_args.args


def test_reuse_top_idea_and_catalog():
    from src.services.client_fit import FITS, EMPLOYEES

    assert set(EMPLOYEES) == {a["slug"] for f in FITS.values() for a in f.team()}
    today = datetime.now(UTC).date()
    day = today + timedelta(days=-today.toordinal() % 3)
    default = content.plan(day, "x", Counter())["idea"]
    winner = (default + 1) % len(content.SCENES)
    assert content.plan(day, "x", Counter({("x", winner): 1}))["idea"] == winner


async def test_public_board_filters_country_and_role():
    def handler(req):
        assert req.url.params["country"] == "sa"
        job = {
            "company": {"name": "اختبار"},
            "location": {"country": "sa"},
            "name": "Digital Marketing",
        }
        return httpx.Response(
            200,
            json={
                "content": [
                    job,
                    {**job, "location": {"country": "us"}},
                    {**job, "name": "Engineer"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = list(await growth.board_jobs(client, "AccorHotel"))
        assert len(rows) == 1 and rows[0][3] == "smartrecruiters"

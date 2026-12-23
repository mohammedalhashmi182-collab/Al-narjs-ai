"""Daily 8-part suspense film every 3 hours, and the post-part review/learning log."""

from collections import Counter
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from unittest.mock import AsyncMock

from src.db.session import Base
from src.models import Decision
from src.services.narjis_os import growth, growth_content as content, growth_film as film, leads

DAY = date(2026, 12, 23)


@pytest.fixture
async def factory():
    db = create_async_engine("sqlite+aiosqlite://")
    async with db.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(db, expire_on_commit=False)
    await db.dispose()


def at(hour, minute=7, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=leads.RIYADH)


async def posts(factory):
    async with factory() as s:
        return [
            r.evidence
            for r in (await s.scalars(select(Decision).where(Decision.status == "post"))).all()
        ]


async def reviews(factory):
    async with factory() as s:
        return [
            r.evidence
            for r in (await s.scalars(select(Decision).where(Decision.status == "review"))).all()
        ]


def connected(monkeypatch):
    monkeypatch.setattr(
        content, "connected", lambda: {p: {"configured": True} for p in growth.CHANNELS}
    )


def test_eight_slots_every_three_hours():
    assert film.PART_HOURS == (0, 3, 6, 9, 12, 15, 18, 21)
    assert [film.part_at(h) for h in range(24)] == [h // 3 + 1 for h in range(24)]


def test_each_day_is_one_story_in_eight_escalating_parts():
    for k in range(12):
        day = DAY + timedelta(days=k)
        ideas = {
            content.plan(day, src, Counter(), part)["idea"]
            for src in growth.CHANNELS
            for part in range(1, 9)
        }
        assert len(ideas) == 1, "one film per day on every platform"
        parts = [content.plan(day, "tiktok", Counter(), part) for part in range(1, 9)]
        assert [p["part"] for p in parts] == list(range(1, 9))
        assert [p["hour"] for p in parts] == list(film.PART_HOURS)
        assert len({p["text"] for p in parts}) == 8
        for p in parts[:7]:
            assert "ترقّب البارت الجاي بعد 3 ساعات" in p["text"]
            assert "0540799266" not in p["text"]
        finale = parts[7]["text"]
        assert "النرجس" in finale and "0540799266" in finale and "alnarjisai.com" in finale
        assert "39 وكيل في 9 أقسام" in finale
        nxt = content.plan(day + timedelta(days=1), "tiktok", Counter(), 1)
        assert nxt["idea"] != parts[0]["idea"], "a new story every day"


def test_story_texts_are_saudi_dialect_with_gulf_keywords():
    dialect = ("وش", "لين", "الحين", "بس", "مو ", "كذا", "تبي", "زي ")
    for story in film.STORIES:
        assert len(story["parts"]) == 8
        blob = " ".join(a + " " + b for a, b in story["parts"])
        assert sum(w in blob for w in dialect) >= 2, story["key"]
        assert story["keywords"]
        assert "النرجس" in story["parts"][7][0]
        for beat, cliff in story["parts"][:7]:
            assert cliff.strip(), "every part before the finale ends on a cliffhanger"


def test_x_parts_fit_and_carry_attribution_link():
    for k in range(20):
        for part in range(1, 9):
            post = content.plan(DAY + timedelta(days=k), "x", Counter(), part)
            assert content.x_weight(post["text"]) <= 280
            assert "/try-demo?src=x&idea=" in post["text"]


async def test_scheduler_posts_one_part_per_slot_once(factory, monkeypatch):
    connected(monkeypatch)
    mocked = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(content, "publish", mocked)
    monkeypatch.setattr(content, "render", lambda frames: b"clip")
    async with factory() as s:
        s.add(growth.event("settings", {"publish": True}, "settings"))
        await s.commit()
    for hour in range(24):
        for minute in (7, 27, 47):  # the cloud autopilot runs every 20 minutes
            await content.tick(factory, at(hour, minute))
    rows = await posts(factory)
    assert len(rows) == 8 * len(growth.CHANNELS)
    assert sorted({p["part"] for p in rows}) == list(range(1, 9))
    assert mocked.await_count == 8 * len(growth.CHANNELS)
    assert {p["state"] for p in rows} == {"submitted"}


async def test_review_log_records_results_and_swaps_weak_hooks(factory, monkeypatch):
    connected(monkeypatch)
    monkeypatch.setattr(content, "publish", AsyncMock(return_value={"success": True}))
    monkeypatch.setattr(content, "render", lambda frames: b"clip")
    async with factory() as s:
        s.add(growth.event("settings", {"publish": True}, "settings"))
        await s.commit()
    await content.tick(factory, at(0))
    part1 = {p["source"]: p for p in await posts(factory)}
    idea = part1["tiktok"]["idea"]
    # Part 1 on TikTok brings a click and a lead inside its 3-hour window; the others bring nothing.
    async with factory() as s:
        for kind in ("click", "lead"):
            ev = growth.event(kind, {"source": "tiktok", "idea": idea})
            ev.created_at = at(1, 30).replace(tzinfo=None) - timedelta(hours=3)  # stored as UTC
            s.add(ev)
        await s.commit()
    assert await reviews(factory) == [], "no review before the 3-hour window closes"
    await content.tick(factory, at(3))
    log = await reviews(factory)
    assert {r["source"] for r in log} == set(growth.CHANNELS)
    for r in log:
        assert r["part"] == 1 and r["day"] == str(DAY)
        assert {"opportunities", "generated_lead", "changed", "swap_next_cycle"} <= set(r)
        assert r["changed"]
    tiktok = next(r for r in log if r["source"] == "tiktok")
    assert (
        tiktok["opportunities"] >= 2 and tiktok["generated_lead"] and not tiktok["swap_next_cycle"]
    )
    weak = next(r for r in log if r["source"] == "youtube")
    assert weak["opportunities"] == 0 and weak["swap_next_cycle"]
    assert weak["underperforming_hook"] == f"youtube:1:{part1['youtube']['hook']}"
    assert weak["underperforming_platform"] == "youtube"
    async with factory() as s:
        learning = await content.learning_state(s)
    assert weak["underperforming_hook"] in learning["weak_hooks"]
    # Next cycle: the same part on the next day uses the other hook variant on YouTube.
    tomorrow = DAY + timedelta(days=1)
    before = content.choose_hook(tomorrow, 1, "youtube")
    after = content.choose_hook(tomorrow, 1, "youtube", {"weak_hooks": [f"youtube:1:{before}"]})
    assert after == 1 - before
    # Reviews are written once per part/platform.
    await content.tick(factory, at(3, 27))
    assert len(await reviews(factory)) == len(growth.CHANNELS)


async def test_yesterday_finale_is_reviewed_after_midnight(factory, monkeypatch):
    connected(monkeypatch)
    monkeypatch.setattr(content, "publish", AsyncMock(return_value={"success": True}))
    monkeypatch.setattr(content, "render", lambda frames: b"clip")
    await content.tick(factory, at(21))
    await content.tick(factory, at(0, 7, DAY + timedelta(days=1)))
    log = await reviews(factory)
    assert {r["part"] for r in log} == {8}
    assert len(log) == len(growth.CHANNELS)

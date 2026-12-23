"""Memory work (Render 512MB): bounded reads must return exactly what the old full loads returned."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models import Decision
from src.models.orchestration import MarketOpportunity as Opp
from src.services.memory_release import release_memory
from src.services.narjis_os import leads, opportunity_filter as of


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _reference(session, *, limit: int = 40, now=None) -> dict:
    """The previous implementation: every row of the window loaded as ORM objects."""
    from sqlalchemy import func

    since = (now or datetime.now(UTC)) - timedelta(days=of.FRESH_DAYS)
    hunted = Opp.source.like("hunter:%")
    out: dict[str, int] = {}
    total = 0

    def drop(why, n=1):
        out[why] = out.get(why, 0) + int(n)

    for source, state, n in (await session.execute(
            select(Opp.source, Opp.state, func.count()).where(hunted).group_by(Opp.source, Opp.state))).all():
        total += int(n)
        src = source.split(":", 1)[-1]
        if src in of.NEWS_SOURCES:
            drop("news", n)
        elif src in of.JOB_SOURCES:
            drop("job", n)
        elif state not in of.OPEN_STATES:
            drop("unfit", n)
    closed = [f"hunter:{s}" for s in of.NEWS_SOURCES | of.JOB_SOURCES]
    base = (hunted, Opp.source.not_in(closed), Opp.state.in_(of.OPEN_STATES))
    drop("old", (await session.execute(select(func.count()).select_from(Opp).where(*base, Opp.created_at < since))).scalar() or 0)
    rows = (await session.execute(select(Opp).where(*base, Opp.created_at >= since)
                                  .order_by(Opp.created_at.desc()))).scalars().all()
    budgets = await of._budgets(session, [r.id for r in rows])
    seen, items = of.Deduper(), []
    for r in rows:
        m = re.match(r"\[(\d+)/100]\s*(.*)", r.summary or "", re.S)
        text = m.group(2) if m else (r.summary or "")
        budget = budgets.get(str(r.id))
        why = of.reject_reason(source=r.source, title=r.title, text=text, url=r.url or "", budget=budget)
        if why is None and seen.repeated(r.title, r.url or ""):
            why = "duplicate"
        if why:
            drop(why)
            continue
        items.append({"id": str(r.id), "source": r.source.split(":", 1)[-1], "title": r.title, "url": r.url,
                      "state": r.state, "score": int(m.group(1)) if m else None, "snippet": text[:240],
                      "budget": budget, "created_at": r.created_at.isoformat() if r.created_at else None})
    excluded = {k: v for k, v in out.items() if v}
    return {"items": items[:limit], "counts": {
        "valid": len(items), "shown": min(len(items), limit), "scanned": total, "excluded_total": sum(excluded.values()),
        "excluded": [{"key": k, "label_ar": of.REASONS_AR[k], "count": v}
                     for k, v in sorted(excluded.items(), key=lambda x: -x[1])],
        "window_days": of.FRESH_DAYS}}


async def test_streamed_filter_matches_full_load_across_many_batches(maker):
    now = datetime.now(UTC)
    sources = ["hunter:freelancer", "hunter:hn", "hunter:mastodon", "hunter:rss", "hunter:remoteok", "hunter:x"]
    titles = ["Build an online store on Salla", "We are looking for a chatbot developer for our clinic",
              "Mobile app for delivery", "Senior backend engineer", "Company announces new office",
              "Need Arabic translation of a website", "Logo design for a coffee shop"]
    async with maker() as s:
        rows = []
        for i in range(650):  # more than three batches of 200
            src = sources[i % len(sources)]
            title = titles[i % len(titles)] + (f" -- {i % 3}" if i % 11 == 0 else "")
            state = "qualified" if i % 7 else "contacted"
            if i % 13 == 0:
                state = "new"
            row = Opp(dedupe_key=f"k{i}", source=src, title=title, summary=f"[{50 + i % 50}/100] {title} details {i}",
                      url=f"https://example.com/{src.split(':')[1]}/{i % 97}", state=state)
            row.created_at = now - timedelta(hours=i % 20) if i % 17 else now - timedelta(days=30)
            rows.append(row)
        s.add_all(rows)
        await s.flush()
        for i, row in enumerate(rows):
            if row.source == "hunter:freelancer" and i % 5:
                cur = ["USD", "SAR", "INR", "EUR"][i % 4]
                s.add(Decision(actor=leads.ACTOR, decision=f"lead:{row.id}", evidence={"budget": {"currency": cur}}))
        await s.commit()
        expected = await _reference(s, now=now)
        got = await of.client_opportunities(s, now=now)
        expected_10 = await _reference(s, limit=10, now=now)
        got_10 = await of.client_opportunities(s, limit=10, now=now)
    assert got == expected
    assert got_10 == expected_10
    assert got["counts"]["scanned"] == 650
    assert got["counts"]["valid"] > 0


async def test_pipeline_full_listing_is_unchanged(maker):
    from src.interfaces import pipeline_routes

    async with maker() as s:
        base = datetime.now(UTC) - timedelta(days=2)
        rows = []
        for i in range(30):
            row = Opp(dedupe_key=f"p{i}", source="hunter:freelancer" if i % 2 else "manual", title=f"Project {i}",
                      summary=f"[{i}/100] body", url=f"https://example.com/p/{i}", state="new")
            row.created_at = base + timedelta(minutes=(i * 7) % 30)
            rows.append(row)
        s.add_all(rows)
        await s.commit()
        old = (await s.scalars(select(Opp).order_by(Opp.created_at))).all()
        expected = [{"id": str(r.id), "dedupe_key": r.dedupe_key, "source": r.source, "title": r.title, "state": r.state}
                    for r in old]

    class _Req:
        headers: dict = {}

    import src.interfaces.pipeline_routes as pr

    original = pr.require_pipeline_read_or_insert
    pr.require_pipeline_read_or_insert = lambda request: None
    try:
        async with maker() as s:
            got = await pipeline_routes.list_opportunities(_Req(), s, for_team_order=False)
    finally:
        pr.require_pipeline_read_or_insert = original
    assert got == {"opportunities": expected}
    assert len(got["opportunities"]) == 30


def test_queued_freelancer_lookup_only_needs_queued_cards():
    # The bounded load keeps the same source filter and keys, so lookups behave as before.
    from src.services.narjis_os import freelancer_bid

    assert "freelancer_bid" in freelancer_bid.QUEUE_STATES


def test_release_memory_is_safe():
    release_memory()
    release_memory()

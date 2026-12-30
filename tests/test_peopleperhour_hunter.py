"""PeoplePerHour public listing hunter: parse fixtures, honour pricing, skip blocks."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.session import Base
from src.models.orchestration import MarketOpportunity
from src.services.narjis_os import hunter, opportunity_filter as of, peopleperhour as pph
from src.services.narjis_os import pricing_minimums as pm
from src.services.narjis_os import sources

FIXTURES = Path(__file__).parent / "fixtures"
LISTINGS = (FIXTURES / "peopleperhour_listings.html").read_text(encoding="utf-8")
CARDS = (FIXTURES / "peopleperhour_cards_only.html").read_text(encoding="utf-8")
BLOCKED = "<html><title>Just a moment...</title><body>cf-challenge</body></html>"


@pytest.fixture
async def factory():
    db = create_async_engine("sqlite+aiosqlite://")
    async with db.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(db, expire_on_commit=False)
    await db.dispose()


def test_peopleperhour_is_registered_public_and_not_a_bidder():
    assert sources.allowed("peopleperhour")
    assert sources.REGISTRY["peopleperhour"].needs_login is False
    assert sources.REGISTRY["peopleperhour"].buyer_by_nature is True
    assert "15 free proposals" in sources.REGISTRY["peopleperhour"].note
    assert "peopleperhour" in hunter.FETCHERS
    assert pph.FREE_PROPOSALS_PER_MONTH == 15
    assert not sources.allowed("mostaql") and not sources.allowed("khamsat")


def test_parse_listings_reads_embedded_json():
    rows = {r["id"]: r for r in pph.parse_listings(LISTINGS)}
    assert set(rows) == {"9000001", "9000002", "9000003", "9000004", "9000005"}
    bot = rows["9000001"]
    assert bot["title"].startswith("AI WhatsApp chatbot")
    assert bot["budget"] == {"currency": "GBP", "type": "fixed", "minimum": 110.0, "maximum": 110.0}
    assert bot["created_ts"] > 0
    assert rows["9000003"]["budget"]["type"] == "hourly"
    assert rows["9000004"]["budget"] is None  # no posted amount: not judged on price
    assert rows["9000005"]["budget"]["currency"] == "INR"


def test_parse_cards_fallback_when_json_is_absent():
    rows = {r["id"]: r for r in pph.parse_listings(CARDS, now=1_800_000_000)}
    assert rows["9000101"]["budget"]["currency"] == "GBP"
    assert rows["9000101"]["budget"]["maximum"] == 200
    assert rows["9000102"]["budget"]["currency"] == "EUR"
    assert rows["9000102"]["budget"]["maximum"] == 1100
    assert rows["9000101"]["created_ts"] == 1_800_000_000 - 4 * 3600


def test_price_labels_and_block_detection():
    assert pph.parse_price("$1.1K")["maximum"] == 1100
    assert pph.parse_price("$22/hr")["type"] == "hourly"
    assert pph.parse_price("$$") is None
    assert pph.looks_blocked(403, "")
    assert pph.looks_blocked(200, BLOCKED)
    assert not pph.looks_blocked(200, LISTINGS)


def test_peopleperhour_jobs_are_scored_as_marketplace_buyers():
    now = 1_798_073_000
    f = hunter.Finding(
        "peopleperhour", "9000001", "AI WhatsApp chatbot for clinic support",
        "Need a WhatsApp chatbot that answers patient FAQs and hands off to a human.",
        "https://www.peopleperhour.com/freelance-jobs/x-9000001", now - 3600,
        budget={"currency": "GBP", "type": "fixed", "minimum": 110, "maximum": 110},
    )
    fit, reasons = hunter.score(f, now=now)
    assert fit >= hunter.QUALIFY_AT, (fit, reasons)


def test_pricing_and_hard_exclusions_on_parsed_rows():
    rows = {r["id"]: r for r in pph.parse_listings(LISTINGS)}
    keep = rows["9000001"]
    assert pm.evaluate(title=keep["title"], text=keep["text"], budget=keep["budget"])["ok"]
    cheap_store = rows["9000002"]
    assert pm.evaluate(title=cheap_store["title"], text=cheap_store["text"],
                       budget=cheap_store["budget"])["verdict"] == "below_minimum"
    assert of.reject_reason(source="peopleperhour", title=cheap_store["title"], text=cheap_store["text"],
                            url=cheap_store["url"], budget=cheap_store["budget"]) is None  # 30 Dec 2026: client budget accepted
    no_budget = rows["9000004"]
    verdict = pm.evaluate(title=no_budget["title"], text=no_budget["text"], budget=no_budget["budget"])
    assert verdict["ok"] and verdict["verdict"] == "no_budget"
    assert of.reject_reason(source="peopleperhour", title=no_budget["title"], text=no_budget["text"],
                            url=no_budget["url"], budget=no_budget["budget"]) is None
    inr = rows["9000005"]
    assert hunter.priced_in_inr(inr["budget"], inr["title"], inr["text"])
    hourly = rows["9000003"]
    assert pm.evaluate(title=hourly["title"], text=hourly["text"], budget=hourly["budget"])["verdict"] == "pass"


async def test_fetch_peopleperhour_uses_fixture_and_skips_blocks():
    def handler(request: httpx.Request) -> httpx.Response:
        if "artificial-intelligence" in str(request.url):
            return httpx.Response(200, text=CARDS)
        return httpx.Response(200, text=LISTINGS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await hunter.fetch_peopleperhour(client)
    ids = {f.ext_id for f in found}
    assert {"9000001", "9000002", "9000101"} <= ids
    assert all(f.source == "peopleperhour" for f in found)
    assert all(f.url.startswith("https://www.peopleperhour.com/") for f in found)

    def blocked(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=BLOCKED)

    async with httpx.AsyncClient(transport=httpx.MockTransport(blocked)) as client:
        skip = await hunter.fetch_peopleperhour(client)
    assert isinstance(skip, hunter.SourceSkip) and skip.reason == "peopleperhour_blocked"


async def test_store_skips_inr_peopleperhour_rows(factory):
    rows = pph.parse_listings(LISTINGS)
    findings = [
        hunter.Finding("peopleperhour", r["id"], r["title"], r["text"], r["url"], r["created_ts"], budget=r["budget"])
        for r in rows
    ]
    async with factory() as s:
        report = {"sources": {}, "new": 0, "qualified": [], "skipped_duplicates": 0, "skipped_inr": 0}
        await hunter.store(s, "peopleperhour", findings, report)
        await s.commit()
        saved = (await s.scalars(select(MarketOpportunity))).all()
    urls = [r.url for r in saved]
    assert not any("rupee-chatbot" in u for u in urls)
    assert report["skipped_inr"] == 1
    assert any("ai-whatsapp-chatbot" in u for u in urls)

"""lead_facts reads the lead's site through Firecrawl when FIRECRAWL_API_KEY is set, and falls back otherwise."""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.models import ClientProject
from src.services import firecrawl_client, lead_demo
from src.services.lead_demo import (
    ensure_demo as real_ensure_demo,  # conftest stubs the module attribute
)

KEY = "fc-test-key-9f3a"
SITE = "https://nukhba.example.sa"
LISTING = "Nukhba Dental Clinics in Riyadh offer whitening, braces and implants, open Saturday to Thursday."
PAYLOAD = {"success": True, "data": {
    "markdown": "# Nukhba Dental Clinics\n\nWe care for families in Riyadh with gentle dentistry and same-week visits."
                "\n\n## Teeth whitening\n## Orthodontics\n- Dental implants\n- [Book now](https://nukhba.example.sa/book)"
                "\n\n![logo](https://nukhba.example.sa/logo.png)",
    "metadata": {"title": "Nukhba Dental Clinics"},
    "branding": {"colors": {"primary": "#0f766e", "accent": "#F59E0B", "background": "#FFFFFF"},
                 "images": {"logo": "https://nukhba.example.sa/logo.png"}},
}}


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)


def _lead(**raw):
    return SimpleNamespace(company_name="Nukhba Dental Clinics", raw_data=raw)


async def _alive(slug):
    return True


def _http(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_a_lead_without_a_website_gets_a_demo_from_its_listing(maker):
    lead = _lead(description=LISTING)
    url = await real_ensure_demo(maker, lead, alive=_alive)
    assert url and url.startswith("https://alnarjisai.com/demo/bot/")
    assert lead.raw_data["demo"]["slug"] in url and lead.raw_data["description"] == LISTING
    async with maker() as session:
        assert (await session.execute(select(ClientProject))).scalar_one().status == "demo"


async def test_without_a_key_the_listing_facts_are_used(monkeypatch):
    async def scrape(url, **kw):
        raise AssertionError("no Firecrawl call without a key")

    monkeypatch.setattr(firecrawl_client, "scrape", scrape)
    assert await lead_demo.lead_facts(_lead(website=SITE, description=LISTING)) == LISTING
    assert await lead_demo.lead_facts(_lead()) == ""


async def test_with_a_key_the_site_is_read_through_firecrawl_once(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", KEY)
    calls = []

    async def scrape(url, **kw):
        calls.append(url)
        return firecrawl_client.parse(PAYLOAD, url)

    monkeypatch.setattr(firecrawl_client, "scrape", scrape)
    lead = _lead(website=SITE, description=LISTING)
    facts = await lead_demo.lead_facts(lead)
    assert "gentle dentistry" in facts and "Book now" in facts and "logo" not in facts
    assert facts.endswith("Services: Teeth whitening; Orthodontics; Dental implants")
    assert await lead_demo.lead_facts(lead) == facts and len(calls) == 1  # cached on the lead
    profile = lead.raw_data["site_profile"]
    assert profile["logo_url"] == "https://nukhba.example.sa/logo.png"
    assert profile["colors"] == ["#0F766E", "#F59E0B"] and profile["title"] == "Nukhba Dental Clinics"


async def test_a_failed_scrape_falls_back_and_never_logs_the_key(monkeypatch, caplog):
    monkeypatch.setenv("FIRECRAWL_API_KEY", KEY)

    def handler(request):
        assert request.headers["authorization"] == f"Bearer {KEY}"
        return httpx.Response(500, text=f"upstream error for {KEY}")

    real = firecrawl_client.scrape

    async def failing(url, **kw):
        async with _http(handler) as http:
            return await real(url, http=http)

    monkeypatch.setattr(firecrawl_client, "scrape", failing)
    lead = _lead(website=SITE, description=LISTING)
    assert await lead_demo.lead_facts(lead) == LISTING and "site_profile" not in lead.raw_data
    assert "HTTP 500" in caplog.text and KEY not in caplog.text

    def broken(request):
        raise httpx.ConnectError(f"cannot reach with {KEY}")

    async with _http(broken) as http:
        assert await real(SITE, http=http) is None
    assert KEY not in caplog.text


async def test_the_scrape_asks_for_branding_and_retries_text_only(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", KEY)
    bodies = []

    def handler(request):
        assert str(request.url) == firecrawl_client.SCRAPE_URL
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(400, json={"success": False, "error": "unknown format"})
        return httpx.Response(200, json=PAYLOAD)

    async with _http(handler) as http:
        profile = await firecrawl_client.scrape(SITE, http=http)
    assert [b["formats"] for b in bodies] == [["markdown", "branding"], ["markdown"]]
    assert profile.services == ["Teeth whitening", "Orthodontics", "Dental implants"]


async def test_no_key_means_no_request():
    def handler(request):
        raise AssertionError("no request without a key")

    async with _http(handler) as http:
        assert await firecrawl_client.scrape(SITE, http=http) is None


def test_unsafe_logos_and_odd_colours_are_dropped():
    payload = json.loads(json.dumps(PAYLOAD))
    payload["data"]["branding"] = {"logo": "http://nukhba.example.sa/logo.svg",
                                   "colors": {"primary": "teal", "accent": "#12345"}}
    profile = firecrawl_client.parse(payload, SITE)
    assert profile.logo_url is None and profile.colors == []
    assert firecrawl_client.parse({"success": True, "data": {"markdown": "Hi"}}, SITE) is None


async def test_a_demo_built_from_firecrawl_carries_the_logo_and_colour(maker, monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", KEY)

    async def scrape(url, **kw):
        return firecrawl_client.parse(PAYLOAD, url)

    async def crawl(*args, **kwargs):
        raise AssertionError("Firecrawl already read the site")

    monkeypatch.setattr(firecrawl_client, "scrape", scrape)
    lead = _lead(website=SITE)
    url = await real_ensure_demo(maker, lead, crawl=crawl, alive=_alive)
    assert url
    async with maker() as session:
        meta = json.loads((await session.execute(select(ClientProject))).scalar_one().subscription_note)
    assert meta["brand_color"] == "#0F766E" and meta["logo_url"] == "https://nukhba.example.sa/logo.png"
    assert lead.raw_data["demo"]["slug"] in url
    assert lead.raw_data["site_profile"]["url"] == lead_demo.lead_site(lead)

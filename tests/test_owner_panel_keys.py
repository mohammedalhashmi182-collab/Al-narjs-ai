"""Owner panel: every nav anchor and JS call points to something real; keys are yes/no; new free lead sources."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.services.narjis_os import hunter, sources

ROOT = Path(__file__).resolve().parents[1]
# The one panel includes the operations sections, so check every template it renders.
_T = ROOT / "src/web/templates"
TPL = "\n".join((_T / n).read_text(encoding="utf-8") for n in (
    "owner_panel.html", "owner_os.html", "owner_studio.html", "owner_command.html", "dashboard.html",
    "partials/_owner_charter.html", "partials/_owner_internal_team.html", "partials/_owner_visits.html",
    "partials/_my_team_desk.html", "partials/growth.html"))
JS = (ROOT / "src/web/static/js/narjis-os.js").read_text(encoding="utf-8")


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(cookies=None):
    from src.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=cookies or {})


def test_every_nav_anchor_has_a_section():
    ids = set(re.findall(r'id="([^"]+)"', TPL))
    anchors = [a for a in re.findall(r'href="#([^"]+)"', TPL) if "{{" not in a]
    tab_list = re.search(r"\{% set tabs = \[(.*?)\] %\}", TPL, re.S)
    tabs = set(re.findall(r"\('([a-z]+)',", tab_list.group(1))) if tab_list else set()
    assert len(tabs) == 8, tabs
    assert len(anchors) >= 7 and 'id="keysT"' in TPL
    # An anchor lands on a section id, or on a panel tab (the tab script opens it).
    missing = [a for a in anchors if a not in ids and a not in tabs]
    assert not missing, missing


def test_every_element_the_js_needs_exists():
    ids = set(re.findall(r'id="([^"]+)"', TPL))
    used = set(re.findall(r'\$\("([A-Za-z]+)"\)', JS)) - {"nosLines"}  # nosLines is created by the JS itself
    assert used <= ids, used - ids


def test_every_js_api_call_is_a_real_route():
    from src.interfaces.narjis_os_routes import router

    paths = {r.path for r in router.routes}
    calls = set(re.findall(r'api\("(/api/[a-z/_-]+)', JS))
    assert {"/api/owner/os/cycle", "/api/owner/os/keys", "/api/owner/os/hunt", "/api/owner/os/run"} <= calls
    for c in calls:
        assert any(p == c or p == c.rstrip("/") or (p.startswith(c) and "{" in p[len(c):]) for p in paths), c


def test_no_old_daily_cap_text():
    assert "بحد أقصى" not in JS


async def test_keys_endpoint_is_owner_only_and_yes_no(maker, monkeypatch):
    from src.main import app

    app.state.session_factory = maker
    monkeypatch.setenv("FB_PAGE_ID", "secret-page-id-123")
    monkeypatch.delenv("FB_PAGE_TOKEN", raising=False)
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "yt-secret-1")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "yt-secret-2")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "yt-secret-3")
    async with _client() as anon:
        assert (await anon.get("/api/owner/os/keys")).status_code == 401
    async with _client({"narjis_owner": make_session_token()}) as c:
        r = await c.get("/api/owner/os/keys")
        page = await c.get("/owner")
    assert r.status_code == 200
    blob = r.text
    assert "secret-page-id-123" not in blob and "yt-secret" not in blob
    g = r.json()["groups"]
    assert g["facebook"]["ready"] is False and g["facebook"]["keys"]["FB_PAGE_ID"] is True
    assert g["youtube"]["ready"] is True
    assert "linkedin" in r.json()["ingest_sources"]
    assert page.status_code == 200 and 'id="keysT"' in page.text and "شغّل دورة الآن" in page.text


def test_new_free_sources_are_registered_and_on_by_default(monkeypatch):
    monkeypatch.delenv("NARJIS_HUNTER_SOURCES", raising=False)
    on = hunter.enabled_sources()
    assert {"freelancer", "himalayas", "workingnomads", "peopleperhour"} <= set(on)
    assert sources.allowed("linkedin") and "linkedin" in hunter.INGEST_SOURCES
    assert not sources.allowed("mostaql") and not sources.allowed("khamsat")


async def test_himalayas_and_workingnomads_keep_only_ai_roles():
    def handler(req: httpx.Request):
        if "himalayas" in req.url.host:
            return httpx.Response(200, json={"jobs": [
                {"title": "AI Chatbot Developer", "excerpt": "Build a WhatsApp chatbot", "companyName": "Rose",
                 "guid": "https://himalayas.app/companies/rose/jobs/ai-chatbot", "pubDate": 1795112100, "categories": []},
                {"title": "Accountant", "excerpt": "Books", "companyName": "X",
                 "guid": "https://himalayas.app/companies/x/jobs/acc", "pubDate": 1795112100, "categories": []}]})
        return httpx.Response(200, json=[
            {"url": "https://www.workingnomads.com/job/go/1/", "title": "Conversational AI engineer (chatbot)",
             "tags": "ai,chatbot", "description": "LLM chatbot", "company_name": "Nomad", "pub_date": "2026-12-09T04:00:51-05:00"},
            {"url": "https://www.workingnomads.com/job/go/2/", "title": "ESL teacher", "tags": "english",
             "description": "teach", "company_name": "Polly", "pub_date": "2026-12-09T04:00:51-05:00"}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        hima = await hunter.fetch_himalayas(client)
        wn = await hunter.fetch_workingnomads(client)
    assert len(hima) == 1 and hima[0].source == "himalayas" and "Chatbot" in hima[0].title
    assert len(wn) == 1 and wn[0].source == "workingnomads"


async def test_linkedin_posts_come_in_through_the_safe_ingest(maker):
    async with maker() as s:
        rep = await hunter.ingest(s, [{"id": "li-1", "url": "https://www.linkedin.com/posts/rose_need-a-chatbot",
                                        "title": "Looking for a chatbot developer",
                                        "text": "We need a WhatsApp chatbot for customer support. Hiring now."}],
                                  source="linkedin")
        await s.commit()
    assert rep["new"] == 1
    with pytest.raises(ValueError):
        async with maker() as s:
            await hunter.ingest(s, [], source="mostaql")


def test_quick_commands_and_owner_actions_are_buttons():
    from src.services.narjis_os.command import QUICK

    for item in QUICK:
        assert f'data-cmd="{item["text"]}"' in TPL
    for needle in ("nosCycleNow", "nosCycleQuiet", "nosHunt", "nosFollowups", "nosMemoryForm",
                   "nosEventForm", "nosLeadForm", "nosIngestForm", "nosMeter", "targetT", "readyT"):
        assert f'id="{needle}"' in TPL
    assert "/api/owner/os/sales/followups" in JS
    assert "/api/owner/os/memory" in JS
    assert "/api/owner/os/ingest" in JS
    banned = "kar" + "maai"
    assert banned not in TPL.lower() and banned not in JS.lower()


def test_lead_review_uses_linked_artifacts_not_opportunity_url():
    review = JS.split("function appendLeadReview", 1)[1].split("function showRun", 1)[0]
    assert "lead.run_id" in review and "lead.demo_path" in review
    assert "d.demo_path" in review and "d.proposal_path" in review
    assert "d.quality_rounds" in review
    assert "lead.url" not in review and "d.url" not in review
    assert "String(d.id) !== String(lead.run_id)" in review
    assert "لا يوجد ديمو خاص مرتبط" in review
    assert JS.count("appendLeadReview(it, r)") == 3

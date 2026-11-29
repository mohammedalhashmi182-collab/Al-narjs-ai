"""Owner studio: AGENTIC layout over the seven-member team, clients, prep and messaging."""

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
from src.models import AcquisitionLead
from src.services import catalog
from src.services.client_prep import SYSTEMS, prep_kit
from src.services.team_specialists import DEPS

JS = Path(__file__).resolve().parents[1] / "src/web/static/js/narjis-owner-studio.js"


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def owner(maker):
    from src.main import app

    app.state.session_factory = maker
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        cookies={"narjis_owner": make_session_token()},
    ) as client:
        yield client


@pytest.fixture
async def anon(maker):
    from src.main import app

    app.state.session_factory = maker
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def _lead(maker, **kw) -> str:
    async with maker() as s:
        lead = AcquisitionLead(
            company_name=kw.get("company_name", "متجر العطور"), phone=kw.get("phone", "+966553078789"),
            lead_status="NEW", segment=kw.get("segment", "ecommerce"), priority="HIGH", priority_score=70,
            suggested_package=kw.get("suggested_package", "numuw"),
        )
        s.add(lead)
        await s.commit()
        return str(lead.id)


async def test_studio_is_owner_only(anon) -> None:
    r = await anon.get("/", follow_redirects=False)
    assert r.status_code in (301, 302, 307) and "/home" in r.headers["location"]
    r = await anon.get("/owner/classic", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/login"
    for path in ("/api/acquisition/leads/x/prep", "/api/acquisition/leads/x/profile"):
        method = anon.post if path.endswith("profile") else anon.get
        assert (await method(path, **({"json": {}} if method is anon.post else {}))).status_code == 401


async def test_studio_shows_all_seven_members_and_the_client_desk(owner) -> None:
    r = await owner.get("/")
    assert r.status_code == 200
    html = r.text
    assert "/static/css/agentic.css" in html and "narjis-owner-studio.js" in html
    roles = re.findall(r'data-specialist-role="([^"]+)"', html)
    assert sorted(roles) == sorted(DEPS.values()) and len(roles) == 7
    for anchor in ('id="team"', 'id="clients"', 'id="send"', 'id="prep"', 'id="clientList"', 'id="msgBody"'):
        assert anchor in html
    data = json.loads(re.search(r'<script type="application/json" id="studioData">(.*?)</script>', html, re.S).group(1))
    assert set(data["roles"]) == set(DEPS) and set(data["systems"]) == set(SYSTEMS)
    assert 'href="/owner/classic"' in html
    assert (await owner.get("/owner/classic")).status_code == 200


async def test_training_run_renders_on_the_studio(owner) -> None:
    html = (await owner.get("/?specialist=sales")).text
    assert 'id="team-result"' in html and 'ring-1' in html


def test_prep_kit_is_owned_by_the_team_and_honest_about_integrations() -> None:
    for system in SYSTEMS:
        for segment in ("ecommerce", "healthcare", "real_estate", "unknown"):
            kit = prep_kit(segment, system, "numuw")
            assert kit["steps"] and kit["ask"]
            assert {s["role"] for s in kit["steps"]} <= set(DEPS)
            assert kit["steps"][-1]["role"] == "quality"
            assert kit["plan"]["price"] == catalog.PACKAGES["numuw"]["price"]
    for system in ("salla", "zid"):
        text = " ".join(s["ar"] for s in prep_kit("ecommerce", system, None)["steps"])
        assert "قريبًا" in text  # the catalog lists these links as coming soon
    assert prep_kit("nonsense", "nonsense", "nonsense")["system"] == "none"
    assert prep_kit(None, None, None)["plan"]["key"] == catalog.RECOMMENDED_PACKAGE


async def test_profile_sets_system_and_type_and_feeds_the_prep(owner, maker) -> None:
    lead_id = await _lead(maker)
    r = await owner.post(f"/api/acquisition/leads/{lead_id}/profile", json={"system": "salla", "segment": "retail"})
    assert r.status_code == 200
    lead = r.json()["lead"]
    assert lead["system"] == "salla" and lead["segment"] == "retail"
    kit = (await owner.get(f"/api/acquisition/leads/{lead_id}/prep")).json()["kit"]
    assert kit["system"] == "salla" and kit["segment"] == "retail"
    assert (await owner.post(f"/api/acquisition/leads/{lead_id}/profile", json={"system": "myspace"})).status_code == 400
    events = (await owner.get(f"/api/acquisition/leads/{lead_id}")).json()["events"]
    assert any(e["event_type"] == "profile_updated" for e in events)


def test_studio_script_never_sends_by_itself_and_never_uses_innerhtml() -> None:
    js = JS.read_text(encoding="utf-8")
    assert "innerHTML" not in js
    assert "https://api.whatsapp.com/send?phone=" in js and "mailto:" in js
    # sending is a link the owner opens; the API is only told afterwards
    assert "/api/acquisition/leads/" in js and "'CONTACTED'" in js
    assert "graph.facebook.com" not in js and "api.telegram.org" not in js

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


@pytest.mark.parametrize("source,stopped,allowed", [
    ("website", False, False), ("introduced", False, True), ("introduced", True, False),
])
async def test_studio_exposes_existing_channel_decisions(owner, maker, source, stopped, allowed):
    async with maker() as s:
        lead = AcquisitionLead(company_name="Example", source=source, opt_out=stopped)
        s.add(lead)
        await s.commit()
    row = (await owner.get(f"/api/acquisition/leads/{lead.id}")).json()["lead"]
    assert row["opt_out"] is stopped
    assert row["whatsapp_allowed"] is allowed


async def test_studio_is_owner_only(anon) -> None:
    r = await anon.get("/", follow_redirects=False)
    assert r.status_code == 200
    assert "owner-studio.css" not in r.text
    assert '<link rel="canonical" href="https://alnarjisai.com/">' in r.text.split("</head>", 1)[0]
    r = await anon.get("/owner/classic", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/login"
    for path in ("/api/acquisition/leads/x/prep", "/api/acquisition/leads/x/profile"):
        method = anon.post if path.endswith("profile") else anon.get
        assert (await method(path, **({"json": {}} if method is anon.post else {}))).status_code == 401


async def test_studio_shows_all_seven_members_and_the_client_desk(owner) -> None:
    r = await owner.get("/")
    assert r.status_code == 200
    html = r.text
    assert "/static/css/owner-studio.css" in html and "narjis-owner-studio.js" in html
    # The one panel shows the owner's 11 private internal roles, not the old seven-member cards.
    roles = re.findall(r'data-internal-role="([^"]+)"', html)
    assert len(roles) == 11 and len(set(roles)) == 11
    for anchor in ('id="team-body"', 'id="clients"', 'id="send"', 'id="prep"', 'id="clientList"', 'id="msgBody"'):
        assert anchor in html
    data = json.loads(re.search(r'<script type="application/json" id="studioData">(.*?)</script>', html, re.S).group(1))
    assert set(data["roles"]) == set(DEPS) and set(data["systems"]) == set(SYSTEMS)
    classic = await owner.get("/owner/classic", follow_redirects=False)
    assert classic.status_code == 302 and classic.headers["location"] == "/owner"


async def test_training_run_renders_on_the_studio(owner) -> None:
    # The old per-specialist training preview is gone; the query no longer changes the one panel.
    r = await owner.get("/?specialist=sales")
    assert r.status_code == 200 and 'id="akPanel"' in r.text and 'id="team-body"' in r.text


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
        assert "قريبًا" not in text and "قريباً" not in text  # Salla and Zid are available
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


# ---------------------------------------------------------------- command center
class _FakeProvider:
    """Answers every step and records the prompts, so the hand-off chain can be checked."""

    def __init__(self):
        self.calls = []

    async def complete_with_fallback(self, _model, request):
        self.calls.append(request)
        class R:  # noqa: D401
            pass
        r = R()
        if "JSON" in request.prompt:
            r.content = '{"sales": "اكتب العرض", "execution": "اكتب ردود واتساب"}'
        elif "الحكم" in request.prompt:
            r.content = "الحكم: معتمد\n- لا وعود بأسعار"
        else:
            r.content = f"مخرج رقم {len(self.calls)}"
        return r


async def _collect(gen):
    return [e async for e in gen]


async def test_team_command_chains_members_and_reviews(monkeypatch) -> None:
    from src.services import team_command

    monkeypatch.setattr(team_command, "model_ready", lambda p: True)
    fake = _FakeProvider()
    events = await _collect(team_command.run("جهزوا خطة إطلاق لمتجر عطور", provider=fake,
                                             selected=["execution", "sales"], client="العميل: متجر"))
    kinds = [e["type"] for e in events]
    assert kinds[0] == "member_start" and "plan" in kinds and kinds[-1] == "final"
    plan = next(e for e in events if e["type"] == "plan")
    assert [t["role"] for t in plan["tasks"]] == ["sales", "execution"]  # hand-off order, not click order
    assert plan["tasks"][0]["task"] == "اكتب العرض"
    # the second member receives the first member's output (the chain)
    second = fake.calls[2].prompt
    assert "ما سلّمه لك الفريق" in second and "مخرج رقم 2" in second and "العميل: متجر" in second
    review = next(e for e in events if e["type"] == "review")
    assert review["verdict"] == "approved"
    # every system prompt carries the no-send / no-invention guard
    assert all("لا ترسل رسائل" in c.system_prompt for c in fake.calls)


@pytest.mark.parametrize(("review", "expected"), [
    ("الحكم: غير معتمد\nوردت كلمة معتمد في تعليق سابق", "needs_changes"),
    ("Verdict: not approved\nPrior sample: approved", "needs_changes"),
    ("اطلعت على مثال معتمد", "unknown"),
    ("Verdict: approved only if evidence arrives", "unknown"),
    ("Verdict: approved.\nThe scope matches.", "approved"),
])
def test_quality_decision_comes_from_the_explicit_verdict(review, expected) -> None:
    from src.services.team_command import verdict_of

    assert verdict_of(review) == expected


async def test_team_command_refuses_without_a_model_or_a_command() -> None:
    from src.services import team_command

    assert (await _collect(team_command.run("short", provider=None)))[0]["type"] == "error"
    assert (await _collect(team_command.run("جهزوا خطة إطلاق كاملة", provider=None)))[0]["type"] == "unavailable"
    assert team_command.parse_plan("not json", ["sales"]) == {}


async def test_team_command_endpoints_are_owner_only_and_record_history(owner, anon, maker, monkeypatch) -> None:
    from src.main import app
    from src.services import team_command

    assert (await anon.post("/api/owner/team/command", json={"command": "جهزوا خطة إطلاق"})).status_code == 401
    assert (await anon.get("/api/owner/team/runs")).status_code == 401
    monkeypatch.setattr(team_command, "model_ready", lambda p: True)
    app.state.model_provider = _FakeProvider()
    lead_id = await _lead(maker)
    r = await owner.post("/api/owner/team/command",
                         json={"command": "جهزوا خطة إطلاق لمتجر", "members": ["sales"], "lead_id": lead_id})
    assert r.status_code == 200 and "text/event-stream" in r.headers["content-type"]
    events = [json.loads(line[6:]) for line in r.text.split("\n\n") if line.startswith("data: ")]
    assert events[0]["type"] == "run" and events[-1]["type"] == "final"
    runs = (await owner.get("/api/owner/team/runs")).json()["runs"]
    assert runs and runs[0]["status"] == "completed" and runs[0]["lead_id"] == lead_id
    detail = (await owner.get(f"/api/owner/team/runs/{runs[0]['id']}")).json()
    assert detail["final"] and any(s["step"] == "member_done:sales" for s in detail["steps"])
    assert detail["verdict"] == "approved"


async def test_studio_keeps_the_full_classic_dashboard_and_the_command_box(owner) -> None:
    html = (await owner.get("/")).text
    # The public-agent provider table (ocProviders) was removed: the private panel is not for the 39 agents.
    for anchor in ('id="command"', 'id="cmdForm"', 'id="operations"', 'id="usage-card"'):
        assert anchor in html, anchor
    assert 'class="n-sidebar' in html or 'id="sidebar"' in html  # the owner shell with navigation

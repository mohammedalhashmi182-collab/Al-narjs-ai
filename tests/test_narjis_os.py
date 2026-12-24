"""Al-Narjis OS: team pipeline, reflection loop, money-only gate, audit, hunter, bot factory, pages."""
from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import ClientProject, StepExecution, WorkflowExecution
from src.models.company import Decision, Task
from src.models.orchestration import MarketOpportunity
from src.services import catalog, client_brand, live_demo
from src.services.narjis_os import (analyst, audit, bot_factory, crawler, hunter, llm, money_gate, orchestrator,
                                    proposal, team)

SITE_HTML = """<html><head><title>Rose Cafe | Riyadh</title>
<meta name="description" content="Rose Cafe serves specialty coffee and desserts in Riyadh."></head>
<body><nav><a href="/menu">Menu</a><a href="/contact">Contact</a></nav>
<h1>Rose Cafe</h1><h2>Specialty coffee</h2><h2>Desserts and cakes</h2>
<p>We are open daily from 7 am to 11 pm. Delivery is available inside Riyadh.</p>
<a href="https://wa.me/966500000000">WhatsApp</a><a href="/faq">FAQ</a>
<script>var x = "ignore me";</script><footer>Copyright Rose</footer></body></html>"""
FAQ_HTML = """<html><head><title>FAQ | Rose Cafe</title></head><body><h1>Frequently asked questions</h1>
<p>Do you take reservations? Yes, book a table for groups of six or more.</p>
<p>Do you have vegan options? Yes, oat milk and two vegan cakes every day.</p></body></html>"""


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    live_demo.reset_limits()

    async def _public(host):  # the mock sites are "public"
        return None

    monkeypatch.setattr(client_brand, "_assert_public", _public)
    monkeypatch.setenv("NARJIS_DEMO_LLM", "0")
    yield
    live_demo.reset_limits()


def _site_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        if path in ("/", ""):
            return httpx.Response(200, text=SITE_HTML, headers={"content-type": "text/html"})
        if path == "/faq":
            return httpx.Response(200, text=FAQ_HTML, headers={"content-type": "text/html"})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def _patch_crawl(monkeypatch):
    real = crawler.crawl

    async def fake(url, *, max_pages=crawler.MAX_PAGES, client=None):
        async with httpx.AsyncClient(transport=_site_transport()) as c:
            return await real(url, max_pages=max_pages, client=c)

    monkeypatch.setattr(crawler, "crawl", fake)


def _client(cookies=None):
    from src.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=cookies or {})


# ----------------------------------------------------------------- team + llm fallback
def test_team_role_cards_with_handoffs():
    keys = [r["key"] for r in team.team()]
    assert keys[:6] == ["ceo", "hunter", "analyst", "bot_engineer", "designer", "critic"]
    team_keys = {t["key"] for t in team.TEAMS}
    for r in team.team():
        assert r["name_ar"] and r["skills_ar"] and all(h in keys for h in r["hands_to"])
        assert r["goal_ar"] and r["output_ar"] and r["acceptance_ar"] and r["team"] in team_keys
    assert all(t["members"] for t in team.teams())


class _Resp:
    def __init__(self, content):
        self.content, self.model = content, "fake-model"


class _Provider:
    """Looks like a ModelProvider with a cloud client; fails ``fail`` times first."""

    def __init__(self, fail=0, content='{"summary": "ملخص"}'):
        from src.core.model_provider import ModelProviderType

        self._clients = {ModelProviderType.GEMINI: object()}
        self.fail, self.calls, self.content = fail, 0, content

    async def complete_with_fallback(self, chain, request):
        self.calls += 1
        if self.calls <= self.fail:
            raise RuntimeError("provider down")
        return _Resp(self.content)


async def test_llm_retries_then_succeeds_and_never_raises(monkeypatch):
    monkeypatch.setattr(llm, "BACKOFF_SECONDS", 0)
    text, meta = await llm.ask(_Provider(fail=1), "s", "p")
    assert text and meta["attempts"] == 2 and meta["error"] is None
    text, meta = await llm.ask(_Provider(fail=5), "s", "p")
    assert text is None and meta["error"] == "RuntimeError"
    text, meta = await llm.ask(None, "s", "p")
    assert text is None and meta["error"] == "no_model"


# ----------------------------------------------------------------- crawler + analyst
async def test_crawler_reads_same_site_respects_robots_and_drops_scripts():
    async with httpx.AsyncClient(transport=_site_transport()) as c:
        pages = await crawler.crawl("https://rose.example.sa/", client=c)
    urls = [p.url for p in pages]
    assert urls[0].startswith("https://rose.example.sa") and any(u.endswith("/faq") for u in urls)
    home = pages[0]
    assert "ignore me" not in home.text and "Copyright" not in home.text
    assert home.signals["whatsapp"] is True and home.signals["chat_widget"] is False
    assert "Specialty coffee" in home.headings


async def test_analyst_profile_is_evidence_based_and_priced_from_catalog():
    async with httpx.AsyncClient(transport=_site_transport()) as c:
        pages = await crawler.crawl("https://rose.example.sa/", client=c)
    prof = await analyst.analyze(pages, url="https://rose.example.sa/", need="نتأخر في الرد على واتساب")
    assert prof["company_name"] == "Rose Cafe"
    assert prof["country"] == "السعودية" and prof["currency"] == "SAR"
    keys = {o["key"] for o in prof["observations"]}
    assert "manual_whatsapp" in keys and "faq_ready" in keys
    assert all(o["evidence"] for o in prof["observations"])
    assert prof["plan"] in catalog.PACKAGES


# ----------------------------------------------------------------- proposal + critic
def test_sample_proposal_passes_the_critic_with_catalog_prices():
    p = proposal.sample()
    assert p["quality"]["passed"] and p["quality"]["score"] >= proposal.PASS_SCORE
    assert p["offer"]["monthly_halalas"] == catalog.plan_amount(p["offer"]["plan_key"], "monthly")
    assert p["roi"]["hours_saved"] == 24.0 and p["roi"]["value_saved"] == 960.0
    assert "تقدير" in p["roi"]["label"]
    html = proposal.render_html(p)
    assert 'dir="rtl"' in html and "نموذج توضيحي" in html and "alnarjisai.com" in html
    assert "/ar/voice" in html and "AlNarjisai@gmail.com" in html and "mark.svg" in html


def test_roi_needs_every_input_and_volume_upgrades_the_plan():
    offer = proposal.build_offer("bidaya")
    assert proposal.compute_roi({"monthly_inquiries": 100}, offer, "SAR") is None
    assert proposal.compute_roi({}, offer, "SAR") is None
    roi = proposal.compute_roi({"monthly_inquiries": 100, "minutes_per_inquiry": 6, "automatable_percent": 50,
                                "hourly_cost": 30, "currency": "USD"}, offer, "SAR")
    assert roi["hours_saved"] == 5.0 and roi["value_saved"] == 150.0 and roi["net_vs_plan"] is None
    assert proposal.plan_for_volume("bidaya", 3000) == "numuw"
    assert proposal.plan_for_volume("bidaya", 900) == "bidaya"


def test_critic_blocks_invented_prices_guarantees_and_tampered_offers():
    p = proposal.sample()
    p["summary"] = "نضمن لك زيادة 50% في المبيعات بسعر 333 ريال فقط"
    v = proposal.critique(p)
    assert not v["passed"] and {"invented_price", "unsupported_claim"} <= {i["code"] for i in v["issues"]}
    p = proposal.sample()
    p["offer"]["monthly_halalas"] = 100
    assert "offer_not_catalog" in proposal.critique(p)["blocking"]
    p = proposal.sample()
    p["summary"] = "Visit karma" + "ai.online"
    assert "legacy_domain" in proposal.critique(p)["blocking"]


async def test_reflection_loop_rewrites_a_bad_model_draft(monkeypatch):
    monkeypatch.setattr(llm, "BACKOFF_SECONDS", 0)
    bad = _Provider(content='{"summary": "نضمن لك أرباح بسعر 333 ريال", "feedback": []}')
    prof = {"company_name": "Rose Cafe", "pages_read": 2, "plan": "bidaya", "addons": 0, "language": "ar",
            "observations": proposal.sample()["observations"][:2]}
    p = await proposal.reflect(prof, demo_url="/demo/bot/x", provider=bad)
    rounds = p["quality"]["rounds"]
    assert rounds[0]["passed"] is False and p["quality"]["passed"] is True
    assert "333" not in p["summary"]


# ----------------------------------------------------------------- money gate + audit
def test_money_gate_only_money():
    assert set(money_gate.MONEY_KINDS) == {"invoice", "discount", "custom_price", "paid_tool", "financial_contract"}
    assert money_gate.review_offer(proposal.build_offer("numuw")) == []
    asks = money_gate.review_offer(proposal.build_offer("numuw", discount_percent=10))
    assert [a["kind"] for a in asks] == ["discount"]
    assert not money_gate.needs_owner("send_email") and not money_gate.needs_owner("research")


async def test_money_request_is_never_runnable_and_decision_is_audited(maker):
    async with maker() as s:
        item = await money_gate.request(s, kind="paid_tool", title="اشتراك أداة", amount_halalas=5000)
        task = (await s.execute(select(Task))).scalar_one()
        assert task.status == money_gate.PENDING != "queued"
        with pytest.raises(money_gate.GateError):
            await money_gate.request(s, kind="send_message", title="x")
        await money_gate.decide(s, item["id"], approve=False, note="لا")
        with pytest.raises(money_gate.GateError):
            await money_gate.decide(s, item["id"], approve=True)
        rows = await audit.recent(s)
        assert {r["role"] for r in rows} >= {"ceo", "owner"}


def test_audit_scrub_removes_contacts_but_keeps_ids():
    out = audit.scrub({"t": "راسلني a.b@x.com أو +966 55 123 4567", "run": "68c64d40-3693-4795-93bf-80dfcd4fb52e"})
    assert "@" not in out["t"] and "4567" not in out["t"]
    assert out["run"] == "68c64d40-3693-4795-93bf-80dfcd4fb52e"


# ----------------------------------------------------------------- full pipeline
async def test_pipeline_ready_run_is_persisted_audited_and_public(maker, monkeypatch):
    from src.main import app

    _patch_crawl(monkeypatch)
    app.state.session_factory = maker
    run_id = await orchestrator.start(maker, None, url="https://rose.example.sa/", need="ردود واتساب",
                                      roi_inputs={"monthly_inquiries": 400, "minutes_per_inquiry": 3,
                                                  "automatable_percent": 50, "hourly_cost": 35},
                                      background=False)
    async with maker() as s:
        ex = (await s.execute(select(WorkflowExecution))).scalar_one()
        assert ex.workflow_id == "narjis-os" and ex.status == "completed"
        assert ex.context["status"] == "ready"
        steps = [r.step_id for r in (await s.execute(select(StepExecution))).scalars()]
        assert steps == ["ceo_plan", "analyst", "bot_engineer", "designer_critic", "money_gate"]
        actors = {d.actor for d in (await s.execute(select(Decision))).scalars()}
        assert {"narjis-os:ceo", "narjis-os:analyst", "narjis-os:bot_engineer", "narjis-os:critic",
                "narjis-os:designer"} <= actors
        assert (await s.execute(select(func.count()).select_from(Task))).scalar() == 0
        detail = await orchestrator.run_detail(s, run_id)
    p = ex.context["proposal"]
    assert p["shareable"] and p["roi"]["hours_saved"] == 10.0
    assert detail["demo_path"].startswith("/demo/bot/")
    async with _client() as c:
        page = await c.get(f"/proposal/{p['token']}")
        assert page.status_code == 200 and "Rose Cafe" in page.text
        assert "noindex" in page.headers["x-robots-tag"]
        demo = await c.get(detail["demo_path"])
        assert demo.status_code == 200 and "Rose Cafe" in demo.text and "/en/voice" in demo.text
        slug = detail["demo_path"].rsplit("/", 1)[-1]
        r = await c.post(f"/api/demo-bot/{slug}/chat", json={"text": "Do you have vegan options?"})
        assert r.status_code == 200 and "vegan" in r.json()["reply"].lower()
        pay = await c.post(f"/api/demo-bot/{slug}/chat", json={"text": "أبي أدفع بالبطاقة"})
        assert pay.json()["kind"] == "demo_no_payment"
        assert (await c.get("/demo/bot/does-not-exist")).status_code == 404
        assert (await c.get("/proposal/not-a-token")).status_code == 404


async def test_discount_stops_for_the_owner_until_approved(maker, monkeypatch):
    from src.main import app

    _patch_crawl(monkeypatch)
    app.state.session_factory = maker
    await orchestrator.start(maker, None, url="https://rose.example.sa/", discount_percent=10, background=False)
    async with maker() as s:
        ex = (await s.execute(select(WorkflowExecution))).scalar_one()
        token = ex.context["proposal"]["token"]
        assert ex.context["status"] == "awaiting_owner" and not ex.context["proposal"]["shareable"]
    owner = {"narjis_owner": make_session_token()}
    async with _client() as anon:
        assert (await anon.get(f"/proposal/{token}")).status_code == 404
        assert (await anon.get("/api/owner/os/overview")).status_code == 401
        page = await anon.get("/owner/os", follow_redirects=False)
        assert page.status_code in (302, 303, 307) and "/login" in page.headers["location"]
    async with _client(owner) as c:
        ov = (await c.get("/api/owner/os/overview")).json()
        assert {"team", "runs", "approvals", "audit", "leads", "demos", "config"} <= set(ov)
        assert len(ov["approvals"]) == 1 and ov["approvals"][0]["kind"] == "discount"
        preview = await c.get(f"/api/owner/os/proposal/{token}")
        assert preview.status_code == 200
        ok = await c.post(f"/api/owner/os/approvals/{ov['approvals'][0]['id']}", json={"approve": True})
        assert ok.status_code == 200 and ok.json()["status"] == money_gate.APPROVED
        again = await c.post(f"/api/owner/os/approvals/{ov['approvals'][0]['id']}", json={"approve": True})
        assert again.status_code == 409
        html = await c.get("/owner")
        assert html.status_code == 200 and "قرارات مالية تخصك" in html.text and 'dir="rtl"' in html.text
    async with _client() as anon:
        assert (await anon.get(f"/proposal/{token}")).status_code == 200


async def test_unreadable_site_fails_with_an_arabic_reason(maker, monkeypatch):
    async def boom(url, **kw):
        raise client_brand.BrandFetchError("private_address")

    monkeypatch.setattr(crawler, "crawl", boom)
    await orchestrator.start(maker, None, url="http://10.0.0.1/", background=False)
    async with maker() as s:
        ex = (await s.execute(select(WorkflowExecution))).scalar_one()
    assert ex.status == "failed" and "عنوان داخلي" in ex.context["error_ar"]


# ----------------------------------------------------------------- hunter
def _hn_transport(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        import time

        now = int(time.time())
        return httpx.Response(200, json={"hits": [
            {"objectID": "111", "story_title": "Ask HN", "created_at_i": now,
             "comment_text": "We are looking for a chatbot developer for WhatsApp customer support. mail me a@b.co"},
            {"objectID": "222", "story_title": "Show HN", "created_at_i": now - 90 * 86400,
             "comment_text": "[For hire] I am a developer, see my portfolio"},
        ]})
    return httpx.MockTransport(handler)


async def test_hunter_scores_stores_dedupes_and_strips_contacts(maker, monkeypatch):
    from urllib.parse import quote

    monkeypatch.setattr(hunter, "POLITE_GAP", 0)
    calls: list[str] = []
    async with maker() as s, httpx.AsyncClient(transport=_hn_transport(calls)) as c:
        first = await hunter.hunt(s, sources=["hn"], client=c)
        second = await hunter.hunt(s, sources=["hn"], client=c)
        rows = (await s.execute(select(MarketOpportunity))).scalars().all()
        board = await hunter.board(s)
    assert first["new"] == 2 and second["new"] == 0 and second["skipped_duplicates"] >= 2
    assert len(rows) == 2 and all("@" not in (r.summary or "") for r in rows)
    states = {r.dedupe_key: r.state for r in rows}
    good = next(r for r in rows if "chatbot" in (r.summary or ""))
    assert states[good.dedupe_key] == "qualified"
    assert any(b["score"] is not None for b in board)
    assert len(calls) == len(hunter.HUNT_QUERIES) * 2
    assert all(u.startswith("https://hn.algolia.com/") for u in calls)
    assert any(quote("بوت") in u for u in calls)


def test_hunter_sources_are_free_and_env_controlled(monkeypatch):
    monkeypatch.delenv("NARJIS_HUNTER_SOURCES", raising=False)
    assert hunter.enabled_sources()[:3] == ["freelancer", "hn_freelance", "hn"]
    assert "reddit" in hunter.enabled_sources()  # owner 9 Dec 2026: read-only Reddit hunting on by default
    assert {"remotive", "jobicy", "wwr", "mastodon", "peopleperhour"} <= set(hunter.enabled_sources())
    monkeypatch.setenv("NARJIS_HUNTER_SOURCES", "reddit,unknown,mostaql,khamsat")
    assert hunter.enabled_sources() == ["reddit"]
    monkeypatch.setenv("NARJIS_REDDIT", "0")
    assert hunter.enabled_sources() == []
    monkeypatch.delenv("NARJIS_REDDIT")
    monkeypatch.setenv("NARJIS_REDDIT", "1")
    assert hunter.enabled_sources() == ["reddit"]


# ----------------------------------------------------------------- public surface
async def test_sample_pages_and_privacy_of_new_routes(maker):
    from src.main import app

    app.state.session_factory = maker
    async with _client() as c:
        sample = await c.get("/proposal/sample")
        assert sample.status_code == 200 and "متجر المثال" in sample.text
        robots = (await c.get("/robots.txt")).text
        assert "Disallow: /proposal" in robots and "Disallow: /demo" in robots
        sitemap = (await c.get("/sitemap.xml")).text
        assert "/proposal" not in sitemap and "/demo/bot" not in sitemap


async def test_sample_pdf_renders_when_the_engine_exists(maker):
    pytest.importorskip("weasyprint")
    from src.main import app

    app.state.session_factory = maker
    async with _client() as c:
        r = await c.get("/proposal/sample.pdf")
    assert r.status_code in (200, 503)
    if r.status_code == 200:
        assert r.content[:4] == b"%PDF"


async def test_factory_demo_expires(maker, monkeypatch):
    async with httpx.AsyncClient(transport=_site_transport()) as c:
        pages = await crawler.crawl("https://rose.example.sa/", client=c)
    async with maker() as s:
        demo = await bot_factory.build(s, company_name="Rose Cafe", source_url="https://rose.example.sa", pages=pages)
        proj = await bot_factory.get_demo(s, demo["slug"])
        assert proj is not None and proj.status == "demo" and proj.phone == "demo"
        meta = json.loads(proj.subscription_note)
        meta["created_at"] = "2020-01-01T00:00:00+00:00"
        proj.subscription_note = json.dumps(meta)
        await s.flush()
        assert await bot_factory.get_demo(s, demo["slug"]) is None
        assert await bot_factory.purge(s) == 1
        assert (await s.execute(select(func.count()).select_from(ClientProject))).scalar() == 0


def test_focused_extract_quotes_the_lines_with_figures():
    hits = [
        {"text": "الباقات والأسعار\nالأسعار شهرية ونهائية\nادفع شهرياً أو سنوياً"},
        {"text": "البداية\n790 ر.س / شهرياً\nالسعر الشهري النهائي: 790.00 ر.س\nمتاح الآن"},
    ]
    out = bot_factory.focused_extract("كم سعر الباقات؟", hits)
    assert out and "790" in out
    assert bot_factory.focused_extract("؟", hits) is None


def test_boilerplate_lines_repeated_across_pages_are_dropped():
    pages = [crawler.Page(url=f"https://x.example/{i}", text=f"شعار الموقع\nEnglish\nمحتوى الصفحة رقم {i}")
             for i in range(4)]
    out = crawler.strip_boilerplate(pages)
    assert all(p.text == f"محتوى الصفحة رقم {i}" for i, p in enumerate(out))


def test_self_demo_may_mention_al_narjis_but_client_demos_may_not():
    assert bot_factory.is_self_demo({"source_url": "https://alnarjisai.com"})
    assert not bot_factory.is_self_demo({"source_url": "https://rose.example.sa"})
    assert not bot_factory.is_self_demo({"source_url": "https://alnarjisai.com.evil.example"})


async def test_failed_demo_holds_offer_even_after_three_reviews(maker, monkeypatch):
    _patch_crawl(monkeypatch)

    async def unavailable(*args, **kwargs):
        raise ValueError("empty_knowledge_base")

    monkeypatch.setattr(bot_factory, "build", unavailable)
    await orchestrator.start(maker, None, url="https://rose.example.sa/", discount_percent=10, background=False)
    async with maker() as s:
        run = (await s.execute(select(WorkflowExecution))).scalar_one()
        p = run.context["proposal"]
        assert not run.context["money_asks"]
        assert run.context["status"] == "needs_review" and not p["shareable"]
        assert "no_demo" in p["quality"]["issues"] and len(p["quality"]["rounds"]) == 3
        assert "demo" not in p["summary"].lower() and not await orchestrator.find_proposal(s, p["token"])


async def test_english_customer_in_riyadh_gets_source_links_and_english_demo(maker, monkeypatch):
    _patch_crawl(monkeypatch)
    await orchestrator.start(maker, None, url="https://rose.example.sa/", background=False)
    async with maker() as s:
        run = (await s.execute(select(WorkflowExecution))).scalar_one()
        p = run.context["proposal"]
        assert p["lang"] == "en" and p["quality"]["passed"]
        assert any(o["evidence"].endswith("/faq") and o["title"] == "Published FAQs" for o in p["observations"])
        assert 'href="https://rose.example.sa/faq"' in proposal.render_html(p)
        bot = await bot_factory.get_demo(s, p["demo_url"].rsplit("/", 1)[1])
        assert bot_factory.info(bot)["lang"] == "en"
        assert "demo" in (await bot_factory.chat(s, bot, "Can I pay now?"))["reply"]

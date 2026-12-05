"""Al-Narjis OS autopilot: hourly hunt -> pipeline -> capped, audited outreach; money-only owner stops."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import Decision
from src.models.orchestration import MarketOpportunity
from src.services import client_brand, live_demo, schedule_service
from src.services.narjis_os import audit, autopilot, crawler, hunter, leads, outreach
from tests.test_narjis_os import FAQ_HTML, SITE_HTML, _site_transport  # noqa: F401


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    live_demo.reset_limits()

    async def _public(host):
        return None

    monkeypatch.setattr(client_brand, "_assert_public", _public)
    monkeypatch.setenv("NARJIS_DEMO_LLM", "0")
    monkeypatch.setenv("NARJIS_HUNTER_SOURCES", "hn")
    monkeypatch.setattr(hunter, "POLITE_GAP", 0)
    real = crawler.crawl

    async def fake(url, *, max_pages=crawler.MAX_PAGES, client=None):
        async with httpx.AsyncClient(transport=_site_transport()) as c:
            return await real(url, max_pages=max_pages, client=c)

    monkeypatch.setattr(crawler, "crawl", fake)
    yield
    live_demo.reset_limits()


def _findings(items):
    async def fetch(client):
        return items
    return fetch


def _finding(i, *, email="", site="", text=None, title=None):
    import time

    return hunter.Finding(
        "hn", f"id{i}", title or f"Looking for a chatbot developer for WhatsApp customer support {i}",
        text or "We are looking for a chatbot developer. WhatsApp customer support automation. Need help.",
        f"https://news.ycombinator.com/item?id={i}", float(time.time()), email, site)


class Sink:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    async def __call__(self, to, msg):
        self.sent.append((to, msg))
        return self.ok


# ----------------------------------------------------------------- contact extraction
def test_extract_contact_uses_only_what_the_poster_published():
    raw = ('Hiring a chatbot dev. Mail jobs at rosecafe dot sa or ahmad@rosecafe.sa. '
           '<a href="https://news.ycombinator.com/item?id=1">hn</a> <a href="https://github.com/x/y">gh</a> '
           '<a href="https://www.rosecafe.sa/menu?x=1">our site</a>')
    email, site = hunter.extract_contact(raw)
    assert email == "jobs@rosecafe.sa" and site == "https://www.rosecafe.sa"
    assert hunter.extract_contact("We were looking at stripe.com and want a chatbot")[0] == ""
    assert hunter.extract_contact("mail ahmad@rosecafe.sa")[0] == "ahmad@rosecafe.sa"
    assert hunter.extract_contact("write to dev [at] shop [dot] example")[0] == "dev@shop.example"
    assert hunter.extract_contact("noreply@shop.example or hello@alnarjisai.com") == ("", "")
    assert hunter.extract_contact("no contact here https://linkedin.com/in/x") == ("", "")


async def test_hunt_keeps_the_contact_only_on_the_private_card(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="a@rose.sa", site="https://rose.example.sa")]))
    async with maker() as s:
        rep = await hunter.hunt(s)
        await s.commit()
        opp = (await s.execute(select(MarketOpportunity))).scalar_one()
        card = await leads.get(s, opp.id)
        trail = await audit.recent(s)
    assert rep["qualified"][0]["has_contact"] and rep["qualified"][0]["has_site"]
    assert "a@rose.sa" not in (opp.summary or "") and card.evidence["email"] == "a@rose.sa"
    assert card.actor == "narjis-lead" and all("a@rose.sa" not in str(r) for r in trail)


# ----------------------------------------------------------------- the message
def test_messages_pass_the_critic_in_both_languages_and_never_use_whatsapp():
    for lang in ("en", "ar"):
        msg = outreach.compose(lang=lang, post_url="https://news.ycombinator.com/item?id=1", reasons=["chatbot", "whatsapp"],
                               site="https://rose.example.sa", company="Rose Cafe",
                               proposal_url="https://alnarjisai.com/proposal/abc", demo_url="https://alnarjisai.com/demo/bot/rose",
                               plan_name="Bidaya", monthly_sar=790)
        assert outreach.check(msg)["passed"], (lang, outreach.check(msg))
        assert "wa.me" not in msg["body"] and "karma" not in msg["body"].lower()
        generic = outreach.compose(lang=lang, post_url="https://x.example/p", reasons=[])
        assert outreach.check(generic)["passed"] and "/demo/bot/alnarjis" in generic["body"]


def test_the_critic_blocks_a_made_up_price_or_a_missing_link():
    msg = outreach.compose(lang="en", post_url="https://x.example/p", reasons=["chatbot"],
                           proposal_url="https://alnarjisai.com/proposal/abc", demo_url="https://alnarjisai.com/demo/bot/r",
                           plan_name="Bidaya", monthly_sar=333)
    assert not outreach.check(msg)["passed"]
    msg = outreach.compose(lang="en", post_url="https://x.example/p", reasons=[], proposal_url="https://alnarjisai.com/proposal/abc",
                           demo_url="https://alnarjisai.com/demo/bot/r")
    msg["body"] = msg["body"].replace("/proposal/abc", "/x")
    assert "missing_links" in outreach.check(msg)["issues"]


# ----------------------------------------------------------------- the hourly cycle
async def test_cycle_hunts_runs_the_pipeline_and_sends_one_message_per_lead(maker, monkeypatch):
    items = [_finding(1, email="ahmad@rose.example.sa", site="https://rose.example.sa"),
             _finding(2, email="ahmad@rose.example.sa", site="https://rose.example.sa")]  # same address twice
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings(items))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["new"] == 2 and report["runs"] == 2 and report["sent"] == 1
    assert len(sink.sent) == 1 and sink.sent[0][0] == "ahmad@rose.example.sa"
    body = sink.sent[0][1]["body"]
    assert "/proposal/" in body and "/demo/bot/" in body and "wa.me" not in body
    async with maker() as s:
        states = {o.dedupe_key: o.state for o in (await s.execute(select(MarketOpportunity))).scalars()}
        trail = [d.decision for d in (await s.execute(select(Decision).where(Decision.actor.like("narjis-os:%")))).scalars()]
        today = await autopilot.today(s)
    assert sorted(states.values()) == ["contacted", "qualified"]
    assert any("أُرسل العرض" in t for t in trail) and any("دورة الفريق" in t for t in trail)
    assert today["counts"]["sent"] == 1 and today["counts"]["leads"] == 2 and today["counts"]["demos"] >= 1
    # Next hour: nothing new, no second message to the same lead.
    again = await autopilot.run_cycle(maker, None, sender=sink)
    assert again["sent"] == 0 and len(sink.sent) == 1 and again["hunt_skipped"] is True


async def test_no_sending_channel_queues_ready_to_send_and_the_owner_can_mark_it(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="sara@rose.example.sa", site="https://rose.example.sa")]))
    monkeypatch.setattr(outreach, "channel_ready", lambda: False)
    report = await autopilot.run_cycle(maker, None, force_hunt=True)
    assert report["sent"] == 0 and report["held"] == 1
    async with maker() as s:
        t = await autopilot.today(s)
        opp_id = t["ready_to_send"][0]["opp"]
    assert t["outreach"]["will_send"] is False and t["ready_to_send"][0]["hold"] == "no_channel"
    assert "/proposal/" in t["ready_to_send"][0]["body"]
    from src.main import app

    app.state.session_factory = maker
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 cookies={"narjis_owner": make_session_token()}) as c:
        ov = (await c.get("/api/owner/os/overview")).json()
        assert ov["today"]["counts"]["ready_to_send"] == 1 and ov["today"]["schedule"]["cron"] == "17 * * * *"
        assert (await c.post(f"/api/owner/os/outreach/{opp_id}", json={"action": "sent"})).status_code == 200
        assert (await c.post(f"/api/owner/os/outreach/{opp_id}", json={"action": "sent"})).status_code == 409
        page = await c.get("/owner/os")
        assert "اللي سوّاه الفريق لحاله اليوم" in page.text and "جاهز للإرسال" in page.text
    async with maker() as s:
        assert (await autopilot.today(s))["counts"]["ready_to_send"] == 0


async def test_lead_without_a_site_gets_the_generic_reply_with_our_own_demo(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="x@nosite.example")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["runs"] == 0 and report["sent"] == 1
    assert "/demo/bot/alnarjis" in sink.sent[0][1]["body"] and "/proposal/" not in sink.sent[0][1]["body"]


async def _site_channel(monkeypatch, **found):
    from src.services.narjis_os import contacts

    async def discover(site, *, client=None):
        return {"email": "", "contact_url": "", "form": None, "pages": 1, **found}

    monkeypatch.setattr(contacts, "discover", discover)


async def test_lead_whose_site_publishes_no_contact_is_held_not_guessed(maker, monkeypatch):
    await _site_channel(monkeypatch)
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["runs"] == 1 and report["sent"] == 0 and report["held"] == 0 and not sink.sent
    async with maker() as s:
        assert (await autopilot.today(s))["counts"]["proposals"] == 1
        assert (await leads.all_cards(s))[0].evidence["hold"] == "no_contact_found"


async def test_site_email_found_on_the_leads_own_website_is_used(maker, monkeypatch):
    await _site_channel(monkeypatch, email="info@rose.example.sa", contact_url="https://rose.example.sa/contact")
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 1 and sink.sent[0][0] == "info@rose.example.sa"
    async with maker() as s:
        ev = (await leads.all_cards(s))[0].evidence
        assert ev["outreach"] == "sent" and ev["contact_source"] == "site"


async def test_public_contact_form_is_used_when_no_email_is_published(maker, monkeypatch):
    from src.services.narjis_os import contacts

    form = {"action": "https://rose.example.sa/send", "fields": [], "method": "post", "page": "https://rose.example.sa/contact"}
    await _site_channel(monkeypatch, form=form)
    posted = []

    async def fake_submit(f, msg):
        posted.append(f["action"])
        return {"ok": True, "status": 200}

    monkeypatch.setattr(contacts, "submit_form", fake_submit)
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 1 and report["forms"] == 1 and posted == ["https://rose.example.sa/send"] and not sink.sent
    async with maker() as s:
        assert (await leads.all_cards(s))[0].evidence["outreach"] == "form_sent"
        assert (await autopilot.today(s))["sent"][0]["to"].startswith("نموذج التواصل")


def test_daily_cap_is_25_then_40_seven_days_later():
    riyadh = timezone(timedelta(hours=3))
    assert outreach.daily_cap(datetime(2026, 12, 5, 3, 30, tzinfo=riyadh)) == 25
    assert outreach.daily_cap(datetime(2026, 12, 11, 23, 59, tzinfo=riyadh)) == 25
    assert outreach.daily_cap(datetime(2026, 12, 12, 0, 0, tzinfo=riyadh)) == 40


async def test_daily_cap_reached_and_the_rest_wait_for_tomorrow(maker, monkeypatch):
    cap = outreach.daily_cap()
    async with maker() as s:
        for i in range(cap):
            opp = MarketOpportunity(dedupe_key=f"k{i}", source="hunter:hn", title=f"t{i}", state="contacted")
            s.add(opp)
            await s.flush()
            c = await leads.create(s, opp.id, email=f"u{i}@x.example")
            leads.update(c, state="done", outreach="sent", sent_at=datetime.now(UTC).isoformat())
        await s.commit()
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(99, email="late@x.example", site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 0 and report["held"] == 1 and not sink.sent
    async with maker() as s:
        assert await leads.sent_today(s) == cap
        card = next(c for c in await leads.all_cards(s) if c.evidence.get("email") == "late@x.example")
        assert card.evidence["hold"] == "cap" and card.evidence["outreach"] == "ready"


async def test_switching_autosend_off_holds_everything(maker, monkeypatch):
    monkeypatch.setenv("NARJIS_AUTOSEND", "0")
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="a@x.example", site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 0 and report["held"] == 1 and not sink.sent


async def test_a_failing_source_does_not_stop_the_cycle(maker, monkeypatch):
    async def boom(client):
        raise RuntimeError("source down")

    monkeypatch.setitem(hunter.FETCHERS, "hn", boom)
    report = await autopilot.run_cycle(maker, None, force_hunt=True)
    assert report["status"] == "ok" and report["new"] == 0 and report["sources"]["hn"]["ok"] is False


# ----------------------------------------------------------------- schedule + guards
def test_schedule_is_hourly_in_riyadh_time_and_pauses_with_the_kill_switch():
    from src.services import automation_switch

    assert autopilot.SCHEDULE_CRON == "17 * * * *"
    nxt = autopilot.next_run(datetime(2026, 12, 5, 10, 30, tzinfo=UTC))
    assert nxt.endswith("+03:00") and nxt.startswith("2026-12-05T14:17")
    assert automation_switch.blocks("narjis_autopilot", True) and not automation_switch.blocks("narjis_autopilot", False)


async def test_ensure_schedule_registers_once_and_the_dispatcher_runs_it(maker, monkeypatch):
    added = []

    class FakeScheduler:
        session_factory = maker

        async def add_schedule(self, cfg):
            added.append(cfg)
            return "id"

    await autopilot.ensure_schedule(FakeScheduler())
    cfg = added[0]
    assert cfg.target_type == "narjis_autopilot" and cfg.cron_expression == "17 * * * *" and cfg.timezone == "Asia/Riyadh"
    called = {}

    async def fake_cycle(factory, provider, **kw):
        called["ok"] = True
        return {"status": "ok", "errors": 0, "sent": 0}

    async def fake_factory():
        return maker

    monkeypatch.setattr(autopilot, "run_cycle", fake_cycle)
    import src.db.session as dbs

    monkeypatch.setattr(dbs, "get_session_factory", fake_factory)
    res = await schedule_service._run_narjis_autopilot()
    assert called["ok"] and res["status"] == "ok"


async def test_cron_endpoint_needs_the_existing_secret(maker, monkeypatch):
    from src.main import app

    app.state.session_factory = maker
    started = []

    async def fake_cycle(factory, provider, **kw):
        started.append(1)
        return {}

    monkeypatch.setattr(autopilot, "run_cycle", fake_cycle)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        monkeypatch.delenv("CRON_SECRET", raising=False)
        assert (await c.post("/webhooks/cron/narjis-os")).status_code == 503
        monkeypatch.setenv("CRON_SECRET", "s3cret-for-tests")
        assert (await c.post("/webhooks/cron/narjis-os", headers={"x-cron-secret": "nope"})).status_code == 401
        ok = await c.post("/webhooks/cron/narjis-os", headers={"authorization": "Bearer s3cret-for-tests"})
        assert ok.status_code == 202


async def test_whatsapp_is_never_a_channel():
    assert outreach.status()["whatsapp"] == "never"
    import inspect

    assert "whatsapp" not in inspect.getsource(outreach._send).lower()


async def test_freelance_thread_source_keeps_only_clients_seeking_work_done(monkeypatch):
    import time

    now = int(time.time())

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search_by_date"):
            return httpx.Response(200, json={"hits": [
                {"objectID": "900", "title": "Ask HN: Freelancer? Seeking freelancer? (December 2026)", "created_at_i": now - 86400},
                {"objectID": "100", "title": "Ask HN: Freelancer? Seeking freelancer? (October 2025)", "created_at_i": now - 400 * 86400}]})
        assert request.url.path.endswith("/items/900")  # the old thread is never opened
        return httpx.Response(200, json={"children": [
            {"id": 1, "created_at_i": now, "text": "SEEKING FREELANCER | Remote<p>We need a WhatsApp chatbot for customer support. "
             "Site <a href=\"https://rose.example.sa/\">rose.example.sa</a>. Mail ahmad@rose.example.sa"},
            {"id": 2, "created_at_i": now, "text": "SEEKING WORK | Remote<p>Chatbot developer, mail me@dev.example"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        found = await hunter.fetch_hn_freelance(c)
    assert len(found) == 1 and found[0].contact == "ahmad@rose.example.sa" and found[0].site == "https://rose.example.sa"
    assert hunter.score(found[0])[0] >= hunter.QUALIFY_AT


async def test_marketplace_job_goes_to_the_freelancer_bid_queue_not_email(maker, monkeypatch):
    import time
    import httpx

    project = {"id": 99, "title": "Build a booking chatbot", "description": "FAQ bot with booking handoff.",
               "budget": {"minimum": 250, "maximum": 500}, "currency": {"code": "USD"}, "type": "fixed",
               "frontend_project_status": "open", "status": "active", "time_submitted": int(time.time())}

    def listing(request):
        assert request.url.host == "www.freelancer.com" and request.method == "GET"
        return httpx.Response(200, json={"status": "success", "result": {"projects": [
            project, {**project, "id": 100, "frontend_project_status": "closed"},
            {**project, "id": 101, "nonpublic": True}, {**project, "id": 102, "hireme": True}]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(listing)) as client:
        findings = await hunter.fetch_freelancer(client)
    assert len(findings) == 1 and findings[0].site == findings[0].contact == ""
    monkeypatch.setenv("NARJIS_HUNTER_SOURCES", "freelancer")
    monkeypatch.setitem(hunter.FETCHERS, "freelancer", _findings(findings))
    sink = Sink()
    monkeypatch.delenv("FREELANCER_OAUTH_TOKEN", raising=False)

    def live(request):
        assert request.method == "GET"  # no token: nothing is ever posted
        return httpx.Response(200, json={"status": "success", "result": project})

    bid_client = httpx.AsyncClient(transport=httpx.MockTransport(live))
    for _ in range(2):
        report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True, bid_client=bid_client)
        assert report["sent"] == 0 and not sink.sent and report["bids"] == 0
    async with maker() as s:
        cards = await leads.all_cards(s)
        assert len(cards) == 1 and cards[0].evidence["outreach"] == "freelancer_bid"
        assert cards[0].evidence["hold"] == "needs_token"
        queue = (await autopilot.today(s))["freelancer"]["queue"]
        assert len(queue) == 1 and queue[0]["bid"]["amount"] == 211 and queue[0]["bid"]["currency"] == "USD"
        assert queue[0]["budget"] == {"minimum": 250, "maximum": 500, "currency": "USD", "type": "fixed"}
        assert "https://" not in queue[0]["body"] and "211 USD" in queue[0]["body"]
        assert not (await autopilot.today(s))["sent"] and not (await autopilot.today(s))["ready_to_send"]
    await bid_client.aclose()


def test_discussions_sellers_and_old_posts_do_not_qualify():
    import time

    for title, note in (
        ("Chatbot automation for WhatsApp", "A note about customer support budgets and CRM"),
        ("Seeking work", "I am a developer and we need chatbot automation for our portfolio"),
    ):
        assert hunter.score(_finding(1, title=title, text=note))[0] < hunter.QUALIFY_AT
    stale = _finding(2)
    stale.created_ts = time.time() - 90 * 86400
    assert hunter.score(stale)[0] < hunter.QUALIFY_AT


async def test_rolling_goal_counts_real_documents_and_credits_only(maker, monkeypatch):
    from datetime import timedelta
    from src.config.settings import settings
    from src.services import revenue_radar
    from src.models import Payment
    from src.models.billing import TaxInvoice

    now = datetime.now(UTC)
    monkeypatch.setattr(settings, "revenue_target_sar", 50_000)
    async with maker() as s:
        def doc(payment, number, when, subtotal, kind="invoice"):
            return TaxInvoice(payment_id=payment.id, invoice_number=number, issued_at=when, kind=kind,
                              seller={}, lines=[], subtotal=subtotal, total=subtotal, vat_total=0, qr_tlv="")
        paid = Payment(amount=100010, currency="SAR", status="paid", gateway="invoice")
        sandbox = Payment(amount=900000, currency="SAR", status="paid", gateway="sandbox")
        historic = Payment(amount=300000, currency="SAR", status="paid", gateway="invoice")
        pending = Payment(amount=700000, currency="SAR", status="pending", gateway="invoice")
        s.add_all([paid, sandbox, historic, pending])
        await s.flush()
        s.add_all([doc(paid, "A", now, 100010), doc(paid, "B", now, 20000, "credit_note"),
                   doc(sandbox, "C", now, 900000), doc(historic, "D", now - timedelta(hours=24), 300000)])
        await s.flush()
        measured = await revenue_radar.revenue_progress(s, now)
        assert measured["net_halalas"] == 80010 and measured["document_count"] == 2
        assert measured["remaining_halalas"] == 5_000_000 - 80010

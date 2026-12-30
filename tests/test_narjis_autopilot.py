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
    hunt = today["hunt_today"]
    assert hunt["sources"]["hn"]["qualified"] >= 1 and hunt["bids"] == {"placed": 0, "queued": 0, "skipped": 0}
    # Next hour: nothing new, no second message to the same lead.
    again = await autopilot.run_cycle(maker, None, sender=sink)
    assert again["sent"] == 0 and len(sink.sent) == 1 and again["hunt_skipped"] is True


async def test_no_sending_channel_queues_ready_to_send_and_the_owner_can_mark_it(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="sara@rose.example.sa", site="https://rose.example.sa")]))
    monkeypatch.setattr(outreach, "channel_ready", lambda: False)
    report = await autopilot.run_cycle(maker, None, force_hunt=True)
    # 30 Dec 2026: with no working mail path the offer and its email wait in the owner panel queue.
    assert report["sent"] == 0
    async with maker() as s:
        cards_ = await leads.all_cards(s)
        ev = cards_[0].evidence
        assert ev["outreach"] == "queued_offer" and ev["hold"] == "mail_unavailable"
        assert "/demo/bot/" in ev["offer_url"] and ev["offer_url"] in ev["message"]["body"]
        opp_id = ev["opp"]
        t = await autopilot.today(s)
    assert t["outreach"]["will_send"] is False
    from src.main import app

    app.state.session_factory = maker
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 cookies={"narjis_owner": make_session_token()}) as c:
        ov = (await c.get("/api/owner/os/overview")).json()
        assert  ov["today"]["schedule"]["cron"] == autopilot.SCHEDULE_CRON
        hunt = ov["today"]["hunt_today"]
        assert hunt["sources"]["hn"]["qualified"] >= 1
        assert set(hunt["bids"]) == {"placed", "queued", "skipped"}
        assert (await c.post(f"/api/owner/os/outreach/{opp_id}", json={"action": "sent"})).status_code == 200
        assert (await c.post(f"/api/owner/os/outreach/{opp_id}", json={"action": "sent"})).status_code == 409
        page = await c.get("/owner")
        assert "اللي سوّاه الفريق لحاله اليوم" in page.text and "جاهز للإرسال" in page.text
        assert 'id="nosSourceCounts"' in page.text and 'id="nosBidSummary"' in page.text
    async with maker() as s:
        assert (await autopilot.today(s))["counts"]["ready_to_send"] == 0


async def test_lead_without_a_site_gets_the_generic_reply_with_our_own_demo(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, email="x@nosite.example")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["runs"] == 0 and report["sent"] == 1
    # 30 Dec 2026: even a lead without a site gets its own offer page, never our generic demo.
    assert "/demo/bot/offer-" in sink.sent[0][1]["body"] and "/demo/bot/alnarjis" not in sink.sent[0][1]["body"]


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
    # 30 Dec 2026: outreach is email with an offer only; contact forms are not submitted.
    assert report["sent"] == 0 and not posted and not sink.sent
    async with maker() as s:
        assert (await leads.all_cards(s))[0].evidence["outreach"] != "form_sent"


def test_daily_cap_paced_at_300_from_29_dec(monkeypatch):
    # 29 Dec 2026: outreach to all collected opportunities is paced at about 300 a day.
    monkeypatch.delenv("NARJIS_OUTREACH_DAILY_CAP", raising=False)
    riyadh = timezone(timedelta(hours=3))
    assert outreach.daily_cap(datetime(2026, 12, 5, 3, 30, tzinfo=riyadh)) == 300
    assert outreach.per_cycle_cap() >= 1


async def test_daily_cap_reached_and_the_rest_wait_for_tomorrow(maker, monkeypatch):
    cap = 3
    monkeypatch.setattr(outreach, "daily_cap", lambda now=None: cap)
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
    assert report["sent"] == 0 and not sink.sent
    async with maker() as s:
        assert await leads.sent_today(s) == cap
        card = next(c for c in await leads.all_cards(s) if c.evidence.get("email") == "late@x.example")
        assert card.evidence["hold"] == "cap"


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

    assert autopilot.SCHEDULE_CRON == "7,27,47 * * * *"
    nxt = autopilot.next_run(datetime(2026, 12, 5, 10, 30, tzinfo=UTC))
    assert nxt.endswith("+03:00") and nxt.startswith("2026-12-05T13:47")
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
    assert cfg.target_type == "narjis_autopilot" and cfg.cron_expression == autopilot.SCHEDULE_CRON and cfg.timezone == "Asia/Riyadh"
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


async def test_marketplace_job_goes_to_the_freelancer_bid_queue_not_email(maker, monkeypatch, capsys):
    import time
    import httpx

    project = {"id": 99, "title": "Build a booking chatbot", "description": "FAQ bot with booking handoff.",
               "budget": {"minimum": 100, "maximum": 500}, "currency": {"code": "USD"}, "type": "fixed",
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
    monkeypatch.delenv("FREELANCER_API_TOKEN", raising=False)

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
        assert len(queue) == 1 and queue[0]["bid"]["amount"] == 107 and queue[0]["bid"]["currency"] == "USD"
        assert queue[0]["budget"] == {"minimum": 100, "maximum": 500, "currency": "USD", "type": "fixed"}
        assert "https://" not in queue[0]["body"] and "107 USD" in queue[0]["body"]
        assert not (await autopilot.today(s))["sent"] and not (await autopilot.today(s))["ready_to_send"]
    await bid_client.aclose()
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("narjis-cycle")]
    assert len(lines) == 2
    assert all("needs_token:1" in ln and "outreach_sent=0" in ln and "bids_queued=1" in ln and "@" not in ln for ln in lines)
    assert "freelancer:1/1" in lines[0] and "freelancer:1/0" in lines[1]


def _open_project(pid, title="WhatsApp chatbot for customer support"):
    import time

    return {"id": pid, "title": title, "description": "We need a chatbot for customer support.",
            "status": "active", "frontend_project_status": "open", "time_submitted": int(time.time()),
            "budget": {"minimum": 100, "maximum": 400}, "currency": {"code": "USD"}, "type": "fixed"}


def test_hunt_queries_cover_the_english_set_and_arabic_terms():
    folded = [q.casefold() for q in hunter.HUNT_QUERIES]
    assert len(folded) == len(set(folded))
    for term in (*hunter.QUERIES, "chatbot", "whatsapp bot", "AI agent", "AI customer support", "automation",
                 "بوت", "واتساب", "خدمة العملاء"):
        assert term.casefold() in folded


def test_arabic_freelancer_request_can_qualify():
    import time

    finding = hunter.Finding("freelancer", "5", "مطلوب بوت واتساب لخدمة العملاء", "نحتاج بوت للرد على العملاء",
                             "https://www.freelancer.com/projects/5", time.time())
    assert hunter.score(finding)[0] >= hunter.QUALIFY_AT


def test_cycle_summary_is_counts_and_reason_codes_only():
    line = autopilot.cycle_summary({
        "status": "ok",
        "sources": {
            "freelancer": {"ok": True, "found": 4, "qualified": 1},
            "hn": {"ok": False, "error": "HTTPStatusError", "found": 0},
            "bad name": {"ok": True, "found": 9, "qualified": 9},
        },
        "hunted": 4, "new": 2, "qualified": 1,
        "bids": 0, "bids_queued": 2, "bids_skipped": 1, "bids_need_token": True,
        "bid_reasons": {"needs_token": 1, "token_invalid": 1, "bid_error:network": 1, "owner@x.com": 4},
        "bid_error": "super-secret-token-value",
        "sent": 1, "held": 2, "errors": 0,
        "email": "owner@alnarjisai.com", "token": "super-secret-token-value",
    })
    assert "freelancer:4/1" in line and "hn:0/0:HTTPStatusError" in line
    assert "needs_token:1" in line and "token_invalid:1" in line and "bid_error:network:1" in line
    assert "outreach_sent=1" in line and "outreach_held=2" in line and "bids_need_token=true" in line
    assert "bid_error=-" in line
    assert "super-secret" not in line and "@" not in line and "bad name" not in line


def test_log_cycle_writes_one_stdout_line(capsys):
    autopilot.log_cycle({"status": "ok", "sent": 1, "held": 2, "bids_need_token": True,
                         "bid_reasons": {"needs_token": 2}})
    out = capsys.readouterr().out
    assert out.count("narjis-cycle") == 1
    assert "needs_token:2" in out and "outreach_sent=1" in out and "outreach_held=2" in out


async def test_freelancer_search_uses_every_query_and_dedupes_by_project():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        calls.append(q)
        assert request.url.params["limit"] == str(hunter.FREELANCER_PER_QUERY)
        projects = [_open_project(1, "Shared chatbot")]
        projects.append(_open_project(1000 + len(calls), f"Bot {q}"))
        if q == "chatbot":
            projects.extend([
                _open_project(50, "closed"),  # rewritten below
            ])
            projects[-1]["frontend_project_status"] = "closed"
            projects.append({**_open_project(51), "nonpublic": True})
        return httpx.Response(200, json={"status": "success", "result": {"projects": projects}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        findings = await hunter.fetch_freelancer(client)
    assert calls == list(hunter.FREELANCER_QUERIES)
    ids = [f.ext_id for f in findings]
    assert ids.count("1") == 1
    assert "50" not in ids and "51" not in ids
    assert len(findings) == 1 + len(hunter.FREELANCER_QUERIES)
    for term in ("بوت", "واتساب", "خدمة العملاء", "automation"):
        assert term in calls


async def test_freelancer_search_keeps_later_queries_when_the_first_is_huge():
    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        if q == hunter.FREELANCER_QUERIES[0]:
            projects = [_open_project(i) for i in range(1, 91)]
        else:
            projects = [_open_project(10_000 + hunter.FREELANCER_QUERIES.index(q))]
        return httpx.Response(200, json={"status": "success", "result": {"projects": projects}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        findings = await hunter.fetch_freelancer(client)
    ids = {f.ext_id for f in findings}
    assert len(findings) == hunter.FREELANCER_MAX
    assert all(str(10_000 + i) in ids for i in range(1, len(hunter.FREELANCER_QUERIES)))


async def test_freelancer_search_stops_after_three_failures_and_a_single_failure_does_not():
    calls = []

    def all_fail(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(all_fail)) as client:
        try:
            await hunter.fetch_freelancer(client)
        except ValueError as exc:
            assert str(exc) == "freelancer_search_unavailable"
        else:
            raise AssertionError("expected freelancer_search_unavailable")
    assert len(calls) == hunter.QUERY_FAIL_STREAK

    seen = []

    def one_fail(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        seen.append(q)
        if q == "بوت":
            return httpx.Response(503)
        return httpx.Response(200, json={"status": "success", "result": {"projects": [_open_project(len(seen))]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(one_fail)) as client:
        findings = await hunter.fetch_freelancer(client)
    assert seen == list(hunter.FREELANCER_QUERIES)
    assert findings and all(f.ext_id != "" for f in findings)


def _reddit_post():
    import time

    return {"data": {"children": [{"data": {
        "id": "abc", "title": "Need a chatbot", "selftext": "We are looking for a chatbot developer.",
        "permalink": "/r/forhire/comments/abc/x/", "created_utc": time.time(),
    }}]}}


async def test_reddit_search_covers_hunt_queries_and_dedupes():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.url.params.get("q")))
        return httpx.Response(200, json=_reddit_post())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await hunter.fetch_reddit(client)
    assert calls == [(f"/r/{sub}/search.json", q) for sub in hunter.REDDIT_SUBS for q in hunter.REDDIT_QUERIES]
    assert any("بوت" in (q or "") for _, q in calls) and any("chatbot" in (q or "") for _, q in calls)
    assert len(found) == 1 and found[0].ext_id == "abc"
    assert found[0].url == "https://www.reddit.com/r/forhire/comments/abc/x/"


async def test_reddit_auth_wall_is_a_reason_code_not_an_exception(maker):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(403, text="blocked")

    async with maker() as s, httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rep = await hunter.hunt(s, sources=["reddit"], client=client)
    assert calls and rep["new"] == 0
    assert rep["sources"]["reddit"] == {"ok": False, "error": "reddit_auth_required", "found": 0, "qualified": 0}
    assert "ValueError" not in str(rep["sources"]["reddit"])


async def test_a_second_cycle_while_one_runs_stays_busy(maker, monkeypatch):
    import asyncio

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(client):
        started.set()
        await release.wait()
        return []

    monkeypatch.setitem(hunter.FETCHERS, "hn", slow)
    first = asyncio.create_task(autopilot.run_cycle(maker, None, force_hunt=True))
    await asyncio.wait_for(started.wait(), timeout=5)
    second = await autopilot.run_cycle(maker, None, force_hunt=True)
    release.set()
    report = await first
    assert second == {"status": "busy"}
    assert report["status"] == "ok" and report["hunt_skipped"] is False


def test_external_cycle_workflow_posts_hourly_and_skips_without_the_secret():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / ".github/workflows/narjis-cycle.yml").read_text()
    assert 'cron: "17 * * * *"' in text and "workflow_dispatch" in text
    assert "https://alnarjisai.com/webhooks/cron/narjis-os" in text
    assert "https://al-narjs-ai-1.onrender.com/webhooks/cron/narjis-os" in text
    assert "secrets.CRON_SECRET" in text and "x-cron-secret" in text and "exit 0" in text
    assert "karma" + "ai" not in text and "mostaql" not in text


async def test_empty_rss_env_uses_public_google_news_feeds(monkeypatch):
    monkeypatch.delenv("NARJIS_RSS_FEEDS", raising=False)
    seen = []
    rss = """<?xml version="1.0"?><rss version="2.0"><channel><item>
<title>Need a WhatsApp chatbot</title><link>https://news.example/p</link><guid>g-news</guid>
<description>We are looking for a chatbot developer for customer support.</description>
<pubDate>Fri, 04 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text=rss)

    from pathlib import Path

    assert "import feedparser" not in Path(hunter.__file__).read_text()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await hunter.fetch_rss(client)
    assert seen == list(hunter.DEFAULT_RSS_FEEDS)
    assert len(found) == 1 and found[0].ext_id == "g-news"
    monkeypatch.setenv("NARJIS_RSS_FEEDS", "https://alerts.example/feed")
    assert hunter.rss_feeds() == ["https://alerts.example/feed"]


async def test_remoteok_keeps_arabic_service_posts():
    payload = [
        {"legal": "Remote OK"},
        {"id": 1, "position": "دعم", "tags": ["بوت", "واتساب"], "company": "A", "description": "رد آلي",
         "url": "https://remoteok.com/remote-jobs/1", "epoch": 1},
        {"id": 2, "position": "Accountant", "tags": ["payroll"], "company": "B", "description": "books",
         "url": "https://remoteok.com/2", "epoch": 1},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await hunter.fetch_remoteok(client)
    assert [f.ext_id for f in found] == ["1"]


async def test_mastodon_tags_include_arabic_and_dedupe():
    from urllib.parse import quote

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=[{
            "id": "9", "content": "<p>نحتاج بوت واتساب</p>", "url": "https://mastodon.social/@a/9",
            "created_at": "2026-12-04T10:00:00.000Z",
        }])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await hunter.fetch_mastodon(client)
    assert any("/tag/chatbot" in path for path in seen)
    assert any(quote("بوت") in path for path in seen)
    assert len(found) == 1 and found[0].ext_id == "9"


async def test_remotive_and_jobicy_search_wider_than_one_term():
    remotive_calls = []

    def remotive(request: httpx.Request) -> httpx.Response:
        remotive_calls.append(request.url.params.get("search"))
        return httpx.Response(200, json={"jobs": [{
            "id": 7, "title": "Chatbot engineer", "company_name": "A", "description": "support bot",
            "url": "https://remotive.com/job/7", "publication_date": "2026-12-04T10:00:00+00:00"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(remotive)) as client:
        found = await hunter.fetch_remotive(client)
    assert remotive_calls == list(hunter.HUNT_QUERIES)
    assert [f.ext_id for f in found] == ["7"]

    jobicy_calls = []

    def jobicy(request: httpx.Request) -> httpx.Response:
        jobicy_calls.append(request.url.params.get("tag"))
        return httpx.Response(200, json={"jobs": [{
            "id": 3, "jobTitle": "WhatsApp chatbot", "jobExcerpt": "customer support automation",
            "companyName": "B", "url": "https://jobicy.com/jobs/3", "pubDate": "Fri, 04 Dec 2026 10:00:00 +0000"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(jobicy)) as client:
        jobs = await hunter.fetch_jobicy(client)
    assert jobicy_calls == list(hunter.JOBICY_TAGS)
    assert "whatsapp" in jobicy_calls and [f.ext_id for f in jobs] == ["3"]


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


async def test_last_cycle_keeps_only_safe_crm_status_and_separates_first_contacts(maker):
    from src.models.automation import ReplyDraft

    now = datetime(2026, 12, 14, 4, 12, tzinfo=UTC)
    async with maker() as session:
        report = {f"field{i}": i for i in range(25)}
        report.update(enrich_checked=10, enrich_email=2, crm_ready=2, crm_sent=1, crm_failed=0,
                      crm_hold_reason="provider_rate_limited", recipient="private@example.test")
        await autopilot._record_cycle(session, report)
        for status, channel, delta in (("sent", "email", 0), ("failed", "email", 0),
                                       ("sent", "whatsapp", 0), ("sent", "email", 1)):
            session.add(ReplyDraft(channel=channel, kind="outreach", draft_text="example", status=status,
                                   recipient="private@example.test", meta={"auto": True},
                                   decided_at=now + timedelta(hours=delta)))
        await session.commit()
        summary = await autopilot.today(session, now)
    assert summary["last_cycle"]["crm"] == {"checked": 10, "found": 2, "ready": 2, "sent": 1,
                                             "failed": 0, "hold": "provider_rate_limited"}
    assert summary["counts"]["crm_sent"] == 1 and summary["counts"]["sent"] == 0
    assert "crm_hold=provider_rate_limited" in autopilot.cycle_summary(report)
    report["crm_hold_reason"] = "private@example.test"
    assert "private" not in autopilot.cycle_summary(report)
    assert "private" not in str(autopilot._crm_summary(report))

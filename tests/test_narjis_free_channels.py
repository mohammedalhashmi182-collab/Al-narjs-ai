"""Owner rule 5 Dec 2026: any free, legal channel. Site contacts, contact forms, Freelancer bids by API."""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models import Decision
from src.models.orchestration import MarketOpportunity
from src.services import client_brand
from src.services.narjis_os import autopilot, contacts, freelancer_bid, leads, outreach


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _public(monkeypatch):
    async def ok(host):
        return None

    monkeypatch.setattr(client_brand, "_assert_public", ok)


HOME = '<html><body><a href="/contact-us">Contact</a><p>Welcome</p></body></html>'
CONTACT = ('<html><body><h1>Contact</h1><a href="mailto:info@rose.example.sa">mail</a> or sales at rose dot example dot sa'
           '<form method="post" action="/send"><input name="your-name"><input type="email" name="your-email" required>'
           '<textarea name="msg" required></textarea><input type="hidden" name="nonce" value="n1"><button>Send</button></form>'
           '</body></html>')
CAPTCHA_PAGE = ('<html><body><div class="g-recaptcha"></div><form method="post"><input name="email">'
                '<textarea name="m"></textarea></form></body></html>')


def _site(pages: dict):
    def handler(request):
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(404)
        if path in pages:
            return httpx.Response(200, text=pages[path], headers={"content-type": "text/html"})
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_discover_finds_the_sites_own_public_email_and_form():
    async with _site({"/": HOME, "/contact-us": CONTACT}) as c:
        found = await contacts.discover("https://rose.example.sa", client=c)
    assert found["email"] == "info@rose.example.sa"
    assert found["contact_url"].endswith("/contact-us")
    assert found["form"]["action"] == "https://rose.example.sa/send"


async def test_discover_skips_captcha_login_and_file_forms_and_invents_nothing():
    bad = ('<form method="post" action="/x"><input type="file" name="f"><textarea name="m"></textarea></form>'
           '<form method="post" action="/login"><input type="password" name="p"><textarea name="m"></textarea></form>'
           '<form method="post" action="/c"><input type="checkbox" name="agree" required><textarea name="m"></textarea></form>')
    async with _site({"/": HOME, "/contact-us": CAPTCHA_PAGE + bad}) as c:
        found = await contacts.discover("https://rose.example.sa", client=c)
    assert found["form"] is None and found["email"] == ""


def test_junk_and_foreign_addresses_rank_below_the_sites_own():
    ranked = contacts.rank_emails(["x@sentry.io", "dev@agency.com", "info@rose.example.sa", "ceo@rose.example.sa"], "rose.example.sa")
    assert ranked[0] == "info@rose.example.sa" and "x@sentry.io" not in ranked


async def test_submit_form_posts_one_honest_message(monkeypatch):
    seen = {}

    def handler(request):
        seen["body"] = request.content.decode()
        seen["url"] = str(request.url)
        return httpx.Response(200, text="thanks")

    monkeypatch.setattr(contacts, "sender_identity", lambda: ("Al Narjis AI", "hello@alnarjisai.com"))
    form = {"action": "https://rose.example.sa/send", "page": "https://rose.example.sa/contact-us",
            "fields": contacts.parse_forms(CONTACT)[0]["fields"]}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        r = await contacts.submit_form(form, {"subject": "Hi", "body": "About your post https://x.example"}, client=c)
    assert r == {"ok": True, "status": 200} and seen["url"] == "https://rose.example.sa/send"
    assert "your-email=hello%40alnarjisai.com" in seen["body"] and "nonce=n1" in seen["body"] and "msg=About" in seen["body"]


# ------------------------------------------------------------------ outreach by contact form, counted in the cap
async def _lead(maker, i, *, site="https://rose.example.sa", email=""):
    async with maker() as s:
        opp = MarketOpportunity(dedupe_key=f"k{i}", source="hunter:hn", title=f"Need a chatbot {i}", summary="we need a chatbot",
                                url=f"https://news.ycombinator.com/item?id={i}", state="qualified")
        s.add(opp)
        await s.flush()
        card = await leads.create(s, opp.id, reasons=["chatbot"], score=80, site=site, email=email)
        await s.commit()
        return opp.id, card.id


async def test_ready_form_lead_is_sent_by_form_once_and_counts_in_the_daily_cap(maker, monkeypatch):
    opp_id, card_id = await _lead(maker, 1)
    calls = []

    async def fake_form(form, msg):
        calls.append(form["action"])
        return {"ok": True, "status": 200}

    async with maker() as s:
        card = (await s.execute(select(Decision).where(Decision.id == card_id))).scalar_one()
        opp = (await s.execute(select(MarketOpportunity))).scalar_one()
        msg = outreach.compose(lang="en", post_url=opp.url, reasons=["chatbot"])
        leads.update(card, outreach="ready", channel="form", message=msg,
                     form={"action": "https://rose.example.sa/send", "fields": [], "page": "https://rose.example.sa/"})
        assert await outreach.attempt(s, card, opp, form_sender=fake_form) == "sent"
        assert card.evidence["outreach"] == "form_sent" and calls == ["https://rose.example.sa/send"]
        assert await leads.sent_today(s) == 1
        assert await leads.contact_already_used(s, "https://www.rose.example.sa/other")


async def test_second_lead_of_the_same_site_is_not_contacted_again(maker):
    _, c1 = await _lead(maker, 1)
    _, c2 = await _lead(maker, 2)
    async with maker() as s:
        first = (await s.execute(select(Decision).where(Decision.id == c1))).scalar_one()
        leads.update(first, outreach="form_sent", sent_at=datetime.now(UTC).isoformat())
        second = (await s.execute(select(Decision).where(Decision.id == c2))).scalar_one()
        opp = (await s.execute(select(MarketOpportunity).where(MarketOpportunity.dedupe_key == "k2"))).scalar_one()
        leads.update(second, outreach="ready", channel="email", email="info@rose.example.sa",
                     message=outreach.compose(lang="en", post_url="https://x.example", reasons=[]))
        assert await outreach.attempt(s, second, opp, sender=lambda *a: True) == "skipped"
        assert second.evidence["hold"] == "duplicate_or_suppressed"


def test_status_lists_every_free_channel_and_keeps_the_legal_bans():
    st = outreach.status()
    assert st["channels"] == ["email", "form", "freelancer"] and st["whatsapp"] == "never"
    import src.services.narjis_os.sources as sources

    assert not any(getattr(src, "reply_allowed", False) for src in sources.REGISTRY.values())


# ------------------------------------------------------------------ Freelancer: fit
def _project(**kw):
    p = {"id": 99, "title": "Chatbot for customer support", "description": "We need an FAQ chatbot with lead capture and WhatsApp.",
         "status": "active", "frontend_project_status": "open", "type": "fixed", "language": "en",
         "budget": {"minimum": 100, "maximum": 400}, "currency": {"code": "USD", "exchange_rate": 1.0},
         "upgrades": {"pf_only": False, "NDA": False, "qualified": False}, "bid_stats": {"bid_count": 12}}
    p.update(kw)
    return p


def test_fit_accepts_an_in_scope_project_at_or_above_our_real_price():
    fit = freelancer_bid.assess(_project())
    assert fit["ok"] and fit["amount"] == 107 and fit["currency"] == "USD" and fit["period"] == 14


def test_fit_converts_the_price_with_the_projects_own_rate_and_never_bids_under_it():
    # Owner, 22 Dec 2026: projects priced in Indian Rupees are never pitched.
    inr = _project(budget={"minimum": 5000, "maximum": 60000}, currency={"code": "INR", "exchange_rate": 0.010754})
    fit = freelancer_bid.assess(inr)
    assert not fit["ok"] and "currency_inr" in fit["reasons"]
    eur = _project(budget={"minimum": 50, "maximum": 600}, currency={"code": "EUR", "exchange_rate": 1.08})
    fit = freelancer_bid.assess(eur)
    assert fit["ok"] and fit["amount"] * 1.08 >= 399 / 3.75
    low = freelancer_bid.assess(_project(budget={"minimum": 10, "maximum": 100}))
    assert not low["ok"] and "under_price" in low["reasons"]


@pytest.mark.parametrize("change,reason", [
    ({"upgrades": {"pf_only": True}}, "preferred_only"),
    ({"upgrades": {"NDA": True}}, "restricted:NDA"),
    ({"hireme": True}, "restricted:hireme"),
    ({"nonpublic": True}, "restricted:nonpublic"),
    # Approved 23 Dec 2026: hourly work is allowed from 75 SAR/hour; without a posted rate it is not guessed.
    ({"type": "hourly", "budget": {}}, "hourly_no_rate"),
    ({"type": "hourly", "budget": {"minimum": 8, "maximum": 15}}, "below_minimum:hourly"),
    ({"frontend_project_status": "closed"}, "closed"),
    ({"title": "AI calling voice agent for loans"}, "out_of_scope:voice_calls"),
    ({"title": "Chatbot", "description": "Build a website and a chatbot"}, "out_of_scope:build_site"),
    ({"title": "Logo design", "description": "Need a logo"}, "weak_fit"),
])
def test_fit_rejects_what_we_may_not_or_do_not_sell(change, reason):
    fit = freelancer_bid.assess(_project(**change))
    assert not fit["ok"] and reason in fit["reasons"]


@pytest.mark.parametrize("lang", ["en", "ar", "es"])
def test_bid_text_states_our_real_price_and_passes_the_critic(lang):
    project = _project(language=lang, description="Chatbot with WhatsApp and Instagram DMs")
    fit = freelancer_bid.assess(project)
    msg = freelancer_bid.compose(project, fit)
    assert "399" in msg["body"] and "107" in msg["body"]
    verdict = outreach.check(msg)
    assert verdict["passed"], verdict
    assert "https://" not in msg["body"] and "@" not in msg["body"]


# ------------------------------------------------------------------ Freelancer: bidding through the API
class FakeFreelancer:
    def __init__(self, project=None, *, bid_response=None, self_status=200):
        self.posted, self.project = [], project or _project()
        self.bid_response, self.self_status = bid_response, self_status

    def client(self):
        def handler(request):
            path = request.url.path
            if request.method == "GET" and path.startswith("/api/projects/0.1/projects/"):
                return httpx.Response(200, json={"status": "success", "result": {**self.project, "id": int(path.strip("/").split("/")[-1])}})
            if path == "/api/users/0.1/self/":
                assert request.headers["freelancer-oauth-v1"] == "tok"
                return httpx.Response(self.self_status, json={"status": "success", "result": {"id": 777}})
            if request.method == "POST" and path == "/api/projects/0.1/bids/":
                assert request.headers["freelancer-oauth-v1"] == "tok"
                self.posted.append(json.loads(request.content))
                return self.bid_response or httpx.Response(200, json={"status": "success", "result": {"id": 5000 + len(self.posted)}})
            return httpx.Response(404)

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _bid_lead(maker, i):
    async with maker() as s:
        opp = MarketOpportunity(dedupe_key=f"f{i}", source="hunter:freelancer", title=f"Chatbot project {i}", summary="faq chatbot",
                                url=f"https://www.freelancer.com/projects/{4000 + i}", state="qualified")
        s.add(opp)
        await s.flush()
        card = await leads.create(s, opp.id, reasons=["chatbot"], score=80)
        leads.update(card, outreach="freelancer_bid", state="done")
        await s.commit()


async def _opps(s):
    return {str(o.id): o for o in (await s.execute(select(MarketOpportunity))).scalars().all()}


async def test_bids_are_placed_through_the_official_api_and_counted(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    await _bid_lead(maker, 1)
    fake = FakeFreelancer()
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["placed"] == 1 and len(fake.posted) == 1
        body = fake.posted[0]
        assert body["project_id"] == 4001 and body["bidder_id"] == 777 and body["amount"] == 107 and body["period"] == 14
        assert body["milestone_percentage"] == 50 and "399" in body["description"]
        card = (await leads.all_cards(s))[0]
        assert card.evidence["outreach"] == "bid_placed" and card.evidence["bid"]["id"] == 5001
        assert await leads.sent_today(s) == 1
        today = await autopilot.today(s)
        assert today["freelancer"]["placed"][0]["bid"]["amount"] == 107 and today["counts"]["bids_placed"] == 1
        # a second pass never bids on the same project twice
        assert (await freelancer_bid.process_queue(s, await _opps(s), client=c))["placed"] == 0 and len(fake.posted) == 1


async def test_only_the_best_fits_up_to_the_daily_limit_are_bid_on(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    monkeypatch.setenv("NARJIS_MAX_BIDS_PER_DAY", "3")
    for i in range(1, 6):
        await _bid_lead(maker, i)
    fake = FakeFreelancer()
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["placed"] == 3 and r["queued"] == 2 and len(fake.posted) == 3
        holds = [c.evidence.get("hold") for c in await leads.all_cards(s) if c.evidence["outreach"] == "freelancer_bid"]
        assert holds == ["cap", "cap"]


async def test_preferred_only_and_underpriced_projects_are_skipped_not_bid(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    await _bid_lead(maker, 1)
    fake = FakeFreelancer(_project(upgrades={"pf_only": True}))
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["skipped"] == 1 and not fake.posted
        card = (await leads.all_cards(s))[0]
        assert card.evidence["outreach"] == "skipped" and "preferred_only" in card.evidence["hold"]


@pytest.mark.parametrize("title,minimum,maximum,quote", [
    ("Chatbot for customer support", 250, 750, 107),
    ("Build a Shopify store for my perfume brand", 750, 1500, 400),
])
async def test_below_minimum_bid_is_skipped_before_posting(maker, monkeypatch, title, minimum, maximum, quote):
    monkeypatch.setenv("NARJIS_PRICE_STORE_SAR", "1500")
    await _bid_lead(maker, 1)
    project = _project(title=title, description="", budget={"minimum": minimum, "maximum": maximum})
    fake = FakeFreelancer(project)
    async with fake.client() as c, maker() as s:
        result = await freelancer_bid.process_queue(s, await _opps(s), client=c, tok="tok")
        await s.commit()
        assert result["skipped"] == 1 and result["placed"] == 0 and not fake.posted
        card = (await leads.all_cards(s))[0]
        assert card.evidence["hold"] == "bid_fit:below_project_minimum"
        assert card.evidence["bid"]["amount"] == quote
        assert card.evidence["bid"]["budget_min"] == minimum
        assert card.evidence["outreach"] == "skipped"


@pytest.mark.parametrize("minimum", [None, 0, "107"])
def test_missing_or_matching_project_minimum_keeps_approved_quote(minimum):
    fit = freelancer_bid.assess(_project(budget={"minimum": minimum, "maximum": 750}))
    assert fit["ok"] and fit["amount"] == 107


@pytest.mark.parametrize("minimum", ["invalid", "NaN"])
def test_invalid_project_minimum_does_not_break_queue(minimum):
    fit = freelancer_bid.assess(_project(budget={"minimum": minimum, "maximum": 750}))
    assert not fit["ok"] and "invalid_project_minimum" in fit["reasons"]


async def test_without_a_token_the_bids_wait_flagged_in_the_queue(maker, monkeypatch):
    monkeypatch.delenv("FREELANCER_OAUTH_TOKEN", raising=False)
    await _bid_lead(maker, 1)
    fake = FakeFreelancer()
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["placed"] == 0 and r["waiting_for_token"] and not fake.posted
        assert r["reasons"] == {"needs_token": 1}
        card = (await leads.all_cards(s))[0]
        assert card.evidence["outreach"] == "freelancer_bid" and card.evidence["hold"] == "needs_token"
        assert (await autopilot.today(s))["freelancer"]["token"] is False


async def test_a_bid_limit_or_bad_token_stops_bidding_and_buys_nothing(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    for i in (1, 2):
        await _bid_lead(maker, i)
    limit = httpx.Response(403, json={"status": "error", "message": "You have no bids left. Upgrade your membership", "error_code": "BidLimit"})
    fake = FakeFreelancer(bid_response=limit)
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["placed"] == 0 and r["error"] == "limit" and len(fake.posted) == 1
        assert r["reasons"] == {"bid_limit": 2}
        assert {c.evidence["hold"] for c in await leads.all_cards(s)} == {"bid_limit"}
    await _bid_lead(maker, 3)
    bad = FakeFreelancer(self_status=401)
    async with bad.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        assert r["error"] == "auth" and not bad.posted
        assert r["reasons"].get("token_invalid") == 1
        assert "freelancer-oauth" not in str(r)


async def test_the_daily_cap_across_all_channels_limits_bids(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    monkeypatch.setattr(outreach, "daily_cap", lambda now=None: 1)
    await _bid_lead(maker, 1)
    _, other = await _lead(maker, 9)
    async with maker() as s:
        card = (await s.execute(select(Decision).where(Decision.id == other))).scalar_one()
        leads.update(card, outreach="sent", sent_at=datetime.now(UTC).isoformat())
        await s.commit()
    fake = FakeFreelancer()
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        assert r["placed"] == 0 and not fake.posted


async def test_project_is_read_with_upgrade_details_so_preferred_only_is_visible(maker):
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"status": "success", "result": _project()})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert (await freelancer_bid.fetch_project(c, 123))["id"] == 99
    assert seen["upgrade_details"] == "true"


async def test_a_preferred_only_rejection_from_the_api_is_skipped_never_retried(maker, monkeypatch):
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "tok")
    await _bid_lead(maker, 1)
    rej = httpx.Response(403, json={"status": "error", "message": "Only preferred freelancers can bid on this project", "error_code": "x"})
    fake = FakeFreelancer(bid_response=rej)
    async with fake.client() as c, maker() as s:
        r = await freelancer_bid.process_queue(s, await _opps(s), client=c)
        await s.commit()
        assert r["placed"] == 0 and r["skipped"] == 1 and not r["error"]
        assert (await leads.all_cards(s))[0].evidence["hold"] == "bid_fit:preferred_only"


# ------------------------------------------------------------------ free tools wired from the owner's list
def test_freelancer_token_is_read_from_FREELANCER_API_TOKEN_or_the_older_name(monkeypatch):
    monkeypatch.delenv("FREELANCER_API_TOKEN", raising=False)
    monkeypatch.delenv("FREELANCER_OAUTH_TOKEN", raising=False)
    assert freelancer_bid.token() == ""
    monkeypatch.setenv("FREELANCER_OAUTH_TOKEN", "old")
    assert freelancer_bid.token() == "old"
    monkeypatch.setenv("FREELANCER_API_TOKEN", "new")
    assert freelancer_bid.token() == "new"


def test_email_goes_through_the_gmail_api_when_only_google_oauth_is_set(monkeypatch):
    from src.config.settings import settings
    from src.services import email_service

    monkeypatch.setattr(settings, "smtp_username", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "brevo_api_key", "")
    for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.setenv("GOOGLE_OAUTH_" + k, "x")
    assert email_service.is_configured() and email_service._uses_gmail_api()
    calls = []

    class R:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            return None

        def json(self):
            return self.data

    def fake_post(url, **kw):
        calls.append((url, kw))
        return R({"access_token": "at"} if "oauth2" in url else {"id": "m1"})

    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    msg = email_service._build_message("a@b.example", "Subj", "Body")
    email_service._send_sync(msg, "a@b.example", "Subj", "Body", None)
    assert calls[0][0].startswith("https://oauth2.googleapis.com/") and calls[1][0].endswith("/users/me/messages/send")
    assert calls[1][1]["headers"]["Authorization"] == "Bearer at" and "raw" in calls[1][1]["json"]


async def test_telegram_channel_post_uses_the_bot_api_and_needs_both_vars(monkeypatch):
    from src.services import social_publisher

    monkeypatch.delenv("TELEGRAM_CHANNEL_ID", raising=False)
    assert (await social_publisher.publish_to_telegram("hi"))["error"] == "telegram_not_configured"
    monkeypatch.setenv("TELEGRAM_TOKEN", "t0k")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@alnarjis")
    seen = {}

    def handler(request):
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    real = httpx.AsyncClient
    monkeypatch.setattr(social_publisher.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    r = await social_publisher.publish_to_telegram("post", "https://alnarjisai.com")
    assert r["success"] and seen["url"] == "https://api.telegram.org/bott0k/sendMessage" and seen["body"]["chat_id"] == "@alnarjis"


async def test_cross_post_publishes_one_due_checked_post_a_day_per_configured_channel(maker, monkeypatch):
    from src.services import social_agent

    for k in ("FB_PAGE_ID", "FB_PAGE_TOKEN", "TELEGRAM_TOKEN", "TELEGRAM_CHANNEL_ID"):
        monkeypatch.delenv(k, raising=False)
    async with maker() as s:
        assert (await social_agent.cross_post(s))["posted"] == []  # nothing connected: nothing happens
    monkeypatch.setenv("TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@c")
    sent = []

    async def tg(text, link=None):
        sent.append(text)
        return {"success": True, "id": "1"}

    from datetime import timedelta

    later = datetime.now(UTC) + timedelta(days=8)  # any week: some drafts are due by then
    async with maker() as s:
        first = await social_agent.cross_post(s, now=later, publishers={"telegram": tg})
        again = await social_agent.cross_post(s, now=later, publishers={"telegram": tg})
        await s.commit()
    assert [p["channel"] for p in first["posted"]] == ["telegram"] and again["posted"] == [] and len(sent) == 1
    assert "399" in sent[0] or "alnarjisai.com" in sent[0]


def test_status_reports_tools_by_name_only(monkeypatch):
    monkeypatch.setenv("NARJIS_RSS_FEEDS", "https://www.google.com/alerts/feeds/1/2,https://x.example/f")
    t = outreach.status()["tools"]
    assert t["rss_feeds"] == 2 and "email" in t and isinstance(t["social_channels"], list)


async def test_bluesky_and_mastodon_posts_use_their_official_free_apis(monkeypatch):
    from src.services import social_agent, social_publisher

    for k in ("BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD", "MASTODON_ACCESS_TOKEN", "MASTODON_INSTANCE"):
        monkeypatch.delenv(k, raising=False)
    assert (await social_publisher.publish_to_bluesky("x"))["error"] == "bluesky_not_configured"
    assert (await social_publisher.publish_to_mastodon("x"))["error"] == "mastodon_not_configured"
    monkeypatch.setenv("BLUESKY_HANDLE", "narjis.bsky.social")
    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "pw")
    monkeypatch.setenv("MASTODON_ACCESS_TOKEN", "mt")
    assert social_agent.configured_channels() == ["bluesky", "mastodon"]
    seen = []

    def handler(request):
        url = str(request.url)
        seen.append((url, request.headers.get("authorization"), request.content))
        if url.endswith("createSession"):
            return httpx.Response(200, json={"accessJwt": "jwt", "did": "did:plc:1"})
        if url.endswith("createRecord"):
            return httpx.Response(200, json={"uri": "at://did:plc:1/app.bsky.feed.post/3abc"})
        return httpx.Response(200, json={"id": "9", "url": "https://mastodon.social/@n/9"})

    real = httpx.AsyncClient
    monkeypatch.setattr(social_publisher.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    b = await social_publisher.publish_to_bluesky("a" * 400, "https://alnarjisai.com")
    m = await social_publisher.publish_to_mastodon("hello", "https://alnarjisai.com")
    assert b["success"] and b["url"] == "https://bsky.app/profile/narjis.bsky.social/post/3abc"
    record = json.loads(seen[1][2])["record"]
    assert len(record["text"]) <= 300 and seen[1][1] == "Bearer jwt"
    assert m["success"] and seen[2][0] == "https://mastodon.social/api/v1/statuses" and seen[2][1] == "Bearer mt"


def test_bidder_skips_human_roles_and_custom_software_but_keeps_bot_asks():
    from src.services.narjis_os import freelancer_bid as f

    assert f.out_of_scope("Customer Support Agent needed for night shift chat") == "human_role"
    assert f.out_of_scope("Hire customer service representative, part-time") == "human_role"
    assert f.out_of_scope("Build automated property matching software") == "custom_software"
    for ask in ("Need WhatsApp chatbot for my clinic bookings", "AI customer support agent for our store FAQ"):
        assert f.out_of_scope(ask) is None and f.SCOPE_IN.search(ask)


def _mk_project(title, desc="", budget=(400, 1500)):
    return {"id": 1, "title": title, "description": desc, "status": "active", "frontend_project_status": "open",
            "type": "fixed", "currency": {"code": "USD", "exchange_rate": 1.0}, "budget": {"minimum": budget[0], "maximum": budget[1]},
            "bid_stats": {"bid_count": 5}, "language": "en", "upgrades": {}}


def test_marketplace_lines_use_approved_minimums_then_bid_at_them(monkeypatch):
    from src.services.narjis_os import freelancer_bid as f
    from src.services.narjis_os import marketplace_services as ms

    for k in ms.LINES:
        monkeypatch.delenv(ms.LINES[k]["env"], raising=False)
    cases = {"Build a Shopify store for my perfume brand": "store",
             "Arabic content writer for Instagram posts and product descriptions": "content",
             "Saudi voice over for a restaurant video ad": "ads"}
    floors = {"store": 1490, "content": 350, "ads": 790}
    for title, line in cases.items():
        fit = f.assess(_mk_project(title, budget=(20, 1500)))
        assert fit["service"] == line and fit["ok"], (title, fit)
        assert fit["base_sar"] == floors[line] and fit["amount"] == -(-floors[line] // 3.75), (title, fit)
    monkeypatch.setenv("NARJIS_PRICE_STORE_SAR", "1500")
    fit = f.assess(_mk_project("Build a Shopify store for my perfume brand"))
    assert fit["ok"] and fit["amount"] == 400  # 1500 SAR / 3.75, rounded up, never under
    msg = f.compose(_mk_project("Build a Shopify store for my perfume brand"), fit)
    assert "400 USD" in msg["body"] and "http" not in msg["body"] and msg["channel"] == "freelancer"
    # The chatbot line still wins when the post asks for a bot.
    assert f.assess(_mk_project("WhatsApp chatbot for our Shopify store"))["service"] == "chatbot"
    assert ms.detect("cold call dialer with arabic voice over") is None


def test_marketplace_lines_are_not_on_the_public_site():
    from pathlib import Path

    for tpl in Path("src/web/templates").rglob("*.html"):
        if tpl.name == "owner_os.html":
            continue
        txt = tpl.read_text(encoding="utf-8")
        assert "NARJIS_PRICE_STORE_SAR" not in txt and "كتابة المحتوى العربي والترجمة" not in txt, tpl


def test_delivery_agents_have_free_toolkits_and_arabic_and_script_checks():
    from src.services.narjis_os import marketplace_services as ms

    for key in ms.LINES:
        plan = ms.delivery_plan(key)
        assert plan["toolkit"] and plan["steps"]
    assert ms.arabic_qa("منتج عناية طبيعي، يناسب البشرة الحساسة.") == []
    bad = ms.arabic_qa("قم بشراء المنتج المنتج الآن, يتم استخدامه من قبل الجميع click here")
    assert {"latin_leftovers", "english_punctuation", "repeated_word", "machine_translation_tells"} <= set(bad)
    ok = ms.script_fit("جوعان؟ برقر وهج يوصلك حار\nاطلب الحين من التطبيق", 15)
    assert ok["ok"] and ok["max_words"] == 33
    assert "too_long_for_duration" in ms.script_fit("كلمة " * 80 + "اطلب", 15)["issues"]



def test_marketplace_quote_goes_above_for_a_bigger_brief_and_never_below(monkeypatch):
    from src.services.narjis_os import freelancer_bid as f
    from src.services.narjis_os import marketplace_services as ms

    monkeypatch.setenv("NARJIS_PRICE_STORE_SAR", "1500")
    monkeypatch.setenv("NARJIS_PRICE_CONTENT_SAR", "350")
    monkeypatch.setenv("NARJIS_PRICE_ADS_SAR", "600")
    assert ms.quote("store", "Build a Shopify store")["sar"] == 1500
    assert ms.quote("store", "Shopify store with 20 products")["sar"] == 1500
    q = ms.quote("store", "Salla store with 50 products")
    assert q["sar"] == 4500 and q["factor"] == 3 and q["sar"] >= q["base_sar"]
    assert ms.quote("content", "10 Arabic Instagram posts")["sar"] == 350
    assert ms.quote("content", "Write 25 Arabic social posts")["sar"] == 1050
    assert ms.quote("content", "Translate 3,000 words into Arabic")["sar"] == 700
    # Approved minimum for ads is 790 SAR (23 Dec 2026); an env value of 600 cannot lower it.
    assert ms.quote("ads", "Saudi voice over for a 30 second restaurant video ad")["sar"] == 790
    assert ms.quote("ads", "a 60-second Saudi restaurant video ad")["sar"] == 1580
    assert ms.quote("ads", "3 videos with a Saudi voice")["sar"] == 2370
    assert ms.quote("ads", "Saudi video ad, 4 revisions")["sar"] == 1580

    fit = f.assess(_mk_project("Build a Shopify store for my perfume brand"))
    assert fit["ok"] and fit["amount"] == 400  # 1500 SAR / 3.75, never under
    msg = f.compose(_mk_project("Build a Shopify store for my perfume brand"), fit)
    assert "400 USD" in msg["body"] and "up to 20 products" in msg["body"] and "http" not in msg["body"]
    big = f.assess(_mk_project("Build a Salla store", "Please upload 50 products and Arabic pages"))
    assert big["ok"] and big["amount"] == 1200  # 4500 SAR / 3.75
    body = f.compose(_mk_project("Build a Salla store", "Please upload 50 products and Arabic pages"), big)["body"]
    assert "1,200 USD" in body and "50 products" in body

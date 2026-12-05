"""Team v2 (5 Dec 2026): source gate, new free sources, X ingest, handoff paper,
shared memory, one critic for every output, 20-question bot self-test, palette."""
from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.services.narjis_os import bot_selftest, critic, handoff, hunter, memory, palette, sources


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def test_gate_blocks_mostaql_and_id_platforms_and_unknowns():
    assert sources.allowed("freelancer") and sources.allowed("reddit") and sources.allowed("x")
    for bad in ("mostaql", "upwork", "fiverr", "unknown", ""):
        assert not sources.allowed(bad)
    assert not any(s.reply_allowed for s in sources.REGISTRY.values())  # never auto-reply on any platform


RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Need a WhatsApp chatbot for my store</title><link>https://example.org/p/1</link><guid>g1</guid>
<description>We are looking for a chatbot developer. Contact: owner@shop.example https://shop.example</description>
<pubDate>Fri, 04 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>t3_abc</id>
<title>[Hiring] AI agent for support</title><link href="https://www.reddit.com/r/forhire/comments/abc/x/"/>
<updated>2026-12-04T10:00:00+00:00</updated><content type="html">we need an ai agent</content></entry></feed>"""


def test_feed_parser_reads_rss_and_atom_with_contacts():
    items = hunter.parse_feed(RSS)
    assert items[0]["id"] == "g1" and items[0]["ts"] > 0
    f = hunter._feed_findings("rss", items)[0]
    assert f.contact == "owner@shop.example" and f.site == "https://shop.example"
    assert "[بريد]" in f.text  # stored text never keeps the address
    atom = hunter.parse_feed(ATOM)
    assert atom[0]["url"].startswith("https://www.reddit.com/") and atom[0]["ts"] > 0


def test_job_boards_count_as_buyers_but_sellers_do_not():
    import time

    job = hunter.Finding("remotive", "1", "Acme: Chatbot engineer", "build our customer support chatbot", "https://x.example",
                         time.time())
    seller = hunter.Finding("mastodon", "2", "I build chatbots", "[for hire] chatbot dev, my portfolio", "https://y.example",
                            time.time())
    assert hunter.score(job)[0] >= hunter.QUALIFY_AT
    assert hunter.score(seller)[0] < hunter.QUALIFY_AT
    marketing = hunter.Finding("remotive", "3", "Serval: Senior Field Marketing Manager",
                               "drive pipeline with marketing automation, crm and ai agent tooling", "https://z.example", time.time())
    assert hunter.score(marketing)[0] < hunter.QUALIFY_AT  # live false positive on 5 Dec, fixed


async def test_x_ingest_dedupes_and_qualifies(maker):
    import time

    item = {"id": "1866", "url": "https://x.com/a/status/1866", "title": "",
            "text": "We need a WhatsApp chatbot for our clinic, budget ok. mail: dr@clinic.example", "created_ts": time.time()}
    async with maker() as s:
        rep = await hunter.ingest(s, [item, item], source="x")
        await s.commit()
    assert rep["new"] == 1 and rep["skipped_duplicates"] == 1 and len(rep["qualified"]) == 1
    async with maker() as s:
        with pytest.raises(ValueError):
            await hunter.ingest(s, [item], source="mostaql")


async def test_ingest_endpoint_needs_secret_or_owner(maker, monkeypatch):
    from src.main import app

    app.state.session_factory = maker
    monkeypatch.setenv("CRON_SECRET", "s3cret-for-tests")
    body = {"source": "x", "items": [{"id": "9", "url": "https://x.com/a/status/9", "text": "we need a chatbot"}]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.post("/api/owner/os/ingest", json=body)).status_code == 401
        assert (await c.post("/api/owner/os/ingest", json=body, headers={"x-cron-secret": "bad"})).status_code == 401
        ok = await c.post("/api/owner/os/ingest", json=body, headers={"x-cron-secret": "s3cret-for-tests"})
        assert ok.status_code == 200 and ok.json()["new"] == 1
        bad = await c.post("/api/owner/os/ingest", json={**body, "source": "mostaql"},
                           headers={"x-cron-secret": "s3cret-for-tests"})
        assert bad.status_code == 422


def test_handoff_without_evidence_or_acceptance_is_refused():
    good = handoff.make(frm="analyst", to="bot_engineer", need="FAQ bot", evidence=["https://a.example/faq"], done=["faq"],
                        acceptance="answers from pages only")
    assert handoff.accept(good)
    assert handoff.problems({**good, "evidence": []}) == ["no_evidence"]
    assert "no_acceptance_test" in handoff.problems({**good, "acceptance": " "})


async def test_memory_keeps_short_unique_lessons(maker):
    async with maker() as s:
        await memory.remember(s, "lesson one")
        await memory.remember(s, "lesson one")
        await memory.remember(s, "x" * 999)
        await s.commit()
        got = await memory.recall(s)
    assert len(got) == 2 and all(len(g["lesson"]) <= memory.MAX_LEN for g in got)


@pytest.mark.parametrize("text,code", [
    ("Visit " + "karma" + "ai.online", "legacy_domain"),
    ("Get 20% off this week", "discount_or_free_offer"),
    ("تجربة مجانية لمدة أسبوع", "discount_or_free_offer"),
    ("خصم خاص لك", "discount_or_free_offer"),
    ("Trusted by 500 businesses", "invented_testimonial_or_count"),
    ("أكثر من 300 عميل", "invented_testimonial_or_count"),
    ("We will message you on WhatsApp", "unsolicited_whatsapp"),
])
def test_critic_blocks_owner_rule_breaks(text, code):
    assert code in critic.review("outreach", text)


def test_critic_passes_clean_copy_and_checks_post_links_and_palette():
    assert critic.review("outreach", "Hi, we built a demo bot from your site: https://alnarjisai.com/demo/bot/x") == []
    assert "non_alnarjis_link" in critic.review("post", "see https://other.example")
    assert "off_palette" in critic.review("proposal", "ok", html="<style>.b{background:#000}</style>")
    assert "off_palette" in critic.review("proposal", "ok", html="<style>.b{color:#ff7a00}</style>")
    assert critic.review("proposal", "ok", html="<style>.b{background:#155dfc;color:#111}</style>") == []


def test_proposal_page_is_on_palette():
    from src.services.narjis_os import proposal

    page = proposal.render_html(proposal.sample())
    assert palette.violations("proposal.html", page) == []
    assert "#155dfc" in page


def test_bot_selftest_asks_twenty_from_pages_and_standard_questions():
    from src.services.narjis_os.crawler import Page

    pages = [Page(url=f"https://a.example/{i}", title=f"Service {i}", headings=[f"Topic {i}a", f"Topic {i}b"]) for i in range(10)]
    qs = bot_selftest.questions(pages, "en")
    assert len(qs) == 20 and qs[-1] == "How do I book or order?"
    assert len(bot_selftest.questions([], "ar")) == 6


async def test_social_drafts_go_through_the_critic(maker):
    from src.services import social_agent

    class P:
        status, platform, text, hashtags = "approved", "facebook", "خصم 50% اليوم", []

    res = await social_agent.publish_approved(P())
    assert res["published"] is False and res["blocker_code"].startswith("critic_")

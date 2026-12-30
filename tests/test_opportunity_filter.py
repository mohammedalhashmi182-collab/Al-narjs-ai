"""Owner panel opportunities: real client requests only, once, never priced in Indian rupees."""
from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models import Decision
from src.models.orchestration import MarketOpportunity
from src.services.narjis_os import leads, opportunity_filter as of


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _opp(key, source, title, summary, url, state="qualified"):
    return MarketOpportunity(dedupe_key=key, source=source, title=title, summary=summary, url=url, state=state)


def test_reject_reason_drops_inr_jobs_news_and_keeps_real_requests():
    assert of.reject_reason(source="freelancer", title="Build a Shopify store",
                            budget={"currency": "INR", "minimum": 5000}) == "inr"
    assert of.reject_reason(source="freelancer", title="Website redesign - budget ₹20,000") == "inr"
    assert of.reject_reason(source="freelancer", title="Build a Shopify store",
                            budget={"currency": "USD", "minimum": 450}) is None
    # Owner decision 30 Dec 2026: a lead we found that posted its own budget is kept, even below our minimum.
    assert of.reject_reason(source="freelancer", title="Build a Shopify store",
                            budget={"currency": "USD", "minimum": 250}) is None
    assert of.reject_reason(source="hunter:remoteok", title="Senior Python developer") == "job"
    assert of.reject_reason(source="hunter:rss", title="AI startup raises $5M") == "news"
    assert of.reject_reason(source="hunter:mastodon", title="Show HN: my new side project") == "news"
    assert of.reject_reason(source="hunter:x", title="Our shop", url="https://alnarjisai.com/x") == "own_site"
    assert of.reject_reason(source="peopleperhour", title="Build a Shopify store",
                            url="https://www.peopleperhour.com/freelance-jobs/x-1",
                            budget={"currency": "USD", "minimum": 450}) is None
    assert of.reject_reason(source="hunter:rss", title="Need a chatbot",
                            url="https://khamsat.com/service/1") == "hsoub"


def test_hn_thread_name_does_not_hide_a_real_buyer_comment():
    buyer = "We are looking for a chatbot developer for WhatsApp customer support."
    assert of.reject_reason(source="hunter:hn", title="Ask HN", text=buyer) is None
    assert of.reject_reason(source="hunter:hn", title="Ask HN", text="Interesting discussion about compilers") == "news"


def test_clean_items_removes_duplicates_and_rupees():
    items = [
        {"title": "Build a CRM dashboard", "url": "https://x.example/1", "budget": {"currency": "USD"}},
        {"title": "build a crm dashboard -- 2", "url": "https://x.example/2", "budget": {"currency": "USD"}},
        {"title": "Logo design", "url": "https://x.example/3", "budget": {"currency": "INR"}},
        {"title": "Full time sales executive", "url": "https://x.example/4", "budget": {"currency": "SAR"}},
    ]
    kept, dropped = of.clean_items(items)
    assert [k["title"] for k in kept] == ["Build a CRM dashboard"]
    assert dropped == {"duplicate": 1, "inr": 1, "job": 1}


async def test_client_opportunities_are_clean_and_counted(maker):
    async with maker() as s:
        good = _opp("a", "hunter:freelancer", "Build an online store on Salla", "[88/100] Need a store built",
                    "https://www.freelancer.com/projects/a")
        dup = _opp("b", "hunter:freelancer", "Build an online store on Salla -- 2", "[80/100] Need a store built",
                   "https://www.freelancer.com/projects/b")
        inr = _opp("c", "hunter:freelancer", "Mobile app for delivery", "[75/100] app", "https://www.freelancer.com/projects/c")
        job = _opp("d", "hunter:remoteok", "Senior backend engineer", "[70/100] job", "https://remoteok.com/d")
        news = _opp("e", "hunter:rss", "Company announces new office", "[60/100] news", "https://news.example/e")
        hn = _opp("f", "hunter:hn", "Ask HN", "[77/100] We are looking for a chatbot developer for our clinic",
                  "https://news.ycombinator.com/item?id=1")
        s.add_all([good, dup, inr, job, news, hn])
        await s.flush()
        s.add_all([
            Decision(actor=leads.ACTOR, decision=f"lead:{good.id}", evidence={"budget": {"currency": "SAR", "minimum": 3000}}),
            Decision(actor=leads.ACTOR, decision=f"lead:{dup.id}", evidence={"budget": {"currency": "USD", "minimum": 500}}),
            Decision(actor=leads.ACTOR, decision=f"lead:{inr.id}", evidence={"budget": {"currency": "INR", "minimum": 20000}}),
        ])
        await s.commit()
        result = await of.client_opportunities(s)

    titles = [i["title"] for i in result["items"]]
    assert set(titles) == {"Build an online store on Salla", "Ask HN"} or set(titles) == {"Build an online store on Salla -- 2", "Ask HN"}
    assert len(titles) == 2
    assert all((i.get("budget") or {}).get("currency") != "INR" for i in result["items"])
    assert all(i["score"] is not None for i in result["items"])
    excluded = {e["key"]: e["count"] for e in result["counts"]["excluded"]}
    assert excluded.get("inr") == 1 and excluded.get("duplicate") == 1
    assert excluded.get("job") == 1 and excluded.get("news") == 1
    assert result["counts"]["valid"] == 2 and result["counts"]["scanned"] == 6


def test_freelancer_job_posts_are_left_out_but_project_requests_stay():
    usd = {"currency": "USD"}
    jobs = [
        ("Java Developer", "Hiring: Java Backend Developer | 100% Remote | Worldwide Applicants Welcome"),
        ("Comercial autónomo a comisión (20 % recurrente) - servicios digitales", "Buscamos comercial"),
        ("International BPO Sales Partner Needed", "Independent B2B Sales Partner (Commission-Based)"),
        ("Business Operations Assistant", "We are looking for a reliable, organized assistant"),
    ]
    for title, text in jobs:
        assert of.reject_reason(source="hunter:freelancer", title=title, text=text, budget=usd) == "job", title
    projects = [
        ("Build Multi-Agent B2B Outreach System", "Experienced AI Developer Required"),
        ("Sales-Focused Shopify Dropshipping Manager", "Looking for a dropshipping specialist to build my store"),
        ("Business Website Design Needed", "I need a professional business website"),
    ]
    for title, text in projects:
        assert of.reject_reason(source="hunter:freelancer", title=title, text=text, budget=usd) is None, title

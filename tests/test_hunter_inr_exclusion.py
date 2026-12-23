"""Owner, 22 Dec 2026: opportunities priced in Indian Rupees are never queued or pitched."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.session import Base
from src.models.orchestration import MarketOpportunity
from src.services.narjis_os import freelancer_bid as bids
from src.services.narjis_os import hunter, leads


@pytest.fixture
async def factory():
    db = create_async_engine("sqlite+aiosqlite://")
    async with db.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(db, expire_on_commit=False)
    await db.dispose()


@pytest.mark.parametrize(
    "text",
    [
        "Budget ₹5,000 for a WhatsApp chatbot",
        "Budget 8000 INR, need a chatbot",
        "Rs. 3000 for website chatbot",
        "Rs 2500 fixed price chatbot",
        "We will pay in rupees, need a chatbot",
        "Payment in rupee",
        "الميزانية 3000 بالروبية لعمل بوت واتساب",
        "الميزانيه ٥٠٠٠ روبيه",
    ],
)
def test_rupee_text_is_detected(text):
    assert hunter.priced_in_inr(text)


@pytest.mark.parametrize(
    "text",
    [
        "Budget 500 SAR for a WhatsApp chatbot",
        "Budget $300 USD",
        "Budget 200 EUR",
        "Budget AED 1,500",
        "Mrs. Smith needs a chatbot",
        "Hours 10 per week",
        "Looking for a chatbot in Riyadh",
        "",
    ],
)
def test_other_currencies_pass(text):
    assert not hunter.priced_in_inr(text)


def test_budget_currency_code():
    assert hunter.priced_in_inr({"currency": "INR", "maximum": 5000})
    for code in ("SAR", "USD", "EUR", "GBP", "AED", "CAD", "AUD"):
        assert not hunter.priced_in_inr({"currency": code, "maximum": 500})


def test_freelancer_finding_keeps_currency():
    project = dict(
        id=42,
        status="active",
        frontend_project_status="open",
        type="fixed",
        title="WhatsApp chatbot",
        description="Need a bot",
        currency={"code": "INR"},
        budget={"minimum": 1500, "maximum": 12500},
        time_submitted=1,
    )
    f = hunter._freelancer_finding(project)
    assert f.budget["currency"] == "INR" and hunter.priced_in_inr(f.budget, f.title, f.text)


async def test_store_and_ingest_never_queue_inr(factory):
    async with factory() as s:
        findings = [
            hunter.Finding(
                "freelancer",
                "1",
                "WhatsApp chatbot for clinic",
                "We are looking for someone to build a WhatsApp chatbot. Budget 600 USD.",
                "https://www.freelancer.com/projects/1",
                budget={"currency": "USD"},
            ),
            hunter.Finding(
                "freelancer",
                "2",
                "WhatsApp chatbot for clinic",
                "We are looking for someone to build a WhatsApp chatbot.",
                "https://www.freelancer.com/projects/2",
                budget={"currency": "INR"},
            ),
            hunter.Finding(
                "reddit",
                "3",
                "Need chatbot",
                "Looking for someone to build a WhatsApp chatbot, budget ₹20,000",
                "https://reddit.com/3",
            ),
        ]
        report = {"sources": {}, "new": 0, "qualified": [], "skipped_duplicates": 0}
        await hunter.store(s, "freelancer", findings, report)
        await s.commit()
        rows = (await s.scalars(select(MarketOpportunity))).all()
        assert [r.url for r in rows] == ["https://www.freelancer.com/projects/1"]
        assert report["skipped_inr"] == 2
        cards = await leads.all_cards(s)
        assert all((c.evidence.get("budget") or {}).get("currency") != "INR" for c in cards)

    async with factory() as s:
        rep = await hunter.ingest(
            s,
            [
                {
                    "id": "a",
                    "url": "https://x.com/a/status/1",
                    "text": "مطلوب مطور شاطر يسوّي بوت واتساب لعيادة، الميزانية بالروبية الهندية",
                },
                {
                    "id": "b",
                    "url": "https://x.com/b/status/2",
                    "text": "مطلوب مطور شاطر يسوّي بوت واتساب لعيادة في الرياض، الميزانية 2000 ريال",
                },
            ],
            source="x",
        )
        await s.commit()
        urls = [r.url for r in (await s.scalars(select(MarketOpportunity))).all()]
        assert "https://x.com/a/status/1" not in urls
        assert rep.get("skipped_inr") == 1


def test_bid_assessment_rejects_inr_projects():
    base = dict(
        title="WhatsApp chatbot for my store",
        description="Need a WhatsApp chatbot",
        language="en",
        status="active",
        frontend_project_status="open",
        type="fixed",
        currency={"code": "USD", "exchange_rate": 1},
        budget={"minimum": 30, "maximum": 250},
    )
    assert "currency_inr" not in bids.assess(base)["reasons"]
    inr = bids.assess({**base, "currency": {"code": "INR", "exchange_rate": 0.012}})
    assert not inr["ok"] and "currency_inr" in inr["reasons"]
    text = bids.assess({**base, "description": "Need a WhatsApp chatbot, budget Rs. 4000"})
    assert not text["ok"] and "currency_inr" in text["reasons"]

"""The seven Narjis OS skills prepare and score. They do not send."""
from __future__ import annotations

import inspect

import pytest
from sqlalchemy import select
from src.models import Decision
from src.services import catalog
from src.services.narjis_os import audit, command, skills
from src.services.narjis_os.crawler import Page


def test_there_are_seven_skills_and_none_send():
    src = inspect.getsource(skills)
    assert skills.SKILLS == (
        "analyse_site", "build_knowledge", "write_offer", "check_demo",
        "pick_package", "write_followup", "critic_review",
    )
    for name in skills.SKILLS:
        assert callable(getattr(skills, name))
    assert "send_email" not in src and "email_service" not in src
    assert "wa.me" not in src


def test_every_owner_route_has_a_quick_command():
    seen = {command.route(item["text"])[0] for item in command.QUICK}
    assert seen == set(command.INTENT_AR)
    for item in command.QUICK:
        assert command.route(item["text"])[0] == item["intent"]


async def test_analyse_site_maps_a_private_address_and_audits(maker, monkeypatch):
    from src.services import client_brand

    async def boom(url, **kwargs):
        raise client_brand.BrandFetchError("private_address")

    monkeypatch.setattr("src.services.narjis_os.crawler.crawl", boom)
    async with maker() as session:
        result = await skills.analyse_site(session, url="http://10.0.0.1/", run_id="r1")
        rows = (await session.execute(select(Decision))).scalars().all()
    assert result["ok"] is False and result["sent"] is False and "عنوان داخلي" in result["error_ar"]
    assert rows and rows[0].actor == "narjis-os:analyst" and rows[0].status == "failed"


async def test_analyse_site_profiles_real_pages(maker, monkeypatch):
    pages = [Page(url="https://rose.example.sa/", title="Rose Cafe",
                  text="Rose Cafe in Riyadh serves coffee and answers guest questions on the public menu.\n" * 3,
                  headings=["Menu"])]

    async def fake(url, **kwargs):
        return pages

    monkeypatch.setattr("src.services.narjis_os.crawler.crawl", fake)
    async with maker() as session:
        result = await skills.analyse_site(session, url="https://rose.example.sa/", company_name="Rose Cafe")
        trail = await audit.recent(session)
    assert result["ok"] and result["profile"]["company_name"] == "Rose Cafe"
    assert result["profile"]["language"] in ("ar", "en")
    assert trail[0]["role"] == "analyst"


async def test_build_knowledge_and_demo_check_are_audited(maker, monkeypatch):
    async def fake_build(session, **kwargs):
        return {"slug": "rose-cafe", "path": "/demo/bot/rose-cafe", "docs": 2, "chunks": 4, "project_id": "p1"}

    async def fake_test(session, project_id, pages, lang="ar"):
        return {"asked": 20, "answered": 6, "passed": True, "pass_at": 6, "misses": []}

    monkeypatch.setattr("src.services.narjis_os.bot_factory.build", fake_build)
    monkeypatch.setattr("src.services.narjis_os.bot_selftest.run", fake_test)
    page = Page(url="https://rose.example.sa/", title="Menu", text="Coffee and cake")
    async with maker() as session:
        built = await skills.build_knowledge(
            session, company_name="Rose Cafe", source_url="https://rose.example.sa", pages=[page], lang="en")
        checked = await skills.check_demo(session, "p1", [page], "en")
        roles = {row.actor for row in (await session.execute(select(Decision))).scalars()}
    assert built["demo"]["path"] == "/demo/bot/rose-cafe" and built["sent"] is False
    assert checked["passed"] is True and checked["sent"] is False
    assert "narjis-os:bot_engineer" in roles


async def test_pick_package_is_catalog_only_and_money_goes_to_the_gate(maker):
    async with maker() as session:
        picked = await skills.pick_package(session, plan="bidaya", monthly_inquiries=10)
        money = await skills.pick_package(session, text="كم السعر مع خصم؟", plan="bidaya")
    key = picked["plan"]
    assert picked["route"] == "catalog" and picked["offer"]["plan_key"] == key
    assert key in catalog.PACKAGES
    assert picked["offer"]["monthly_halalas"] == catalog.plan_amount(key, "monthly", 0)
    assert picked["offer"]["discount_percent"] == 0
    assert money["route"] == "money_gate" and money["offer"] is None and money["sent"] is False
    assert money["asks"] and "سعر" in money["asks"][0]["detail"] or money["asks"][0]["kind"] in (
        "custom_price", "discount")


async def test_write_offer_holds_without_a_demo(maker, monkeypatch):
    async def fake_reflect(profile, **kwargs):
        return {"offer": {"plan_name": "البداية", "plan_key": "bidaya"}, "lang": profile.get("language", "ar"),
                "quality": {"score": 96, "passed": True, "rounds": [], "issues": []}, "token": "tok",
                "demo_url": kwargs.get("demo_url")}

    monkeypatch.setattr("src.services.narjis_os.proposal.reflect", fake_reflect)
    async with maker() as session:
        held = await skills.write_offer(
            session, {"language": "ar", "company_name": "روز"}, demo_url=None, roi_inputs=None,
            discount_percent=0, provider=None, on_round=None)
        ready = await skills.write_offer(
            session, {"language": "en", "company_name": "Rose"}, demo_url="/demo/bot/rose-cafe",
            roi_inputs=None, discount_percent=0, provider=None, on_round=None)
    assert held["held_without_demo"] is True and held["lang"] == "ar"
    assert ready["held_without_demo"] is False and ready["demo_url"] == "/demo/bot/rose-cafe"


async def test_followup_needs_the_customers_demo_and_never_sends(maker):
    async with maker() as session:
        missing = await skills.write_followup(session, lang="ar", demo_path=None)
        generic = await skills.write_followup(session, lang="ar", demo_path="/demo/bot/alnarjis")
        draft = await skills.write_followup(
            session, lang="en", company="Rose Cafe", demo_path="/demo/bot/rose-cafe",
            proposal_url="https://alnarjisai.com/proposal/abc")
    assert missing["held"] and missing["message"] is None and missing["sent"] is False
    assert generic["hold"] == "no_demo" and generic["sent"] is False
    assert draft["sent"] is False
    assert draft["message"] and "/demo/bot/rose-cafe" in draft["message"]["body"]
    assert "alnarjisai.com" in draft["message"]["body"]


async def test_critic_holds_below_90_and_passes_a_clean_draft(maker, monkeypatch):
    async with maker() as session:
        bad = await skills.critic_review(
            session, kind="outreach",
            text="نضمن لك خصم 50% وعملاؤنا يقولون أننا الأفضل في العالم.")
        good = await skills.critic_review(
            session, kind="post",
            text="النرجس للذكاء الاصطناعي تبني وكلاء ردود. التفاصيل على https://alnarjisai.com")
    assert bad["passed"] is False and bad["score"] < 90 and bad["action"] in ("revise", "hold")
    assert good["passed"] is True and good["score"] >= 90 and good["action"] == "ready"

    def low(_document):
        return {"score": 89, "passed": False, "blocking": ["no_demo"], "issues": [{"code": "no_demo"}]}

    monkeypatch.setattr("src.services.narjis_os.proposal.critique", low)
    async with maker() as session:
        reviewed = await skills.critic_review(session, kind="proposal", proposal={"token": "x"})
    assert reviewed["passed"] is False and reviewed["score"] == 89 and reviewed["action"] in ("revise", "hold")


async def test_cycle_hook_prepares_followups_without_sending(maker):
    from src.services.narjis_os import leads

    async with maker() as session:
        card = Decision(decision="lead", actor=leads.ACTOR, status="done",
                        evidence={"outreach": "ready", "opp": "1", "demo": {"slug": "rose-cafe"},
                                  "message": {"lang": "ar"}})
        session.add(card)
        await session.flush()
        report = await skills.on_cycle(session)
        await session.refresh(card)
    assert report["sent"] == 0
    assert card.evidence["followup_preview"]["sent"] is False
    assert "held" in card.evidence["followup_preview"]


@pytest.fixture
async def maker():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool
    from src.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()

"""CRM autopilot: free public enrichment, then one gated email per lead under the shared cap."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.models import AcquisitionLead
from src.models.automation import ReplyDraft
from src.services import crm_autopilot as crm
from src.services import email_service
from src.services import outreach_quality as oq


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def mails(monkeypatch):
    calls: list[dict] = []

    async def _mail(to, subject, body, *a, **kw):
        calls.append({"to": to, "subject": subject, "body": body})
        return True

    monkeypatch.setattr(email_service, "send_email", _mail)
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    return calls


async def _lead(maker, name, **kw) -> str:
    async with maker() as s:
        lead = AcquisitionLead(company_name=name, phone=kw.get("phone"), email=kw.get("email"), segment="restaurant_food",
                               lead_status=kw.get("lead_status", "NEW"), priority="HIGH", priority_score=kw.get("score", 50),
                               suggested_package="numuw")
        s.add(lead)
        await s.commit()
        return str(lead.id)


def test_names_match_is_strict():
    assert crm.names_match("مطعم الأصالة", ["مطعم الأصالة"])
    assert crm.names_match("مطعم الأصالة", ["Al Asala", "مطعم الأصالة للمأكولات"])
    assert not crm.names_match("مطعم الأصالة", ["مطعم الواحة"])
    assert not crm.names_match("", ["مطعم الواحة"])
    assert not crm.names_match("شركة", ["شركة الأمل"])  # only a generic word: never matches


def test_pick_osm_takes_email_and_site_only_for_the_same_business():
    results = [
        {"name": "مطعم الواحة", "namedetails": {"name": "مطعم الواحة"}, "extratags": {"email": "x@wrong.com"}},
        {"name": "مطعم الأصالة", "namedetails": {"name": "مطعم الأصالة"},
         "extratags": {"contact:email": "Info@Asala.sa;b@asala.sa", "website": "asala.sa"}},
    ]
    hit = crm.pick_osm(results, "مطعم الأصالة")
    assert hit["email"] == "info@asala.sa" and hit["website"] == "https://asala.sa"
    assert crm.pick_osm(results, "مقهى النخيل") == {"email": "", "website": "", "matched": ""}
    assert crm.pick_osm([{"name": "مطعم الأصالة", "extratags": None}], "مطعم الأصالة")["email"] == ""


def test_social_and_directory_links_are_not_a_business_site():
    assert crm.clean_site("https://www.facebook.com/asala") == ""
    assert crm.clean_site("instagram.com/asala") == ""
    assert crm.clean_site("asala.sa") == "https://asala.sa"


def test_compose_email_adds_opt_out_before_signature():
    body = crm.compose_email("السلام عليكم.\nنص الرسالة.\n— فريق النرجس للذكاء الاصطناعي، الرياض")
    lines = body.split("\n")
    assert crm.OPT_OUT_AR in body and lines[-1] == "— alnarjisai.com"
    assert body.index(crm.OPT_OUT_AR) < body.index("— فريق النرجس")


def test_bid_profile_allows_platform_names_and_titles_but_not_broken_text():
    ok = ("السلام عليكم،\n\nقرأت طلبكم «Shopify store setup». أنا محمد من النرجس للذكاء الاصطناعي في الرياض.\n\n"
          "عرضي: بناء المتاجر (Shopify / سلة / زد) بمبلغ 1,500 SAR، والتسليم خلال 10 أيام.\n\n"
          "ما أسلّمه:\n• تجهيز متجر كامل\n• الحسابات تبقى باسمكم\n\nأرسلوا التفاصيل ونبدأ فور الاتفاق داخل المنصة.")
    assert oq.rule_issues(ok, profile="bid") == []
    assert "mixed_english" in oq.rule_issues(ok)  # the cold-outreach profile stays strict
    bad = ok.replace("ونبدأ فور", "ونبدأ ونبدأ فور")
    assert oq.rule_issues(bad, profile="bid")


async def test_enrich_stores_a_public_email_and_skips_recent_checks(maker):
    hit = await _lead(maker, "مطعم الأصالة", phone="+966553078789", score=90)
    miss = await _lead(maker, "مقهى النخيل", score=10)

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        if "الأصالة" in q:
            return httpx.Response(200, json=[{"name": "مطعم الأصالة", "namedetails": {"name": "مطعم الأصالة"},
                                              "extratags": {"email": "info@asala.sa"}}])
        return httpx.Response(200, json=[])

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    out = await crm.enrich_batch(maker, limit=5, osm_client=client, pace=False)
    assert out["enrich_checked"] == 2 and out["enrich_email"] == 1
    async with maker() as s:
        a = await s.get(AcquisitionLead, __import__("uuid").UUID(hit))
        b = await s.get(AcquisitionLead, __import__("uuid").UUID(miss))
        assert a.email == "info@asala.sa" and a.raw_data["enrichment"]["email_source"] == "osm"
        assert not b.email and b.raw_data["enrichment"]["checked_at"]
    again = await crm.enrich_batch(maker, limit=5, osm_client=client, pace=False)
    assert again["enrich_checked"] == 0  # the empty one is not retried for 30 days
    await client.aclose()


async def test_send_ready_sends_once_through_the_gate_and_respects_the_limit(maker, mails):
    await _lead(maker, "مطعم الأصالة", email="info@asala.sa", score=90)
    await _lead(maker, "مقهى النخيل", email="hello@nakheel.sa", score=80)
    await _lead(maker, "متجر الورد", phone="+966553078789", score=70)  # no email: never WhatsApp
    out = await crm.send_ready(maker, None, limit=1)
    assert out["crm_sent"] == 1 and len(mails) == 1
    assert mails[0]["to"] == "info@asala.sa" and mails[0]["subject"] == "مطعم الأصالة | تبسيط اختيار الوجبات وطلبات الحجز"
    assert crm.OPT_OUT_AR in mails[0]["body"] and "مطعم الأصالة" in mails[0]["body"]
    out2 = await crm.send_ready(maker, None, limit=5)
    assert out2["crm_sent"] == 1 and mails[1]["to"] == "hello@nakheel.sa"
    out3 = await crm.send_ready(maker, None, limit=5)
    assert out3["crm_sent"] == 0 and len(mails) == 2
    async with maker() as s:
        drafts = (await s.execute(select(ReplyDraft))).scalars().all()
        assert {d.status for d in drafts} == {"sent"} and all((d.meta or {}).get("auto") for d in drafts)
        assert await crm.sent_today(s) == 2


async def test_send_ready_holds_broken_text_and_stops_when_autosend_is_off(maker, mails, monkeypatch):
    from src.services import lead_outreach

    await _lead(maker, "مطعم الأصالة", email="a@x.sa")
    monkeypatch.setattr(lead_outreach, "generate_message", lambda *a, **k: {"message": "السلام عليكم شركة س ص هاذا عرض مستمر مستمر لكم يا اخوان؟"})
    out = await crm.send_ready(maker, None)
    assert out["crm_sent"] == 0 and out["crm_held"] == 1 and not mails
    async with maker() as s:
        lead = (await s.execute(select(AcquisitionLead))).scalars().one()
        assert lead.raw_data["autosend"]["hold"] == "quality"
    monkeypatch.undo()
    monkeypatch.setenv("NARJIS_AUTOSEND", "0")
    monkeypatch.setattr(email_service, "is_configured", lambda: True)
    await _lead(maker, "مقهى النخيل", email="info@asala.sa")
    assert (await crm.send_ready(maker, None))["crm_hold_reason"] == "autosend_off" and not mails


async def test_opportunity_dedupe_returns_the_row_without_a_lazy_load(maker):
    """The hourly ceo_loop failed with MissingGreenlet here: updated_at is expired by the commit."""
    from src.services.opportunity_engine import OpportunityEngine

    engine = OpportunityEngine(maker)
    first = await engine.create(title="فرصة اختبار", owner_agent="ceo", area="sales", evidence={"a": 1}, confidence=0.4)
    second = await engine.create(title="فرصة اختبار", owner_agent="ceo", area="sales", evidence={"b": 2}, confidence=0.9)
    assert second["deduplicated"] is True and second["id"] == first["id"] and second["confidence"] == 0.9


async def test_model_veto_on_our_template_falls_back_to_the_name_free_text(maker, mails, monkeypatch):
    calls = []

    async def fake_proofread(provider, text, **kw):
        calls.append(text)
        return "rejected", text, ["llm_flagged"]

    monkeypatch.setattr(oq, "proofread", fake_proofread)
    await _lead(maker, "مطعم الأصالة", email="info@asala.sa")
    out = await crm.send_ready(maker, object())
    assert out["crm_sent"] == 1 and len(calls) == 2
    assert "الأصالة" not in mails[0]["body"] and crm.OPT_OUT_AR in mails[0]["body"]




@pytest.mark.real_demo
async def test_no_working_personalized_demo_holds_the_email(maker, mails, monkeypatch):
    from src.services import lead_demo

    async def none_demo(session_factory, lead, **kw):
        return None

    monkeypatch.setattr(lead_demo, "ensure_demo", none_demo)
    await _lead(maker, "مطعم الأصالة", email="info@asala.sa", score=90)
    out = await crm.send_ready(maker, None, limit=5)
    assert out["crm_sent"] == 0 and not mails and out["crm_issue_codes"].get("no_demo") == 1


async def test_sent_email_carries_the_personalized_demo_link(maker, mails):
    await _lead(maker, "مطعم الأصالة", email="info@asala.sa", score=90)
    await crm.send_ready(maker, None, limit=5)
    assert "https://alnarjisai.com/demo/bot/test-client" in mails[0]["body"]


async def test_lookup_reaches_the_801st_lead_without_rescanning_or_leaking_personal_data(maker, monkeypatch):
    from src.models.funnel import FunnelCallback

    now = datetime.now(UTC)
    recent = {"enrichment": {"checked_at": now.isoformat()}}
    async with maker() as s:
        s.add_all(AcquisitionLead(company_name="مطعم الأصيل", priority_score=98, raw_data=recent)
                  for _ in range(800))
        for fields in ({"historical_customer": True}, {"last_contacted_at": now}, {"last_reply_at": now},
                       {"lead_status": "FOLLOW_UP"}, {"outreach_status": "DO_NOT_CONTACT"}, {"opt_out": True}):
            s.add(AcquisitionLead(company_name="مطعم مستبعد", priority_score=96, **fields))
        s.add(AcquisitionLead(company_name="محمد المنصور", priority_score=95))
        callback = AcquisitionLead(company_name="مطعم التجربة", phone="0550000000", priority_score=94)
        s.add(callback)
        await s.flush()
        s.add(FunnelCallback(lead_id=callback.id, source="website", next_step="demo", owner_agent="test",
                             work_kind="demo", sla_due_at=now))
        await s.commit()
    await _lead(maker, "مطعم الأصالة", score=10)
    await _lead(maker, "مقهى النخيل", score=5)
    queries = []

    async def directory(client, name, city):
        queries.append(name)
        return [{"name": name, "extratags": {"email": "info@asala.sa"}}]

    monkeypatch.setattr(crm, "_osm_search", directory)
    result = await crm.enrich_batch(maker, limit=1, pace=False)
    assert queries == ["مطعم الأصالة"]
    assert result == {"enrich_checked": 1, "enrich_email": 1, "enrich_form": 0, "enrich_pending": 1}


async def test_first_email_once_even_in_auto_mode_and_never_to_other_queues(maker, mails):
    from src.models.automation import ChannelSetting
    from src.services import suppression
    from src.services.narjis_os import funnel, leads

    async with maker() as s:
        s.add(ChannelSetting(channel="email", mode="auto"))
        s.add(ReplyDraft(channel="email", recipient="HOLD@shop.sa", kind="outreach", draft_text="x", status="pending"))
        await funnel.record_sent(s, email="past@shop.sa", company="shop", sector="estore", variant="formal")
        card = await leads.create(s, uuid4(), email="prior@shop.sa")
        leads.update(card, outreach="sent")
        await suppression.store_fingerprints(s, [("email", suppression.fingerprint("stop@shop.sa"))])
        await s.commit()
    for email in ("hold@shop.sa", "past@shop.sa", "prior@shop.sa", "stop@shop.sa",
                  "info@shop.sa", "INFO@shop.sa", "a" * 60 + "@shop.sa"):
        await _lead(maker, "مطعم الأصالة", email=email)
    assert (await crm.send_ready(maker))["crm_sent"] == 1
    assert (await crm.send_ready(maker))["crm_sent"] == 0
    assert [m["to"] for m in mails] == ["info@shop.sa"]


@pytest.mark.parametrize("mode", ["off", "review"])
async def test_explicit_email_mode_takes_priority(maker, mails, mode):
    from src.models.automation import ChannelSetting

    async with maker() as s:
        s.add(ChannelSetting(channel="email", mode=mode))
        await s.commit()
    await _lead(maker, "مطعم الأصالة", email="info@shop.sa")
    assert (await crm.send_ready(maker))["crm_hold_reason"] == "email_not_auto"
    assert not mails


async def test_final_quality_check_blocks_malformed_outreach(maker, mails, monkeypatch):
    original = crm.compose_email
    monkeypatch.setattr(crm, "compose_email", lambda text: original(text) + "\nunfinished text")
    await _lead(maker, "مطعم الأصالة", email="info@shop.sa")
    result = await crm.send_ready(maker)
    assert result["crm_issue_codes"] == {"final_quality": 1}
    assert not mails


async def test_sent_count_only_includes_company_email_already_sent_today(maker):
    now = datetime(2026, 12, 14, 9, tzinfo=UTC)
    async with maker() as s:
        for channel, project, at in (("email", None, now), ("email", None, now + timedelta(minutes=1)),
                                     ("email", uuid4(), now), ("whatsapp", None, now)):
            s.add(ReplyDraft(channel=channel, recipient="info@shop.sa", kind="outreach", draft_text="x",
                             project_id=project, status="sent", decided_at=at, meta={"auto": True}))
        await s.commit()
        assert await crm.sent_today(s, now) == 1

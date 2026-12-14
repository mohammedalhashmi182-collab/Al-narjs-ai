"""Sales push of 6 Dec 2026: approved offer, 5-email sequence, variants, objections, unsubscribe, funnel."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.services import catalog
from src.services.narjis_os import critic, funnel, offers, outreach, palette, sequence, team

EMAIL = "info@example-clinic.sa"


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(cookies=None):
    from src.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=cookies or {})


# ------------------------------------------------------------------ offer
def test_offer_table_is_the_catalogue_with_double_before_price():
    rows = {p["name_en"]: p for p in offers.plans()}
    assert [rows[n]["sale_monthly_sar"] for n in ("Starter", "Growth", "Business")] == [399, 790, 1490]
    for key, name in (("bidaya", "Starter"), ("numuw", "Growth"), ("sharikat", "Business")):
        p = rows[name]
        assert p["sale_monthly_sar"] == int(catalog.PACKAGES[key]["amount"]) // 100  # sale price = real price
        assert p["before_monthly_sar"] == 2 * p["sale_monthly_sar"] and p["off_percent"] == 50
        assert p["setup_fee_sar"] == int(catalog.PACKAGES[key]["setup_fee"]) // 100
    assert offers.TRIAL_HOURS == 24 and offers.OFFER_NAME_AR == "عرض الجمعة البيضاء الممدد"
    assert offers.table()["marketplace_floors_sar"] == {"store": 1500, "content": 350, "ads": 600}


def test_critic_allows_only_the_approved_offer_wording():
    ok = "خصم 50% وتجربة مجانية لمدة 24 ساعة"
    assert "discount_or_free_offer" in critic.review("outreach", ok)
    assert "discount_or_free_offer" not in critic.review("outreach", ok, approved_offer=True)
    for other in ("خصم 15% للإغلاق", "شهر مجاناً", "free trial 30 days", "خصم 50% + خصم إضافي"):
        assert "discount_or_free_offer" in critic.review("outreach", other, approved_offer=True), other


# ------------------------------------------------------------------ sequence + variants
@pytest.mark.parametrize("variant", sequence.VARIANTS)
@pytest.mark.parametrize("step", range(1, 6))
def test_every_message_passes_the_critic_with_unsubscribe(variant, step):
    msg = sequence.compose(variant=variant, step=step, company="مجمع الأفق الطبي", sector="clinic", email=EMAIL)
    verdict = outreach.check(msg)
    assert verdict["passed"], verdict
    assert ("karma" + "ai") not in msg["body"].lower() and "linkedin" not in msg["body"].lower()
    assert "/unsubscribe/" in msg["body"] and "إيقاف" in msg["body"] and "alnarjisai.com" in msg["body"]
    assert palette.clean(msg["body"])
    if step == 1:  # first email carries the full offer
        for p in offers.plans():
            assert f"{p['before_monthly_sar']:,}" in msg["body"] and f"{p['sale_monthly_sar']:,}" in msg["body"]
        assert "24 ساعة" in msg["body"] and offers.OFFER_NAME_AR in msg["body"]


def test_another_discount_in_a_sequence_email_is_blocked():
    msg = sequence.compose(variant="formal", step=2, company="شركة", sector="estore", email=EMAIL)
    msg["body"] += "\nولكم خصم إضافي 20%"
    assert not outreach.check(msg)["passed"]


def test_variants_rotate_evenly():
    picks = [sequence.pick_variant(i) for i in range(9)]
    assert picks == ["formal", "dialect", "value"] * 3


def test_schedule_days_1_3_5_8_12_never_friday_and_stops_on_events():
    assert sequence.SEQUENCE_DAYS == (1, 3, 5, 8, 12)
    first = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)  # Sunday 09:00 Riyadh
    ev = {"status": "active", "step": 1, "first_sent_at": first.isoformat()}
    assert sequence.next_step_due(ev, first + timedelta(days=1)) is None
    assert sequence.next_step_due(ev, first + timedelta(days=2, hours=1)) == 2     # day 3 (Tuesday)
    ev["step"] = 4
    assert sequence.next_step_due(ev, first + timedelta(days=10)) is None           # day 12 is the 17th
    assert sequence.next_step_due(ev, first + timedelta(days=11, hours=1)) == 5
    ev["step"] = 5
    assert sequence.next_step_due(ev, first + timedelta(days=30)) is None           # finished
    for stop in sequence.STOP_STATES:
        assert sequence.next_step_due({**ev, "step": 1, "status": stop}, first + timedelta(days=30)) is None
    friday = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    assert sequence.next_step_due({"status": "active", "step": 1, "first_sent_at": (friday - timedelta(days=3)).isoformat()}, friday) is None


def test_objection_replies_have_no_extra_discount():
    assert set(sequence.OBJECTIONS) == {"expensive", "trust", "time", "want_more"}
    for text, key in (("غالي علينا", "expensive"), ("ما أثق فيكم", "trust"), ("ما عندي وقت", "time"), ("ابي اشوف اكثر", "want_more")):
        assert sequence.objection_for(text) == key
    for o in sequence.OBJECTIONS.values():
        assert ("karma" + "ai") not in o["reply_ar"] and "%" not in o["reply_ar"]
        assert not critic.review("outreach", o["reply_ar"])
    growth = catalog.PACKAGES["numuw"]
    conversations = growth["limits"]["conversations"]
    per_conversation = round(growth["amount"] / conversations)
    reply = sequence.OBJECTIONS["expensive"]["reply_ar"]
    assert f"{conversations:,} محادثة" in reply
    assert f"{catalog.tier_price_sar('numuw'):,} ر.س شهرياً" in reply
    assert f"{per_conversation} هللة للمحادثة" in reply


def test_unsubscribe_token_roundtrip_and_malformed():
    t = sequence.unsub_token(" Info@Example-Clinic.sa ")
    assert sequence.read_unsub_token(t) == EMAIL
    assert sequence.read_unsub_token("junk") is None and sequence.read_unsub_token("") is None
    assert sequence.read_unsub_token(sequence.unsub_token("not-an-email")) is None


def test_new_role_cards_have_sourced_playbooks_and_valid_handoffs():
    keys = [r["key"] for r in team.team()]
    for k in ("sequencer", "prospector", "competitor_analyst", "seo_writer", "closer", "dashboard"):
        r = next(r for r in team.team() if r["key"] == k)
        assert r["playbook"] and all(h in keys for h in r["hands_to"]) and r["team"] in {t["key"] for t in team.TEAMS}
    assert all(t["members"] for t in team.teams())


# ------------------------------------------------------------------ funnel (real data only)
async def test_funnel_is_all_zeros_without_data(maker):
    async with maker() as s:
        f = await funnel.funnel(s)
    assert (f["sent_today"], f["sent_total"], f["replies"], f["meetings"], f["signed_deals"], f["signed_sar"]) == (0, 0, 0, 0, 0, 0)
    assert f["target_sar"] == 50000 and f["remaining_sar"] == 50000 and all(v["reply_rate_pct"] is None for v in f["by_variant"])


async def test_funnel_counts_events_and_ab_rates(maker):
    now = datetime.now(UTC)
    async with maker() as s:
        for i, (v, e) in enumerate((("formal", "a@a.sa"), ("dialect", "b@b.sa"), ("value", "c@c.sa"), ("formal", "d@d.sa"))):
            await funnel.record_sent(s, email=e, company=f"شركة {i}", sector="clinic", variant=v, at=now)
        await funnel.record_event(s, "a@a.sa", "reply")
        await funnel.record_event(s, "b@b.sa", "meeting")
        await funnel.record_event(s, "c@c.sa", "signed", amount_sar=14900)
        await s.commit()
        f = await funnel.funnel(s)
    assert (f["sent_today"], f["sent_total"], f["replies"], f["meetings"], f["signed_deals"]) == (4, 4, 3, 1, 1)
    assert f["signed_sar"] == 14900 and f["remaining_sar"] == 50000 - 14900
    by = {v["variant"]: v for v in f["by_variant"]}
    assert by["formal"]["reply_rate_pct"] == 50.0 and by["dialect"]["reply_rate_pct"] == 100.0 and by["value"]["companies"] == 1


async def test_followups_send_when_due_and_stop_on_reply_and_unsubscribe(maker, monkeypatch):
    monkeypatch.setattr(outreach, "enabled", lambda: True)
    first = datetime.now(UTC) - timedelta(days=3)
    while (first + timedelta(days=2)).astimezone(sequence.RIYADH).weekday() == 4 or datetime.now(UTC).astimezone(sequence.RIYADH).weekday() == 4:
        first -= timedelta(days=1)
        if first < datetime.now(UTC) - timedelta(days=8):
            pytest.skip("only Fridays in range")
    async with maker() as s:
        for e in ("go@a.sa", "replied@b.sa", "unsub@c.sa"):
            await funnel.record_sent(s, email=e, company="شركة", sector="realestate", variant="formal", at=first)
        await funnel.record_event(s, "replied@b.sa", "reply")
        await funnel.record_event(s, "unsub@c.sa", "unsubscribe")
        await s.commit()
    sent = []

    async def sender(to, msg):
        sent.append((to, msg["step"], msg["variant"]))
        return True

    async def never_replied(email, since):
        return False

    if datetime.now(UTC).astimezone(sequence.RIYADH).weekday() == 4:
        pytest.skip("no sending on Friday")
    rep = await funnel.run_followups(maker, sender=sender, reply_checker=never_replied)
    assert sent == [("go@a.sa", 2, "formal")] and rep["sent"] == 1
    again = await funnel.run_followups(maker, sender=sender, reply_checker=never_replied)
    assert again["sent"] == 0 and len(sent) == 1  # step 3 is not due yet


async def test_followup_is_held_when_replies_cannot_be_checked(maker, monkeypatch):
    monkeypatch.setattr(outreach, "enabled", lambda: True)
    monkeypatch.delenv("NARJIS_FOLLOWUP_BLIND", raising=False)
    now = datetime.now(UTC)
    if now.astimezone(sequence.RIYADH).weekday() == 4:
        pytest.skip("no sending on Friday")
    async with maker() as s:
        await funnel.record_sent(s, email="x@x.sa", company="شركة", sector="estore", variant="value", at=now - timedelta(days=4))
        await s.commit()
    sent = []

    async def sender(to, msg):
        sent.append(to)
        return True

    async def unknown(email, since):
        return None

    rep = await funnel.run_followups(maker, sender=sender, reply_checker=unknown)
    assert sent == [] and rep["held"] >= 1


# ------------------------------------------------------------------ routes
async def test_unsubscribe_page_is_public_and_records_the_stop(maker):
    from src.main import app

    app.state.session_factory = maker
    async with maker() as s:
        await funnel.record_sent(s, email=EMAIL, company="عيادة", sector="clinic", variant="dialect")
        await s.commit()
    token = sequence.unsub_token(EMAIL)
    async with _client() as c:
        page = await c.get(f"/unsubscribe/{token}")
        assert page.status_code == 200 and "noindex" in page.headers["x-robots-tag"] and "أوقفوا الرسائل" in page.text
        assert (await c.get("/unsubscribe/junk")).status_code == 404
        done = await c.post(f"/unsubscribe/{token}")
        assert done.status_code == 200 and "تم الإيقاف" in done.text
    assert palette.clean(page.text)
    async with maker() as s:
        from src.services import suppression

        assert await suppression.is_suppressed(s, EMAIL)
        assert (await funnel.get(s, EMAIL)).evidence["status"] == "unsubscribed"


async def test_sales_api_is_owner_only_and_overview_carries_the_funnel(maker):
    from src.main import app

    app.state.session_factory = maker
    owner = {"narjis_owner": make_session_token()}
    body = {"leads": [{"email": EMAIL, "company": "مجمع الأفق الطبي", "sector": "clinic", "variant": "formal"}]}
    async with _client() as anon:
        assert (await anon.get("/api/owner/os/sales")).status_code == 401
        assert (await anon.post("/api/owner/os/sales/leads", json=body)).status_code == 401
        assert (await anon.post("/api/owner/os/sales/event", json={"email": EMAIL, "kind": "reply"})).status_code == 401
    async with _client(owner) as c:
        assert (await c.post("/api/owner/os/sales/leads", json=body)).json() == {"recorded": 1}
        assert (await c.post("/api/owner/os/sales/event", json={"email": EMAIL, "kind": "meeting"})).json()["status"] == "meeting"
        data = (await c.get("/api/owner/os/sales")).json()
        assert data["funnel"]["sent_total"] == 1 and data["funnel"]["meetings"] == 1
        assert [p["sale_monthly_sar"] for p in data["offer"]["plans"]] == [399, 790, 1490]
        ov = (await c.get("/api/owner/os/overview")).json()
        assert ov["sales"]["sent_total"] == 1 and ov["sales"]["offer_table"]["off_percent"] == 50
        html = await c.get("/owner/os")
        assert "مبيعات الشركات الكبيرة" in html.text


async def test_competitor_lessons_are_written_once_into_shared_memory(maker):
    from src.services.narjis_os import competitors, memory

    async with maker() as s:
        assert await competitors.ensure_memory(s) == len(competitors.LESSONS)
        await s.commit()
    async with maker() as s:
        assert await competitors.ensure_memory(s) == 0
        got = await memory.recall(s, limit=20)
    assert sum(1 for g in got if g["kind"] == "competitor") == len(competitors.LESSONS)
    for lesson in competitors.LESSONS:
        assert len(lesson) <= memory.MAX_LEN


async def test_batch_files_import_once_and_replies_stop_the_sequence(maker, tmp_path):
    import json

    now = datetime.now(UTC).isoformat()
    (tmp_path / "b.json").write_text(json.dumps({
        "leads": [{"email": "x@x.sa", "company": "شركة س", "sector": "clinic", "variant": "formal", "step": 1, "sent_at": now},
                  {"email": "y@y.sa", "company": "شركة ص", "sector": "estore", "variant": "dialect", "step": 1, "sent_at": now}],
        "events": [{"email": "y@y.sa", "kind": "reply", "at": now}]}), encoding="utf-8")
    first = await funnel.import_batches(maker, str(tmp_path))
    again = await funnel.import_batches(maker, str(tmp_path))
    assert first == {"files": 1, "leads": 2, "events": 1} and again == {"files": 1, "leads": 0, "events": 0}
    async with maker() as s:
        f = await funnel.funnel(s)
        assert f["sent_total"] == 2 and f["replies"] == 1
        assert (await funnel.get(s, "y@y.sa")).evidence["status"] == "replied"


async def test_owner_totals_include_whole_day_and_sends_outside_board_preview(maker):
    from src.models import Decision
    from src.services.narjis_os import autopilot, leads

    now = datetime(2026, 12, 14, 20, tzinfo=UTC)
    async with maker() as s:
        for i in range(60):
            s.add(Decision(decision="cycle", actor=autopilot.CYCLE_ACTOR,
                           created_at=now - timedelta(minutes=20 * i),
                           evidence={"bids_skipped": 1, "bids_queued": 2}))
        for i in range(501):
            s.add(Decision(decision="card", actor=leads.ACTOR,
                           created_at=now - timedelta(days=2, minutes=i),
                           evidence={"outreach": "bid_placed" if i == 500 else "skipped",
                                     "sent_at": now.isoformat()}))
        row = await funnel.record_sent(s, email=EMAIL, company="Test", sector="clinic", variant="formal", at=now)
        row.evidence = {**row.evidence, "hold": "reply_check_unavailable"}
        await s.commit()
        today = await autopilot.today(s, now)
        assert today["cycles_today"] == 60
        assert today["hunt_today"]["bids"]["skipped"] == 60
        assert today["hunt_today"]["bids"]["queued"] == 2
        sales = await funnel.funnel(s, now)
        assert sales["sent_today"] == sales["sent_total"] == 2
        assert sales["b2b"]["followups_waiting_reply_check"] == 1
        await funnel.record_event(s, EMAIL, "reply")
        assert (await funnel.funnel(s, now))["b2b"]["followups_waiting_reply_check"] == 0

"""Per-lead follow-up lines after Al Narjis offer emails."""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

os.environ.setdefault("SECRET_KEY", "test")
os.environ.setdefault("OWNER_PASSWORD", "test")

import pytest

from src.services import offer_followup as fu

OFFER = "https://alnarjisai.com/demo/bot/offer-13c5349a904c"


def test_schedule_days_3_7_14_at_9_riyadh():
    sent = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)  # 18:00 Riyadh, Wednesday
    d1 = fu.due_at(sent, 1).astimezone(fu.RIYADH)
    d2 = fu.due_at(sent, 2).astimezone(fu.RIYADH)
    d3 = fu.due_at(sent, 3).astimezone(fu.RIYADH)
    assert (d1.date().isoformat(), d1.hour) == ("2027-01-02", 9)
    assert d2.date().isoformat() == "2027-01-06"
    assert d3.date().isoformat() == "2027-01-13"


def test_friday_moves_to_saturday():
    sent = datetime(2026, 12, 29, 8, 0, tzinfo=UTC)  # +3 days = Friday 1 Jan 2027
    assert fu.due_at(sent, 1).astimezone(fu.RIYADH).date().isoformat() == "2027-01-02"


def test_texts_are_different_and_safe():
    msgs = [fu.compose(s, company="مجمع نوفا الطبي", offer_url=OFFER, email="info@nova.sa", sector="healthcare")
            for s in (1, 2, 3)]
    assert len({m["subject"] for m in msgs}) == 3
    assert len({m["body"] for m in msgs}) == 3
    for m in msgs:
        assert fu.text_ok(m, OFFER), m["body"]
        assert "/unsubscribe/" in m["body"]
        assert "خصم" not in m["body"] and "مجاناً" not in m["body"]
    assert "موظف خدمة العملاء" in msgs[0]["body"]
    assert "399" in msgs[1]["body"] and "1,490" in msgs[1]["body"]


async def _seed(factory, email="info@nova-clinic.sa", sent=None, status="CONTACTED"):
    from src.models.crm import AcquisitionLead

    sent = sent or datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    async with factory() as s:
        lead = AcquisitionLead(company_name="مجمع نوفا الطبي", email=email, source="excel_import",
                               segment="healthcare", lead_status=status, outreach_status="CONTACTED",
                               raw_data={"autosend": {"sent_at": sent.isoformat(), "offer_url": OFFER, "channel": "email"}})
        s.add(lead)
        await s.commit()
        return lead.id


async def _factory():
    from src.db.session import async_session_factory, init_db

    await init_db()
    return async_session_factory


async def _line(factory, email):
    from sqlalchemy import select

    from src.models import Decision

    async with factory() as s:
        rows = (await s.scalars(select(Decision).where(Decision.actor == fu.ACTOR))).all()
    return next(r for r in rows if (r.evidence or {}).get("email") == email)


async def _no_inbox(since):
    return {"ok": False, "reason": "no_inbox_credentials", "messages": []}


async def _empty_inbox(since):
    return {"ok": True, "messages": []}


@pytest.mark.asyncio
async def test_enroll_and_do_not_send_early_or_without_reply_check():
    f = await _factory()
    email = f"info@{uuid4().hex[:8]}.sa"
    await _seed(f, email)
    sent = []

    async def sender(to, msg):
        sent.append(to)
        return True

    rep = await fu.run(f, sender=sender, reader=_empty_inbox, now=datetime(2026, 12, 31, 9, 0, tzinfo=UTC), notify=False)
    assert rep["enrolled_new"] >= 1 and sent == []
    row = await _line(f, email)
    assert row.evidence["next_due_at"].startswith("2027-01-02")
    rep = await fu.run(f, sender=sender, reader=_no_inbox, now=datetime(2027, 1, 2, 7, 0, tzinfo=UTC), notify=False)
    assert sent == []
    row = await _line(f, email)
    assert row.evidence["hold"] == "reply_check_unavailable"
    rep = await fu.run(f, sender=sender, reader=_empty_inbox, now=datetime(2027, 1, 2, 7, 0, tzinfo=UTC), notify=False)
    assert email in sent
    row = await _line(f, email)
    assert row.evidence["step_done"] == 1 and row.evidence["next_due_at"].startswith("2027-01-06")


@pytest.mark.asyncio
async def test_reply_stops_line_updates_lead_and_drafts_for_owner():
    from src.models.automation import ReplyDraft
    from src.models.crm import AcquisitionLead
    from sqlalchemy import select

    f = await _factory()
    email = f"info@{uuid4().hex[:8]}.sa"
    lid = await _seed(f, email)
    await fu.run(f, sender=None, reader=_empty_inbox, now=datetime(2026, 12, 31, 9, 0, tzinfo=UTC), notify=False)

    async def inbox(since):
        return {"ok": True, "messages": [{"id": f"<{uuid4().hex}@x>", "from": email, "subject": "رد",
                                         "at": datetime(2026, 12, 31, 10, 0, tzinfo=UTC).isoformat(),
                                         "text": "مهتمين، كم الأسعار؟", "auto": False}]}

    sent = []

    async def sender(to, msg):
        sent.append(to)
        return True

    await fu.run(f, sender=sender, reader=inbox, now=datetime(2027, 1, 3, 9, 0, tzinfo=UTC), notify=False)
    assert email not in sent
    row = await _line(f, email)
    assert row.evidence["status"] == "replied"
    async with f() as s:
        lead = await s.get(AcquisitionLead, lid)
        assert lead.lead_status in ("REPLIED", "INTERESTED")
        drafts = (await s.scalars(select(ReplyDraft).where(ReplyDraft.recipient == email))).all()
    assert len(drafts) == 1 and drafts[0].status == "pending"


@pytest.mark.asyncio
async def test_opt_out_bounce_and_do_not_contact_stop():
    from src.models.crm import AcquisitionLead

    f = await _factory()
    e1 = f"a@{uuid4().hex[:8]}.sa"
    e2 = f"b@{uuid4().hex[:8]}.sa"
    e3 = f"c@{uuid4().hex[:8]}.sa"
    await _seed(f, e1)
    await _seed(f, e2)
    lid3 = await _seed(f, e3, status="DO_NOT_CONTACT")

    async def inbox(since):
        return {"ok": True, "messages": [
            {"id": f"<{uuid4().hex}@x>", "from": e1, "subject": "إيقاف", "text": "إيقاف",
             "at": datetime(2026, 12, 31, 10, 0, tzinfo=UTC).isoformat(), "auto": False},
            {"id": f"<{uuid4().hex}@x>", "from": "mailer-daemon@googlemail.com",
             "subject": "Delivery Status Notification (Failure)", "text": f"Address not found: {e2}",
             "at": datetime(2026, 12, 31, 10, 0, tzinfo=UTC).isoformat(), "auto": False},
        ]}

    sent = []

    async def sender(to, msg):
        sent.append(to)
        return True

    await fu.run(f, sender=sender, reader=inbox, now=datetime(2027, 1, 4, 9, 0, tzinfo=UTC), notify=False)
    assert not ({e1, e2, e3} & set(sent))
    assert (await _line(f, e1)).evidence["status"] == "unsubscribed"
    assert (await _line(f, e2)).evidence["status"] == "bounced"
    assert (await _line(f, e3)).evidence["status"] == "do_not_contact"


@pytest.mark.asyncio
async def test_summary_counts():
    f = await _factory()
    async with f() as s:
        data = await fu.summary(s)
    assert "due_today" in data["counts"] and data["schedule_days"] == [3, 7, 14]

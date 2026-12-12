"""Urgent pre-send fixes: fail-closed governance, per-lead isolation,
idempotency claims, kill switch, distinguished failure codes, shared demos.

Nothing here sends: wa_templates.send_business_initiated is always faked.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from src.db.session import Base
from src.services.company_task_runner import handler_for, run_queued_tasks

DEMO_URL = "https://alnarjisai.com/demo/bot/sector-retail"


async def _engine():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def maker():
    engine, factory = await _engine()
    yield factory
    await engine.dispose()


def _lead(**kwargs):
    from src.models import AcquisitionLead

    data = {
        "company_name": "متجر النور",
        "lead_status": "READY",
        "outreach_status": "NOT_STARTED",
        "priority": "HIGH",
        "priority_score": 80,
        "source": "excel_import",
        "opt_out": False,
        "phone": "+966500000001",
        "segment": "retail",
        "raw_data": {},
    }
    data.update(kwargs)
    return AcquisitionLead(**data)


def _send_task(**kwargs):
    from src.models import Task

    evidence = {
        "handler": "send_outreach_batch",
        "campaign_id": "camp-1",
        "owner_approved": True,
        "introducer_name": "شركة صديقة",
    }
    evidence.update(kwargs.pop("evidence", {}))
    data = {
        "key": uuid4().hex[:24],
        "title": "Send outreach batch",
        "owner_agent": "sales_closer",
        "status": "queued",
        "priority": 180,
        "evidence": evidence,
    }
    data.update(kwargs)
    return Task(**data)


class _Gov:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.calls = []

    async def authorize(self, agent, action):
        self.calls.append((agent, action))
        return {"allowed": self.allowed}


def _patch_send(monkeypatch, *, send=None, paused=False, mode="auto", demo_url=DEMO_URL):
    """Fake every external edge of the executor; return the send-call log."""
    from src.services import automation_switch, lead_demo, smart_reply, wa_templates, whatsapp_sender

    calls = []

    async def fake_send(session, *, phone, purpose, text, params, lead_id, record_fallback=True):
        assert record_fallback is False  # batch failures never create fallback rows
        calls.append({"phone": phone, "purpose": purpose, "text": text, "params": params})
        if send is not None:
            return await send(phone)
        return {"ok": True, "path": "template"}

    async def fake_demo(session, lead):
        if callable(demo_url):
            url = demo_url(lead)
        else:
            url = demo_url
        if url:
            raw = dict(lead.raw_data or {})
            raw["demo"] = {"slug": "sector-retail", "kind": "sector", "shared": True}
            lead.raw_data = raw
        return url

    async def fake_paused(session):
        return paused() if callable(paused) else paused

    async def fake_mode(session, channel):
        assert channel == "whatsapp"
        return mode

    monkeypatch.setattr(wa_templates, "send_business_initiated", fake_send)
    monkeypatch.setattr(lead_demo, "ensure_demo", fake_demo)
    monkeypatch.setattr(automation_switch, "is_paused", fake_paused)
    monkeypatch.setattr(smart_reply, "get_mode", fake_mode)
    monkeypatch.setattr(whatsapp_sender, "is_enabled", lambda: True)
    return calls


async def _seed(maker, leads, tasks):
    async with maker() as session:
        session.add_all([*leads, *tasks])
        await session.commit()
        return [lead.id for lead in leads]


async def _leads_by_id(maker, ids):
    from src.models import AcquisitionLead

    async with maker() as session:
        return {lead_id: await session.get(AcquisitionLead, lead_id) for lead_id in ids}


def test_followup_titles_are_never_converted_to_a_send() -> None:
    for title in (
        "Follow-up with contacted leads",
        "Due follow-ups",
        "Send outreach to the ready batch",
        "contact_lead wave",
        "متابعة العملاء الذين تم التواصل معهم",
        "إرسال الحملة للعملاء الجاهزين",
    ):
        task = SimpleNamespace(title=title, evidence={})
        assert handler_for(task) == "", title
    explicit = SimpleNamespace(
        title="متابعة", evidence={"handler": "send_outreach_batch"},
    )
    assert handler_for(explicit) == "send_outreach_batch"


async def test_followup_title_task_escalates_and_sends_nothing(maker, monkeypatch) -> None:
    calls = _patch_send(monkeypatch)
    await _seed(maker, [_lead()], [_send_task(
        title="متابعة العملاء", evidence={"handler": ""},
    )])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["escalated"] == 1
    assert report["tasks"][0]["blocker_code"] == "no_executor"
    assert calls == []


async def test_send_fails_closed_without_governance(maker, monkeypatch) -> None:
    calls = _patch_send(monkeypatch)
    ids = await _seed(maker, [_lead()], [_send_task()])
    report = await run_queued_tasks(maker, governance=None)
    assert report["escalated"] == 1
    assert report["tasks"][0]["blocker_code"] == "governance_unavailable"
    assert report["tasks"][0]["sent"] == 0
    assert calls == []
    leads = await _leads_by_id(maker, ids)
    assert leads[ids[0]].lead_status == "READY"


async def test_send_fails_closed_without_campaign_authorization(maker, monkeypatch) -> None:
    from src.models import Task

    calls = _patch_send(monkeypatch)
    tasks = [
        _send_task(key="no-campaign", evidence={"campaign_id": ""}),
        _send_task(key="not-approved", evidence={"owner_approved": False}),
        _send_task(key="wrong-agent", owner_agent="marketing_agent"),
        _send_task(key="policy-denied"),
    ]
    await _seed(maker, [_lead()], tasks)
    report = await run_queued_tasks(maker, governance=_Gov(allowed=False))
    assert report["escalated"] == 4
    assert calls == []
    async with maker() as session:
        by_key = {t.key: t for t in (await session.execute(select(Task))).scalars().all()}
    assert by_key["no-campaign"].result["blocker_code"] == "missing_campaign_authorization"
    assert by_key["not-approved"].result["blocker_code"] == "missing_campaign_authorization"
    assert by_key["wrong-agent"].result["blocker_code"] == "policy_denied"
    assert by_key["policy-denied"].result["blocker_code"] == "policy_denied"
    assert all(t.result["sent"] == 0 for t in by_key.values())


async def test_one_lead_failure_does_not_roll_back_sent_leads(maker, monkeypatch) -> None:
    async def flaky(phone):
        if phone.endswith("2"):
            raise RuntimeError("provider exploded")
        return {"ok": True, "path": "template"}

    calls = _patch_send(monkeypatch, send=flaky)
    leads = [
        _lead(phone="+966500000001", priority_score=90),
        _lead(phone="+966500000002", priority_score=80),
        _lead(phone="+966500000003", priority_score=70),
    ]
    ids = await _seed(maker, leads, [_send_task()])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["completed"] == 1
    assert report["tasks"][0]["sent"] == 2
    assert len(calls) == 3
    # Sector template params carry the demo URL, never a placeholder.
    assert calls[0]["purpose"] == "outreach_sector"
    assert calls[0]["params"][0]
    assert calls[0]["params"][1:] == ["شركة صديقة", "التجزئة", DEMO_URL]
    by_id = await _leads_by_id(maker, ids)
    assert by_id[ids[0]].lead_status == "CONTACTED"
    assert by_id[ids[2]].lead_status == "CONTACTED"
    failed = by_id[ids[1]]
    assert failed.lead_status == "READY"  # not marked contacted without an ack
    assert failed.raw_data["outreach_failure"]["code"] == "provider_failed"
    # Unknown outcome stays claimed: never auto-resent.
    assert failed.raw_data["outreach_claims"]["camp-1"]["status"] == "unknown"
    assert by_id[ids[0]].raw_data["outreach_claims"]["camp-1"]["status"] == "sent"


async def test_rerun_same_campaign_sends_zero(maker, monkeypatch) -> None:
    calls = _patch_send(monkeypatch)
    leads = [
        _lead(phone="+966500000001", priority_score=90),
        _lead(phone="+966500000002", priority_score=80),
    ]
    async with maker() as session:
        session.add_all(leads)
        await session.commit()
        ids = [lead.id for lead in leads]
    evidence = {"lead_ids": [str(i) for i in ids]}
    async with maker() as session:
        session.add(_send_task(evidence=evidence))
        await session.commit()
    first = await run_queued_tasks(maker, governance=_Gov())
    assert first["tasks"][0]["sent"] == 2

    async with maker() as session:
        session.add(_send_task(evidence=evidence))
        await session.commit()
    second = await run_queued_tasks(maker, governance=_Gov())
    assert second["tasks"][0]["sent"] == 0
    assert len(calls) == 2  # the claim, not just the status, blocks resending


async def test_kill_switch_paused_stops_batch(maker, monkeypatch) -> None:
    calls = _patch_send(monkeypatch, paused=True)
    await _seed(maker, [_lead()], [_send_task()])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["escalated"] == 1
    assert report["tasks"][0]["blocker_code"] == "automation_paused"
    assert report["tasks"][0]["sent"] == 0
    assert calls == []


async def test_channel_off_stops_batch(maker, monkeypatch) -> None:
    calls = _patch_send(monkeypatch, mode="off")
    await _seed(maker, [_lead()], [_send_task()])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["escalated"] == 1
    assert report["tasks"][0]["blocker_code"] == "channel_off"
    assert calls == []


async def test_kill_switch_mid_batch_reports_true_sent_count(maker, monkeypatch) -> None:
    checks = iter([False, False, True])  # preflight, lead 1, lead 2
    calls = _patch_send(monkeypatch, paused=lambda: next(checks))
    leads = [
        _lead(phone="+966500000001", priority_score=90),
        _lead(phone="+966500000002", priority_score=80),
    ]
    ids = await _seed(maker, leads, [_send_task()])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["escalated"] == 1
    assert report["tasks"][0]["blocker_code"] == "automation_paused"
    assert report["tasks"][0]["sent"] == 1
    assert len(calls) == 1
    by_id = await _leads_by_id(maker, ids)
    assert by_id[ids[0]].lead_status == "CONTACTED"
    assert by_id[ids[1]].lead_status == "READY"
    assert "outreach_claims" not in (by_id[ids[1]].raw_data or {})


async def test_failure_codes_are_distinguished(maker, monkeypatch) -> None:
    from src.models import Task

    reasons = {
        "1": "outside 24h window and no approved template for outreach_sector",
        "2": "WhatsApp Cloud API not configured",
        "3": "template outreach_sector_ar send failed (500)",
    }

    async def failing(phone):
        return {"ok": False, "path": "fallback", "reason": reasons[phone[-1]]}

    _patch_send(
        monkeypatch, send=failing,
        demo_url=lambda lead: None if lead.company_name == "بدون ديمو" else DEMO_URL,
    )
    leads = [
        _lead(phone="+966500000001", priority_score=95),
        _lead(phone="+966500000002", priority_score=90),
        _lead(phone="+966500000003", priority_score=85),
        _lead(phone="123", priority_score=80),
        _lead(company_name="بدون ديمو", phone="+966500000005", priority_score=75),
    ]
    ids = await _seed(maker, leads, [_send_task()])
    report = await run_queued_tasks(maker, governance=_Gov())
    assert report["tasks"][0]["sent"] == 0
    async with maker() as session:
        task = (await session.execute(select(Task))).scalar_one()
    assert task.result["failures_by_code"] == {
        "awaiting_template": 1,
        "whatsapp_not_configured": 1,
        "provider_failed": 1,
        "no_phone": 1,
        "awaiting_demo": 1,
    }
    by_id = await _leads_by_id(maker, ids)
    codes = [by_id[i].raw_data["outreach_failure"]["code"] for i in ids]
    assert codes == [
        "awaiting_template", "whatsapp_not_configured", "provider_failed",
        "no_phone", "awaiting_demo",
    ]
    assert all(by_id[i].lead_status == "READY" for i in ids)
    # Definitive non-send releases the claim so the campaign can retry once
    # a template is approved; provider failure keeps it claimed.
    assert by_id[ids[0]].raw_data["outreach_claims"]["camp-1"]["status"] == "released"
    assert by_id[ids[0]].raw_data["awaiting_template"]["purpose"] == "outreach_sector"
    assert by_id[ids[2]].raw_data["outreach_claims"]["camp-1"]["status"] == "unknown"


@pytest.mark.real_demo
async def test_no_site_leads_share_sector_and_standard_demos(maker, monkeypatch) -> None:
    from src.services import lead_demo
    from src.services.narjis_os import bot_factory

    built = []

    async def fake_get_demo(session, slug):
        return object() if slug in built else None

    async def fake_build(session, *, company_name, source_url, pages, slug=None):
        built.append(slug)
        assert company_name == "المنشأة"  # generic name, never the lead's
        assert "المنشأة" in pages[0].text
        return {"slug": slug, "path": f"/demo/bot/{slug}"}

    monkeypatch.setattr(bot_factory, "get_demo", fake_get_demo)
    monkeypatch.setattr(bot_factory, "build", fake_build)

    async def dead(slug):
        return False  # open session: live check must be skipped, not fail

    retail_a = SimpleNamespace(company_name="متجر أ", segment="retail", raw_data={})
    retail_b = SimpleNamespace(company_name="متجر ب", segment="retail", raw_data={})
    unknown = SimpleNamespace(company_name="شركة ج", segment="unknown", raw_data={})
    async with maker() as session:
        url_a = await lead_demo.ensure_demo(session, retail_a, alive=dead)
        url_b = await lead_demo.ensure_demo(session, retail_b, alive=dead)
        url_u = await lead_demo.ensure_demo(session, unknown, alive=dead)
        await session.commit()
    assert url_a == url_b == "https://alnarjisai.com/demo/bot/sector-retail"
    assert url_u == "https://alnarjisai.com/demo/bot/standard-demo"
    assert built == ["sector-retail", "standard-demo"]  # built once, then reused
    assert retail_a.raw_data["demo"] == {
        "slug": "sector-retail", "site": "", "kind": "sector",
        "segment": "retail", "shared": True,
    }
    assert unknown.raw_data["demo"]["kind"] == "standard"
    assert unknown.raw_data["demo"]["shared"] is True


@pytest.mark.real_demo
async def test_owned_factory_commits_before_alive_check(maker, monkeypatch) -> None:
    from src.models import Task
    from src.services import lead_demo
    from src.services.narjis_os import bot_factory

    async def fake_get_demo(session, slug):
        return None

    async def fake_build(session, *, company_name, source_url, pages, slug=None):
        session.add(Task(key="demo-built-marker", title="marker", owner_agent="test"))
        await session.flush()
        return {"slug": slug, "path": f"/demo/bot/{slug}"}

    async def alive_sees_committed(slug):
        async with maker() as session:
            rows = (await session.execute(
                select(Task).where(Task.key == "demo-built-marker")
            )).scalars().all()
        return len(rows) == 1

    monkeypatch.setattr(bot_factory, "get_demo", fake_get_demo)
    monkeypatch.setattr(bot_factory, "build", fake_build)
    lead = SimpleNamespace(company_name="متجر", segment="retail", raw_data={})
    url = await lead_demo.ensure_demo(maker, lead, alive=alive_sees_committed)
    assert url == "https://alnarjisai.com/demo/bot/sector-retail"


@pytest.mark.real_demo
async def test_shared_demos_are_exempt_from_demo_cap(maker, monkeypatch) -> None:
    from src.services.narjis_os import bot_factory
    from src.services.narjis_os.crawler import Page

    monkeypatch.setattr(bot_factory, "MAX_DEMOS", 0)
    pages = [Page(url="listing", title="المنشأة", text="المنشأة منشأة تعمل في قطاع التجزئة. " * 4)]
    async with maker() as session:
        built = await bot_factory.build(
            session, company_name="المنشأة", source_url="", pages=pages, slug="sector-retail",
        )
        assert built["slug"] == "sector-retail"
        with pytest.raises(ValueError, match="demo_limit"):
            await bot_factory.build(
                session, company_name="متجر خاص", source_url="https://example.com",
                pages=pages, slug="private-shop-1234",
            )
        await session.rollback()

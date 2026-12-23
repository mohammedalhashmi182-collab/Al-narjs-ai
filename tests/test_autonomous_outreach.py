"""Autonomous outreach in the cloud Owner Panel: reachable leads are not dropped silently,
every skip has a reason, INR leads are never contacted, and the owner can pause sending."""
from __future__ import annotations

import httpx
from sqlalchemy import select
import pytest

from src.core.owner_auth import make_session_token
from src.services.narjis_os import autopilot, hunter, leads, outreach
from tests.test_narjis_autopilot import Sink, _finding, _findings, maker  # noqa: F401
from tests.test_narjis_autopilot import _env  # noqa: F401


async def _cards(maker):
    async with maker() as s:
        return [dict(c.evidence or {}) for c in await leads.all_cards(s)]


async def test_site_lead_whose_pipeline_is_not_ready_still_gets_the_generic_first_email(maker, monkeypatch):
    from uuid import UUID

    from src.models import WorkflowExecution

    real_start = autopilot.orchestrator.start

    async def start(session_factory, *a, **kw):
        run_id = await real_start(session_factory, *a, **kw)
        async with session_factory() as s:
            ex = (await s.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(run_id)))).scalar_one()
            ex.context = {**(ex.context or {}), "status": "needs_review"}
            await s.commit()
        return run_id

    monkeypatch.setattr(autopilot.orchestrator, "start", start)
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings(
        [_finding(1, email="lead@rose.example.sa", site="https://rose.example.sa")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 1 and len(sink.sent) == 1
    body = sink.sent[0][1]["body"]
    assert "wa.me" not in body
    ev = (await _cards(maker))[0]
    assert ev["outreach"] == "sent" and ev.get("message_kind") == "generic_fallback"


async def test_lead_without_any_contact_records_why_it_was_not_sent(maker, monkeypatch):
    from tests.test_narjis_autopilot import _site_channel

    await _site_channel(monkeypatch)
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(1, site="https://rose.example.sa")]))
    report = await autopilot.run_cycle(maker, None, sender=Sink(), force_hunt=True)
    assert report["sent"] == 0
    assert report["hold_reasons"].get("no_contact_found") == 1
    line = autopilot.cycle_summary(report)
    assert "outreach_hold_reasons=no_contact_found:1" in line
    ev = (await _cards(maker))[0]
    assert ev["outreach"] == "no_channel" and ev["hold"] == "no_contact_found"


async def test_inr_priced_lead_is_never_contacted(maker, monkeypatch):
    monkeypatch.setitem(hunter.FETCHERS, "hn", _findings([_finding(
        1, email="inr@example.in", site="https://rose.example.sa",
        title="Looking for a chatbot developer for WhatsApp customer support",
        text="We are looking for a chatbot developer. WhatsApp customer support automation. Budget ₹5000.")]))
    sink = Sink()
    report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
    assert report["sent"] == 0 and not sink.sent


async def test_owner_panel_toggle_pauses_and_resumes_automatic_sending(maker, monkeypatch):
    from src.main import app

    app.state.session_factory = maker
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 cookies={"narjis_owner": make_session_token()}) as c:
        monkeypatch.setattr(outreach, "channel_ready", lambda: True)
        r = await c.post("/api/owner/os/outreach-auto", json={"paused": True})
        assert r.status_code == 200 and r.json()["panel_paused"] is True
        monkeypatch.setitem(hunter.FETCHERS, "hn", _findings(
            [_finding(1, email="p@rose.example.sa", site="https://rose.example.sa")]))
        sink = Sink()
        report = await autopilot.run_cycle(maker, None, sender=sink, force_hunt=True)
        assert report["sent"] == 0 and report["held"] == 1 and not sink.sent
        assert report["hold_reasons"].get("owner_paused") == 1
        assert (await _cards(maker))[0]["hold"] == "owner_paused"
        old = await c.get("/owner/os", follow_redirects=False)
        assert old.status_code == 302 and old.headers["location"] == "/owner"
        page = await c.get("/owner")
        assert 'id="nosAutoToggle"' in page.text
        r = await c.post("/api/owner/os/outreach-auto", json={"paused": False})
        assert r.json()["panel_paused"] is False
    report = await autopilot.run_cycle(maker, None, sender=sink)
    assert report["sent"] == 1 and len(sink.sent) == 1


async def test_outreach_toggle_requires_owner(maker):
    from src.main import app

    app.state.session_factory = maker
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/api/owner/os/outreach-auto", json={"paused": True})
        assert r.status_code in (401, 403, 302, 303)

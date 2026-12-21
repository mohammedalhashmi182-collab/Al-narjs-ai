"""Launch blockers: package-mismatch activation exploit, public contact leaks,
agent-result email delivery, and API docs in production."""
from __future__ import annotations
import re

import os
import pathlib
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models import ClientAgent, ClientProject, Payment
from src.services import catalog
from src.services import payments as pm

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@contextmanager
def _settings(**values):
    from src.config import settings as s

    old = {k: getattr(s, k) for k in values}
    for k, v in values.items():
        object.__setattr__(s, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            object.__setattr__(s, k, v)


def _client(maker, owner=False, project=None):
    from src import main
    from src.core import portal_auth
    from src.core.owner_auth import make_session_token

    main.app.state.session_factory = maker
    main._payment_replays.clear()
    main._payment_locks.clear()
    main._portal_run_replays.clear()
    main._portal_run_locks.clear()
    cookies = {"narjis_owner": make_session_token()} if owner else {}
    if project is not None:
        cookies[portal_auth.COOKIE_NAME] = portal_auth.make_session_token(project)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test", cookies=cookies)


async def _project(maker, package="numuw", addons=0, status="pending", email=None):
    async with maker() as s:
        p = ClientProject(client_name="c", phone="0555000111", package=package, status=status,
                          addon_agents=addons, email=email)
        s.add(p)
        await s.commit()
        return p


def _price(package, addons=0):
    return min(pm.expected_order_amounts(catalog.resolve_tier(package), catalog.resolve_billing_period(None), addons))


async def _paid(maker, project, package, addons=0, amount=None):
    async with maker() as s:
        pay = Payment(amount=_price(package, addons) if amount is None else amount, currency="SAR",
                      package=package, addon_agents=addons, customer_phone=project.phone,
                      project_id=project.id, status="paid", gateway="moyasar")
        s.add(pay)
        await s.commit()
        return pay


def _cheapest_and_bigger():
    tiers = sorted({catalog.resolve_tier(k) for k in ("bidaya", "numuw", "sharikat")}, key=_price)
    return tiers[0], tiers[-1]


# --- 1. package-mismatch privilege escalation --------------------------------

@pytest.mark.parametrize("kind", ["cheaper_package", "fewer_addons", "wrong_amount"])
async def test_mismatched_payment_does_not_activate_and_goes_to_review(maker, kind):
    cheap, big = _cheapest_and_bigger()
    assert cheap != big
    project = await _project(maker, package=big, addons=2)
    if kind == "cheaper_package":
        pay = await _paid(maker, project, cheap, addons=2)
    elif kind == "fewer_addons":
        pay = await _paid(maker, project, big, addons=0)
    else:
        pay = await _paid(maker, project, big, addons=2, amount=100)
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is False and out.get("review") is True
    async with maker() as s:
        assert (await s.get(ClientProject, project.id)).status == "pending"
        assert (await s.get(Payment, pay.id)).status == pm.REVIEW_STATUS


async def test_matching_payment_activates(maker):
    _, big = _cheapest_and_bigger()
    project = await _project(maker, package=big, addons=1)
    pay = await _paid(maker, project, big, addons=1)
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is True
    async with maker() as s:
        assert (await s.get(ClientProject, project.id)).status == "active"


async def test_create_payment_takes_package_and_addons_from_the_project(maker):
    cheap, big = _cheapest_and_bigger()
    project = await _project(maker, package=big, addons=1)
    async with _client(maker, owner=True) as c:
        with _settings():
            r = await c.post("/api/payments", json={
                "refund_consent": True, "package": cheap, "addons": 0, "method": "invoice",
                "project_id": str(project.id)})
    assert r.status_code == 200, r.text
    async with maker() as s:
        pay = (await s.execute(select(Payment))).scalar_one()
    assert catalog.resolve_tier(pay.package) == big
    assert int(pay.addon_agents or 0) == 1
    assert pay.amount == _price(big, 1)


async def test_create_payment_rejects_unknown_or_bad_project(maker):
    async with _client(maker, owner=True) as c:
        with _settings():
            missing = await c.post("/api/payments", json={"refund_consent": True, "package": "bidaya",
                                   "method": "invoice", "project_id": "00000000-0000-0000-0000-000000000000"})
            bad = await c.post("/api/payments", json={"refund_consent": True, "package": "bidaya",
                               "method": "invoice", "project_id": "nope"})
    assert missing.status_code == 404
    assert bad.status_code == 422


# --- 2. no phone / email on public pages --------------------------------------

OWNER_ONLY = {"sales_dashboard.html", "sales_lead.html"}
FORBIDDEN = ("tel:", "0540799266")
OFFICIAL_MAILTO = "mailto:AlNarjisai@gmail.com"  # owner decision Oct 2026: company email is the public contact


def _only_official_mailto(text):
    return [m for m in re.findall(r'mailto:[^"\s?]*', text) if m != OFFICIAL_MAILTO]


def test_public_templates_have_no_phone_or_mailto():
    bad = []
    for path in (ROOT / "src/web/templates").rglob("*.html"):
        if path.name in OWNER_ONLY:
            continue
        text = path.read_text(encoding="utf-8")
        if path.name in {"bot_demo.html", "bot_showcase.html"}:
            assert 'href="https://wa.me/966540799266"' in text and "<bdi>0540799266</bdi>" in text
            text = text.replace("<bdi>0540799266</bdi>", "")
        bad += [f"{path.relative_to(ROOT)}: {n}" for n in FORBIDDEN if n in text]
        bad += [f"{path.relative_to(ROOT)}: {m}" for m in _only_official_mailto(text)]
    assert not bad, bad


@pytest.mark.parametrize("path", ["/", "/home", "/ar/home", "/contact", "/about", "/pricing", "/privacy",
                                  "/refund-policy", "/dpa", "/subprocessors", "/data-deletion",
                                  "/ar/services/chatbots", "/invoice/deadbeef-0000-0000-0000-000000000000"])
async def test_rendered_public_pages_have_no_phone_or_mailto(maker, path):
    async with _client(maker) as c:
        r = await c.get(path, follow_redirects=True)
    assert r.status_code < 500
    for needle in FORBIDDEN:
        assert needle not in r.text, (path, needle)
    assert not _only_official_mailto(r.text), path


async def test_capabilities_has_no_contact(maker):
    async with _client(maker) as c:
        caps = (await c.get("/api/payments/capabilities")).json()
    assert "contact" not in caps
    assert "0540799266" not in str(caps)


def test_operator_identity_is_kept():
    text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "src/web/templates").rglob("*.html"))
    assert "FL-272182297" in text


# --- 3. agent results are emailed ---------------------------------------------

def _fake_runtime(monkeypatch, content="RESULT"):
    from src import main

    tmpl = SimpleNamespace(template_text="Do the work for {{client_name}}")
    agent_def = SimpleNamespace(name="Agent", prompt_templates={"default": tmpl}, default_parameters={})

    class _Reg:
        async def get_agent(self, slug):
            return agent_def

    class _Engine:
        def render(self, text, variables):
            return SimpleNamespace(user_prompt=text, system_prompt="sys")

    class _Model:
        async def complete_with_fallback(self, provider, req):
            return SimpleNamespace(content=content)

    monkeypatch.setattr(main.app.state, "agent_registry", _Reg(), raising=False)
    monkeypatch.setattr(main.app.state, "prompt_engine", _Engine(), raising=False)
    monkeypatch.setattr(main.app.state, "model_provider", _Model(), raising=False)
    from src.services import agent_tools

    async def _ctx(*a, **k):
        return ""

    monkeypatch.setattr(agent_tools, "run_context", _ctx)


async def _run(maker, monkeypatch, send):
    from src.services import email_service

    monkeypatch.setattr(email_service, "send_email", send)
    _fake_runtime(monkeypatch)
    project = await _project(maker, status="active", email="buyer@shop.sa")
    async with maker() as s:
        s.add(ClientAgent(project_id=project.id, slug="customer_service", status="awake"))
        await s.commit()
    async with _client(maker, project=project) as c:
        r = await c.post(f"/api/portal/projects/{project.id}/agents/customer_service/run", json={"answers": {}})
    async with maker() as s:
        agent = (await s.execute(select(ClientAgent).where(ClientAgent.project_id == project.id))).scalar_one()
    return r, agent


async def test_run_emails_the_result(maker, monkeypatch):
    sent = []

    async def send(to, subject, body, *a, **k):
        sent.append((to, body))
        return True

    r, agent = await _run(maker, monkeypatch, send)
    assert r.status_code == 200, r.text
    assert r.json()["emailed"] is True and r.json()["emailed_to"] == "buyer@shop.sa"
    assert sent == [("buyer@shop.sa", "RESULT")]
    assert agent.result_emailed_at is not None


@pytest.mark.parametrize("mode", ["false", "raises"])
async def test_email_failure_does_not_break_the_run_or_claim_delivery(maker, monkeypatch, mode):
    async def send(*a, **k):
        if mode == "raises":
            raise RuntimeError("smtp down")
        return False

    r, agent = await _run(maker, monkeypatch, send)
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "RESULT"
    assert r.json()["emailed"] is False and r.json()["emailed_to"] is None
    assert agent.result_emailed_at is None


def test_portal_only_claims_email_when_sent():
    html = (ROOT / "src/web/templates/portal.html").read_text(encoding="utf-8")
    assert "data.emailed === true" in html


# --- 4. public API docs stay filtered in production ---------------------------

def test_docs_are_filtered_in_production():
    """Production serves the customer spec. Owner and webhook paths stay out."""
    code = (
        "from fastapi.testclient import TestClient\n"
        "from src.main import app\n"
        "c = TestClient(app)\n"
        "codes = [c.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')]\n"
        "paths = ' '.join(c.get('/openapi.json').json().get('paths', {}))\n"
        "leaked = [p for p in ('/api/owner', '/webhooks', '/health/deep', 'moyasar-live-test') if p in paths]\n"
        "print(codes)\n"
        "print(leaked)\n"
    )
    env = {**os.environ, "ENVIRONMENT": "production"}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    lines = out.stdout.strip().splitlines()
    assert lines[-2] == "[200, 200, 200]"
    assert lines[-1] == "[]"


def test_docs_stay_available_outside_production():
    from fastapi.testclient import TestClient
    from src.main import app

    assert TestClient(app).get("/openapi.json").status_code == 200


# --- addendum: currency, refusal side effects, run idempotency, contact ------

@pytest.mark.parametrize("currency,ok", [("SAR", True), ("sar", True), ("USD", False), ("", False)])
async def test_activation_requires_sar(maker, currency, ok):
    project = await _project(maker, package="numuw")
    pay = await _paid(maker, project, "numuw")
    async with maker() as s:
        p = await s.get(Payment, pay.id)
        p.currency = currency
        await s.commit()
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is ok
    async with maker() as s:
        assert (await s.get(ClientProject, project.id)).status == ("active" if ok else "pending")
        if not ok:
            assert out.get("review") is True and "currency" in out["reason"]
            assert (await s.get(Payment, pay.id)).status == pm.REVIEW_STATUS


async def _lead_payment(maker, currency):
    from src.models import AcquisitionLead

    project = await _project(maker, package="numuw")
    pay = await _paid(maker, project, "numuw")
    async with maker() as s:
        lead = AcquisitionLead(company_name="L")
        s.add(lead)
        await s.flush()
        p = await s.get(Payment, pay.id)
        p.lead_id, p.currency = lead.id, currency
        await s.commit()
        return project, pay, lead.id


@pytest.mark.parametrize("currency,activated", [("SAR", True), ("USD", False)])
async def test_lead_won_and_success_log_only_after_activation(maker, currency, activated):
    from src import main
    from src.models import AcquisitionLead, Decision

    project, pay, lead_id = await _lead_payment(maker, currency)
    async with maker() as s:
        out = await main._apply_paid_outcome(s, pay.id)
    assert out["activated"] is activated
    async with maker() as s:
        lead = await s.get(AcquisitionLead, lead_id)
        dec = (await s.execute(select(Decision).where(Decision.reason == f"payment_ref:{pay.id}"))).scalars().all()
    assert len(dec) == 1
    if activated:
        assert lead.lead_status == "WON" and dec[0].status == "resolved"
    else:
        assert lead.lead_status != "WON"
        assert dec[0].status == "review" and dec[0].actual == "review"


async def test_moyasar_paid_retry_recovers_outcome_and_deduplicates(maker, monkeypatch):
    from unittest.mock import AsyncMock

    from sqlalchemy.ext.asyncio import AsyncSession

    from src import main
    from src.models import AcquisitionLead, Decision

    project, pay, lead_id = await _lead_payment(maker, "SAR")
    async with maker() as session:
        payment = await session.get(Payment, pay.id)
        payment.gateway_payment_id = "inv_test_recovery"
        payment.gateway_source = "invoice"
        await session.commit()

    commit = AsyncSession.commit
    fail_once = True

    async def flaky_commit(session):
        nonlocal fail_once
        if fail_once and session.bind is maker.kw["bind"]:
            fail_once = False
            raise RuntimeError("simulated interrupted outcome")
        await commit(session)

    verified = AsyncMock(side_effect=AssertionError("settled payment must never contact gateway"))
    track = AsyncMock()
    monkeypatch.setattr(pm, "verify_payment", verified)
    monkeypatch.setattr("src.services.funnel.track", track)
    monkeypatch.setattr(AsyncSession, "commit", flaky_commit)
    monkeypatch.setattr(main.app.state, "session_factory", maker, raising=False)

    transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        body = {"id": "inv_test_recovery"}
        failed = await client.post("/webhooks/moyasar/invoice", json=body)
        assert failed.status_code == 500
        async with maker() as session:
            assert (await session.get(Payment, pay.id)).status == "paid"
            assert (await session.get(ClientProject, project.id)).status == "pending"
            assert (await session.get(AcquisitionLead, lead_id)).lead_status == "NEW"

        recovered = await client.post("/webhooks/moyasar/invoice", json=body)
        assert recovered.json()["already"] is True
        async with maker() as session:
            end = (await session.get(ClientProject, project.id)).current_period_end
        secret = "unit_test_moyasar_recovery"
        with _settings(moyasar_webhook_secret=secret):
            repeated = await client.post("/webhooks/moyasar", json={
                "type": "payment_paid", "data": {"invoice_id": body["id"]}, "secret_token": secret,
            })
        assert repeated.json()["already"] is True

    async with maker() as session:
        active = await session.get(ClientProject, project.id)
        assert active.status == "active"
        assert active.current_period_end == end
        assert (await session.get(AcquisitionLead, lead_id)).lead_status == "WON"
        decisions = await session.scalars(select(Decision).where(Decision.reason == f"payment_ref:{pay.id}"))
        assert len(decisions.all()) == 1
    verified.assert_not_awaited()
    assert [call.args[0] for call in track.await_args_list] == ["payment_succeeded", "project_activated"]


async def test_paid_order_without_contact_does_not_activate_unrelated_project(maker):
    project = await _project(maker, package="numuw")
    async with maker() as session:
        payment = Payment(amount=_price("numuw"), currency="SAR", package="numuw", status="paid")
        session.add(payment)
        await session.commit()

        result = await pm.activate_subscription(session, payment)
        assert result["reason"] == "no matching project"
        assert (await session.get(ClientProject, project.id)).status == "pending"


async def test_owner_cannot_manually_mark_moyasar_order_paid(maker):
    async with maker() as session:
        payment = Payment(amount=_price("numuw"), currency="SAR", package="numuw", status="pending",
                          gateway="moyasar", gateway_payment_id="inv_test_requires_verification")
        session.add(payment)
        await session.commit()
        payment_id = payment.id

    async with _client(maker, owner=True) as client:
        response = await client.post(f"/api/payments/{payment_id}/confirm-received", json={})
    assert response.status_code == 409
    async with maker() as session:
        assert (await session.get(Payment, payment_id)).status == "pending"


async def _keyed_runs(maker, monkeypatch, keys, header=True):
    from src.services import email_service

    sent = []

    async def send(to, subject, body, *a, **k):
        sent.append(to)
        return True

    monkeypatch.setattr(email_service, "send_email", send)
    _fake_runtime(monkeypatch)
    project = await _project(maker, status="active", email="buyer@shop.sa")
    async with maker() as s:
        s.add(ClientAgent(project_id=project.id, slug="customer_service", status="awake"))
        await s.commit()
    out = []
    async with _client(maker, project=project) as c:
        for k in keys:
            url = f"/api/portal/projects/{project.id}/agents/customer_service/run"
            if header:
                r = await c.post(url, json={"answers": {}}, headers={"Idempotency-Key": k})
            else:
                r = await c.post(url, json={"answers": {}, "run_id": k})
            assert r.status_code == 200, r.text
            out.append(r.json())
    return out, sent


@pytest.mark.parametrize("header", [True, False])
async def test_same_run_key_does_not_rerun_or_resend(maker, monkeypatch, header):
    out, sent = await _keyed_runs(maker, monkeypatch, ["k1", "k1"], header=header)
    assert sent == ["buyer@shop.sa"]
    assert out[1]["result"] == out[0]["result"] and out[1].get("replayed") is True


async def test_new_run_key_still_runs(maker, monkeypatch):
    out, sent = await _keyed_runs(maker, monkeypatch, ["k1", "k2"])
    assert len(sent) == 2 and not out[1].get("replayed")


def test_portal_js_sends_a_run_key_and_disables_while_running():
    html = pathlib.Path("src/web/templates/portal.html").read_text(encoding="utf-8")
    assert "'Idempotency-Key': runKey" in html and "setRunBusy(true)" in html
    assert "if (state.running) return;" in html


_PHONE = __import__("re").compile(r"(?:\+?966|\b0)5\d{8}\b|05\d{2}\s?\d{3}\s?\d{3}")
_EMAIL = __import__("re").compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def test_kb_and_grounding_have_no_phone_or_email():
    import inspect

    from src import main

    kb = pathlib.Path("data/kb/narjs_services.md").read_text(encoding="utf-8")
    src = inspect.getsource(main._consult_grounded)
    for text in (kb, src, pathlib.Path("content/contact.json").read_text(encoding="utf-8")):
        assert not _PHONE.search(text)
    assert not _EMAIL.search(src)
    assert not _EMAIL.search(pathlib.Path("content/contact.json").read_text(encoding="utf-8"))
    # The published company address is the support channel. No other address.
    assert {m.rstrip(".") for m in _EMAIL.findall(kb)} <= {"AlNarjisai@gmail.com"}
    assert "SUPPORT_EMAIL" not in src


def test_grounding_facts_do_not_contain_support_email(monkeypatch):
    from src import main
    from src.services.rag import generate
    from src.services.support import SUPPORT_EMAIL

    seen = {}

    def fake(reply, hits, extra_facts=""):
        seen["facts"] = extra_facts
        return True

    monkeypatch.setattr(generate, "grounded", fake)
    main._consult_grounded("x", [], "pkgs")
    assert not _PHONE.search(seen["facts"])
    assert {m.rstrip(".") for m in _EMAIL.findall(seen["facts"])} <= {SUPPORT_EMAIL}


# --- addendum 2: promo snapshot (no promo drift) -----------------------------

_PROMO = dict(promo_code="LAUNCH", promo_percent=30, promo_expires="2099-01-01")


async def _promo_order(maker, project):
    with _settings(**_PROMO):
        async with maker() as s:
            pay = await pm.create_payment(s, catalog.resolve_tier(project.package), promo="launch",
                                          project_id=project.id, founding=False)
    full = pm.total_with_vat(catalog.plan_amount(catalog.resolve_tier(project.package), "monthly", 0)
                             + catalog.setup_fee(catalog.resolve_tier(project.package), "monthly"))
    assert pay.total_halalas < full  # the promo really discounted the order
    return pay


async def _mark_paid(maker, pay):
    async with maker() as s:
        p = await s.get(Payment, pay.id)
        p.status = "paid"
        await s.commit()


async def test_snapshot_records_server_price(maker):
    project = await _project(maker, package="numuw")
    pay = await _promo_order(maker, project)
    snap = pay.pricing_snapshot
    assert snap["expected_total_halalas"] == pay.total_halalas == pm.total_with_vat(pay.amount)
    assert snap["amount"] == pay.amount and snap["currency"] == "SAR"
    assert snap["package"] == pay.package and snap["addon_agents"] == 0
    assert snap["promo_code"] == "LAUNCH" and snap["discount_pct"] == 30


@pytest.mark.parametrize("change", [
    dict(promo_code=None),
    dict(promo_percent=10),
    dict(promo_code="OTHER"),
    dict(promo_expires="2000-01-01"),
])
async def test_promo_changed_after_creation_still_activates(maker, change):
    project = await _project(maker, package="numuw")
    pay = await _promo_order(maker, project)
    await _mark_paid(maker, pay)
    with _settings(**{**_PROMO, **change}):
        async with maker() as s:
            out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is True, out
    async with maker() as s:
        assert (await s.get(ClientProject, project.id)).status == "active"


@pytest.mark.parametrize("change", [dict(promo_code=None), dict(promo_percent=10)])
def test_gateway_accepts_exact_snapshot_amount_after_promo_change(change):
    snap_total = 34_500
    pay = Payment(amount=30_000, total_halalas=snap_total, currency="SAR", package="numuw",
                  pricing_snapshot={"amount": 30_000, "expected_total_halalas": snap_total, "currency": "SAR"})
    with _settings(**{**_PROMO, **change}):
        assert pm.gateway_amount_matches(pay, {"amount": snap_total, "currency": "SAR"})
        assert not pm.gateway_amount_matches(pay, {"amount": snap_total + 1, "currency": "SAR"})
        assert not pm.gateway_amount_matches(pay, {"amount": snap_total, "currency": "USD"})


@pytest.mark.parametrize("tamper", ["amount", "total", "package", "addons", "snapshot_currency"])
async def test_payment_differing_from_snapshot_goes_to_review(maker, tamper):
    project = await _project(maker, package="numuw")
    pay = await _promo_order(maker, project)
    async with maker() as s:
        p = await s.get(Payment, pay.id)
        p.status = "paid"
        snap = dict(p.pricing_snapshot)
        if tamper == "amount":
            p.amount = p.amount + 100
        elif tamper == "total":
            p.total_halalas = p.total_halalas + 1
        elif tamper == "package":
            snap["package"] = "team"
        elif tamper == "addons":
            snap["addon_agents"] = 2
        else:
            snap["currency"] = "USD"
        p.pricing_snapshot = snap
        await s.commit()
    with _settings(**_PROMO):
        async with maker() as s:
            out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is False and out.get("review") is True
    async with maker() as s:
        assert (await s.get(Payment, pay.id)).status == pm.REVIEW_STATUS
        assert (await s.get(ClientProject, project.id)).status == "pending"


async def test_snapshot_order_still_rejects_non_sar(maker):
    project = await _project(maker, package="numuw")
    pay = await _promo_order(maker, project)
    async with maker() as s:
        p = await s.get(Payment, pay.id)
        p.status, p.currency = "paid", "USD"
        await s.commit()
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is False and "currency" in out["reason"]


async def test_legacy_row_without_snapshot_uses_current_rules(maker):
    project = await _project(maker, package="numuw")
    pay = await _paid(maker, project, "numuw")  # no pricing_snapshot
    assert pay.pricing_snapshot is None and pm.pricing_snapshot(pay) is None
    assert pm.expected_charge(pay) == pm.payment_total(pay)
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, pay.id))
    assert out["activated"] is True
    bad = await _paid(maker, await _project(maker, package="numuw"), "numuw", amount=100)
    async with maker() as s:
        out = await pm.activate_subscription(s, await s.get(Payment, bad.id))
    assert out.get("review") is True


def test_migration_0015_chains_on_0014():
    src = (ROOT / "alembic/versions/0015_payment_pricing_snapshot.py").read_text()
    assert 'revision: str = "0015"' in src and 'down_revision: str | None = "0014"' in src

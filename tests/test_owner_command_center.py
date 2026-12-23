"""Owner command center: /owner/command page and GET /api/owner/summary."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import AcquisitionLead, ClientProject, Payment, WorkflowExecution
from src.models.automation import LeadPipeline, ReplyDraft
from src.services import owner_summary

NOW = datetime.now(timezone.utc)


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seed(maker):
    async with maker() as s:
        a = ClientProject(client_name="مقهى", phone="0555000001", package="radd", status="active",
                          current_period_end=NOW + timedelta(days=3), founding=True, founding_at=NOW)
        b = ClientProject(client_name="متجر", phone="0555000002", package="radd", status="active",
                          current_period_end=NOW + timedelta(days=40))
        s.add_all([a, b])
        lead = AcquisitionLead(
            company_name="شركة", phone="0555000003", lead_status="NEW", source="website",
            raw_data={"attribution": {"consent": True, "acquisition_channel": "meta_ads"}},
        )
        s.add(lead)
        await s.flush()
        s.add_all([
            Payment(amount=59900, package="radd", status="paid", gateway="moyasar", gateway_payment_id="m1", lead_id=lead.id),
            Payment(amount=59900, package="radd", status="paid", gateway="moyasar", gateway_payment_id="m0",
                    lead_id=lead.id, updated_at=NOW - timedelta(days=40)),
            Payment(amount=59900, package="radd", status="pending", gateway="invoice", customer_name="عميل تحويل"),
            Payment(amount=59900, package="radd", status="initiated", gateway="moyasar", gateway_payment_id="m2"),
            ReplyDraft(channel="whatsapp", recipient="9665", draft_text="مرحبا", status="pending"),
            ReplyDraft(channel="whatsapp", recipient="9666", draft_text="تم", status="sent"),
            LeadPipeline(lead_id=lead.id, stage="qualified"),
        ])
        await s.commit()
        return a, b


def _client(cookies=None):
    from src.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=cookies or {})


async def test_summary_and_page_require_owner(maker):
    from src.main import app

    app.state.session_factory = maker
    async with _client() as anon:
        assert (await anon.get("/api/owner/summary")).status_code == 401
        page = await anon.get("/owner/command", follow_redirects=False)
        assert page.status_code in (302, 303, 307) and "/login" in page.headers["location"]
    async with _client({"narjis_owner": "forged.token"}) as bad:
        assert (await bad.get("/api/owner/summary")).status_code == 401


async def test_summary_shape_and_numbers(maker):
    from src.main import app

    await _seed(maker)
    app.state.session_factory = maker
    async with _client({"narjis_owner": make_session_token()}) as owner:
        r = await owner.get("/api/owner/summary")
        for old in ("/ar/owner/command", "/en/owner/command"):
            moved = await owner.get(old, follow_redirects=False)
            assert moved.status_code == 302 and moved.headers["location"] == old[:3] + "/owner"
        page = await owner.get("/ar/owner")
        english_page = await owner.get("/en/owner")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert set(d) >= {"generated_at", "revenue", "subscriptions", "renewals_due", "orders", "founding",
                      "usage", "review_queue", "leads", "health"}
    assert d["revenue"]["revenue_halalas"] == 59900 and d["revenue"]["paid_count"] == 1
    assert d["subscriptions"]["active"] == 2 and d["subscriptions"]["mrr_halalas"] == 2 * 59900
    assert d["subscriptions"]["by_plan"][0] == {"plan": "radd", "name": "ردّ", "count": 2,
                                                "mrr_halalas": 119800, "mrr_sar": 1198.0}
    assert d["plan_labels"]["radd"] == {"ar": "ردّ", "en": "Reply"}
    assert d["renewals_due"]["count"] == 1 and d["renewals_due"]["items"][0]["client_name"] == "مقهى"
    assert d["orders"]["unpaid_count"] == 2 and d["orders"]["awaiting_transfer_count"] == 1
    transfers = d["orders"]["awaiting_transfer_confirmation"]
    assert len(transfers) == 1 and transfers[0]["customer"] == "عميل تحويل"
    assert len(d["orders"]["pending_gateway"]) == 1
    # Founding offer removed by the owner: the panel reports it as disabled.
    assert d["founding"]["enabled"] is False and d["founding"]["customers"] == []
    assert d["review_queue"]["pending_total"] == 1
    assert d["leads"]["pipeline"]["qualified"] == 1 and d["leads"]["total_leads"] == 1
    assert d["leads"]["paid_leads"] == 1 and d["leads"]["by_source"] == {"website": 1}
    assert d["leads"]["campaign_sources"] == {"meta_ads": 1}
    assert d["health"]["database"] is True and d["health"]["status"] in ("ok", "degraded")
    assert {u["flag"] for u in d["usage"]["customers"]} <= {"ok", "warn", "over"}
    assert page.status_code == 200 and "المالية والاشتراكات" in page.text and 'dir="rtl"' in page.text
    assert "no-store" in page.headers["cache-control"]
    assert english_page.status_code == 200
    assert '<html lang="en" dir="ltr">' in english_page.text
    assert '<h2 class="cc-h1">Finance and subscriptions</h2>' in english_page.text
    assert '<div class="cc" dir="ltr"' in english_page.text
    assert "/api/owner/summary" in page.text and "confirm-received" in page.text


def test_usage_flags_and_scrub():
    assert owner_summary.scrub("boom sk_live_abcdefghijklmnop failed") == "boom [KEY] failed"
    assert "[TOKEN]" in owner_summary.scrub("x" * 40)
    assert "example-value" not in owner_summary.scrub('{"api_key": "example-value"}')
    assert len(owner_summary.scrub("a " * 500)) <= 160
    assert owner_summary.scrub("Failure for report@example.test") == "Failure for [EMAIL_1]"


async def test_workflow_health_counts_every_recent_failure_with_bounded_details(maker, monkeypatch):
    from src.services import payments

    monkeypatch.setattr(payments, "capabilities", lambda: {"card": True, "methods": {"paypal": False}})
    async with maker() as session:
        session.add_all([
            WorkflowExecution(
                workflow_id=f"failed-{index}", status="failed", error="Report for report@example.test",
                created_at=NOW - timedelta(days=2), completed_at=NOW - timedelta(minutes=index),
            )
            for index in range(12)
        ])
        session.add(WorkflowExecution(
            workflow_id="older", status="failed", created_at=NOW - timedelta(days=3),
        ))
        await session.commit()
        health = await owner_summary._health(session, NOW)

    assert health["status"] == "degraded"
    assert health["errors_24h"] == 12
    assert len(health["recent_errors"]) == 10
    assert health["recent_errors"][0]["message"] == "Report for [EMAIL_1]"
    assert health["payment_methods"] == {"paypal": False, "moyasar": True}


async def test_unpaid_totals_include_orders_outside_the_preview(maker):
    async with maker() as session:
        session.add_all([
            Payment(
                amount=100, package="radd", status="pending", gateway="invoice",
                created_at=NOW - timedelta(days=1),
            )
            for _ in range(201)
        ])
        session.add(Payment(
            amount=25, package="radd", status="pending", gateway="none", gateway_payment_id="legacy-identifier",
            created_at=NOW,
        ))
        await session.commit()
        orders = await owner_summary._orders(session)

    assert orders["unpaid_count"] == 202
    assert orders["unpaid_sar"] == 201.25
    assert orders["awaiting_transfer_count"] == 201
    assert orders["pending_gateway"][0]["gateway"] == "moyasar"
    assert len(orders["awaiting_transfer_confirmation"]) == 199


async def test_campaign_totals_require_website_source_and_boolean_consent(maker):
    async with maker() as session:
        session.add_all([
            AcquisitionLead(company_name="Test", source=source, raw_data={
                "attribution": {"consent": consent, "acquisition_channel": channel},
            })
            for source, consent, channel in (
                ("website", True, "meta"),
                ("website", "true", "meta_ads"),
                ("website", 1, "meta_ads"),
                ("website", False, "campaign"),
                ("website", True, "unknown"),
                ("excel_import", True, "meta_ads"),
            )
        ])
        await session.commit()
        leads = await owner_summary._leads(session)

    assert leads["by_source"] == {"excel_import": 1, "website": 5}
    assert leads["campaign_sources"] == {"meta": 1}


def test_revoke_button_is_styled():
    html = open("src/web/templates/dashboard.html", encoding="utf-8").read()
    assert 'class="oc-btn"' in html and ".oc-btn{" in html


async def test_usage_rows_flag_at_80_and_100_percent(monkeypatch):
    from src.services import usage

    def row(name, pct, over=False):
        return {"project_id": name, "client_name": name, "package": "radd", "over_limit": over,
                "metrics": {"conversations": {"used": pct * 10, "limit": 1000, "pct": float(pct)}}}

    async def fake(session, now=None, include_inactive=False):
        return [row("a", 50), row("b", 85), row("c", 100), row("d", 10, over=True)]

    monkeypatch.setattr(usage, "owner_usage_report", fake)
    out = await owner_summary._usage(None, NOW)
    flags = {c["client_name"]: c["flag"] for c in out["customers"]}
    assert flags == {"a": "ok", "b": "warn", "c": "over", "d": "over"}
    assert out["warn_count"] == 1 and out["over_count"] == 2


async def test_owner_reports_exclude_test_charges_and_other_currencies(maker):
    from src.main import app

    app.state.session_factory = maker
    async with maker() as s:
        lead = AcquisitionLead(company_name="Importer", source="excel_import")
        s.add(lead)
        await s.flush()
        for fields in (
            {"package": "moyasar_live_test"},
            {"pricing_snapshot": {"kind": "moyasar_live_test"}},
            {"gateway": "sandbox"},
            {"currency": "USD"},
        ):
            for state in ("pending", "paid"):
                s.add(Payment(amount=100, status=state, lead_id=lead.id, **fields))
        # Do not exclude genuine small orders or rows with no snapshot.
        s.add(Payment(amount=100, gateway="moyasar", status="paid"))
        s.add(Payment(amount=200, gateway="invoice", status="pending"))
        await s.commit()

    async with _client() as public:
        assert (await public.get("/api/owner/visits")).status_code == 401
    async with _client({"narjis_owner": make_session_token()}) as owner:
        assert (await owner.get("/api/owner/visits?period=bad")).status_code == 422
        r = await owner.get("/api/owner/visits")
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
        assert r.json()["paid_orders"] == 1 and r.json()["paid_sar"] == 1
        summary = (await owner.get("/api/owner/summary")).json()
        assert summary["revenue"]["all_time_sar"] == 1
        assert summary["leads"]["paid_leads"] == 0
        assert summary["orders"]["unpaid_count"] == 1
        assert summary["orders"]["unpaid_sar"] == 2
        overview = (await owner.get("/api/owner/overview")).json()
        assert overview["payments"]["by_status"] == {"paid": 1, "pending": 1}
        assert overview["payments"]["revenue_sar"] == 1
        assert len(overview["recent_payments"]) == 2
        assert overview["leads"]["site_requests"] == 0 and overview["recent_leads"] == []
        for path in ("/", "/owner", "/en/owner"):
            page = await owner.get(path)
            assert page.status_code == 200
            assert page.text.count('id="ownerVisits"') == 1


async def test_visits_respect_riyadh_midnight_and_separate_guests_from_sales(maker):
    from src.models.billing import TaxInvoice
    from src.models.ops import FunnelEvent

    now = datetime(2026, 12, 14, 1, tzinfo=timezone.utc)
    start = now - timedelta(hours=4)
    earlier = start - timedelta(minutes=1)
    async with maker() as s:
        for at, sid, page in (
            (earlier, "old", "/ar/home"),
            (start, "one", "/ar/services/automation"),
            (start, "one", "/ar/ai-agent/support"),
            (now, None, "/en/home"),
            (now + timedelta(hours=1), "later", "/ar/home"),
        ):
            s.add(FunnelEvent(event="landing_view", session_hash=sid, props={"page": page}, created_at=at))
        s.add_all([
            FunnelEvent(event="checkout_started", created_at=start),
            FunnelEvent(event="payment_succeeded", created_at=start),
            AcquisitionLead(company_name="Imported", source="excel_import", created_at=start),
            AcquisitionLead(company_name="Private", source="website", created_at=start),
            AcquisitionLead(company_name="Private", source="consult_assistant", created_at=start),
            ClientProject(client_name="Private", phone="123", package="bidaya", status="demo", created_at=start),
            ClientProject(client_name="Private", phone="123", package="bidaya", status="pending", created_at=start),
        ])
        payment = Payment(amount=12345, status="paid", updated_at=now)
        s.add(payment)
        await s.flush()
        s.add(TaxInvoice(invoice_number="N", payment_id=payment.id, issued_at=earlier,
                         seller={}, lines=[], subtotal=12345, vat_total=0, total=12345, qr_tlv=""))
        await s.commit()
        report = await owner_summary.visit_summary(s, "today", now)
        assert report == {
            "from": start.isoformat(), "through": now.isoformat(), "views": 3,
            "sessions": 1, "agent_views": 1, "service_views": 1, "checkouts": 1,
            "inquiries": 2, "pending_requests": 1, "paid_orders": 0, "paid_sar": 0,
        }
        last_day = await owner_summary.visit_summary(s, "24h", now)
        assert last_day["views"] == 4 and last_day["sessions"] == 2
        assert last_day["paid_sar"] == 123.45 and last_day["paid_orders"] == 1

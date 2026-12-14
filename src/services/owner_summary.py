"""Owner command center: one read-only snapshot of the business.

Feeds both the owner page (``/owner/command``) and the JSON endpoint
``GET /api/owner/summary`` that an assistant bot reads. Everything here is a
read: no row is modified. Amounts are halalas (pre-VAT) plus a SAR float.
Nothing secret is returned: error texts are cut short and scrubbed of anything
that looks like a key or token.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.pii_mask import mask
from src.services import error_monitor

RIYADH = timezone(timedelta(hours=3))
RENEWAL_WINDOW_DAYS = 7
USAGE_WARN_PCT = 80.0
USAGE_LIMIT_PCT = 100.0
UNPAID_STATUSES = ("pending", "initiated", "authorized")
SITE_SOURCES = ("website", "consult_assistant", "ceo_brief")


def customer_sar():
    """Keep test charges out of sales even when the provider marked them paid."""
    from src.models import Payment
    from src.services.payments import MOYASAR_LIVE_TEST_PACKAGE

    # Match is_moyasar_live_test, including legacy rows missing one marker.
    # A NULL gateway alone is not sufficient to discard a legacy order.
    return (
        (Payment.currency == "SAR")
        & (func.lower(func.trim(func.coalesce(Payment.gateway, ""))) != "sandbox")
        & (func.coalesce(Payment.package, "") != MOYASAR_LIVE_TEST_PACKAGE)
        & (func.coalesce(Payment.pricing_snapshot["kind"].as_string(), "") != "moyasar_live_test")
    )


def _payment_date():
    """Prefer the immutable invoice date. Legacy payments only have row timestamps."""
    from src.models import Payment
    from src.models.billing import TaxInvoice

    issued = select(func.min(TaxInvoice.issued_at)).where(
        TaxInvoice.payment_id == Payment.id, TaxInvoice.kind == "invoice"
    ).scalar_subquery()
    return func.coalesce(issued, Payment.updated_at, Payment.created_at)


async def visit_summary(session, period: str, now: Optional[datetime] = None) -> dict:
    """Anonymous traffic and separate business records, never inferred purchases."""
    from src.models import AcquisitionLead, ClientProject, Payment
    from src.models.ops import FunnelEvent

    now = _utc(now) or datetime.now(timezone.utc)
    start = {
        "today": now.astimezone(RIYADH).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc),
        "24h": now - timedelta(hours=24),
        "7d": now - timedelta(days=7),
    }[period]

    def within(column):
        return column.between(start, now)

    view = FunnelEvent.event == "landing_view"
    page = FunnelEvent.props["page"].as_string()
    events = (await session.execute(
        select(
            func.count(func.distinct(FunnelEvent.session_hash)).filter(view).label("sessions"),
            func.count().filter(view).label("views"),
            func.count().filter(view & page.contains("/ai-agent/")).label("agent_views"),
            func.count().filter(view & page.contains("/services/")).label("service_views"),
            func.count().filter(FunnelEvent.event == "checkout_started").label("checkouts"),
        ).where(within(FunnelEvent.created_at))
    )).mappings().one()
    inquiries = await session.scalar(select(func.count()).select_from(AcquisitionLead).where(
        within(AcquisitionLead.created_at), AcquisitionLead.source.in_(SITE_SOURCES)
    ))
    pending = await session.scalar(select(func.count()).select_from(ClientProject).where(
        within(ClientProject.created_at), ClientProject.status == "pending"
    ))
    count, total = (await session.execute(
        select(func.count(), func.coalesce(func.sum(Payment.amount), 0))
        .where(customer_sar(), Payment.status == "paid", within(_payment_date()))
    )).one()
    return {
        "from": start.isoformat(), "through": now.isoformat(), **events,
        "inquiries": inquiries, "pending_requests": pending,
        "paid_orders": count, "paid_sar": _sar(total),
    }


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    d = _utc(dt)
    return d.isoformat() if d else None


def _sar(halalas) -> float:
    return round(int(halalas or 0) / 100, 2)


def scrub(text: Optional[str], limit: int = 160) -> str:
    """Short, key-free one-liner for an error message."""
    safe_line, _ = mask(str(text or "")[: limit * 4])
    return error_monitor.scrub(safe_line, limit=limit)


def month_start(now: datetime) -> datetime:
    """Start of the current calendar month in Riyadh, as UTC."""
    local = _utc(now).astimezone(RIYADH)
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def monthly_value(project) -> int:
    """Monthly list-price estimate in halalas, independent of billing period."""
    from src.services import catalog

    pkg = project.package
    if pkg not in catalog.PACKAGES and pkg not in catalog.LEGACY_TIERS:
        return 0
    try:
        return int(catalog.plan_amount(pkg, "monthly", project.addon_agents or 0))
    except Exception:
        return 0


def _plan_name(key: Optional[str]) -> str:
    from src.services import catalog

    pkg = catalog.PACKAGES.get(key or "") or catalog.LEGACY_TIERS.get(key or "") or {}
    return pkg.get("name") or (key or "-")


async def _revenue(session, now) -> dict:
    from src.models import Payment

    start = month_start(now)
    recorded = _payment_date()
    month = (recorded >= start) & (recorded <= now)
    count, total, all_time = (await session.execute(
        select(
            func.count().filter(month),
            func.coalesce(func.sum(Payment.amount).filter(month), 0),
            func.coalesce(func.sum(Payment.amount), 0),
        ).where(customer_sar(), Payment.status == "paid")
    )).one()
    return {"month_start": start.isoformat(), "paid_count": count,
            "revenue_halalas": total, "revenue_sar": _sar(total),
            "all_time_halalas": all_time, "all_time_sar": _sar(all_time)}


async def _subscriptions(session, now) -> tuple[dict, list[dict]]:
    from src.models import ClientProject

    active = (await session.execute(
        select(ClientProject).where(ClientProject.status == "active")
    )).scalars().all()
    by_plan: dict[str, dict] = {}
    mrr = 0
    for p in active:
        v = monthly_value(p)
        mrr += v
        b = by_plan.setdefault(p.package, {"plan": p.package, "name": _plan_name(p.package), "count": 0, "mrr_halalas": 0})
        b["count"] += 1
        b["mrr_halalas"] += v
    for b in by_plan.values():
        b["mrr_sar"] = _sar(b["mrr_halalas"])

    horizon = _utc(now) + timedelta(days=RENEWAL_WINDOW_DAYS)
    renewals = []
    for p in active:
        end = _utc(p.current_period_end)
        if end is not None and end <= horizon:
            renewals.append({
                "project_id": str(p.id), "client_name": p.client_name, "plan": p.package,
                "billing_period": p.billing_period, "period_end": end.isoformat(),
                "days_left": (end - _utc(now)).days, "overdue": end < _utc(now),
                "renewal_invoice_raised": p.renewal_payment_id is not None,
                "amount_sar": _sar(monthly_value(p)),
            })
    renewals.sort(key=lambda r: r["period_end"])
    subs = {"active": len(active), "mrr_halalas": mrr, "mrr_sar": _sar(mrr),
            "mrr_note": "estimated from monthly list prices, independent of billing period",
            "by_plan": sorted(by_plan.values(), key=lambda b: -b["count"])}
    return subs, renewals


async def _orders(session) -> dict:
    from src.models import Payment

    unpaid = customer_sar() & Payment.status.in_(UNPAID_STATUSES)
    # Match the legacy Moyasar inference in the payment service. Older card
    # orders can have a provider reference with no explicit gateway name.
    gateway = func.lower(func.trim(func.coalesce(Payment.gateway, "")))
    legacy_card = gateway.in_(("", "none")) & (func.coalesce(Payment.gateway_payment_id, "") != "")
    provider = case((legacy_card, "moyasar"), else_=gateway)
    manual_transfer = ~provider.in_(("moyasar", "paypal"))
    count, total, transfers_count = (await session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Payment.amount), 0),
            func.count().filter(manual_transfer),
        ).where(unpaid)
    )).one()
    rows = (await session.execute(
        select(
            Payment.id, Payment.customer_name, Payment.customer_email, Payment.package,
            Payment.status, provider.label("gateway"), Payment.amount, Payment.is_renewal,
            Payment.created_at,
            manual_transfer.label("is_manual_transfer"),
        ).where(unpaid).order_by(desc(Payment.created_at)).limit(200)
    )).all()

    def row(p):
        return {"payment_id": str(p.id), "customer": p.customer_name or p.customer_email or "-",
                "plan": p.package, "status": p.status, "gateway": p.gateway,
                "amount_sar": _sar(p.amount), "is_renewal": bool(p.is_renewal),
                "created_at": _iso(p.created_at), "invoice_url": f"/invoice/{p.id}"}

    transfers = [row(p) for p in rows if p.is_manual_transfer]
    others = [row(p) for p in rows if not p.is_manual_transfer]
    return {"unpaid_count": count, "unpaid_sar": _sar(total),
            "awaiting_transfer_count": transfers_count,
            "awaiting_transfer_confirmation": transfers, "pending_gateway": others[:50]}


async def _usage(session, now) -> dict:
    from src.services import usage

    try:
        rows = await usage.owner_usage_report(session, now=now)
    except Exception:
        return {"customers": [], "warn_count": 0, "over_count": 0, "error": "usage_unavailable"}
    out = []
    for r in rows:
        peak = max([m.get("pct", 0.0) for m in r["metrics"].values()] or [0.0])
        flag = "over" if (peak >= USAGE_LIMIT_PCT or r["over_limit"]) else ("warn" if peak >= USAGE_WARN_PCT else "ok")
        out.append({"project_id": r["project_id"], "client_name": r["client_name"], "plan": r["package"],
                    "metrics": r["metrics"], "peak_pct": peak, "flag": flag})
    out.sort(key=lambda r: -r["peak_pct"])
    return {"customers": out, "warn_count": sum(r["flag"] == "warn" for r in out),
            "over_count": sum(r["flag"] == "over" for r in out),
            "thresholds_pct": [USAGE_WARN_PCT, USAGE_LIMIT_PCT]}


async def _review_queue(session) -> dict:
    from src.models.automation import ReplyDraft

    rows = (await session.execute(
        select(ReplyDraft.channel, ReplyDraft.meta).where(ReplyDraft.status == "pending")
    )).all()
    by_project: dict[str, int] = {}
    by_channel: dict[str, int] = {}
    for channel, meta in rows:
        key = str((meta or {}).get("project_id") or "karma")  # no project = our own sales inbox
        by_project[key] = by_project.get(key, 0) + 1
        by_channel[channel] = by_channel.get(channel, 0) + 1
    return {"pending_total": len(rows), "by_project": by_project, "by_channel": by_channel}


async def _leads(session) -> dict:
    from src.models import AcquisitionLead, Payment
    from src.models.automation import PIPELINE_STAGES, LeadPipeline

    stages = dict((await session.execute(
        select(LeadPipeline.stage, func.count()).group_by(LeadPipeline.stage))).all())
    statuses = dict((await session.execute(
        select(AcquisitionLead.lead_status, func.count()).group_by(AcquisitionLead.lead_status))).all())
    sources = dict((await session.execute(
        select(AcquisitionLead.source, func.count()).group_by(AcquisitionLead.source))).all())
    attribution = AcquisitionLead.raw_data["attribution"]
    channel = attribution["acquisition_channel"].as_string()
    if session.get_bind().dialect.name == "postgresql":
        consent = (func.json_typeof(attribution["consent"]) == "boolean") & (
            attribution["consent"].as_string() == "true"
        )
    else:
        consent = func.json_type(AcquisitionLead.raw_data, "$.attribution.consent") == "true"
    campaign_sources = dict((await session.execute(
        select(channel, func.count())
        .where(AcquisitionLead.source == "website", consent, channel.in_(("meta_ads", "meta", "campaign")))
        .group_by(channel)
    )).all())
    paid_leads = await session.scalar(
        select(func.count(func.distinct(Payment.lead_id)))
        .select_from(Payment)
        .join(AcquisitionLead, Payment.lead_id == AcquisitionLead.id)
        .where(customer_sar(), Payment.status == "paid")
    )
    from src.models.engagement import CustomerEngagement

    engagement_rows = (await session.execute(
        select(CustomerEngagement.stage, func.count()).group_by(CustomerEngagement.stage)
    )).all()
    engagements = {str(stage): int(count) for stage, count in engagement_rows}
    return {"pipeline": {s: int(stages.get(s, 0)) for s in PIPELINE_STAGES},
            "lead_status": {k: int(v) for k, v in sorted(statuses.items(), key=lambda kv: str(kv[0]))},
            "by_source": {k: int(v) for k, v in sorted(sources.items())},
            "campaign_sources": {k: int(v) for k, v in sorted(campaign_sources.items())},
            "engagements": {"by_stage": engagements, "total": int(sum(engagements.values()))},
            "total_leads": int(sum(statuses.values())),
            "paid_leads": paid_leads}


async def _health(session, now) -> dict:
    from src.models import WorkflowExecution

    db_ok = True
    try:
        await session.execute(select(1))
    except Exception:
        db_ok = False
    since = _utc(now) - timedelta(hours=24)
    errors = []
    count = None
    failed = WorkflowExecution.status == "failed"
    failed_at = func.coalesce(WorkflowExecution.completed_at, WorkflowExecution.created_at)
    try:
        count = await session.scalar(
            select(func.count()).where(failed, failed_at >= since, failed_at <= now)
        )
        rows = (await session.execute(
            select(WorkflowExecution.id, WorkflowExecution.error, failed_at.label("failed_at"))
            .where(failed).order_by(desc(failed_at)).limit(10)
        )).all()
        errors = [{"source": "workflow", "id": str(e.id), "at": _iso(e.failed_at),
                   "message": scrub(e.error)} for e in rows]
    except Exception:
        pass
    pay = {}
    try:
        from src.services import payments as pm

        caps = pm.capabilities()  # config booleans only; no live probe here
        pay = {k: v for k, v in (caps.get("methods") or caps).items() if isinstance(v, bool)}
        pay["moyasar"] = bool(caps.get("card"))
    except Exception:
        pay = {}
    status = "down" if not db_ok else ("degraded" if count is None or count else "ok")
    return {"status": status, "database": db_ok, "errors_24h": count,
            "payment_methods": pay, "recent_errors": errors}


async def build_summary(session: AsyncSession, now: Optional[datetime] = None) -> dict:
    from src.services import catalog, founding

    now = _utc(now) or datetime.now(timezone.utc)
    subs, renewals = await _subscriptions(session, now)
    fstatus = await founding.status(session, now)
    return {
        "generated_at": now.isoformat(),
        "currency": "SAR",
        "plan_labels": {
            key: {"ar": plan["name"], "en": plan["name_en"]}
            for key, plan in (catalog.LEGACY_TIERS | catalog.PACKAGES).items()
        },
        "revenue": await _revenue(session, now),
        "subscriptions": subs,
        "renewals_due": {"window_days": RENEWAL_WINDOW_DAYS, "count": len(renewals), "items": renewals},
        "orders": await _orders(session),
        "founding": {k: fstatus[k] for k in ("enabled", "seats_total", "seats_used", "seats_remaining", "available")
                     if k in fstatus}
        | {"enabled": bool(fstatus.get("enabled", True)),
           "customers": await founding.founding_projects(session) if fstatus.get("enabled", True) else []},
        "usage": await _usage(session, now),
        "review_queue": await _review_queue(session),
        "leads": await _leads(session),
        "health": await _health(session, now),
    }

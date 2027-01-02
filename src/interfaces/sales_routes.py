"""Sales dashboard routes for the customer-acquisition system.

Everything here is owner-gated (same cookie auth as the rest of the admin area)
and deliberately small: the dashboard answers "who do I contact today, why, and
what do I say". No automatic sending happens anywhere in this module.
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from src.config.settings import get_settings
from src.core.owner_auth import check_owner, require_owner
from src.models import (
    ACTIVE_STATUSES,
    LEAD_STATUSES,
    AcquisitionLead,
    Campaign,
    CampaignLead,
    LeadEvent,
)
from src.services import client_brand, client_fit, demo_content, lead_importer
from src.services.lead_campaigns import (
    DEFAULT_BATCH_SIZE,
    build_campaign,
    campaign_csv,
    campaign_payload,
    export_campaign_json,
)
from src.services.lead_next_action import compute_next_action, prepare_follow_up
from src.services import lead_outreach
from src.services.lead_outreach import VARIANT_LABELS_AR, determine_variant, generate_message
from src.services.lead_segmentation import SEGMENT_LABELS_AR
from src.services.suppression import contact_block_reason

router = APIRouter()
templates = Jinja2Templates(directory="src/web/templates")
from src.services import payments as _vat_pm  # noqa: E402
from src.services.checkout_link import subscribe_path as _subscribe_path  # noqa: E402
templates.env.globals.update(vat_rate=_vat_pm.vat_rate, vat_percent=_vat_pm.vat_percent, vat_enabled=_vat_pm.vat_enabled)
templates.env.globals["page_lang"] = lambda request: request.cookies.get("narjis_lang", "ar")
templates.env.globals["settings"] = get_settings()
templates.env.globals["promo_info"] = lambda: {}
templates.env.globals["payments_open"] = _vat_pm.payments_open
templates.env.globals["subscribe_path"] = _subscribe_path


def _session_factory(request: Request):
    return request.app.state.session_factory


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _raw_field(lead: AcquisitionLead, group: str, key: str):
    raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
    block = raw.get(group) if isinstance(raw.get(group), dict) else {}
    value = block.get(key)
    return value if isinstance(value, str) and value else None


def _lead_dict(lead: AcquisitionLead) -> dict:
    from src.services.lead_attribution import attribution_summary

    next_action = compute_next_action(lead)
    return {
        "next_action": next_action["next_action"],
        "next_action_reason": next_action["reason"],
        "next_action_due": next_action["due"],
        "next_action_due_at": next_action["due_at"],
        "next_action_due_label": next_action["due_label"],
        "next_action_missing": next_action["missing"],
        "id": str(lead.id),
        "company_name": lead.company_name,
        "contact_name": lead.contact_name,
        "phone": lead.phone,
        "phone_raw": lead.phone_raw,
        "email": lead.email,
        "source": lead.source,
        "attribution": attribution_summary(lead.raw_data),
        "engagement_stage": _raw_field(lead, "engagement", "stage"),
        "handoff_reason": _raw_field(lead, "handoff", "reason"),
        "handoff_channel": _raw_field(lead, "handoff", "channel"),
        "source_sheet": lead.source_sheet,
        "historical_customer": lead.historical_customer,
        "quotation_without_purchase": lead.quotation_without_purchase,
        "last_activity": lead.last_activity.isoformat() if lead.last_activity else None,
        "invoice_count": lead.invoice_count,
        "sales_representative": lead.sales_representative,
        "segment": lead.segment,
        "segment_label": SEGMENT_LABELS_AR.get(lead.segment, lead.segment),
        "system": _raw_field(lead, "profile", "system"),
        "segment_reason": lead.segment_reason,
        "suggested_package": lead.suggested_package,
        "lead_status": lead.lead_status,
        "opt_out": bool(lead.opt_out),
        "priority": lead.priority,
        "priority_score": lead.priority_score,
        "priority_reason": lead.priority_reason or [],
        "outreach_status": lead.outreach_status,
        "last_contacted_at": lead.last_contacted_at.isoformat() if lead.last_contacted_at else None,
        "next_followup_at": lead.next_followup_at.isoformat() if lead.next_followup_at else None,
        "followup_count": lead.followup_count,
        "followup_stage": lead.followup_stage,
        "notes": lead.notes,
        "last_message": lead.last_message,
        "record_count": lead.record_count,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "updated_at": lead.updated_at.isoformat() if lead.updated_at else None,
    }


def _event_dict(event: LeadEvent) -> dict:
    return {
        "id": str(event.id),
        "event_type": event.event_type,
        "status_before": event.status_before,
        "status_after": event.status_after,
        "channel": event.channel,
        "message": event.message,
        "note": event.note,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


async def _log_event(
    session,
    lead: AcquisitionLead,
    event_type: str,
    *,
    status_before: Optional[str] = None,
    status_after: Optional[str] = None,
    channel: Optional[str] = None,
    message: Optional[str] = None,
    note: Optional[str] = None,
) -> None:
    session.add(LeadEvent(
        lead_id=lead.id,
        event_type=event_type,
        status_before=status_before,
        status_after=status_after,
        channel=channel,
        message=message,
        note=note,
    ))


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@router.get("/acquisition", response_class=HTMLResponse)
async def sales_dashboard_page(request: Request):
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "sales_dashboard.html")


@router.get("/acquisition/leads/{lead_id}", response_class=HTMLResponse)
async def sales_lead_page(request: Request, lead_id: str):
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "sales_lead.html", {"lead_id": lead_id})


@router.get("/acquisition/leads/{lead_id}/demo", response_class=HTMLResponse)
async def sales_lead_demo_page(request: Request, lead_id: str):
    if not check_owner(request):
        return RedirectResponse("/login")

    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        lead_dict = _lead_dict(lead)
        brand = client_brand.brand_view(lead.raw_data, lead.company_name, client_fit.lead_sector(lead))

    package_key = lead_dict.get("suggested_package") or "social"
    detail = demo_content.get_package_detail(package_key) or demo_content.get_package_detail("social")
    return templates.TemplateResponse(
        request,
        "sales_demo.html",
        {"lead": lead_dict, "detail": detail, "package_key": package_key, "brand": brand},
    )


@router.get("/acquisition/leads/{lead_id}/proposal", response_class=HTMLResponse)
async def sales_lead_proposal_page(request: Request, lead_id: str):
    """Printable one-page proposal built from evidence (never fabricated)."""
    if not check_owner(request):
        return RedirectResponse("/login")

    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        lead_dict = _lead_dict(lead)
        brand = client_brand.brand_view(lead.raw_data, lead.company_name, client_fit.lead_sector(lead))

    package_key = lead_dict.get("suggested_package") or "social"
    detail = demo_content.get_package_detail(package_key) or demo_content.get_package_detail("social")
    from src.services import catalog as _catalog
    from src.services.revenue_tiers import (
        PRICE_SAR,
        data_flags,
        provenance,
        reference_id,
        score_lead,
    )

    price = PRICE_SAR.get(package_key) or _catalog.tier_price_sar(package_key)
    from src.services import payments as _pm
    vat = round(price * _pm.vat_rate())
    tier = score_lead(lead_dict)
    return templates.TemplateResponse(
        request,
        "sales_proposal.html",
        {
            "lead": lead_dict,
            "brand": brand,
            "fit": client_fit.FITS[client_fit.lead_sector(lead)],
            "detail": detail,
            "package_key": package_key,
            "price": price,
            "vat": vat,
            "total": price + vat,
            "tier": tier.tier,
            "tier_score": tier.score,
            "tier_reasons": tier.reasons,
            "reference_id": reference_id(lead_dict),
            "provenance": provenance(lead_dict),
            "flags": data_flags(lead_dict),
            "catalog_names": {**_catalog.DOMAINS, **_catalog.PACKAGES},
        },
    )


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(400, "Invalid id") from None


# ---------------------------------------------------------------------------
# API — overview + leads
# ---------------------------------------------------------------------------

@router.get("/api/acquisition/overview", dependencies=[Depends(require_owner)])
async def sales_overview(request: Request):
    now = _now()
    async with _session_factory(request)() as session:
        status_rows = dict(
            (await session.execute(
                select(AcquisitionLead.lead_status, func.count()).group_by(AcquisitionLead.lead_status)
            )).all()
        )
        total = (await session.execute(select(func.count()).select_from(AcquisitionLead))).scalar_one()
        segment_rows = dict(
            (await session.execute(
                select(AcquisitionLead.segment, func.count()).group_by(AcquisitionLead.segment)
            )).all()
        )
        priority_rows = dict(
            (await session.execute(
                select(AcquisitionLead.priority, func.count()).group_by(AcquisitionLead.priority)
            )).all()
        )

        due_rows = (
            await session.execute(
                select(AcquisitionLead)
                .where(AcquisitionLead.next_followup_at.is_not(None))
                .where(AcquisitionLead.next_followup_at <= now)
                .where(AcquisitionLead.lead_status.in_(ACTIVE_STATUSES))
                .order_by(AcquisitionLead.next_followup_at)
                .limit(50)
            )
        ).scalars().all()

        priority_leads = (
            await session.execute(
                select(AcquisitionLead)
                .where(AcquisitionLead.lead_status.in_(ACTIVE_STATUSES))
                .order_by(AcquisitionLead.priority_score.desc())
                .limit(50)
            )
        ).scalars().all()

    def rate(stage: str) -> float:
        return round((status_rows.get(stage, 0) / total * 100), 1) if total else 0.0

    pipelines = {
        "NEW": status_rows.get("NEW", 0),
        "READY": status_rows.get("READY", 0),
        "CONTACTED": status_rows.get("CONTACTED", 0),
        "REPLIED": status_rows.get("REPLIED", 0),
        "INTERESTED": status_rows.get("INTERESTED", 0),
        "DEMO": status_rows.get("DEMO", 0),
        "PROPOSAL": status_rows.get("PROPOSAL", 0),
        "WON": status_rows.get("WON", 0),
        "LOST": status_rows.get("LOST", 0),
        "FOLLOW_UP": status_rows.get("FOLLOW_UP", 0),
        "DO_NOT_CONTACT": status_rows.get("DO_NOT_CONTACT", 0),
    }
    return {
        "totals": {
            "total_leads": total,
            "unique_companies": total,
            "by_status": pipelines,
            "by_priority": priority_rows,
            "by_segment": segment_rows,
        },
        "today": {
            "followups_due": len(due_rows),
            "followups": [_lead_dict(l) for l in due_rows],
            "replies": [_lead_dict(l) for l in priority_leads if l.lead_status == "REPLIED"],
            "new_leads": pipelines["NEW"],
            "ready": pipelines["READY"],
            "demos": pipelines["DEMO"],
            "proposals": pipelines["PROPOSAL"],
        },
        "conversion": {
            "contacted_rate": rate("CONTACTED"),
            "reply_rate": rate("REPLIED"),
            "demo_rate": rate("DEMO"),
            "proposal_rate": rate("PROPOSAL"),
            "won_rate": rate("WON"),
        },
        "contact_email": "AlNarjisai@gmail.com",
        "contact_phone": "0540799266",
        "top_leads": [_lead_dict(l) for l in priority_leads],
    }


@router.get("/api/acquisition/leads", dependencies=[Depends(require_owner)])
async def sales_list_leads(
    request: Request,
    status: Optional[str] = None,
    segment: Optional[str] = None,
    priority: Optional[str] = None,
    q: Optional[str] = None,
    due: bool = False,
    limit: int = 50,
    offset: int = 0,
):
    query = select(AcquisitionLead)
    if status:
        query = query.where(AcquisitionLead.lead_status == status)
    if segment:
        query = query.where(AcquisitionLead.segment == segment)
    if priority:
        query = query.where(AcquisitionLead.priority == priority)
    if due:
        query = query.where(AcquisitionLead.next_followup_at.is_not(None)).where(
            AcquisitionLead.next_followup_at <= _now()
        ).where(AcquisitionLead.lead_status.in_(ACTIVE_STATUSES))
    if q:
        like = f"%{q}%"
        query = query.where(or_(
            AcquisitionLead.company_name.ilike(like),
            AcquisitionLead.phone.ilike(like),
            AcquisitionLead.email.ilike(like),
        ))

    query = query.order_by(AcquisitionLead.priority_score.desc(), AcquisitionLead.company_name)
    query = query.limit(min(limit, 500)).offset(offset)

    async with _session_factory(request)() as session:
        rows = (await session.execute(query)).scalars().all()
    return {"leads": [_lead_dict(l) for l in rows], "count": len(rows)}


@router.get("/api/acquisition/leads/{lead_id}", dependencies=[Depends(require_owner)])
async def sales_lead_detail(request: Request, lead_id: str):
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        events = (
            await session.execute(
                select(LeadEvent).where(LeadEvent.lead_id == lead.id).order_by(LeadEvent.created_at.desc())
            )
        ).scalars().all()
        draft = generate_message(lead)
        # Resolve permission only for the selected client, never per row of a list.
        contact = _lead_dict(lead)
        for channel in ("email", "whatsapp"):
            recipient, reason = await _contact_target(session, lead, channel)
            contact[f"{channel}_allowed"] = reason is None
            if channel == "whatsapp":
                draft["lead_mobile"] = recipient
        from src.models.funnel import FunnelCallback
        from src.services.funnel_callback import public_callback

        callback_row = (
            await session.execute(select(FunnelCallback).where(FunnelCallback.lead_id == lead.id))
        ).scalar_one_or_none()
    return {
        "lead": contact,
        "events": [_event_dict(e) for e in events],
        "callback": public_callback(callback_row) if callback_row is not None else None,
        "draft": draft,
        "follow_up": prepare_follow_up(lead, events),
        "variants": VARIANT_LABELS_AR,
        "suggested_variant": determine_variant(lead),
    }


class StatusUpdate(BaseModel):
    status: str
    note: Optional[str] = None
    channel: Optional[str] = None


@router.post("/api/acquisition/leads/{lead_id}/status", dependencies=[Depends(require_owner)])
async def sales_update_status(request: Request, lead_id: str, body: StatusUpdate):
    if body.status not in LEAD_STATUSES:
        raise HTTPException(400, f"Unknown status: {body.status}")

    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)).with_for_update())
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")

        if body.status == "CONTACTED":
            # An older tab must never reverse an opt-out when logging a manual send.
            await _require_contact(session, lead, body.channel)
        before = lead.lead_status
        lead.lead_status = body.status
        lead.outreach_status = body.status
        if body.status in ("CONTACTED", "REPLIED", "INTERESTED", "DEMO", "PROPOSAL", "WON", "FOLLOW_UP"):
            lead.last_contacted_at = _now()
        if body.status == "WON":
            lead.next_followup_at = None
        await _log_event(
            session, lead, "status_change",
            status_before=before, status_after=body.status,
            channel=body.channel, note=body.note,
        )
        await session.commit()
        await session.refresh(lead)
        lead_dict = _lead_dict(lead)
    return {"success": True, "lead": lead_dict}


class MessageRequest(BaseModel):
    variant: Optional[str] = None
    lang: str = "ar"


@router.post("/api/acquisition/leads/{lead_id}/message", dependencies=[Depends(require_owner)])
async def sales_generate_message(request: Request, lead_id: str, body: MessageRequest):
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")

        variant = body.variant or determine_variant(lead)
        draft = generate_message(lead, variant=variant, lang=body.lang if body.lang in ("ar", "en") else "ar")
        draft["lead_mobile"] = _outreach_recipient(lead, "whatsapp")
        lead.last_message = draft["message"]
        lead.outreach_status = "READY"
        await _log_event(
            session, lead, "message_generated",
            channel="telegram", message=draft["message"], note=draft["variant_label"],
        )
        await session.commit()
    return {"success": True, "draft": draft}


class FollowupRequest(BaseModel):
    days: Optional[int] = None
    next_followup_at: Optional[str] = None
    note: Optional[str] = None


@router.post("/api/acquisition/leads/{lead_id}/followup", dependencies=[Depends(require_owner)])
async def sales_schedule_followup(request: Request, lead_id: str, body: FollowupRequest):
    target = _parse_dt(body.next_followup_at)
    if target is None and body.days is not None:
        target = _now() + timedelta(days=max(1, body.days))
    if target is None:
        raise HTTPException(400, "Provide days or next_followup_at")

    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)).with_for_update())
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")

        await _require_contact(session, lead, None)
        lead.next_followup_at = target
        lead.followup_count = (lead.followup_count or 0) + 1
        lead.followup_stage = lead.lead_status
        if lead.lead_status in ("CONTACTED", "REPLIED", "INTERESTED", "DEMO", "PROPOSAL"):
            lead.lead_status = "FOLLOW_UP"
        lead.outreach_status = "FOLLOW_UP"
        await _log_event(
            session, lead, "followup_scheduled",
            status_before=lead.followup_stage, status_after=lead.lead_status,
            note=body.note or f"متابعة بعد {body.days or '-'} يوم",
        )
        await session.commit()
        await session.refresh(lead)
        lead_dict = _lead_dict(lead)
    return {"success": True, "lead": lead_dict}


class NoteRequest(BaseModel):
    note: str


@router.post("/api/acquisition/leads/{lead_id}/note", dependencies=[Depends(require_owner)])
async def sales_add_note(request: Request, lead_id: str, body: NoteRequest):
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        lead.notes = ((lead.notes + "\n") if lead.notes else "") + body.note.strip()
        await _log_event(session, lead, "note", note=body.note.strip())
        await session.commit()
    return {"success": True}


@router.post("/api/acquisition/leads/{lead_id}/do-not-contact", dependencies=[Depends(require_owner)])
async def sales_do_not_contact(request: Request, lead_id: str):
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        before = lead.lead_status
        lead.lead_status = "DO_NOT_CONTACT"
        lead.outreach_status = "DO_NOT_CONTACT"
        lead.next_followup_at = None
        await _log_event(
            session, lead, "opt_out",
            status_before=before, status_after="DO_NOT_CONTACT",
            note="طلب عدم التواصل",
        )
        await session.commit()
    return {"success": True, "lead_status": "DO_NOT_CONTACT"}


class ProfileRequest(BaseModel):
    system: Optional[str] = None
    segment: Optional[str] = None


class BrandRequest(BaseModel):
    url: Optional[str] = Field(None, max_length=500)
    name: Optional[str] = Field(None, max_length=80)
    logo_url: Optional[str] = Field(None, max_length=1000)
    color: Optional[str] = Field(None, max_length=7)


@router.get("/api/acquisition/leads/{lead_id}/brand", dependencies=[Depends(require_owner)])
async def sales_get_brand(request: Request, lead_id: str):
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        return {"brand": raw.get("brand") or None, "view": client_brand.brand_view(raw, lead.company_name, client_fit.lead_sector(lead))}


@router.post("/api/acquisition/leads/{lead_id}/brand", dependencies=[Depends(require_owner)])
async def sales_set_brand(request: Request, lead_id: str, body: BrandRequest):
    """Pull the client's name, logo and colour from their store link; manual values win."""
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        raw = dict(lead.raw_data) if isinstance(lead.raw_data, dict) else {}
        brand = dict(raw.get("brand")) if isinstance(raw.get("brand"), dict) else {}
        warning = None
        try:
            if body.url:
                try:
                    brand = await client_brand.fetch_brand(body.url)
                except client_brand.BrandFetchError as exc:
                    if not (body.name or body.logo_url or body.color):
                        raise HTTPException(422, f"brand_fetch_failed:{exc}") from exc
                    warning = str(exc)
                    brand["site_url"] = body.url
            brand = client_brand.merge_manual(brand, name=body.name, logo_url=body.logo_url, color=body.color)
        except client_brand.BrandFetchError as exc:
            raise HTTPException(422, str(exc)) from exc
        raw["brand"] = brand
        lead.raw_data = raw
        await _log_event(session, lead, "brand_updated", note=brand.get("source"))
        await session.commit()
        return {"brand": brand, "view": client_brand.brand_view(raw, lead.company_name, client_fit.lead_sector(lead)), "warning": warning}


@router.post("/api/acquisition/leads/{lead_id}/profile", dependencies=[Depends(require_owner)])
async def sales_set_profile(request: Request, lead_id: str, body: ProfileRequest):
    """Owner sets the client's selling system (and may correct its type)."""
    from src.services.client_prep import SYSTEMS

    if body.system is not None and body.system not in SYSTEMS:
        raise HTTPException(400, f"Unknown system: {body.system}")
    if body.segment is not None and body.segment not in SEGMENT_LABELS_AR:
        raise HTTPException(400, f"Unknown segment: {body.segment}")
    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        raw = dict(lead.raw_data) if isinstance(lead.raw_data, dict) else {}
        profile = dict(raw.get("profile")) if isinstance(raw.get("profile"), dict) else {}
        changes = []
        if body.system is not None:
            profile["system"] = body.system
            changes.append(f"system={body.system}")
        raw["profile"] = profile
        lead.raw_data = raw  # reassign so the JSON column is marked dirty
        if body.segment is not None and body.segment != lead.segment:
            changes.append(f"segment={lead.segment}->{body.segment}")
            lead.segment = body.segment
        await _log_event(session, lead, "profile_updated", note=", ".join(changes) or None)
        await session.commit()
        await session.refresh(lead)
        lead_dict = _lead_dict(lead)
    return {"success": True, "lead": lead_dict}


@router.get("/api/acquisition/leads/{lead_id}/prep", dependencies=[Depends(require_owner)])
async def sales_client_prep(request: Request, lead_id: str):
    """Preparation kit for this client: what to ask for and who on the team does what."""
    from src.services.client_prep import prep_kit

    async with _session_factory(request)() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))
        ).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        kit = prep_kit(lead.segment, _raw_field(lead, "profile", "system"), lead.suggested_package)
    return {"kit": kit}


class QueueDraftRequest(BaseModel):
    text: str
    channel: str = "whatsapp"
    variant: Optional[str] = None


def _outreach_recipient(lead, channel: str) -> Optional[str]:
    if channel == "email":
        return (lead.email or "").strip() or None
    from src.services.lead_normalize import normalize_mobile_e164

    for raw in (getattr(lead, "phone_number", None), lead.phone, getattr(lead, "phone_raw", None)):
        mobile = normalize_mobile_e164(raw)
        if mobile:
            return mobile
    return None


async def _contact_target(session, lead, channel: str | None) -> tuple[str | None, str | None]:
    from src.services import outreach_quality as oq

    recipient = _outreach_recipient(lead, channel) if channel in ("whatsapp", "email") else None
    reason = await contact_block_reason(session, lead, recipient)
    if not reason and channel == "whatsapp" and not oq.whatsapp_allowed(lead):
        reason = oq.COLD_WHATSAPP_REASON_AR
    return recipient, reason


async def _require_contact(session, lead, channel: str | None) -> str | None:
    recipient, reason = await _contact_target(session, lead, channel)
    if reason:
        raise HTTPException(409, reason)
    if not recipient and channel in ("whatsapp", "email"):
        raise HTTPException(422, "No WhatsApp mobile number" if channel == "whatsapp" else "No email address")
    return recipient


async def _queue_outreach(session, lead, text: str, channel: str, variant: Optional[str], provider=None):
    """One owner-reviewed outreach draft in the approval queue. Never sent from here.

    Gate: WhatsApp only to a lead who asked for contact or is on the owner-approved
    introduced list (override 12 Dec 2026; opt-out always wins), and the text must pass
    ``outreach_quality`` (rules + free-model proofread) or it never reaches the panel.
    Always pending: channel ``auto`` mode governs inbound replies, never this queue.
    """
    from src.models.automation import ReplyDraft
    from src.services import outreach_quality as oq
    from src.services import smart_reply

    recipient = await _require_contact(session, lead, channel)
    raw = lead.company_name or ""
    verdict = await oq.gate(text, raw_name=raw, display_name=oq.clean_company_name(raw)["name"],
                            provider=provider, min_len=10)
    if not verdict.ok:
        raise HTTPException(422, "Message failed the quality gate: " + ", ".join(verdict.issues))
    meta = {"source": "owner_studio", "variant": variant, "gate": oq.GATE_VERSION, "gate_ok": True,
            "proofread": verdict.proofread}
    if channel == "email":
        meta["subject"] = generate_message(lead)["subject"]
    draft = ReplyDraft(channel=channel, recipient=recipient[:64], lead_id=lead.id, kind="outreach",
                       draft_text=verdict.text.strip()[:4000], plan_key=lead.suggested_package, meta=meta)
    await smart_reply.queue_or_send(session, draft, force_pending=True)
    await _log_event(session, lead, "outreach_queued", channel=channel, note=variant)
    return draft


@router.post("/api/acquisition/leads/{lead_id}/queue", dependencies=[Depends(require_owner)])
async def sales_queue_draft(request: Request, lead_id: str, body: QueueDraftRequest):
    """Put the composed message in the owner's approval queue (sent only on approve)."""
    from src.services import smart_reply

    if body.channel not in ("whatsapp", "email"):
        raise HTTPException(400, "channel must be whatsapp or email")
    if len((body.text or "").strip()) < 10:
        raise HTTPException(422, "message too short")
    async with _session_factory(request)() as session:
        lead = (await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == _uuid(lead_id)))).scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        draft = await _queue_outreach(session, lead, body.text, body.channel, body.variant,
                                      provider=getattr(request.app.state, "model_provider", None))
        await session.commit()
        return {"draft": smart_reply.draft_to_dict(draft)}


class PrepareRequest(BaseModel):
    limit: int = 20
    segment: Optional[str] = None
    lang: str = "ar"
    channel: Optional[str] = None  # None = best free channel per lead; "whatsapp" only reaches leads who asked


@router.post("/api/owner/outreach/repair", dependencies=[Depends(require_owner)])
async def owner_repair_outreach(request: Request):
    """Re-check every pending outreach draft with the quality gate; fix, move or set aside the bad ones.
    Nothing is deleted and no lead is touched."""
    from src.services import outreach_quality as oq

    return await oq.repair_pending(_session_factory(request), getattr(request.app.state, "model_provider", None))


@router.post("/api/owner/outreach/prepare", dependencies=[Depends(require_owner)])
async def owner_prepare_outreach(request: Request, body: PrepareRequest):
    """The team prepares today's outreach: one personal draft per eligible lead, all
    waiting in the approval queue. Skips opted-out leads, leads without a mobile, and
    leads that already have a pending draft. Nothing is sent."""
    from src.models.automation import ReplyDraft
    from src.services import outreach_quality as oq
    from src.services import smart_reply

    provider = getattr(request.app.state, "model_provider", None)
    limit = max(1, min(body.limit, 50))
    async with _session_factory(request)() as session:
        pending = set((await session.execute(
            select(ReplyDraft.lead_id).where(ReplyDraft.status == "pending", ReplyDraft.lead_id.is_not(None))
        )).scalars().all())
        base_query = (select(AcquisitionLead)
                      .where(AcquisitionLead.opt_out.is_(False),
                             AcquisitionLead.lead_status.in_(["NEW", "READY", "FOLLOW_UP", "REPLIED", "INTERESTED"]))
                      .order_by(AcquisitionLead.priority_score.desc().nullslast(), AcquisitionLead.id))
        if body.segment:
            base_query = base_query.where(AcquisitionLead.segment == body.segment)
        made = []
        skipped = {"pending": 0, "no_mobile": 0, "no_free_channel": 0, "quality": 0}
        offset = 0
        examined = 0
        while len(made) < limit and examined < 2000:
            leads = (await session.execute(base_query.offset(offset).limit(200))).scalars().all()
            offset += 200
            if not leads:
                break
            for lead in leads:
                if len(made) >= limit or examined >= 2000:
                    break
                examined += 1
                if lead.id in pending:
                    skipped["pending"] += 1
                    continue
                channel = oq.pick_channel(lead)  # WhatsApp only if the lead asked; else email; else none
                if body.channel and channel != body.channel:
                    channel = None
                if channel == "whatsapp" and not body.channel and not _outreach_recipient(lead, "whatsapp"):
                    # Introduced/imported lead without a usable mobile: fall back to a
                    # valid email instead of dropping the lead as no_mobile.
                    from src.services.lead_normalize import is_valid_email

                    channel = "email" if is_valid_email(lead.email) else None
                if channel is None:
                    skipped["no_free_channel"] += 1
                    continue
                if not _outreach_recipient(lead, channel):
                    skipped["no_mobile"] += 1
                    continue
                variant = determine_variant(lead)
                text = generate_message(lead, variant=variant, lang="en" if body.lang == "en" else "ar")["message"]
                try:
                    draft = await _queue_outreach(session, lead, text, channel, variant, provider=provider)
                except HTTPException:
                    skipped["quality"] += 1
                    continue
                made.append(smart_reply.draft_to_dict(draft))
        await session.commit()
    return {"prepared": len(made), "examined": examined, "skipped": skipped, "drafts": made}


# ---------------------------------------------------------------------------
# API — campaigns
# ---------------------------------------------------------------------------

class CampaignRequest(BaseModel):
    size: int = DEFAULT_BATCH_SIZE
    name: Optional[str] = None


@router.get("/api/acquisition/campaigns", dependencies=[Depends(require_owner)])
async def sales_list_campaigns(request: Request):
    async with _session_factory(request)() as session:
        campaigns = (
            await session.execute(select(Campaign).order_by(Campaign.batch_no.desc()))
        ).scalars().all()
        counts = dict(
            (await session.execute(
                select(CampaignLead.campaign_id, func.count()).group_by(CampaignLead.campaign_id)
            )).all()
        )
    return {"campaigns": [
        {
            "id": str(c.id),
            "name": c.name,
            "batch_no": c.batch_no,
            "status": c.status,
            "count": counts.get(c.id, 0),
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in campaigns
    ]}


@router.post("/api/acquisition/campaigns", dependencies=[Depends(require_owner)])
async def sales_create_campaign(request: Request, body: CampaignRequest):
    size = max(1, min(body.size or DEFAULT_BATCH_SIZE, 500))
    async with _session_factory(request)() as session:
        campaign = await build_campaign(session, size=size, name=body.name)
        payload = await campaign_payload(session, campaign)
        await export_campaign_json(session, campaign)
    return {"success": True, "campaign": {k: payload[k] for k in ("id", "name", "batch_no", "status", "count")}}


@router.get("/api/acquisition/campaigns/{campaign_id}", dependencies=[Depends(require_owner)])
async def sales_campaign_detail(request: Request, campaign_id: str):
    async with _session_factory(request)() as session:
        campaign = (
            await session.execute(select(Campaign).where(Campaign.id == _uuid(campaign_id)))
        ).scalar_one_or_none()
        if not campaign:
            raise HTTPException(404, "Campaign not found")
        payload = await campaign_payload(session, campaign)
    return payload


@router.get("/api/acquisition/campaigns/{campaign_id}/export.csv", dependencies=[Depends(require_owner)])
async def sales_campaign_csv(request: Request, campaign_id: str):
    async with _session_factory(request)() as session:
        campaign = (
            await session.execute(select(Campaign).where(Campaign.id == _uuid(campaign_id)))
        ).scalar_one_or_none()
        if not campaign:
            raise HTTPException(404, "Campaign not found")
        content = await campaign_csv(session, campaign)
    return PlainTextResponse(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="campaign_{campaign.batch_no:03d}.csv"'},
    )


@router.post("/api/acquisition/import", dependencies=[Depends(require_owner)])
async def sales_import_lead_source(
    request: Request,
    file: UploadFile = File(...),
    campaign: int = Form(0),
):
    """Owner-gated, idempotent lead-source import (same pipeline as import_leads.py).

    Accepts the historical invoices/quotations .xlsx (or .csv) and persists the
    normalized leads into the production database, optionally building the next
    campaign batch of `campaign` leads. No messages are sent here.
    """
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm", ".csv", ".txt")):
        raise HTTPException(415, "يُقبل فقط ملفات .xlsx أو .csv")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "الملف كبير جداً (الحد الأقصى 25MB)")

    suffix = Path(file.filename).suffix or ".xlsx"
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(data)
        tmp.close()
        raw = lead_importer.extract_records(tmp.name)
        leads = lead_importer.build_leads(raw)
        stats = lead_importer.compute_stats(raw, leads)
        if not leads:
            return {"imported": 0, "created": 0, "updated": 0, "stats": stats}
        async with _session_factory(request)() as session:
            created, updated = await lead_importer.persist_leads(session, leads)
        result = {
            "imported": len(leads),
            "created": created,
            "updated": updated,
            "stats": stats,
        }
        if campaign:
            from src.services.lead_campaigns import build_campaign

            size = max(1, min(campaign, 500))
            async with _session_factory(request)() as session:
                batch = await build_campaign(session, size=size)
            result["campaign"] = {
                "id": str(batch.id),
                "batch_no": batch.batch_no,
                "target": size,
            }
        return result
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass

"""Drain ``company_tasks`` that the CEO brain queues and nobody else executes.

The brain promotes observable work into ``company_tasks`` with status
``queued``. Nothing in the process claimed those rows, so a task such as
"Qualify N new/ready leads" stayed queued indefinitely.

This runner is the missing consumer. It is deliberately narrow:

* Qualification writes a count-only report and, for at most five recent
  inbound enquiries, a draft in the existing campaign tables.
* Qualification is count-only. The outreach executor (owner decision
  2026-12-12) sends WhatsApp to READY / due follow-up leads on the
  owner-approved introduced list, records sent_at / awaiting_template per
  lead, and moves sent leads to CONTACTED.
* ``opt_out`` / DO_NOT_CONTACT always block sending.
* A task with no safe handler is marked ``escalated`` with an explicit
  blocker instead of sitting in ``queued``.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select, update

from src.utils.logger import get_logger

logger = get_logger(__name__)

MAX_TASKS_PER_RUN = 25
DRAFT_CAP = 5
INBOUND_SOURCES = frozenset({"website", "consult_assistant", "assistant"})

_QUALIFY_LEARNING = (
    "أُنجز تقرير التأهيل دون تغيير حالة أي عميل ودون إرسال. "
    "المسودات، إن وُجدت، لطلبات واردة فقط وبحد خمسة، وتنتظر موافقة المالك قبل أي إرسال. "
    "سجلات الاستيراد وغياب إلغاء الاشتراك ليسا إذناً بالتسويق."
)
_BLOCKED_LEARNING = (
    "لا يوجد منفّذ آمن لهذه المهمة. لم يُرسَل شيء ولم تُغيَّر بيانات العملاء. تحتاج قرار المالك."
)
_DENIED_LEARNING = (
    "سياسة الوكيل لا تسمح بالعمل الداخلي لهذه المهمة. لم يُرسَل شيء ولم تُغيَّر بيانات العملاء."
)
_FAILED_LEARNING = "تعذّر تنفيذ المهمة. لم يُرسَل شيء ولم تُغيَّر بيانات العملاء."


def handler_for(task) -> str:
    evidence = task.evidence or {}
    explicit = str(evidence.get("handler") or "").strip()
    if explicit in ("qualify_new_ready", "send_outreach_batch"):
        return explicit
    title = (task.title or "").strip().lower()
    if title.startswith("qualify ") or "new/ready leads" in title:
        return "qualify_new_ready"
    if (
        "contact_lead" in title or "send outreach" in title or "outreach batch" in title
        or "due follow" in title or "follow-up" in title or "followup" in title
        or "إرسال" in (task.title or "") or "متابعة" in (task.title or "")
    ):
        return "send_outreach_batch"
    return ""


async def run_queued_tasks(session_factory, *, governance=None, limit: int = MAX_TASKS_PER_RUN) -> dict:
    """Claim queued company tasks and finish or escalate each one."""
    completed = escalated = failed = 0
    reports: list[dict] = []
    for _ in range(limit):
        task_id = await _claim_next(session_factory)
        if task_id is None:
            break
        outcome = await _execute_one(session_factory, task_id, governance)
        reports.append(outcome)
        status = outcome.get("status")
        if status == "completed":
            completed += 1
        elif status == "escalated":
            escalated += 1
        else:
            failed += 1
    return {
        "claimed": len(reports),
        "completed": completed,
        "escalated": escalated,
        "failed": failed,
        "tasks": reports,
    }


async def _claim_next(session_factory) -> UUID | None:
    from src.models import Task

    # PostgreSQL workers skip locked rows. SQLite serializes the UPDATE.
    candidate = (
        select(Task.id)
        .where(Task.status == "queued", ~Task.key.like("funnel:%"))
        .order_by(Task.priority.desc(), Task.created_at.asc(), Task.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    async with session_factory() as session:
        task_id = (
            await session.execute(
                update(Task)
                .where(Task.id == candidate.scalar_subquery(), Task.status == "queued")
                .values(status="running")
                .returning(Task.id)
            )
        ).scalar_one_or_none()
        await session.commit()
        return task_id


async def _execute_one(session_factory, task_id: UUID, governance) -> dict:
    from src.models import Task

    async with session_factory() as session:
        task = await session.get(Task, task_id)
        if task is None:
            return {"status": "failed", "blocker_code": "missing"}
        key = task.key
        if task.status != "running":
            return {"key": key, "status": "failed", "blocker_code": "claim_lost"}
        try:
            handler = handler_for(task)
            if handler == "send_outreach_batch":
                allowed = governance is None or (
                    await governance.authorize(task.owner_agent or "sales_closer", "external")
                ).get("allowed")
                if allowed:
                    payload = await _send_outreach(session, task)
                else:
                    payload = {
                        "status": "escalated",
                        "learning": _DENIED_LEARNING,
                        "result": {
                            "handler": handler,
                            "blocker_code": "policy_denied",
                            "sent": 0,
                            "lead_status_changed": 0,
                        },
                    }
            elif handler == "qualify_new_ready":
                allowed = governance is None or (
                    await governance.authorize(task.owner_agent or "sales_closer", "internal")
                ).get("allowed")
                if allowed:
                    payload = await _qualify(session, task)
                else:
                    payload = {
                        "status": "escalated",
                        "learning": _DENIED_LEARNING,
                        "result": {
                            "handler": handler,
                            "blocker_code": "policy_denied",
                            "sent": 0,
                            "lead_status_changed": 0,
                        },
                    }
            else:
                payload = {
                    "status": "escalated",
                    "learning": _BLOCKED_LEARNING,
                    "result": {
                        "handler": "none",
                        "blocker_code": "no_executor",
                        "sent": 0,
                        "lead_status_changed": 0,
                    },
                }
            if not await _save_outcome(session, task_id, payload):
                return {"key": key, "status": "failed", "blocker_code": "claim_lost"}
        except Exception as exc:  # noqa: BLE001 - one task must not stall the drain
            await session.rollback()
            logger.warning("company task failed", error_type=type(exc).__name__)
            failure = {
                "status": "failed",
                "learning": _FAILED_LEARNING,
                "result": {
                    "blocker_code": "executor_error",
                    "error_type": type(exc).__name__,
                    "sent": 0,
                    "lead_status_changed": 0,
                },
            }
            saved = await _save_outcome(session, task_id, failure)
            blocker = "executor_error" if saved else "claim_lost"
            return {"key": key, "status": "failed", "blocker_code": blocker}
        return {
            "key": key,
            "status": payload["status"],
            "blocker_code": payload["result"].get("blocker_code"),
            "drafts_prepared": payload["result"].get("drafts_prepared", 0),
            "sent": payload["result"].get("sent", 0),
        }


async def _save_outcome(session, task_id: UUID, payload: dict) -> bool:
    from src.models import Task

    saved = (
        await session.execute(
            update(Task)
            .where(Task.id == task_id, Task.status == "running")
            .values(**payload)
            .returning(Task.id)
        )
    ).scalar_one_or_none()
    if saved is None:
        await session.rollback()
        return False
    await session.commit()
    return True


async def _qualify(session, task) -> dict:
    """Count the new/ready pool and draft at most five inbound enquiries."""
    from src.models import AcquisitionLead, Campaign, CampaignLead
    from src.services.lead_normalize import is_valid_email, is_valid_phone
    from src.services.lead_outreach import generate_message

    rows = (
        await session.execute(
            select(
                AcquisitionLead.id,
                AcquisitionLead.source,
                AcquisitionLead.opt_out,
                AcquisitionLead.email,
                AcquisitionLead.phone,
                AcquisitionLead.priority_score,
            ).where(AcquisitionLead.lead_status.in_(("NEW", "READY")))
        )
    ).all()

    new_or_ready = len(rows)
    opt_out = 0
    inbound = 0
    reachable = 0
    eligible: list[tuple] = []
    for lead_id, source, opted_out, email, phone, score in rows:
        if opted_out:
            opt_out += 1
        can_reach = is_valid_email(email) or is_valid_phone(phone)
        if can_reach:
            reachable += 1
        is_inbound = (source or "") in INBOUND_SOURCES
        if is_inbound:
            inbound += 1
        if is_inbound and not opted_out and can_reach:
            eligible.append((int(score or 0), lead_id))

    eligible.sort(key=lambda item: item[0], reverse=True)
    chosen = [lead_id for _score, lead_id in eligible[:DRAFT_CAP]]

    drafts_prepared = 0
    campaign_id = None
    if chosen:
        name = f"owner-review:{task.key}"
        campaign = (
            await session.execute(select(Campaign).where(Campaign.name == name))
        ).scalars().first()
        if campaign is None:
            batch_no = (
                await session.execute(select(func.max(Campaign.batch_no)))
            ).scalar_one_or_none()
            campaign = Campaign(
                name=name,
                batch_no=int(batch_no or 0) + 1,
                description="Inbound enquiry drafts awaiting owner approval. Nothing is sent.",
                status="awaiting_owner_approval",
            )
            session.add(campaign)
            await session.flush()
        campaign_id = str(campaign.id)
        already = set(
            (
                await session.execute(
                    select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign.id)
                )
            ).scalars().all()
        )
        for lead_id in chosen:
            if lead_id in already:
                continue
            lead = await session.get(AcquisitionLead, lead_id)
            if lead is None or lead.lead_status not in ("NEW", "READY") or lead.opt_out:
                continue
            if (lead.source or "") not in INBOUND_SOURCES:
                continue
            draft = generate_message(lead)
            session.add(
                CampaignLead(
                    campaign_id=campaign.id,
                    lead_id=lead.id,
                    segment=lead.segment,
                    message_variant=draft["variant"],
                    message_text=draft["message"],
                    status="DRAFT",
                )
            )
            drafts_prepared += 1

    blocker = "drafts_await_owner" if drafts_prepared else "no_consented_outreach"
    return {
        "status": "completed",
        "learning": _QUALIFY_LEARNING,
        "result": {
            "handler": "qualify_new_ready",
            "blocker_code": blocker,
            "counts": {
                "new_or_ready": new_or_ready,
                "opt_out": opt_out,
                "inbound": inbound,
                "cold": new_or_ready - inbound,
                "reachable": reachable,
                "eligible_inbound": len(eligible),
            },
            "drafts_prepared": drafts_prepared,
            "draft_cap": DRAFT_CAP,
            "campaign_id": campaign_id,
            "sent": 0,
            "lead_status_changed": 0,
        },
    }


# ---------------------------------------------------------------------------
# Outreach sending executor (owner decision 2026-12-12)
#
# Al-Qareen / the team sends; the owner does not send manually. This handler
# takes READY (or due follow-up) leads on the owner-approved introduced list,
# builds each lead's demo (sector-tailored, standard when sector unknown),
# and sends via wa_templates.send_business_initiated (free text inside the
# 24h window, Meta-approved template outside it). Opt-out / DO_NOT_CONTACT
# always block; the daily cap and per-lead cooldown are enforced here as
# well as in whatsapp_sender. When no approved template exists yet the lead
# is recorded as awaiting_template instead of being marked contacted.

_SEND_LEARNING = "نفّذ القرين/الفريق الإرسال وسجّل النتيجة لكل عميل في اللوحة."
_SEND_BATCH_CAP = 200


async def _sent_today_count(session) -> int:
    from datetime import UTC, datetime, time

    from src.models import OutboundMessage

    start = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
    return int((await session.execute(
        select(func.count(OutboundMessage.id)).where(
            OutboundMessage.channel == "whatsapp",
            OutboundMessage.status == "sent",
            OutboundMessage.sent_at >= start,
        )
    )).scalar_one() or 0)


async def _lead_cooldown_active(session, lead_id, hours: int) -> bool:
    from datetime import UTC, datetime, timedelta

    from src.models import OutboundMessage

    last = (await session.execute(
        select(func.max(OutboundMessage.sent_at)).where(
            OutboundMessage.lead_id == lead_id,
            OutboundMessage.channel == "whatsapp",
            OutboundMessage.status == "sent",
        )
    )).scalar_one_or_none()
    if last is None:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return datetime.now(UTC) - last < timedelta(hours=hours)


async def _send_outreach(session, task) -> dict:
    from datetime import UTC, datetime

    from src.config.settings import get_settings
    from src.models import AcquisitionLead, LeadEvent
    from src.services import lead_demo, outreach_quality as oq, wa_templates
    from src.services.lead_normalize import is_valid_phone, normalize_phone
    from src.services.lead_outreach import generate_message

    evidence = task.evidence or {}
    followups_only = bool(evidence.get("followups_only")) or "follow" in (task.title or "").lower()
    limit = min(int(evidence.get("limit") or _SEND_BATCH_CAP), _SEND_BATCH_CAP)
    introducer = str(evidence.get("introducer_name") or "").strip()
    settings = get_settings()
    daily_cap = int(getattr(settings, "whatsapp_daily_auto_limit", 200) or 200)
    cooldown_hours = int(getattr(settings, "whatsapp_lead_cooldown_hours", 12) or 12)

    statuses = ("FOLLOW_UP", "CONTACTED") if followups_only else ("READY", "NEW")
    query = (
        select(AcquisitionLead)
        .where(
            AcquisitionLead.lead_status.in_(statuses),
            AcquisitionLead.opt_out.is_(False),
        )
        .order_by(AcquisitionLead.priority_score.desc(), AcquisitionLead.created_at.asc())
        .limit(limit * 3)
    )
    lead_ids = evidence.get("lead_ids") or []
    if lead_ids:
        ids = []
        for raw_id in lead_ids:
            try:
                ids.append(UUID(str(raw_id)))
            except (ValueError, TypeError):
                continue
        if ids:
            query = select(AcquisitionLead).where(AcquisitionLead.id.in_(ids))
    leads = list((await session.execute(query)).scalars().all())

    sent = awaiting_template = skipped = 0
    sent_today = await _sent_today_count(session)
    now = datetime.now(UTC)
    for lead in leads:
        if sent >= limit:
            break
        if (lead.lead_status or "") == "DO_NOT_CONTACT" or lead.opt_out:
            skipped += 1
            continue
        phone = normalize_phone(lead.phone) or lead.phone
        if not phone or not is_valid_phone(phone) or not oq.whatsapp_allowed(lead):
            skipped += 1
            continue
        if sent_today >= daily_cap:
            break
        if await _lead_cooldown_active(session, lead.id, cooldown_hours):
            skipped += 1
            continue

        segment = (lead.segment or "unknown").strip().lower()
        sector_known = segment not in ("", "unknown")
        demo_url = await lead_demo.ensure_demo(session, lead)
        draft = generate_message(lead)
        text = draft["message"]
        if demo_url:
            text = lead_demo.with_demo_line(text, demo_url)
        company = oq.clean_company_name(lead.company_name or "")["name"] or (lead.company_name or "فريقكم")
        raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
        who = introducer or str(raw.get("introduced_by") or "").strip() or "أحد شركائنا"
        if sector_known:
            purpose = "outreach_sector"
            params = [company, who, lead_demo._SECTOR_AR.get(segment, segment)]
        else:
            purpose = "outreach_standard"
            params = [company, who]
        result = await wa_templates.send_business_initiated(
            session, phone=phone, purpose=purpose, text=text, params=params, lead_id=lead.id,
        )
        before = lead.lead_status
        if result.get("ok"):
            sent += 1
            sent_today += 1
            lead.lead_status = "CONTACTED"
            lead.outreach_status = "SENT"
            lead.last_contacted_at = now
            lead.last_message = text[:2000]
            raw["sent_at"] = now.isoformat()
            raw.pop("awaiting_template", None)
            lead.raw_data = raw
            session.add(LeadEvent(
                lead_id=lead.id, event_type="outreach_sent", status_before=before,
                status_after="CONTACTED", channel="whatsapp", message=text[:2000],
                note=f"executor=company_task_runner path={result.get('path')} demo={demo_url or '-'}",
            ))
        else:
            # No approved Meta template / WhatsApp not configured yet: record
            # awaiting_template; never mark the lead contacted without an ack.
            awaiting_template += 1
            raw["awaiting_template"] = {
                "purpose": purpose, "reason": str(result.get("reason") or "")[:200],
                "at": now.isoformat(),
            }
            lead.raw_data = raw
            session.add(LeadEvent(
                lead_id=lead.id, event_type="outreach_awaiting_template",
                status_before=before, status_after=before, channel="whatsapp",
                message=text[:2000],
                note=f"executor=company_task_runner reason={str(result.get('reason') or '')[:200]}",
            ))
        await session.flush()

    blocker = None
    if sent == 0 and awaiting_template:
        blocker = "awaiting_template"
    elif sent == 0:
        blocker = "no_eligible_leads"
    return {
        "status": "completed",
        "learning": _SEND_LEARNING,
        "result": {
            "handler": "send_outreach_batch",
            "blocker_code": blocker,
            "sent": sent,
            "awaiting_template": awaiting_template,
            "skipped": skipped,
            "lead_status_changed": sent,
            "followups_only": followups_only,
        },
    }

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
  lead, and moves sent leads to CONTACTED. Sending is fail-closed: only an
  explicit ``evidence.handler == "send_outreach_batch"`` task owned by
  ``sales_closer`` with ``evidence.campaign_id`` and
  ``evidence.owner_approved is True`` may send, and only when governance
  authorizes ``external``. A task title alone never triggers sending.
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
_SEND_BLOCKED_LEARNING = (
    "لم يُرسَل شيء: إرسال الحملة يحتاج حوكمة مفعّلة، وحملة معتمدة من المالك "
    "(campaign_id و owner_approved)، ووكيل sales_closer بسياسة external مسموحة."
)
# The only agent allowed to send outreach. No defaulting: a send task owned
# by anyone else (or nobody) is denied, never silently reassigned.
SENDING_AGENT = "sales_closer"


def handler_for(task) -> str:
    """Resolve a task's handler.

    Sending is never inferred from a title: follow-up / متابعة / إرسال /
    "send outreach" titles do not convert a task into a send. Only an
    explicit ``evidence.handler == "send_outreach_batch"`` (set deliberately
    with campaign evidence) reaches the outreach executor. Qualification
    keeps its historical title match because it is count/draft only.
    """
    evidence = task.evidence or {}
    explicit = str(evidence.get("handler") or "").strip()
    if explicit in ("qualify_new_ready", "send_outreach_batch"):
        return explicit
    title = (task.title or "").strip().lower()
    if title.startswith("qualify ") or "new/ready leads" in title:
        return "qualify_new_ready"
    return ""


def _escalated(handler: str, blocker_code: str, learning: str, **extra) -> dict:
    return {
        "status": "escalated",
        "learning": learning,
        "result": {
            "handler": handler,
            "blocker_code": blocker_code,
            "sent": 0,
            "lead_status_changed": 0,
            **extra,
        },
    }


async def _send_blocker(task, governance) -> str | None:
    """Fail-closed gate for sending; returns a blocker_code or None.

    No policy is auto-seeded here: the owner seeds the ``sales_closer``
    policy deliberately through the existing governance endpoint. Until
    then ``authorize`` denies/escalates and nothing sends.
    """
    if governance is None:
        return "governance_unavailable"
    evidence = task.evidence or {}
    if not evidence.get("campaign_id") or evidence.get("owner_approved") is not True:
        return "missing_campaign_authorization"
    if (task.owner_agent or "") != SENDING_AGENT:
        return "policy_denied"
    allowed = (await governance.authorize(SENDING_AGENT, "external")).get("allowed")
    return None if allowed else "policy_denied"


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

    key = None
    try:
        async with session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                return {"status": "failed", "blocker_code": "missing"}
            key = task.key
            if task.status != "running":
                return {"key": key, "status": "failed", "blocker_code": "claim_lost"}
            handler = handler_for(task)
            if handler == "send_outreach_batch":
                blocker = await _send_blocker(task, governance)
                if blocker is not None:
                    learning = _DENIED_LEARNING if blocker == "policy_denied" else _SEND_BLOCKED_LEARNING
                    payload = _escalated(handler, blocker, learning)
                    if not await _save_outcome(session, task_id, payload):
                        return {"key": key, "status": "failed", "blocker_code": "claim_lost", "sent": 0}
                    return _outcome_report(key, payload)
                # Snapshot, then close this session: the executor commits
                # per lead in its own sessions, and must not hold this
                # transaction (or a stale task row) open across sends.
                snapshot = {
                    "key": task.key,
                    "title": task.title,
                    "owner_agent": task.owner_agent,
                    "evidence": dict(task.evidence or {}),
                }
            elif handler == "qualify_new_ready":
                allowed = governance is None or (
                    await governance.authorize(task.owner_agent or "sales_closer", "internal")
                ).get("allowed")
                if allowed:
                    payload = await _qualify(session, task)
                else:
                    payload = _escalated(handler, "policy_denied", _DENIED_LEARNING)
                if not await _save_outcome(session, task_id, payload):
                    return {"key": key, "status": "failed", "blocker_code": "claim_lost", "sent": 0}
                return _outcome_report(key, payload)
            else:
                payload = _escalated("none", "no_executor", _BLOCKED_LEARNING)
                if not await _save_outcome(session, task_id, payload):
                    return {"key": key, "status": "failed", "blocker_code": "claim_lost", "sent": 0}
                return _outcome_report(key, payload)
        payload = await _send_outreach(session_factory, snapshot)
        async with session_factory() as session:
            if not await _save_outcome(session, task_id, payload):
                # Owner cancelled mid-batch: per-lead sends already
                # committed stay sent (and claimed); report the true count.
                return {
                    "key": key,
                    "status": "failed",
                    "blocker_code": "claim_lost",
                    "sent": payload["result"].get("sent", 0),
                }
        return _outcome_report(key, payload)
    except Exception as exc:  # noqa: BLE001 - one task must not stall the drain
        # Any uncommitted work in the failed session rolled back when it
        # closed; per-lead sends that already committed stay committed.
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
        async with session_factory() as session:
            saved = await _save_outcome(session, task_id, failure)
        blocker = "executor_error" if saved else "claim_lost"
        return {"key": key, "status": "failed", "blocker_code": blocker}


def _outcome_report(key, payload: dict) -> dict:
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
# 24h window, Meta-approved template outside it, record_fallback=False so
# batch failures never create manual-fallback rows). Opt-out /
# DO_NOT_CONTACT always block; the daily cap and per-lead cooldown are
# enforced here as well as in whatsapp_sender. Each lead is isolated in its
# own transaction and claimed (committed) before its send; the kill switch
# (automation pause / WhatsApp channel off) is checked before the batch and
# before every lead. When no approved template exists yet the lead is
# recorded as awaiting_template instead of being marked contacted, and its
# claim is released so a later run can retry once a template is approved.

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


def _failure_code(reason: str) -> str:
    """Map a wa_templates failure reason to a stable, distinguishable code."""
    r = (reason or "").lower()
    if "no phone" in r or "no_phone" in r:
        return "no_phone"
    if "not configured" in r:
        return "whatsapp_not_configured"
    if "no approved template" in r or "awaiting_template" in r or "outside 24h" in r:
        return "awaiting_template"
    return "provider_failed"


# Definitive non-sends: the provider never accepted a message, so the
# idempotency claim is released and a later run (template approved, WhatsApp
# configured, phone fixed) may retry the same campaign. Provider failures and
# exceptions keep the claim: the outcome is unknown and must never auto-resend.
_RELEASE_CLAIM_CODES = frozenset({"awaiting_template", "whatsapp_not_configured", "no_phone", "awaiting_demo"})


async def _stop_reason(session) -> str | None:
    """Kill switch: owner pause or WhatsApp channel off stops the batch."""
    from src.services import automation_switch, smart_reply

    if await automation_switch.is_paused(session):
        return "automation_paused"
    if await smart_reply.get_mode(session, "whatsapp") == "off":
        return "channel_off"
    return None


async def _record_lead_failure(
    session_factory, lead_id, *, campaign_id: str, code: str, purpose: str,
    reason: str, message: str = "",
) -> None:
    """Persist a per-lead failure in its own transaction.

    Releases the campaign claim for definitive non-sends; keeps it (marked
    ``unknown``) when the provider outcome is unknown.
    """
    from datetime import UTC, datetime

    from src.models import AcquisitionLead, LeadEvent

    now = datetime.now(UTC)
    async with session_factory() as session:
        lead = await session.get(AcquisitionLead, lead_id)
        if lead is None:
            return
        raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
        raw["outreach_failure"] = {
            "code": code, "purpose": purpose, "reason": str(reason or "")[:200],
            "at": now.isoformat(),
        }
        if code == "awaiting_template":
            raw["awaiting_template"] = {
                "purpose": purpose, "reason": str(reason or "")[:200], "at": now.isoformat(),
            }
        claims = raw.get("outreach_claims") if isinstance(raw.get("outreach_claims"), dict) else {}
        if campaign_id in claims and isinstance(claims[campaign_id], dict):
            if code in _RELEASE_CLAIM_CODES:
                claims[campaign_id] = {
                    **claims[campaign_id], "status": "released", "code": code,
                    "released_at": now.isoformat(),
                }
            else:
                claims[campaign_id] = {**claims[campaign_id], "status": "unknown", "code": code}
            raw["outreach_claims"] = claims
        lead.raw_data = raw
        session.add(LeadEvent(
            lead_id=lead.id,
            event_type="outreach_awaiting_template" if code == "awaiting_template" else "outreach_failed",
            status_before=lead.lead_status, status_after=lead.lead_status,
            channel="whatsapp", message=(message or "")[:2000],
            note=f"executor=company_task_runner code={code} reason={str(reason or '')[:200]}",
        ))
        await session.commit()


async def _send_outreach(session_factory, task) -> dict:
    """Send one owner-approved campaign, isolated per lead.

    Each lead runs in its own session and commits independently, so a later
    lead's failure never rolls back an earlier lead's send. Before any send
    the lead is claimed in ``raw_data.outreach_claims[campaign_id]`` and that
    claim is committed; an existing (unreleased) claim skips the lead and is
    never auto-resent, because its outcome may be unknown.
    """
    from datetime import UTC, datetime

    from src.config.settings import get_settings
    from src.models import AcquisitionLead, LeadEvent
    from src.services import lead_demo, outreach_quality as oq, wa_templates, whatsapp_sender
    from src.services.lead_normalize import is_valid_phone, normalize_phone
    from src.services.lead_outreach import generate_message

    evidence = task.get("evidence") if isinstance(task, dict) else (task.evidence or {})
    evidence = evidence or {}
    campaign_id = str(evidence.get("campaign_id") or "")
    followups_only = bool(evidence.get("followups_only"))
    limit = min(int(evidence.get("limit") or _SEND_BATCH_CAP), _SEND_BATCH_CAP)
    introducer = str(evidence.get("introducer_name") or "").strip()
    settings = get_settings()
    daily_cap = int(getattr(settings, "whatsapp_daily_auto_limit", 200) or 200)
    cooldown_hours = int(getattr(settings, "whatsapp_lead_cooldown_hours", 12) or 12)

    sent = awaiting_template = awaiting_demo = skipped = already_claimed = 0
    failures_by_code: dict[str, int] = {}

    def _result(status: str, blocker) -> dict:
        return {
            "status": status,
            "learning": _SEND_LEARNING if status == "completed" else _SEND_BLOCKED_LEARNING,
            "result": {
                "handler": "send_outreach_batch",
                "blocker_code": blocker,
                "campaign_id": campaign_id,
                "sent": sent,
                "awaiting_template": awaiting_template,
                "awaiting_demo": awaiting_demo,
                "skipped": skipped,
                "already_claimed": already_claimed,
                "failures_by_code": failures_by_code,
                "lead_status_changed": sent,
                "followups_only": followups_only,
            },
        }

    # Preflight, before touching any lead: kill switch, then configuration.
    # WhatsApp not configured escalates the whole batch instead of burning
    # a claim/failure record on every lead.
    async with session_factory() as session:
        stop = await _stop_reason(session)
        if stop:
            return _result("escalated", stop)
        if not whatsapp_sender.is_enabled():
            failures_by_code["whatsapp_not_configured"] = 1
            return _result("escalated", "whatsapp_not_configured")
        statuses = ("FOLLOW_UP", "CONTACTED") if followups_only else ("READY", "NEW")
        query = (
            select(AcquisitionLead.id)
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
                query = select(AcquisitionLead.id).where(AcquisitionLead.id.in_(ids))
        candidate_ids = list((await session.execute(query)).scalars().all())
        sent_today = await _sent_today_count(session)

    stop = None
    for lead_id in candidate_ids:
        if sent >= limit:
            break
        if sent_today >= daily_cap:
            stop = "daily_cap_reached"
            break
        claimed = False
        purpose = "outreach_standard"
        text = ""
        try:
            async with session_factory() as session:
                # Kill switch is re-checked for every lead, before any claim.
                stop = await _stop_reason(session)
                if stop:
                    break
                lead = (await session.execute(
                    select(AcquisitionLead)
                    .where(AcquisitionLead.id == lead_id)
                    .with_for_update()
                )).scalar_one_or_none()
                if lead is None or (lead.lead_status or "") == "DO_NOT_CONTACT" or lead.opt_out:
                    skipped += 1
                    continue
                raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
                claims = raw.get("outreach_claims") if isinstance(raw.get("outreach_claims"), dict) else {}
                existing = claims.get(campaign_id)
                if isinstance(existing, dict) and existing.get("status") != "released":
                    # Already sent, in flight, or unknown outcome: never resend.
                    already_claimed += 1
                    skipped += 1
                    continue
                if not oq.whatsapp_allowed(lead):
                    skipped += 1
                    continue
                if await _lead_cooldown_active(session, lead.id, cooldown_hours):
                    skipped += 1
                    continue
                segment = (lead.segment or "unknown").strip().lower()
                sector_known = segment in lead_demo._SECTOR_AR
                purpose = "outreach_sector" if sector_known else "outreach_standard"
                phone = normalize_phone(lead.phone) or lead.phone
                if not phone or not is_valid_phone(phone):
                    failures_by_code["no_phone"] = failures_by_code.get("no_phone", 0) + 1
                    await session.rollback()
                    await _record_lead_failure(
                        session_factory, lead_id, campaign_id=campaign_id,
                        code="no_phone", purpose=purpose, reason="no phone",
                    )
                    continue
                demo_url = await lead_demo.ensure_demo(session, lead)
                if not demo_url:
                    # Never send a template with a placeholder demo link.
                    awaiting_demo += 1
                    failures_by_code["awaiting_demo"] = failures_by_code.get("awaiting_demo", 0) + 1
                    await session.rollback()
                    await _record_lead_failure(
                        session_factory, lead_id, campaign_id=campaign_id,
                        code="awaiting_demo", purpose=purpose, reason="demo unavailable",
                    )
                    continue
                draft = generate_message(lead)
                text = lead_demo.with_demo_line(draft["message"], demo_url)
                company = oq.clean_company_name(lead.company_name or "")["name"] or (lead.company_name or "فريقكم")
                raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
                who = introducer or str(raw.get("introduced_by") or "").strip() or "أحد شركائنا"
                if sector_known:
                    params = [company, who, lead_demo._SECTOR_AR[segment], demo_url]
                else:
                    params = [company, who, demo_url]
                before = lead.lead_status
                # Idempotency claim, committed BEFORE the send. This commit
                # also commits a demo built in this session, so the demo
                # link is live before the message carrying it is sent.
                claims = raw.get("outreach_claims") if isinstance(raw.get("outreach_claims"), dict) else {}
                claims[campaign_id] = {
                    "status": "claimed", "purpose": purpose,
                    "at": datetime.now(UTC).isoformat(),
                }
                raw["outreach_claims"] = claims
                lead.raw_data = raw
                await session.commit()
                claimed = True
                await session.refresh(lead)
                result = await wa_templates.send_business_initiated(
                    session, phone=phone, purpose=purpose, text=text, params=params,
                    lead_id=lead.id, record_fallback=False,
                )
                if result.get("ok"):
                    now = datetime.now(UTC)
                    sent += 1
                    sent_today += 1
                    lead.lead_status = "CONTACTED"
                    lead.outreach_status = "SENT"
                    lead.last_contacted_at = now
                    lead.last_message = text[:2000]
                    raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
                    raw["sent_at"] = now.isoformat()
                    raw.pop("awaiting_template", None)
                    raw.pop("outreach_failure", None)
                    claims = raw.get("outreach_claims") if isinstance(raw.get("outreach_claims"), dict) else {}
                    if isinstance(claims.get(campaign_id), dict):
                        claims[campaign_id] = {
                            **claims[campaign_id], "status": "sent", "sent_at": now.isoformat(),
                        }
                        raw["outreach_claims"] = claims
                    lead.raw_data = raw
                    session.add(LeadEvent(
                        lead_id=lead.id, event_type="outreach_sent", status_before=before,
                        status_after="CONTACTED", channel="whatsapp", message=text[:2000],
                        note=f"executor=company_task_runner path={result.get('path')} demo={demo_url}",
                    ))
                    await session.commit()
                else:
                    reason = str(result.get("reason") or "")
                    code = _failure_code(reason)
                    failures_by_code[code] = failures_by_code.get(code, 0) + 1
                    if code == "awaiting_template":
                        awaiting_template += 1
                    await session.rollback()
                    await _record_lead_failure(
                        session_factory, lead_id, campaign_id=campaign_id,
                        code=code, purpose=purpose, reason=reason, message=text,
                    )
        except Exception as exc:  # noqa: BLE001 - one lead must not stall or roll back the batch
            logger.warning("outreach lead failed", error_type=type(exc).__name__)
            code = "provider_failed" if claimed else "executor_error"
            failures_by_code[code] = failures_by_code.get(code, 0) + 1
            try:
                await _record_lead_failure(
                    session_factory, lead_id, campaign_id=campaign_id, code=code,
                    purpose=purpose, reason=type(exc).__name__, message=text,
                )
            except Exception:  # noqa: BLE001 - claim (if any) stays; move on
                logger.warning("outreach failure record failed", lead_id=str(lead_id))
            continue

    if stop in ("automation_paused", "channel_off"):
        return _result("escalated", stop)
    blocker = stop
    if blocker is None and sent == 0 and awaiting_template:
        blocker = "awaiting_template"
    elif blocker is None and sent == 0 and failures_by_code:
        blocker = next(iter(failures_by_code))
    elif blocker is None and sent == 0:
        blocker = "no_eligible_leads"
    return _result("completed", blocker)

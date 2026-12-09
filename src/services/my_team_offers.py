"""Private, portable pre-sale previews and owner-sent acquisition drafts."""
import re
from datetime import datetime, time, timedelta, timezone

from uuid import UUID

from sqlalchemy import func, select

from src.models import AcquisitionLead, AuditLog, Decision, LeadEvent, Payment
from src.services.lean_pod import EVENT, TASK
from src.services.pipeline_report import RIYADH as ZONE

GOAL = "team_workspace.marketing_goal"
SENT = "team_workspace.owner_sent"
MODE = "team_workspace.marketing_control"

SECTORS = (
    (r"wash\s*out|أسطول|مركب|غسيل|fleet", "خدمة الأساطيل", "عدد المركبات", "موقع الخدمة", "طلب عرض للأسطول"),
    (r"أكتال|اكتال|عقار|وحدات|عقاري|aktal|property", "الاستفسارات العقارية", "نوع العقار", "المنطقة المطلوبة", "طلب معاينة"),
    (r"سلة|متجر|تجارة|salla|store|zid", "خدمة المتجر", "نوع الاستفسار", "المنتج أو الخدمة", "متابعة استفسار متجر"),
    (r"عياد|مركز طبي|clinic", "استقبال العيادة", "الخدمة المطلوبة", "الوقت المفضل", "طلب موعد"),
)
GENERAL = ("استقبال الطلبات", "الخدمة المطلوبة", "الأولوية", "طلب متابعة")


def sector(text):
    return next((row[1:] for row in SECTORS if re.search(row[0], text, re.I)), GENERAL)


def infer_preview(brief):
    if re.search(r"ديمو|دينو|عرض تفاعلي|\bdemo\b",brief,re.I):
        return "demo"
    if re.search(r"(?:ول.?د|توليد|أنشئ|جهز|جهّز|ابن|صمم|صمّم|إنشاء)\s+(?:لي\s+)?(?:وكيل|ايجنت|إيجنت)|(?:generate|build|create) (?:an? )?agent",brief,re.I):
        return "agent"
    return "work"


def offer(brief, source):
    name = source.get("client") or "العميل"
    subject, first, second, action = sector(name + " " + brief)
    kind = source["output"]
    return {"kind":"presales", "output":kind, "client":name, "brief":brief,
            "title":("وكيل " if kind == "agent" else "ديمو ") + subject,
            "fields":[first, second], "action":action,
            "system_prompt": f"أنت مساعد {name} في {subject}. النطاق المطلوب هو «{brief}». اجمع {first} ثم {second}. اعرض ملخصاً للعميل. أي سعر أو حجز أو معلومة غير موثقة تُحال إلى المسؤول.",
            "handoff":{"request_type":action,"fields":[first, second],"status":"draft"}}


def outreach(source):
    audience = source["audience"]
    subject, first, second, action = sector(audience)
    step = source.get("day_index", 0) % 3
    copies = [
        f"كيف يتابع فريقكم طلبات {subject}؟ جهّزنا في النرجس تجربة تجمع {first} و{second} في طلب واحد. هل يناسبكم أن أرسل مثالاً على «{action}»؟",
        f"مثال عملي لـ{audience}: يبدأ الزائر بطلب «{action}»، يجيب عن سؤالين، ثم يصل للموظف ملخص جاهز للمتابعة. أي خطوة تستغرق اليوم أطول وقت عندكم؟",
        f"إذا كانت أولوية فريقكم هي {subject}، أقدر أجهز لكم مثالاً باسم المنشأة. ما الخدمة التي تحبون أن يبدأ منها العميل؟",
    ]
    return {"kind":"owner_outreach","audience":audience,"message":copies[step],
            "channel":"بريد تعريفي" if source.get("prospects") else "منشور عضوي", "sender":"owner",
            "prospects":source.get("prospects",[]),
            "goal_ref":source["goal_ref"], "date":source["date"]}


async def find_prospects(session, audience, goal_id):
    from src.services.funnel_callback import outreach_blocked
    from src.services.lead_segmentation import classify
    segment, _ = classify(audience)
    if segment == "unknown":
        return []
    query = select(AcquisitionLead).where(
        AcquisitionLead.segment == segment, AcquisitionLead.opt_out.is_(False),
        AcquisitionLead.lead_status.in_(["NEW","READY","REPLIED","INTERESTED"]),
        AcquisitionLead.email.is_not(None), AcquisitionLead.last_contacted_at.is_(None)).order_by(
            AcquisitionLead.priority_score.desc(), AcquisitionLead.id).limit(50)
    history = await session.scalars(select(AuditLog.changes).where(AuditLog.action == TASK,
        AuditLog.changes["origin"].as_string() == "marketing", AuditLog.changes["case_id"].as_string() == str(goal_id)))
    used = {lead["lead_ref"] for task in history for lead in task.get("source",{}).get("prospects",[])}
    found = []
    for lead in await session.scalars(query):
        if str(lead.id) in used or await outreach_blocked(session,lead,purpose="marketing"):
            continue
        found.append({"lead_ref":str(lead.id), "company":lead.company_name, "segment":segment})
        if len(found) == 3:
            break
    return found


async def company_outcomes(session, metric, start, end):
    """Read the company's verified records without changing a lead or payment."""
    if metric == "qualified":
        first_qualified = func.min(LeadEvent.created_at)
        query = (select(LeadEvent.lead_id)
                 .where(LeadEvent.event_type == "engagement", LeadEvent.channel == "website",
                        LeadEvent.note == "stage=ready")
                 .group_by(LeadEvent.lead_id)
                 .having(first_qualified >= start, first_qualified < end))
        return {str(lead_id) for lead_id in await session.scalars(query)}

    from src.services.payments import is_moyasar_live_test
    rows = await session.execute(select(Decision.reason, Decision.evidence).where(
        Decision.actual == "paid", Decision.status == "resolved",
        Decision.reason.like("payment_ref:%"), Decision.created_at >= start,
        Decision.created_at < end))
    payment_ids = set()
    for reason, evidence in rows:
        ref = (evidence or {}).get("payment_id")
        if ref and reason == f"payment_ref:{ref}":
            try:
                payment_ids.add(UUID(str(ref)))
            except ValueError:
                continue
    cases = set()
    ids = list(payment_ids)
    for offset in range(0, len(ids), 500):
        payments = await session.scalars(select(Payment).where(
            Payment.id.in_(ids[offset:offset + 500]), Payment.status == "paid",
            Payment.is_renewal.is_(False)))
        for payment in payments:
            case = payment.lead_id or payment.project_id
            if case and not is_moyasar_live_test(payment):
                cases.add(str(case))
    return cases


async def goal_snapshot(session, row, now):
    from src.services.my_team_runner import environment
    cfg = row.changes
    since = datetime.fromisoformat(cfg["started_at"])
    ends = datetime.combine(datetime.fromisoformat(cfg["deadline"]).date()+timedelta(days=1), time.min, tzinfo=ZONE)
    kind = {"qualified":"opportunity.qualified", "paid":"payment.verified"}[cfg["metric"]]
    rows = await session.scalars(select(AuditLog.changes).where(
        AuditLog.action == EVENT, AuditLog.changes["event"].as_string() == kind,
        AuditLog.changes["environment"].as_string() == environment(),
        AuditLog.changes["occurred_at"].as_string() >= since.astimezone(timezone.utc).date().isoformat()))
    cases = {event["case_id"] for event in rows if event.get("evidence_ref") and event.get("case_id")
             and event.get("role") == ("IC4" if kind == "opportunity.qualified" else "BILL-IC3")
             and not event.get("is_renewal")
             and since <= datetime.fromisoformat(event["occurred_at"]) < min(ends, now + timedelta(microseconds=1))}
    cases.update(await company_outcomes(session, cfg["metric"], since, min(ends, now + timedelta(microseconds=1))))
    count = len(cases)
    state = "achieved" if count >= cfg["target"] else "expired" if now >= ends else "active"
    control = await session.scalar(select(AuditLog).where(AuditLog.action==MODE, AuditLog.resource_id==row.id)
        .order_by(AuditLog.changes["version"].as_integer().desc()).limit(1))
    return {**cfg, "id":str(row.id), "actual":count, "state":state, "environment":environment(),
            "marketing_active":control.changes["active"] if control else True,
            "control_version":control.changes["version"] if control else 0}


async def latest_goal(session):
    return await session.scalar(select(AuditLog).where(AuditLog.action == GOAL)
                                .order_by(AuditLog.created_at.desc(), AuditLog.changes["started_at"].as_string().desc(), AuditLog.id.desc()).limit(1))


async def plan_day(session, now):
    from src.services.my_team_runner import enqueue
    row = await latest_goal(session)
    if row is None:
        return
    goal = await goal_snapshot(session, row, now)
    if not goal["marketing_active"]:
        return
    today = now.astimezone(ZONE).date()
    started = datetime.fromisoformat(goal["started_at"]).astimezone(ZONE).date()
    from src.services.lean_pod import key
    reference = f"{row.id}/{today}"
    if await session.get(AuditLog,key("auto-task",f"marketing/{reference}/IC2")):
        return
    prospects = await find_prospects(session,goal["audience"],row.id)
    await enqueue(session, role="IC2", brief="تجهيز مادة تسويقية لـ" + goal["audience"], origin="marketing",
                  reference=reference, case_id=row.id, context={"output":"marketing",
                  "audience":goal["audience"], "goal_ref":str(row.id), "date":today.isoformat(),
                  "prospects":prospects, "day_index":(today-started).days})

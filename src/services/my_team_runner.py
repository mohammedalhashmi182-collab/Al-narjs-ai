"""Durable internal work. Each database transaction owns one step and its handoff."""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import aliased

from src.config.settings import settings
from src.models import AuditLog
from src.services.lean_pod import EVENT, RESULT, TASK, key
from src.services.lean_pod_telemetry import SOURCE_ROLES, ZONE, last_closed_week, weekly_report

ROLES = frozenset((*SOURCE_ROLES, "GROWTH-IC5"))
log = logging.getLogger(__name__)


def environment():
    return "production" if settings.environment == "production" else "sandbox"


def record(identity, action, resource_id, data):
    return dict(id=identity, action=action, resource_type="owner_team_workspace",
                resource_id=resource_id, changes=data)


async def enqueue(session, *, role, brief, origin, reference, context=None, project_ref=None,
                  parent=None, case_id=None, prior_artifact=None, payment_ref=None):
    if role not in ROLES:
        raise ValueError("Unknown internal role")
    identity = key("auto-task", f"{origin}/{reference}/{role}")
    payload = {"role": role, "brief": brief[:1800], "mode": "automatic", "origin": origin,
               "case_id": str(case_id or identity), "source": context or {}}
    if parent:
        payload.update(parent_id=str(parent), prior_artifact=prior_artifact or {})
    if project_ref:
        payload["project_ref"] = str(project_ref)
    if payment_ref:
        payload["payment_ref"] = str(payment_ref)
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    await session.execute(insert(AuditLog).values(**record(identity, TASK, identity, payload))
                          .on_conflict_do_nothing(index_elements=["id"]))
    return identity


async def process(session, task):
    from src.services.my_team_roles import handle
    if task["role"] != "GROWTH-IC5":
        return await handle(session, task)
    env = environment()
    rows = await session.scalars(select(AuditLog.changes).where(AuditLog.action == EVENT,
                                 AuditLog.changes["environment"].as_string() == env))
    report = weekly_report(rows, environment=env)
    return "completed", "تقرير الأسبوع المكتمل وتوصياته جاهزة.", report, None


def add_event(session, row, kind, reference):
    identity = key(kind, str(row.id))
    changes = {"event_id": str(identity), "event": kind, "role": row.changes["role"],
               "case_id": str(row.changes.get("case_id") or row.id), "evidence_ref": reference,
               "environment": environment(), "occurred_at": datetime.now(timezone.utc).isoformat()}
    session.add(AuditLog(**record(identity, EVENT, row.id, changes)))


async def run_one(factory):
    result_row = aliased(AuditLog)
    has_result = select(result_row.id).where(result_row.resource_id == AuditLog.id,
                                              result_row.action == RESULT).exists()
    async with factory() as session, session.begin():
        task = await session.scalar(select(AuditLog).where(
            AuditLog.action == TASK, AuditLog.changes["mode"].as_string() == "automatic", ~has_result,
            or_(AuditLog.changes["retry_after"].as_string().is_(None),
                AuditLog.changes["retry_after"].as_string() <= datetime.now(timezone.utc).isoformat())
        ).order_by(AuditLog.created_at, AuditLog.id).limit(1).with_for_update(skip_locked=True))
        if task is None:
            return False
        work = dict(task.changes)
        try:
            async with session.begin_nested():
                status, lesson, artifact, next_role = await process(session, work)
        except (ValueError, TypeError, KeyError) as error:
            log.exception("Internal task data could not be processed: %s", task.id)
            status, lesson, artifact, next_role = ("blocked", "تحتاج بيانات المهمة إلى مراجعة.",
                        {"reason": type(error).__name__, "escalation_to": "owner"}, None)
        except Exception as error:
            log.exception("My Team handler failed: %s", task.id)
            attempts = int(work.get("attempts",0)) + 1
            if attempts < 3:
                retry = datetime.now(timezone.utc) + timedelta(seconds=10 * attempts)
                task.changes = {**work,"attempts":attempts,"retry_after":retry.isoformat()}
                return True
            status, lesson, artifact, next_role = ("blocked","تعذّر التنفيذ بعد ثلاث محاولات.",
                        {"reason":type(error).__name__,"escalation_to":"owner"},None)
        trail = work.get("trail", [])
        if next_role and (next_role not in ROLES or next_role == work["role"] or next_role in trail):
            status, lesson, next_role = "blocked", "توقف التسليم لمنع تكرار دور في المهمة.", None
            artifact["escalation_to"] = "owner"
        evidence = key("auto-result", str(task.id))
        ref = f"result:{evidence}"
        outcome = {"status": status, "evidence_ref": ref, "lesson": lesson, "artifact": artifact,
                   "next_role": next_role, "automatic": True}
        session.add(AuditLog(**record(evidence, RESULT, task.id, outcome)))
        if status != "waiting":
            add_event(session, task, "execution.succeeded" if status == "completed" else "execution.failed", ref)
        if work["role"] == "IC4" and artifact.get("confirmed_engagement") and status == "completed":
            add_event(session, task, "opportunity.qualified", ref)
        if next_role and status == "completed":
            child_id = await enqueue(session, role=next_role, brief=work["brief"], origin="handoff",
                           reference=str(task.id), context=work.get("source"), project_ref=work.get("project_ref"),
                           payment_ref=work.get("payment_ref"), parent=task.id, case_id=work.get("case_id",task.id),
                           prior_artifact=artifact)
            child = await session.get(AuditLog, child_id)
            child.changes = {**child.changes, "trail": [*trail, work["role"]]}
        return True


async def worker(factory):
    scheduled = None
    next_campaign_check = 0.0
    while True:
        try:
            now = datetime.now(ZONE)
            closed_week = last_closed_week(now)
            report_due = datetime.combine(closed_week + timedelta(days=7), time(9), tzinfo=ZONE)
            week = closed_week.isoformat()
            if now >= report_due and scheduled != week:
                async with factory() as session, session.begin():
                    await enqueue(session, role="GROWTH-IC5", brief="تقرير آخر أسبوع مكتمل بتوقيت الرياض",
                                  origin="weekly", reference=week)
                scheduled = week
            clock = asyncio.get_running_loop().time()
            if clock >= next_campaign_check:
                from src.services.my_team_offers import plan_day
                async with factory() as session, session.begin():
                    await plan_day(session, datetime.now(timezone.utc))
                next_campaign_check = clock + 60
            if await run_one(factory):
                await asyncio.sleep(0)
                continue
        except Exception:
            log.exception("My Team worker will retry")
        await asyncio.sleep(3)


@asynccontextmanager
async def running(factory):
    job = asyncio.create_task(worker(factory), name="owner-my-team")
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from src.utils.logger import get_logger

logger = get_logger(__name__)


async def execute_schedule(session, schedule_id) -> dict:
    from src.models import Schedule

    if not isinstance(schedule_id, UUID):
        schedule_id = UUID(str(schedule_id))
    result = await session.execute(select(Schedule).where(Schedule.id == schedule_id))
    sched = result.scalar_one_or_none()
    if not sched:
        return {"status": "not_found", "schedule_id": str(schedule_id)}

    target_type = sched.target_type or ""
    from src.services import automation_switch

    if automation_switch.blocks(target_type, await automation_switch.is_paused(session)):
        # Paused by the owner: do nothing and do not stamp a run, so the job is
        # still seen as missed when the owner resumes.
        logger.info("Schedule %s type=%s skipped: automation paused", sched.id, target_type)
        return {"status": "paused", "target_type": target_type}
    logger.info("Executing schedule %s type=%s", sched.id, target_type)
    try:
        if target_type == "lead_email":
            result = await _send_lead_followup(session, sched)
        elif target_type == "workflow":
            result = await _run_workflow(session, sched)
        elif target_type == "agent":
            result = await _run_agent(sched)
        elif target_type == "ceo_loop":
            result = await _run_ceo_loop(sched)
        elif target_type == "billing_renewals":
            result = await _run_billing_renewals(session, sched)
        elif target_type == "automation_followups":
            result = await _run_automation_followups(session)
        elif target_type == "ops_uptime":
            result = await _run_ops_uptime()
        elif target_type == "weekly_reports":
            result = await _run_weekly_reports(session)
        elif target_type == "daily_digest":
            from src.services import daily_digest

            result = await daily_digest.send_digest(session)
        elif target_type == "narjis_autopilot":
            result = await _run_narjis_autopilot()
        elif target_type == "twin_desktop_check":
            from src.db.session import async_session_factory
            from src.services import twin_desktop

            result = await twin_desktop.heartbeat(async_session_factory)
        elif target_type == "demo_purge":
            from src.services import live_demo

            purged = await live_demo.purge_expired(session)
            await session.commit()
            result = {"status": "ok", "purged": purged}
        else:
            result = {"status": "unsupported", "target_type": target_type}
    except Exception as e:
        logger.exception("Schedule %s failed: %s", sched.id, type(e).__name__)
        result = {"status": "error", "message": str(e)[:300]}
    await _alert_if_failed(session, sched, target_type, result)
    try:
        await _touch_run(session, sched, result)
    except Exception as e:  # noqa: BLE001 - the job result still has to be returned
        logger.exception("Schedule run stamp failed: %s", type(e).__name__)
    return result


FAILED_STATUSES = frozenset({"error", "brain_unavailable"})


async def _alert_if_failed(session, sched, target_type: str, result) -> None:
    """Failure alert to the owner's Telegram (throttled) plus a decision-log line."""
    status = (result or {}).get("status") if isinstance(result, dict) else None
    if status not in FAILED_STATUSES:
        return
    try:
        from src.services import daily_digest

        detail = (result or {}).get("message") or status
        await daily_digest.report_job_failure(
            session, name=getattr(sched, "name", "") or "", target_type=target_type, detail=str(detail))
    except Exception as e:  # noqa: BLE001 - alerting must never break the job runner
        logger.warning("failure alert could not be raised: %s", type(e).__name__)


async def _touch_run(session, sched, result=None) -> None:
    """Record that the live dispatcher ran. The duplicate in services/__init__ never did."""
    await session.refresh(sched)
    sched.run_count = int(sched.run_count or 0) + 1
    sched.last_run_at = datetime.now(UTC)
    if sched.max_runs and sched.run_count >= sched.max_runs:
        sched.is_active = False
    # One-shot DateTrigger jobs never fire again; leaving them active made every
    # restart re-register months-old lead follow-ups.
    status = (result or {}).get("status") if isinstance(result, dict) else None
    oneshot = bool(sched.run_once_at) and not sched.cron_expression and not sched.interval_seconds
    if oneshot and status not in FAILED_STATUSES:
        sched.is_active = False
    await session.commit()


async def _run_narjis_autopilot() -> dict:
    """Hourly: the Al-Narjis OS CEO hunts, runs the pipeline for new leads and sends the capped outreach."""
    from src.db.session import get_session_factory
    from src.services.narjis_os import autopilot

    factory = await get_session_factory()
    try:
        from src.main import app

        provider = getattr(app.state, "model_provider", None)
    except Exception:  # noqa: BLE001 - rules-only mode still works
        provider = None
    # A hung network call must not hold the cycle lock forever: cap one cycle at 25 minutes,
    # then the next hourly run starts clean.
    try:
        report = await asyncio.wait_for(autopilot.run_cycle(factory, provider), timeout=25 * 60)
    except asyncio.TimeoutError:
        logger.warning("narjis autopilot cycle timed out after 25 min; next hourly run will start fresh")
        from src.services.memory_release import release_memory

        release_memory()
        return {"status": "error", "message": "cycle_timeout"}
    try:
        if report.get("status") != "busy":
            from src.services.memory_release import release_memory
            from src.services.narjis_os.growth_content import tick

            # Hunt/cycle objects must leave RSS before the 3-hour film encode.
            release_memory()
            try:
                await asyncio.wait_for(tick(factory), timeout=480)
            except Exception as exc:
                logger.warning("Growth cycle failed (%s)", type(exc).__name__)
                report["growth_errors"] = 1
    finally:
        from src.services.memory_release import release_memory

        release_memory()
    return {"status": "ok" if report.get("errors", 0) == 0 else "error",
            "message": f"errors={report.get('errors')}", **{k: v for k, v in report.items() if isinstance(v, (int, str))}}


async def _run_ops_uptime() -> dict:
    """5-minute self-check: db + external providers + public /health; alerts the owner."""
    from src.db.session import get_session_factory
    from src.services import ops_monitor

    result = await ops_monitor.run_uptime_check(await get_session_factory())
    return {"status": result["status"]}


async def _run_weekly_reports(session) -> dict:
    """Weekly: draft one report per Operate project for owner review (nothing is sent)."""
    from src.services import weekly_reports

    reports = await weekly_reports.generate_all(session)
    return {"status": "ok", "drafted": len(reports)}


async def _run_automation_followups(session) -> dict:
    """Hourly lead-pipeline pass: paid detection, follow-up drafts, lost after silence."""
    from src.services.lead_pipeline import run_followups

    result = await run_followups(session)
    await session.commit()
    return {"status": "ok", **result}


async def _run_billing_renewals(session, sched) -> dict:
    """Daily renewal pass: invoice before expiry, expire after the grace period."""
    from src.services.renewals import RENEWAL_LEAD_DAYS, run_renewals

    days = int((sched.payload or {}).get("days_before", RENEWAL_LEAD_DAYS))
    result = await run_renewals(session, days_before=days)
    from src.services.collections import run_collections

    try:
        coll = await run_collections(session)
    except Exception as e:  # collections must never block renewals
        logger.exception("collections pass failed: %s", e)
        coll = {"reminders": [], "recovery": [], "overage": [], "error": str(e)[:200]}
    return {
        "status": "executed",
        "invoiced": len(result["invoiced"]),
        "expired": len(result["expired"]),
        "reminders": len(coll["reminders"]),
        "recovery": len(coll["recovery"]),
        "overage": len(coll["overage"]),
    }


async def _run_ceo_loop(sched) -> dict:
    """One CompanyBrain operating cycle, triggered by the scheduler."""
    from src.main import app

    brain = getattr(app.state, "company_brain", None)
    if brain is None:
        return {"status": "brain_unavailable"}
    result = await brain.run_once()
    failed = int((result.get("task_runs") or {}).get("failed") or 0)
    if failed:
        return {"status": "error", "message": f"{failed} company task(s) failed in this CEO cycle"}
    return {
        "status": "executed",
        "priorities": len(result.get("priorities", [])),
        "promoted": [p["task_key"] for p in result.get("promoted", [])],
    }


async def _send_lead_followup(session, sched) -> dict:
    """Scheduled lead follow-up: drafted into the owner's outbox, never sent directly."""
    from src.services import email_service, outbox

    payload = sched.payload or {}
    step = int(payload.get("step", 1) or 1)
    email = payload.get("email")
    name = payload.get("name") or "عميلنا العزيز"
    if not email:
        return {"status": "skipped_no_email", "step": step}

    subject, body = email_service.followup_text(step, name)
    try:
        draft = await outbox.queue_message(
            session, channel="email", recipient=email, text=body, kind="followup",
            source=f"lead_followup:{step}", lead_id=payload.get("lead_id") or None, subject=subject,
            meta={"step": step},
        )
    except PermissionError:
        return {"status": "skipped_opt_out", "step": step}
    await session.commit()
    return {"status": "queued_for_approval", "step": step, "draft_id": str(draft.id)}


async def _run_workflow(session, sched) -> dict:
    from src.models import Workflow

    target = str(sched.target_id)
    wf = None
    try:
        wf = (
            await session.execute(select(Workflow).where(Workflow.id == UUID(target)))
        ).scalar_one_or_none()
    except Exception:
        wf = None
    if wf is None:
        wf = (
            await session.execute(select(Workflow).where(Workflow.slug == target))
        ).scalar_one_or_none()
    if not wf:
        return {"status": "no_workflow", "target": target}

    from src.automation.workflow_engine import WorkflowDefinition
    from src.main import app

    definition = WorkflowDefinition(**wf.definition)
    result = await app.state.workflow_engine.execute(definition, sched.payload or {})
    return {"status": "executed"}


async def _run_agent(sched) -> dict:
    from src.main import app

    slug = str(sched.target_id)
    agent = await app.state.agent_registry.get_agent(slug)
    if not agent:
        return {"status": "no_agent", "target": slug}

    template_name = (sched.payload or {}).get("prompt_template")
    tmpl = agent.prompt_templates.get(template_name) if template_name else None
    if not tmpl and agent.prompt_templates:
        tmpl = next(iter(agent.prompt_templates.values()))
    if not tmpl:
        return {"status": "no_template", "target": slug}

    input_data = (sched.payload or {}).get("input", {})
    rendered = app.state.prompt_engine.render(tmpl.template_text, input_data)

    from src.services import agent_runtime

    response = await agent_runtime.execute(
        app.state.model_provider,
        agent,
        prompt=rendered.user_prompt,
        system_prompt=rendered.system_prompt,
        locale=str((sched.payload or {}).get("locale") or "ar"),
        metadata={"schedule_id": str(sched.id), "target": slug},
        quality_gate=True,
    )
    return {"status": "executed", "target": slug, "quality": response.quality}
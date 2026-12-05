"""The CEO agent: one shared state, explicit hand-offs, persisted and audited.

A plain-Python state machine in the LangGraph style (nodes over one shared
``state`` dict) instead of a new framework dependency:

    ceo_plan -> analyst -> bot_engineer -> designer <-> critic -> money_gate -> done

* Shared state lives in ``WorkflowExecution.context["state"]`` (workflow_id
  ``narjis-os``), one ``StepExecution`` per node with latency, model and retry
  count, so the owner can reopen any run.
* Every node writes its decision to the audit log (``audit``).
* A failing optional node (demo bot, model polish) degrades, it does not stop
  the run. A failing required node (the client site cannot be read) ends the
  run with a clear Arabic reason.
* The run stops for the owner only on money (``money_gate``). Otherwise the
  proposal is ready for the owner to share; nothing is sent from here.
"""
from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import select

from src.services.narjis_os import (analyst, audit, bot_factory, bot_selftest, crawler, handoff, memory, money_gate,
                                    proposal)

WORKFLOW_ID = "narjis-os"
_SEM = asyncio.Semaphore(2)
_TASKS: set[asyncio.Task] = set()
STATUS_AR = {
    "running": "قيد التنفيذ", "ready": "جاهز للمشاركة", "awaiting_owner": "بانتظار اعتمادك المالي",
    "needs_review": "يحتاج مراجعة جودة", "failed": "تعذّر", "rejected": "رفضته مالياً",
}
CRAWL_ERRORS_AR = {
    "empty_url": "لم يُدخل رابط", "bad_url": "الرابط غير صالح", "bad_port": "منفذ غير مسموح",
    "dns_failed": "اسم الموقع لا يعمل", "private_address": "الرابط يشير لعنوان داخلي غير مسموح",
    "too_many_redirects": "تحويلات كثيرة", "no_pages": "لم نجد نصاً مقروءاً في الموقع",
}


def _now() -> datetime:
    return datetime.now(UTC)


async def start(session_factory, provider: Any, *, url: str, company_name: str = "", need: str = "",
                roi_inputs: Optional[dict] = None, discount_percent: float = 0.0,
                opportunity_id: Optional[str] = None, background: bool = True, trigger: str = "owner") -> str:
    from src.models import WorkflowExecution

    payload = {"url": (url or "").strip()[:300], "company_name": (company_name or "").strip()[:80],
               "need": (need or "").strip()[:600], "roi_inputs": roi_inputs or {},
               "discount_percent": float(discount_percent or 0), "opportunity_id": opportunity_id}
    async with session_factory() as session:
        ex = WorkflowExecution(workflow_id=WORKFLOW_ID, trigger_type=trigger[:20], trigger_payload=audit.scrub(payload),
                               status="running", started_at=_now(), current_step="ceo_plan",
                               context={"state": {"input": payload}, "status": "running"})
        session.add(ex)
        await session.flush()
        run_id = str(ex.id)
        await audit.log(session, "ceo", "استلام مهمة جديدة من المالك" if trigger == "owner" else "مهمة جديدة من دورة الفريق", reason=payload["url"],
                        evidence={"need": payload["need"]}, run_id=run_id)
        await session.commit()
    if background:
        task = asyncio.create_task(execute(session_factory, provider, run_id))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    else:
        await execute(session_factory, provider, run_id)
    return run_id


async def _step(session, ex, step_id: str, role: str, fn, *, required: bool = True):
    from src.models import StepExecution

    t0 = time.perf_counter()
    row = StepExecution(workflow_execution_id=ex.id, step_id=step_id, status="running", started_at=_now(),
                        input_data={"role": role})
    session.add(row)
    ex.current_step = step_id
    await session.flush()
    try:
        result, info = await fn()
        row.status = "completed"
        row.output_data = audit.scrub(info or {})
        row.model_used = (info or {}).get("model")
        row.retry_count = max(0, int((info or {}).get("attempts") or 1) - 1)
        return result
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised or degraded
        row.status = "failed"
        row.error = (str(exc) or type(exc).__name__)[:300]
        await audit.log(session, role, f"تعذّرت خطوة {step_id}", reason=row.error, status="failed", run_id=str(ex.id))
        if required:
            raise
        return None
    finally:
        row.latency_ms = int((time.perf_counter() - t0) * 1000)
        row.completed_at = _now()
        await session.flush()


async def execute(session_factory, provider: Any, run_id: str) -> None:
    from src.models import WorkflowExecution

    async with _SEM, session_factory() as session:
        ex = (await session.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(run_id)))).scalar_one()
        state: dict = dict((ex.context or {}).get("state") or {})
        inp = state.get("input") or {}

        def save(status: str, **extra) -> None:
            ctx = dict(ex.context or {})
            ctx.update({"state": state, "status": status, **extra})
            ex.context = ctx

        try:
            async def plan():
                roles = ["analyst", "bot_engineer", "designer", "critic"]
                state["plan"] = {"roles": roles, "reason": "رابط عميل: تحليل ثم ديمو ثم عرض ثم نقد"}
                await audit.log(session, "ceo", "توزيع المهمة على الفريق", reason="، ".join(roles), run_id=run_id)
                return None, {"roles": roles}
            await _step(session, ex, "ceo_plan", "ceo", plan)

            async def analyse():
                try:
                    pages = await crawler.crawl(inp.get("url") or "")
                except Exception as exc:  # noqa: BLE001
                    code = str(exc.args[0]) if getattr(exc, "args", None) else type(exc).__name__
                    raise RuntimeError(CRAWL_ERRORS_AR.get(code, "تعذّر فتح موقع العميل")) from exc
                if not pages:
                    raise RuntimeError(CRAWL_ERRORS_AR["no_pages"])
                profile = await analyst.analyze(pages, url=pages[0].url, hint_name=inp.get("company_name", ""),
                                                need=inp.get("need", ""), provider=provider)
                state["profile"] = profile
                state["_pages"] = pages
                await audit.log(session, "analyst", f"تحليل {profile['company_name']}: {len(profile['observations'])} ملاحظات بالدليل",
                                reason=f"قرأ {len(pages)} صفحة؛ اللغة {profile['language']}؛ السوق {profile['country']}",
                                evidence={"observations": [o["key"] for o in profile["observations"]],
                                          "plan": profile["plan"]}, run_id=run_id)
                return profile, {"pages": len(pages), **(profile.get("model_meta") or {})}
            profile = await _step(session, ex, "analyst", "analyst", analyse)
            pages = state.pop("_pages", [])
            paper = handoff.make(
                frm="analyst", to="bot_engineer", need=inp.get("need") or profile.get("need") or profile.get("summary", ""),
                evidence=[o.get("evidence") for o in profile.get("observations") or []],
                done=[o.get("key") for o in profile.get("observations") or []],
                acceptance=("The demo answers customer questions from the client's own pages only (20-question self-test)"
                            if profile.get("language") == "en" else
                            "الديمو يجاوب أسئلة العملاء من صفحات العميل فقط (اختبار 20 سؤال)"),
                language=profile.get("language", ""))
            state["handoffs"] = [paper]
            if not handoff.accept(paper):
                await audit.log(session, "bot_engineer", "رفض ورقة التسليم: ناقصة", reason="، ".join(handoff.problems(paper)),
                                status="revise", run_id=run_id)
                raise RuntimeError("ورقة التسليم من المحلل ناقصة (لا دليل أو لا معيار قبول)")
            save("running")
            await session.commit()

            async def engineer():
                demo = await bot_factory.build(session, company_name=profile["company_name"], source_url=profile["url"],
                                               pages=pages, run_id=run_id, lang=profile["language"])
                from uuid import UUID as _UUID

                test = await bot_selftest.run(session, _UUID(demo["project_id"]), pages, profile.get("language", "ar"))
                demo["selftest"] = test
                state["demo_selftest"] = test
                await audit.log(session, "bot_engineer", f"اختبار 20 سؤال: {test['answered']}/{test['asked']}" + (" ✓" if test["passed"] else ""),
                                reason="إجابات من صفحات العميل فقط", status="done" if test["passed"] else "revise", run_id=run_id)
                if not test["passed"]:
                    await memory.remember(session, f"ديمو {profile['company_name']} أجاب {test['answered']}/{test['asked']} فقط: نحتاج صفحات أكثر أو أوضح قبل العرض",
                                          kind="demo", role="bot_engineer")
                    raise RuntimeError("demo_selftest_failed")
                state["demo"] = demo  # only a demo that passed its self-test can be linked
                await audit.log(session, "bot_engineer", f"بناء بوت تجريبي من {demo['docs']} صفحة ({demo['chunks']} مقطع معرفة)",
                                reason="ردود مستندة إلى محتوى الموقع فقط", evidence={"path": demo["path"]}, run_id=run_id)
                return demo, demo
            demo = await _step(session, ex, "bot_engineer", "bot_engineer", engineer, required=False)
            save("running")
            await session.commit()

            async def on_round(r):
                await audit.log(session, "critic", f"جولة نقد {r['round']}: {r['score']}/100" + (" ✓" if r["passed"] else ""),
                                reason="، ".join(r["issues"]) or "لا ملاحظات حاجبة",
                                evidence={"model_feedback": r.get("model_feedback")},
                                status="done" if r["passed"] else "revise", run_id=run_id)

            async def design():
                p = await proposal.reflect(profile, demo_url=(demo or {}).get("path"), roi_inputs=inp.get("roi_inputs"),
                                           discount_percent=inp.get("discount_percent") or 0, provider=provider,
                                           on_round=on_round)
                await audit.log(session, "designer", f"عرض {p['offer']['plan_name']} بجودة {p['quality']['score']}/100",
                                reason="أسعار الكتالوج فقط" + ("، مع تقدير عائد من مدخلات" if p.get("roi") else ""),
                                run_id=run_id)
                return p, {"rounds": len(p["quality"]["rounds"]), "score": p["quality"]["score"]}
            p = await _step(session, ex, "designer_critic", "designer", design)
            if not p["quality"]["passed"]:
                codes = sorted({(i.get("code") if isinstance(i, dict) else str(i)) for i in p["quality"].get("issues") or []})
                await memory.remember(session, "عرض توقف عند الناقد بسبب: " + "، ".join(codes[:5]), kind="proposal", role="critic")
            state["proposal_token"] = p["token"]

            async def gate():
                asks = money_gate.review_offer(p["offer"])
                made = []
                for a in asks:
                    made.append(await money_gate.request(
                        session, kind=a["kind"], title=f"{a['detail']} — {profile['company_name']}", detail=a["detail"],
                        amount_halalas=p["offer"]["monthly_halalas"], run_id=run_id, client=profile["company_name"]))
                if not asks:
                    await audit.log(session, "ceo", "لا قرار مالي مطلوب: أسعار منشورة بلا خصم",
                                    reason="البوابة المالية لم تتوقف", run_id=run_id)
                return made, {"money_asks": len(made)}
            asks = []
            if p["quality"]["passed"]:
                asks = await _step(session, ex, "money_gate", "ceo", gate)
            if asks:
                status = "awaiting_owner"
            elif not p["quality"]["passed"]:
                status = "needs_review"
            else:
                status = "ready"
            p["shareable"] = status == "ready"
            save(status, proposal=p, money_asks=[a["id"] for a in asks])
            ex.status = "completed"
            ex.completed_at = _now()
            await audit.log(session, "ceo", f"نتيجة المهمة: {STATUS_AR[status]}",
                            reason=f"جودة {p['quality']['score']}/100", status="done", run_id=run_id)
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            ex = (await session.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(run_id)))).scalar_one()
            reason = str(exc)[:300] or type(exc).__name__
            ctx = dict(ex.context or {})
            ctx.update({"status": "failed", "error_ar": reason})
            ex.context = ctx
            ex.status = "failed"
            ex.error = reason
            ex.completed_at = _now()
            await audit.log(session, "ceo", "توقفت المهمة", reason=reason, status="failed", run_id=run_id)
            await session.commit()


def _summary(ex) -> dict:
    ctx = ex.context or {}
    state = ctx.get("state") or {}
    p = ctx.get("proposal") or {}
    status = ctx.get("status") or ex.status
    return {
        "id": str(ex.id), "status": status, "status_ar": STATUS_AR.get(status, status),
        "step": ex.current_step, "error": ctx.get("error_ar"),
        "client": (state.get("profile") or {}).get("company_name") or (state.get("input") or {}).get("company_name")
        or (state.get("input") or {}).get("url"),
        "url": (state.get("input") or {}).get("url"),
        "quality": (p.get("quality") or {}).get("score"), "plan": (p.get("offer") or {}).get("plan_name"),
        "proposal_path": f"/proposal/{p['token']}" if p.get("token") else None,
        "shareable": bool(p.get("shareable")), "demo_path": (state.get("demo") or {}).get("path"),
        "created_at": ex.created_at.isoformat() if ex.created_at else None,
    }


async def runs(session, limit: int = 20) -> list[dict]:
    from src.models import WorkflowExecution

    rows = (await session.execute(select(WorkflowExecution).where(WorkflowExecution.workflow_id == WORKFLOW_ID)
                                  .order_by(WorkflowExecution.created_at.desc()).limit(limit))).scalars().all()
    return [_summary(r) for r in rows]


async def run_detail(session, run_id: str) -> Optional[dict]:
    from src.models import StepExecution, WorkflowExecution

    try:
        rid = UUID(run_id)
    except ValueError:
        return None
    ex = (await session.execute(select(WorkflowExecution).where(
        WorkflowExecution.id == rid, WorkflowExecution.workflow_id == WORKFLOW_ID))).scalar_one_or_none()
    if ex is None:
        return None
    steps = (await session.execute(select(StepExecution).where(StepExecution.workflow_execution_id == rid)
                                   .order_by(StepExecution.started_at))).scalars().all()
    out = _summary(ex)
    ctx = ex.context or {}
    out["profile"] = (ctx.get("state") or {}).get("profile")
    out["quality_rounds"] = ((ctx.get("proposal") or {}).get("quality") or {}).get("rounds")
    out["steps"] = [{"step": s.step_id, "status": s.status, "latency_ms": s.latency_ms, "model": s.model_used,
                     "retries": s.retry_count, "error": s.error} for s in steps]
    out["audit"] = await audit.recent(session, limit=40, run_id=run_id)
    return out


async def find_proposal(session, token: str, *, owner: bool = False) -> Optional[dict]:
    from src.models import WorkflowExecution

    if not token or len(token) > 40:
        return None
    rows = (await session.execute(select(WorkflowExecution).where(WorkflowExecution.workflow_id == WORKFLOW_ID)
                                  .order_by(WorkflowExecution.created_at.desc()).limit(500))).scalars().all()
    for ex in rows:
        p = (ex.context or {}).get("proposal") or {}
        if p.get("token") == token and (owner or p.get("shareable")):
            return p
    return None


async def on_money_decision(session, run_id: Optional[str]) -> None:
    """After the owner decides, a run becomes shareable once every money ask is approved."""
    from src.models import WorkflowExecution
    from src.models.company import Task

    if not run_id:
        return
    try:
        rid = UUID(run_id)
    except ValueError:
        return
    ex = (await session.execute(select(WorkflowExecution).where(WorkflowExecution.id == rid))).scalar_one_or_none()
    if ex is None:
        return
    ctx = dict(ex.context or {})
    ids = ctx.get("money_asks") or []
    if not ids:
        return
    tasks = (await session.execute(select(Task).where(Task.id.in_([UUID(i) for i in ids])))).scalars().all()
    statuses = {t.status for t in tasks}
    p = dict(ctx.get("proposal") or {})
    if money_gate.REJECTED in statuses:
        ctx["status"], p["shareable"] = "rejected", False
    elif len(tasks) == len(ids) and statuses == {money_gate.APPROVED}:
        ok = (p.get("quality") or {}).get("passed")
        ctx["status"], p["shareable"] = ("ready", True) if ok else ("needs_review", False)
    ctx["proposal"] = p
    ex.context = ctx
    await session.flush()

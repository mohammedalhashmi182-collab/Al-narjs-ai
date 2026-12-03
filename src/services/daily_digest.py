"""Daily owner digest (Telegram, simple Saudi Arabic) and job-failure alerts.

Numbers come only from rows that exist. A query that fails is reported as
"ما قدرت أقرأه" and is never replaced with a made-up zero. Nothing here sends to
customers: the only recipient is the owner's own Telegram chat.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from src.utils.logger import get_logger

logger = get_logger(__name__)

DIGEST_SCHEDULE_NAME = "owner-daily-digest"
DIGEST_CRON = "0 10 * * *"  # 10:00 Riyadh, after the 09:30 CEO run
RIYADH = ZoneInfo("Asia/Riyadh")
UNPAID = ("pending", "initiated", "authorized")
MONEY_ACTIONS = ("budget_spend", "pricing_change", "legal_commitment", "destructive")
MONEY_DRAFT_KINDS = ("payment_link", "billing")
FAILURE_ALERT_COOLDOWN = 3 * 3600
MAX_LEN = 3900

KIND_AR = {
    "reply": "رد على عميل", "followup": "متابعة", "payment_link": "رابط دفع",
    "outreach": "تواصل جديد", "billing": "تذكير فاتورة", "agent": "من الفريق", "human": "يدوي",
}
LOOP_AR = {"ceo_engine.daily": "الدورة اليومية", "ceo_engine.intraday": "دورة كل ٦ ساعات"}


async def ensure_digest_schedule(scheduler) -> None:
    """Register the 10:00 (Riyadh) digest once; same pattern as the other jobs."""
    from src.automation.scheduler import ScheduleConfig
    from src.models import Schedule

    try:
        async with scheduler.session_factory() as session:
            exists = (
                await session.execute(select(Schedule).where(Schedule.name == DIGEST_SCHEDULE_NAME))
            ).scalar_one_or_none()
        if exists is not None:
            return
        await scheduler.add_schedule(ScheduleConfig(
            name=DIGEST_SCHEDULE_NAME, target_type="daily_digest", target_id=uuid4(),
            payload={}, cron_expression=DIGEST_CRON, timezone="Asia/Riyadh",
        ))
    except Exception:  # noqa: BLE001 - never crash startup
        logger.warning("Could not register the daily digest schedule")


def _sar(halalas: int | None) -> str:
    return f"{int(halalas or 0) / 100:,.0f}"


def _ago(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "ما اشتغلت للحين"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    local = dt.astimezone(RIYADH)
    hours = (now - dt).total_seconds() / 3600
    day = "اليوم" if local.date() == now.astimezone(RIYADH).date() else local.strftime("%Y-%m-%d")
    return f"{day} {local.strftime('%H:%M')}" + (f" (قبل {int(hours)} ساعة)" if hours >= 1 else "")


async def _safe(label: str, coro, default: Any = None) -> Any:
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001
        logger.warning("digest section %s failed: %s", label, type(exc).__name__)
        return default


async def collect(session, now: datetime | None = None) -> dict:
    """Read the facts. Each section is independent; a failed one is ``None``."""
    from src.models import Decision, Payment, Schedule, Task
    from src.models.automation import ReplyDraft, SocialPostDraft
    from src.models.ops import ErrorEvent
    from src.services import automation_switch

    now = now or datetime.now(UTC)
    since = now - timedelta(hours=24)

    async def ceo():
        runs = (await session.execute(
            select(func.count()).select_from(Decision).where(Decision.actor == "ceo", Decision.created_at >= since)
        )).scalar_one()
        loops = {}
        for name in LOOP_AR:
            row = (await session.execute(select(Schedule).where(Schedule.name == name))).scalars().first()
            loops[name] = None if row is None else {"last_run_at": row.last_run_at, "active": bool(row.is_active)}
        titles = (await session.execute(
            select(Task.title).where(Task.created_at >= since, ~Task.key.like("funnel:%"))
            .order_by(Task.priority.desc()).limit(3)
        )).scalars().all()
        return {"runs": int(runs), "loops": loops, "top_titles": list(titles)}

    async def tasks():
        rows = (await session.execute(
            select(Task.status, func.count()).where(Task.updated_at >= since).group_by(Task.status)
        )).all()
        by = {str(s): int(c) for s, c in rows}
        open_now = (await session.execute(
            select(func.count()).select_from(Task).where(Task.status.in_(("queued", "running")))
        )).scalar_one()
        return {"completed": by.get("completed", 0), "escalated": by.get("escalated", 0),
                "failed": by.get("failed", 0), "open": int(open_now)}

    async def outbox():
        rows = (await session.execute(
            select(ReplyDraft.kind, func.count()).where(ReplyDraft.status == "pending").group_by(ReplyDraft.kind)
        )).all()
        oldest = (await session.execute(
            select(func.min(ReplyDraft.created_at)).where(ReplyDraft.status == "pending")
        )).scalar_one()
        social = (await session.execute(
            select(func.count()).select_from(SocialPostDraft).where(SocialPostDraft.status.in_(("draft", "approved")))
        )).scalar_one()
        return {"by_kind": {str(k): int(c) for k, c in rows}, "oldest": oldest, "social_waiting": int(social)}

    async def money():
        unpaid_n, unpaid_sum = (await session.execute(
            select(func.count(), func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status.in_(UNPAID))
        )).one()
        paid_n, paid_sum = (await session.execute(
            select(func.count(), func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.status == "paid", func.coalesce(Payment.updated_at, Payment.created_at) >= since)
        )).one()
        money_drafts = (await session.execute(
            select(func.count()).select_from(ReplyDraft).where(
                ReplyDraft.status == "pending", ReplyDraft.kind.in_(MONEY_DRAFT_KINDS))
        )).scalar_one()
        esc = (await session.execute(
            select(Decision.decision, Decision.evidence).where(
                Decision.status == "escalated", Decision.created_at >= since)
        )).all()
        gov = sum(1 for _d, ev in esc if isinstance(ev, dict) and ev.get("action") in MONEY_ACTIONS)
        return {"unpaid_count": int(unpaid_n), "unpaid_sum": int(unpaid_sum), "paid_count": int(paid_n),
                "paid_sum": int(paid_sum), "money_drafts": int(money_drafts), "governance": gov}

    async def problems():
        jobs = (await session.execute(
            select(func.count()).select_from(Decision).where(
                Decision.actor == "scheduler", Decision.status == "failed", Decision.created_at >= since)
        )).scalar_one()
        errs = (await session.execute(
            select(func.coalesce(func.sum(ErrorEvent.count), 0)).where(ErrorEvent.last_seen >= since)
        )).scalar_one()
        return {"job_failures": int(jobs), "server_errors": int(errs or 0)}

    return {
        "now": now,
        "ceo": await _safe("ceo", ceo()),
        "tasks": await _safe("tasks", tasks()),
        "outbox": await _safe("outbox", outbox()),
        "money": await _safe("money", money()),
        "problems": await _safe("problems", problems()),
        "switch": await _safe("switch", automation_switch.status(session)),
    }


def render(data: dict) -> str:
    """Plain-text Arabic message (no markup, so nothing can break Telegram parsing)."""
    now: datetime = data["now"]
    local = now.astimezone(RIYADH)
    lines = [f"تقرير النرجس اليومي — {local.strftime('%Y-%m-%d')}", ""]

    sw = data.get("switch")
    if sw and sw.get("paused"):
        src = "من إعدادات الخادم" if sw.get("source") == "env" else "من لوحتك"
        lines += [f"⏸️ الأتمتة موقوفة ({src}). ما يشتغل شي تلقائي لين تشغّلها.", ""]

    ceo = data.get("ceo")
    lines.append("المدير التنفيذي:")
    if ceo is None:
        lines.append("• ما قدرت أقرأ بياناته.")
    else:
        lines.append(f"• دورات اشتغلت آخر ٢٤ ساعة: {ceo['runs']}")
        for name, label in LOOP_AR.items():
            info = ceo["loops"].get(name)
            lines.append(f"• {label}: " + ("غير مسجّلة" if info is None else _ago(info["last_run_at"], now)))
        if ceo["top_titles"]:
            lines.append("• أبرز مهام جديدة: " + "، ".join(ceo["top_titles"]))

    t = data.get("tasks")
    lines += ["", "المهام (آخر ٢٤ ساعة):"]
    if t is None:
        lines.append("• ما قدرت أقرأها.")
    else:
        lines.append(f"• خلصت: {t['completed']}")
        lines.append(f"• وقفت وتنتظر قرارك أو منفّذ: {t['escalated']}")
        lines.append(f"• فشلت: {t['failed']}")
        lines.append(f"• لسا في الطابور: {t['open']}")

    ob = data.get("outbox")
    lines += ["", "صندوق الإرسال (ينتظر موافقتك):"]
    if ob is None:
        lines.append("• ما قدرت أقرأه.")
    else:
        total = sum(ob["by_kind"].values())
        if total == 0 and ob["social_waiting"] == 0:
            lines.append("• فاضي، ما ينتظرك شي.")
        else:
            if total:
                parts = "، ".join(f"{KIND_AR.get(k, k)} {n}" for k, n in sorted(ob["by_kind"].items()))
                lines.append(f"• رسائل: {total} ({parts})")
                if ob["oldest"] is not None:
                    lines.append(f"• أقدمها: {_ago(ob['oldest'], now)}")
            if ob["social_waiting"]:
                lines.append(f"• منشورات تنتظر اعتمادك: {ob['social_waiting']}")

    m = data.get("money")
    lines += ["", "الفلوس:"]
    if m is None:
        lines.append("• ما قدرت أقرأها.")
    else:
        flagged = m["money_drafts"] + m["governance"]
        lines.append(f"• دخل مؤكد آخر ٢٤ ساعة: {m['paid_count']} دفعة" + (f" بمجموع {_sar(m['paid_sum'])} ريال قبل الضريبة" if m["paid_count"] else ""))
        lines.append(f"• طلبات دفع لسا ما انسددت: {m['unpaid_count']}" + (f" بمجموع {_sar(m['unpaid_sum'])} ريال" if m["unpaid_count"] else ""))
        if m["money_drafts"]:
            lines.append(f"• رسائل دفع أو فواتير تنتظر موافقتك: {m['money_drafts']}")
        if m["governance"]:
            lines.append(f"• طلبات صرف أو تسعير أو التزام وقفها النظام لقرارك: {m['governance']}")
        lines.append("• قرار مطلوب منك في الفلوس: " + ("نعم، راجع اللوحة" if flagged else "ما فيه"))

    p = data.get("problems")
    lines += ["", "المشاكل:"]
    if p is None:
        lines.append("• ما قدرت أقرأها.")
    elif p["job_failures"] == 0 and p["server_errors"] == 0:
        lines.append("• ما سُجّل شي.")
    else:
        if p["job_failures"]:
            lines.append(f"• مهام مجدولة فشلت: {p['job_failures']}")
        if p["server_errors"]:
            lines.append(f"• أخطاء في الموقع: {p['server_errors']}")

    text = "\n".join(lines)
    return text if len(text) <= MAX_LEN else text[: MAX_LEN - 1] + "…"


async def send_digest(session, now: datetime | None = None) -> dict:
    """Build and send the digest. Reports honestly when Telegram is not configured."""
    from src.services import telegram_sender

    data = await collect(session, now)
    text = render(data)
    result = await telegram_sender.send_owner_alert(text)
    if not result.get("ok"):
        logger.warning("daily digest not delivered: %s", result.get("error_code") or result.get("error"))
        return {"status": "not_delivered", "reason": result.get("error_code") or "send_failed", "chars": len(text)}
    return {"status": "sent", "chars": len(text)}


async def report_job_failure(session, *, name: str, target_type: str, detail: str) -> None:
    """Log the failure (append-only decision log) and alert the owner, throttled per job."""
    from src.models import Decision
    from src.services import error_monitor, ops_monitor

    safe_detail = error_monitor.scrub((detail or "").replace("\n", " "), 120)
    try:
        session.add(Decision(
            id=uuid4(), decision=f"scheduled job failed: {target_type}", reason=safe_detail or None,
            evidence={"target_type": target_type, "schedule": name}, actor="scheduler", status="failed",
        ))
        await session.commit()
    except Exception:  # noqa: BLE001 - logging the failure must not hide it
        await session.rollback()
    await ops_monitor.alert_owner(
        f"job-failed:{target_type}",
        f"⚠️ مهمة مجدولة فشلت: {target_type}\nالسبب: {safe_detail or 'غير معروف'}\nما أُرسل شي للعملاء.",
        cooldown=FAILURE_ALERT_COOLDOWN,
    )

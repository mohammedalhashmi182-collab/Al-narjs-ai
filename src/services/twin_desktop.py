"""«القرين الرقمي» from the owner's PC, running inside the cloud owner panel.

The desktop app (Windows folder "my me") kept its own SQLite file, memory
notes, a team of agents, a marketing mission and Telegram commands. This module
holds that data in the cloud database and gives the owner panel and the
Telegram bot the same views and commands, so the PC no longer has to be on.

Nothing here sends outreach. Desktop leads are shown to the owner only.
"""
from __future__ import annotations

import base64
import gzip
import json
import logging
import re
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, or_, select

log = logging.getLogger(__name__)

SEED_PATH = Path(__file__).resolve().parent / "twin_desktop_seed" / "qareen_desktop_snapshot.b64"
SEED_MARKER = "_meta/seed"
PROMOTE_MARKER = "_meta/promoted"
TABLES = ("leads", "chat_history", "pending_approvals", "mission", "mission_log", "agent_runs",
          "autosend", "autosend_log", "deals", "approval_messages", "ai_models", "ai_calls_summary")
EDITABLE_DOCS = ("user_profile.md", "style_samples.md", "persona.md", "skills/ceo.md", "skills/writer.md",
                 "skills/demo.md", "skills/closer.md", "skills/followup.md")
DOC_TITLES = {
    "user_profile.md": "ملف التفضيلات",
    "style_samples.md": "أمثلة من أسلوبك",
    "persona.md": "شخصية القرين",
    "skills/ceo.md": "تعليمات القائد",
    "skills/writer.md": "تعليمات الكاتب",
    "skills/demo.md": "تعليمات مجهّز الديمو",
    "skills/closer.md": "تعليمات المُغلق",
    "skills/followup.md": "تعليمات المتابع",
}
LEAD_STATUS_AR = {
    "new": "جديدة",
    "analyzed": "محلّلة",
    "pending_approval": "مسودة تنتظر موافقتك",
    "sent": "انرسل لها بريد",
    "handed_off": "تسلّمت للتواصل اليدوي",
    "skipped": "مستبعدة",
    "outcome_unknown": "نتيجتها غير معروفة",
}
AGENT_AR = {
    "ceo": "القائد", "scout": "الباحث", "analyst": "المحلل", "writer": "الكاتب", "demo": "مجهّز الديمو",
    "qa": "فاحص الجودة", "security": "فاحص الأمان", "sender": "المرسل",
}
RUN_STATUS_AR = {"ok": "نجح", "fail": "فشل", "blocked": "متوقف", "skip": "تم تخطيه"}
MISSION_STATUS_AR = {"idle": "واقفة", "running": "شغالة", "stopped": "موقوفة", "done": "خلصت"}


def _key(kind: str, row: dict, idx: int) -> str:
    if kind == "ai_calls_summary":
        return f"{row.get('day')}|{row.get('agent')}|{row.get('model')}|{row.get('status')}"
    if kind == "ai_models":
        return f"{row.get('model')}|{row.get('account', '')}"
    for col in ("id", "action_id"):
        if row.get(col) is not None:
            return str(row[col])
    return str(idx)


def load_seed() -> Optional[dict]:
    if not SEED_PATH.exists():
        return None
    raw = base64.b64decode(SEED_PATH.read_text(encoding="ascii"))
    return json.loads(gzip.decompress(raw).decode("utf-8"))


async def import_snapshot(session, snap: dict, *, overwrite_docs: bool = False) -> dict:
    """Idempotent import: existing records are updated, nothing is deleted."""
    from src.models.twin_desktop import TwinDesktopDoc, TwinDesktopRecord

    counts: dict[str, int] = {}
    existing = {(r.kind, r.source_id): r for r in (await session.scalars(select(TwinDesktopRecord))).all()}
    tables = dict(snap.get("tables") or {})
    if snap.get("ai_calls_summary") is not None:
        tables["ai_calls_summary"] = snap["ai_calls_summary"]
    for kind, rows in tables.items():
        if kind not in TABLES:
            continue
        for idx, row in enumerate(rows or []):
            sid = _key(kind, row, idx)
            status = row.get("status")
            name = row.get("business_name") or row.get("agent") or row.get("tool_name")
            email = row.get("email")
            rec = existing.get((kind, sid))
            if rec is None:
                session.add(TwinDesktopRecord(kind=kind, source_id=sid, status=status,
                                              name=(str(name)[:300] if name else None),
                                              email=(str(email)[:255] if email else None), payload=row))
            else:
                rec.status, rec.payload = status, row
                rec.name = str(name)[:300] if name else None
                rec.email = str(email)[:255] if email else None
            counts[kind] = counts.get(kind, 0) + 1
    docs = 0
    for name, content in (snap.get("docs") or {}).items():
        doc = await session.get(TwinDesktopDoc, name)
        if doc is None:
            session.add(TwinDesktopDoc(name=name, content=content or ""))
            docs += 1
        elif overwrite_docs:
            doc.content = content or ""
            docs += 1
    marker = await session.get(TwinDesktopDoc, SEED_MARKER)
    meta = json.dumps({"imported_at": datetime.now(UTC).isoformat(), "source": snap.get("source", ""),
                       "counts": counts, "docs": len(snap.get("docs") or {})}, ensure_ascii=False)
    if marker is None:
        session.add(TwinDesktopDoc(name=SEED_MARKER, content=meta))
    else:
        marker.content = meta
    await session.commit()
    return {"counts": counts, "docs_written": docs}


async def ensure_seeded(session_factory) -> dict:
    """Import the bundled desktop snapshot once (startup)."""
    from src.models.twin_desktop import TwinDesktopDoc

    async with session_factory() as session:
        done = await session.get(TwinDesktopDoc, SEED_MARKER) is not None
        res: dict = {"status": "already"}
        if not done:
            snap = load_seed()
            if snap is None:
                return {"status": "no_seed"}
            res = {"status": "imported", **(await import_snapshot(session, snap))}
            log.info("desktop twin snapshot imported: %s", res["counts"])
        if await session.get(TwinDesktopDoc, PROMOTE_MARKER) is None:
            res["promotion"] = await promote_leads(session)
            log.info("desktop twin leads promotion: %s", res["promotion"])
        return res


# ------------------------------------------------------------------ eligible desktop leads -> offer outreach
DESKTOP_SOURCE = "desktop_qareen"
CONTACTED_STATUSES = ("sent", "handed_off", "outcome_unknown")
EXCLUDED_STATUSES = CONTACTED_STATUSES + ("skipped",)
# Directories, listing sites, marketplaces and platforms: the email belongs to the directory, not a client.
DIRECTORY_HOSTS = (
    "saudigates.net", "ksadalil.com", "dlilsa.com", "restaurantguru.com", "business-directories.co",
    "hungerstation.com", "gludo.org", "amazon.sa", "salamksa.com", "saudiarestaurants.com", "eatapp.co",
    "mawidi.com", "reserva.sa", "tabibgroup", "dalilalasnan.com", "yellowpages", "tripadvisor",
    "facebook.com", "instagram.com", "haraj.com.sa", "opensooq.com", "google.com", "youtube.com",
    "prokr.co", "linkedin.com", "tiktok.com", "x.com", "twitter.com", "maroof.sa",
)
NICHE_SEGMENT = {
    "عيادات أسنان": "healthcare", "عيادات تجميل": "beauty", "مكاتب عقار": "real_estate",
    "مراكز تدريب": "training", "مطاعم": "restaurant_food", "شركات خدمات منزلية": "services",
}


def _host(url: str) -> str:
    m = re.match(r"(?:https?://)?([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower().removeprefix("www.")


def classify_leads(rows: list[dict]) -> tuple[list[dict], dict]:
    """Split desktop leads into outreach-eligible ones and exclusion counts (pure, testable)."""
    from src.services.owner_offer import business_email

    contacted = {(r.get("email") or "").strip().lower() for r in rows
                 if r.get("status") in CONTACTED_STATUSES and r.get("email")}
    contacted_hosts = {_host(r.get("website_url") or "") for r in rows if r.get("status") in CONTACTED_STATUSES}
    reasons: dict[str, int] = {}
    eligible: list[dict] = []
    seen_emails: set[str] = set()
    seen_hosts: set[str] = set()

    def skip(why: str) -> None:
        reasons[why] = reasons.get(why, 0) + 1

    for r in rows:
        st = r.get("status") or ""
        if st in EXCLUDED_STATUSES:
            skip({"sent": "already_sent", "handed_off": "handed_off", "outcome_unknown": "outcome_unknown",
                  "skipped": "skipped"}[st])
            continue
        raw_email = (r.get("email") or "").strip().lower()
        if not raw_email:
            skip("no_email")
            continue
        email = business_email(raw_email)
        if not email:
            skip("personal_or_invalid_email")
            continue
        text = " ".join(str(r.get(k) or "") for k in ("summary", "draft_message", "contact_source", "city"))
        if re.search(r"\bINR\b|₹|روبية", text):
            skip("inr")
            continue
        if re.search(r"opt.?out|unsubscribe|لا تراسل", text, re.I):
            skip("opt_out")
            continue
        host = _host(r.get("website_url") or "")
        dom = email.rsplit("@", 1)[-1]
        if dom.endswith(".gov.sa") or host.endswith(".gov.sa"):
            skip("government")
            continue
        if any(d in host or d in dom for d in DIRECTORY_HOSTS):
            skip("directory_or_platform")
            continue
        if email in contacted or (host and host in contacted_hosts):
            skip("already_contacted_same_company")
            continue
        if email in seen_emails or (host and host in seen_hosts):
            skip("duplicate_in_desktop")
            continue
        seen_emails.add(email)
        if host:
            seen_hosts.add(host)
        eligible.append(r)
    return eligible, reasons


async def promote_leads(session) -> dict:
    """Add eligible desktop leads to the saved clients so the offer outreach can reach them.

    Dedupe against everything already in the cloud (same email or same website). Never re-adds.
    """
    from src.models.crm import AcquisitionLead
    from src.models.twin_desktop import TwinDesktopDoc
    from src.services import suppression
    from src.services.lead_demo import lead_site

    rows = [r.payload or {} for r in await _rows(session, "leads")]
    eligible, reasons = classify_leads(rows)
    existing = (await session.scalars(select(AcquisitionLead))).all()
    cloud_emails = {(l.email or "").strip().lower() for l in existing if l.email}
    cloud_hosts = {_host(lead_site(l)) for l in existing}
    cloud_hosts.discard("")
    added = 0
    dup_cloud = 0
    suppressed = 0
    for r in eligible:
        email = (r.get("email") or "").strip().lower()
        host = _host(r.get("website_url") or "")
        if email in cloud_emails or (host and host in cloud_hosts):
            dup_cloud += 1
            continue
        if await suppression.is_suppressed(session, email):
            suppressed += 1
            continue
        niche = r.get("niche") or ""
        session.add(AcquisitionLead(
            company_name=(r.get("business_name") or host or email)[:512],
            email=email[:255],
            phone=(r.get("phone") or None),
            source=DESKTOP_SOURCE,
            source_customer_code=f"desktop-{r.get('id')}",
            segment=NICHE_SEGMENT.get(niche, "unknown"),
            lead_status="NEW",
            outreach_status="NOT_STARTED",
            notes=(r.get("summary") or "")[:2000] or None,
            dedup_key=f"email:{email}",
            raw_data={
                "website": r.get("website_url") or "", "activity": niche, "city": r.get("city") or "",
                "desktop": {"id": r.get("id"), "status": r.get("status"), "lead_score": r.get("lead_score"),
                            "whatsapp": r.get("whatsapp") or "", "created_at": r.get("created_at")},
            },
        ))
        cloud_emails.add(email)
        if host:
            cloud_hosts.add(host)
        added += 1
    result = {"desktop_leads": len(rows), "eligible_before_cloud_dedupe": len(eligible), "added": added,
              "duplicate_in_cloud": dup_cloud, "suppressed": suppressed, "excluded": reasons,
              "at": datetime.now(UTC).isoformat()}
    session.add(TwinDesktopDoc(name=PROMOTE_MARKER, content=json.dumps(result, ensure_ascii=False)))
    await session.commit()
    return result


async def promotion_result(session) -> Optional[dict]:
    from src.models.twin_desktop import TwinDesktopDoc

    d = await session.get(TwinDesktopDoc, PROMOTE_MARKER)
    if d is None:
        return None
    try:
        return json.loads(d.content or "{}")
    except Exception:  # noqa: BLE001
        return None


async def desktop_offer_progress(session) -> dict:
    """How the promoted desktop leads are doing in the offer outreach."""
    from src.models.crm import AcquisitionLead

    rows = (await session.scalars(select(AcquisitionLead).where(AcquisitionLead.source == DESKTOP_SOURCE))).all()
    out = {"in_cloud": len(rows), "sent": 0, "queued": 0, "waiting": 0, "offers": []}
    for l in rows:
        a = ((l.raw_data or {}) if isinstance(l.raw_data, dict) else {}).get("autosend") or {}
        if a.get("sent_at"):
            out["sent"] += 1
        elif a.get("queued_offer"):
            out["queued"] += 1
        else:
            out["waiting"] += 1
        if a.get("offer_url") and len(out["offers"]) < 20:
            out["offers"].append({"company": l.company_name, "offer_url": a.get("offer_url"),
                                  "state": "sent" if a.get("sent_at") else "queued"})
    return out


async def usage_summary(session) -> dict:
    rows = [r.payload or {} for r in await _rows(session, "ai_calls_summary")]
    by_model: dict[str, dict] = {}
    for r in rows:
        m = by_model.setdefault(r.get("model") or "?", {"model": r.get("model"), "calls": 0, "ok": 0})
        m["calls"] += int(r.get("n") or 0)
        if r.get("status") == "ok":
            m["ok"] += int(r.get("n") or 0)
    return {"total_calls": sum(m["calls"] for m in by_model.values()),
            "models": sorted(by_model.values(), key=lambda x: -x["calls"])}


async def _rows(session, kind: str) -> list:
    from src.models.twin_desktop import TwinDesktopRecord

    return list((await session.scalars(select(TwinDesktopRecord).where(TwinDesktopRecord.kind == kind))).all())


async def lead_counts(session) -> dict:
    from src.models.twin_desktop import TwinDesktopRecord

    rows = (await session.execute(
        select(TwinDesktopRecord.status, func.count()).where(TwinDesktopRecord.kind == "leads")
        .group_by(TwinDesktopRecord.status))).all()
    by = {s or "": int(n) for s, n in rows}
    with_email = int(await session.scalar(
        select(func.count()).where(TwinDesktopRecord.kind == "leads", TwinDesktopRecord.email.is_not(None),
                                   TwinDesktopRecord.email != "")) or 0)
    return {"total": sum(by.values()), "with_email": with_email,
            "by_status": [{"status": s, "label": LEAD_STATUS_AR.get(s, s), "count": n}
                          for s, n in sorted(by.items(), key=lambda x: -x[1])]}


async def list_leads(session, *, status: str = "", q: str = "", limit: int = 50, offset: int = 0) -> dict:
    from src.models.twin_desktop import TwinDesktopRecord

    stmt = select(TwinDesktopRecord).where(TwinDesktopRecord.kind == "leads")
    if status:
        stmt = stmt.where(TwinDesktopRecord.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(TwinDesktopRecord.name.ilike(like), TwinDesktopRecord.email.ilike(like)))
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = (await session.scalars(stmt.order_by(TwinDesktopRecord.id).offset(max(0, offset)).limit(
        max(1, min(limit, 200))))).all()
    items = []
    for r in rows:
        p = r.payload or {}
        items.append({
            "id": p.get("id"), "name": p.get("business_name") or "", "site": p.get("website_url") or "",
            "niche": p.get("niche") or "", "city": p.get("city") or "", "email": p.get("email") or "",
            "phone": p.get("phone") or "", "whatsapp": p.get("whatsapp") or "",
            "status": p.get("status") or "", "status_label": LEAD_STATUS_AR.get(p.get("status") or "", p.get("status")),
            "score": p.get("lead_score"), "summary": (p.get("summary") or "")[:300],
            "draft": p.get("draft_message") or "", "has_demo": bool(p.get("demo_content")),
        })
    return {"total": total, "items": items}


async def docs(session) -> list[dict]:
    from src.models.twin_desktop import TwinDesktopDoc

    out = []
    for name in EDITABLE_DOCS:
        d = await session.get(TwinDesktopDoc, name)
        out.append({"name": name, "title": DOC_TITLES.get(name, name), "content": d.content if d else "",
                    "updated_at": d.updated_at.isoformat() if d is not None and d.updated_at else None})
    return out


async def save_doc(session, name: str, content: str) -> dict:
    from src.models.twin_desktop import TwinDesktopDoc

    if name not in EDITABLE_DOCS:
        raise ValueError("unknown doc")
    content = (content or "")[:20000]
    d = await session.get(TwinDesktopDoc, name)
    if d is None:
        session.add(TwinDesktopDoc(name=name, content=content))
    else:
        d.content = content
    await session.commit()
    return {"saved": True, "name": name}


async def mission(session) -> dict:
    rows = await _rows(session, "mission")
    m = (rows[0].payload if rows else {}) or {}
    try:
        plan = json.loads(m.get("plan") or "{}")
    except Exception:  # noqa: BLE001
        plan = {}
    logrows = sorted(await _rows(session, "mission_log"), key=lambda r: int(r.source_id or 0))[-15:]
    deals = await _rows(session, "deals")
    auto = await _rows(session, "autosend")
    return {
        "status": m.get("status"), "status_label": MISSION_STATUS_AR.get(m.get("status") or "", m.get("status")),
        "goal_sar": plan.get("goal_sar"), "deal_sar": plan.get("deal_sar"),
        "niches": plan.get("niches") or [], "cities": plan.get("cities") or [],
        "searches": m.get("searches"), "found": m.get("found"), "drafted": m.get("drafted"),
        "note": m.get("note") or "", "updated_at": m.get("updated_at"),
        "autosend_enabled_on_pc": bool((auto[0].payload or {}).get("enabled")) if auto else False,
        "autosend_note": (auto[0].payload or {}).get("note", "") if auto else "",
        "deals": len(deals), "revenue_sar": sum(int((d.payload or {}).get("amount") or 0) for d in deals),
        "log": [{"at": (r.payload or {}).get("at"), "text": (r.payload or {}).get("text")} for r in reversed(logrows)],
    }


async def team(session) -> list[dict]:
    agg: dict[str, dict] = {}
    for r in await _rows(session, "agent_runs"):
        p = r.payload or {}
        a = agg.setdefault(p.get("agent") or "?", {"agent": p.get("agent"), "label": AGENT_AR.get(p.get("agent"), p.get("agent")),
                                                   "runs": 0, "ok": 0, "fail": 0, "blocked": 0, "skip": 0, "last_at": None})
        a["runs"] += 1
        st = p.get("status")
        if st in a:
            a[st] += 1
        if p.get("at") and (a["last_at"] is None or str(p["at"]) > str(a["last_at"])):
            a["last_at"] = p.get("at")
    return sorted(agg.values(), key=lambda x: -x["runs"])


async def approvals(session, limit: int = 50) -> list[dict]:
    rows = sorted(await _rows(session, "pending_approvals"), key=lambda r: str((r.payload or {}).get("created_at") or ""),
                  reverse=True)
    out = []
    for r in rows[:limit]:
        p = r.payload or {}
        out.append({"id": p.get("action_id"), "tool": p.get("tool_name"), "status": p.get("status"),
                    "summary": (p.get("summary") or "")[:300], "created_at": p.get("created_at")})
    return out


async def chat_history(session, limit: int = 30) -> list[dict]:
    rows = sorted(await _rows(session, "chat_history"), key=lambda r: int(r.source_id or 0))
    return [{"role": (r.payload or {}).get("role"), "content": ((r.payload or {}).get("content") or "")[:1500],
             "at": (r.payload or {}).get("created_at"), "surface": (r.payload or {}).get("surface")}
            for r in rows[-limit:]]


def telegram_state() -> dict:
    from src.config.settings import settings
    from src.services import telegram_sender

    return {"bot_configured": bool(telegram_sender.is_enabled()),
            "owner_chat_configured": bool(getattr(settings, "telegram_owner_chat_id", None)),
            "desktop_bot_was_configured": False}


async def overview(session) -> dict:
    from src.models.twin_desktop import TwinDesktopDoc

    marker = await session.get(TwinDesktopDoc, SEED_MARKER)
    meta = {}
    if marker is not None:
        try:
            meta = json.loads(marker.content or "{}")
        except Exception:  # noqa: BLE001
            meta = {}
    hb = await session.get(TwinDesktopDoc, "_meta/heartbeat")
    return {
        "imported": marker is not None, "import_meta": meta,
        "leads": await lead_counts(session), "mission": await mission(session), "team": await team(session),
        "approvals": await approvals(session), "chat": await chat_history(session), "docs": await docs(session),
        "telegram": telegram_state(),
        "heartbeat": json.loads(hb.content) if hb is not None and hb.content else None,
        "promotion": await promotion_result(session), "offers": await desktop_offer_progress(session),
        "usage": await usage_summary(session), "packages": "الباقات الرسمية: البداية 399، النمو 790، الشركات 1,490 ريال شهرياً.",
        "not_moved": [
            {"feature": "المتصفح المباشر (واتساب ويب وقراءة المحادثات والرد فيها)",
             "why": "يعتمد على متصفح مفتوح على جهازك ومسجل دخولك فيه، وما يشتغل في السحابة."},
            {"feature": "اختصار سطح المكتب ونافذة التطبيق",
             "why": "خاصة بجهازك. اللوحة نفسها صارت داخل لوحة عبد الكريم على الموقع."},
        ],
    }


async def heartbeat(session_factory) -> dict:
    """Scheduled check: the desktop data is present and readable in the cloud."""
    from src.models.twin_desktop import TwinDesktopDoc

    async with session_factory() as session:
        seeded = await ensure_seeded(session_factory)
        counts = await lead_counts(session)
        data = {"at": datetime.now(UTC).isoformat(), "leads": counts["total"], "seed": seeded.get("status")}
        hb = await session.get(TwinDesktopDoc, "_meta/heartbeat")
        if hb is None:
            session.add(TwinDesktopDoc(name="_meta/heartbeat", content=json.dumps(data)))
        else:
            hb.content = json.dumps(data)
        await session.commit()
    return {"status": "ok", **data}


HEARTBEAT_SCHEDULE_NAME = "قرين الجهاز: فحص يومي في السحابة"


async def ensure_schedule(scheduler) -> None:
    from uuid import uuid4

    from src.automation.scheduler import ScheduleConfig
    from src.models import Schedule

    try:
        async with scheduler.session_factory() as session:
            exists = (await session.execute(
                select(Schedule).where(Schedule.name == HEARTBEAT_SCHEDULE_NAME))).scalar_one_or_none()
        if exists is None:
            await scheduler.add_schedule(ScheduleConfig(
                name=HEARTBEAT_SCHEDULE_NAME, target_type="twin_desktop_check", target_id=uuid4(),
                payload={}, cron_expression="15 6 * * *", timezone="Asia/Riyadh"))
        await ensure_seeded(scheduler.session_factory)
    except Exception:  # noqa: BLE001 - never crash startup
        log.exception("desktop twin schedule/seed failed")


# ------------------------------------------------------------------ owner chat / Telegram commands
HELP_AR = (
    "أوامر القرين:\n"
    "/status — حالة القرين والجهات\n"
    "/leads — أعداد الجهات حسب الحالة\n"
    "/remember <ملاحظة> — يحفظ ملاحظة في ملف تفضيلاتك\n"
    "/mission — حالة المهمة التسويقية\n"
    "/team — شغل فريق الوكلاء\n"
    "/approvals — الموافقات المحفوظة من الجهاز\n"
    "أو اسألني أي سؤال عن الجهات والشغل."
)


async def _remember(session, note: str) -> str:
    from src.models.twin_desktop import TwinDesktopDoc

    note = (note or "").strip()
    if not note:
        return "اكتب الملاحظة بعد /remember."
    d = await session.get(TwinDesktopDoc, "user_profile.md")
    line = f"\n- ({datetime.now(UTC).strftime('%Y-%m-%d')}) {note[:500]}"
    if d is None:
        session.add(TwinDesktopDoc(name="user_profile.md", content=line.strip()))
    else:
        d.content = (d.content or "").rstrip() + line
    await session.commit()
    return "تم، حفظت الملاحظة في ملف تفضيلاتك."


async def answer(session, text: str, provider: Any = None) -> str:
    """One owner message in (panel or Telegram), one Saudi-Arabic answer out."""
    text = (text or "").strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@", 1)[0].lower()
    if cmd in ("/start", "/help", "/qareen"):
        counts = await lead_counts(session)
        return (f"هلا، أنا القرين الرقمي وصرت أشتغل في السحابة داخل لوحة عبد الكريم.\n"
                f"جهات الجهاز المحفوظة: {counts['total']}.\n\n" + HELP_AR)
    if cmd in ("/status", "/leads"):
        counts = await lead_counts(session)
        lines = [f"الجهات المحفوظة من جهازك: {counts['total']} (منها {counts['with_email']} عندها بريد)."]
        lines += [f"- {x['label']}: {x['count']}" for x in counts["by_status"]]
        if cmd == "/status":
            m = await mission(session)
            lines.append(f"المهمة التسويقية على الجهاز كانت: {m['status_label']}. {m['note']}".strip())
            lines.append("القرين يشتغل الحين من السحابة، وجهازك مو لازم يكون شغال.")
        return "\n".join(lines)
    if cmd == "/remember":
        return await _remember(session, arg)
    if cmd == "/mission":
        m = await mission(session)
        return (f"المهمة التسويقية (آخر حالة على الجهاز): {m['status_label']}\n"
                f"الهدف: {m['goal_sar']} ريال، بحث: {m['searches']}، جهات لقاها: {m['found']}، مسودات: {m['drafted']}\n"
                f"{m['note']}\nالصفقات المسجلة: {m['deals']} ({m['revenue_sar']} ريال).")
    if cmd == "/team":
        rows = await team(session)
        return "شغل فريق الوكلاء على الجهاز:\n" + "\n".join(
            f"- {r['label']}: {r['runs']} تشغيل، نجح {r['ok']}" for r in rows)
    if cmd == "/approvals":
        rows = await approvals(session)
        by: dict[str, int] = {}
        for r in rows:
            by[r["status"] or ""] = by.get(r["status"] or "", 0) + 1
        return f"الموافقات المحفوظة من الجهاز: {len(rows)}. " + "، ".join(f"{k}: {v}" for k, v in by.items())
    if cmd in ("/setdemo", "/hunt", "/outreach", "/result", "/clear"):
        return ("هذا الأمر كان في نسخة الجهاز. في السحابة البحث والتواصل يمشون عن طريق عروض القرين في لوحة عبد الكريم، "
                "وكل تواصل يطلع معه عرض خاص بالعميل.")
    return await _chat(session, text, provider)


async def _chat(session, text: str, provider: Any) -> str:
    from src.models.twin_desktop import TwinDesktopDoc
    from src.services import arabic_proofreader
    from src.services.narjis_os import llm

    counts = await lead_counts(session)
    m = await mission(session)
    parts = []
    for name in ("persona.md", "user_profile.md", "style_samples.md"):
        d = await session.get(TwinDesktopDoc, name)
        if d is not None and d.content:
            parts.append(f"## {name}\n{d.content[:2500]}")
    history = await chat_history(session, 6)
    facts = (f"جهات الجهاز المحفوظة: {counts['total']}، منها ببريد: {counts['with_email']}. "
             + "، ".join(f"{x['label']}: {x['count']}" for x in counts["by_status"])
             + f". المهمة التسويقية: {m['status_label']}، الهدف {m['goal_sar']} ريال. صفقات مسجلة: {m['deals']}.")
    system = ("أنت «القرين الرقمي» الخاص بصاحب النرجس AI، وتشتغل في السحابة داخل لوحة عبد الكريم. "
              "رد بلهجة سعودية بسيطة وواضحة، وبدون اختراع أرقام. الأرقام الوحيدة المعتمدة هي اللي تحت.\n"
              + "\n\n".join(parts))
    prompt = (f"الحقائق: {facts}\n"
              + "آخر محادثات من الجهاز:\n" + "\n".join(f"{h['role']}: {h['content'][:200]}" for h in history)
              + f"\n\nكلام صاحب المشروع: {text[:1200]}")
    reply = None
    if provider is not None and llm.ready(provider):
        reply, _meta = await llm.ask(provider, system, prompt, max_tokens=600)
    if not reply:
        reply = f"أنا معك. {facts} اكتب /help عشان تشوف الأوامر."
    try:
        reply = await arabic_proofreader.proofread_text(reply)
    except Exception:  # noqa: BLE001
        pass
    await _save_chat(session, text, reply)
    return reply


async def _save_chat(session, text: str, reply: str) -> None:
    from src.models.twin_desktop import TwinDesktopRecord

    now = datetime.now(UTC)
    base = int(now.timestamp() * 1000)
    for i, (role, content) in enumerate((("user", text), ("assistant", reply))):
        session.add(TwinDesktopRecord(kind="cloud_chat", source_id=f"{base}-{i}", status=role, name=role,
                                      payload={"role": role, "content": content[:4000], "at": now.isoformat(),
                                               "surface": "cloud"}))
    await session.commit()


async def cloud_chat(session, limit: int = 20) -> list[dict]:
    rows = sorted(await _rows(session, "cloud_chat"), key=lambda r: r.source_id)
    return [r.payload for r in rows[-limit:]]


# ------------------------------------------------------------------ Telegram
def is_owner_chat(chat_id: Any, chat_type: str = "") -> bool:
    from src.config.settings import settings

    owner = str(getattr(settings, "telegram_owner_chat_id", "") or "").strip()
    return bool(owner) and str(chat_id) == owner and (chat_type in ("", "private"))


async def handle_telegram_owner(session_factory, payload: dict, provider: Any = None) -> Optional[dict]:
    """If this update is the owner talking to the bot in private, answer as the twin.

    Returns None when the update is not from the owner (normal customer flow).
    """
    message = payload.get("message") or payload.get("edited_message") or {}
    chat = message.get("chat") or {}
    if not message or not is_owner_chat(chat.get("id"), chat.get("type") or ""):
        return None
    text = str(message.get("text") or message.get("caption") or "").strip()
    if not text:
        return {"handled": True, "sent": False}
    async with session_factory() as session:
        reply = await answer(session, text, provider)
    from src.services import telegram_sender

    res = await telegram_sender.send_text(chat.get("id"), reply)
    return {"handled": True, "sent": bool(res.get("ok"))}

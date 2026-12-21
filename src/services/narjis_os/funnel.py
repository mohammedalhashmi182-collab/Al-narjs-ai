"""B2B sales funnel: lead rows, events (reply, meeting, signed, unsubscribe), follow-ups, real numbers.

One row per company in ``company_decisions`` (actor ``narjis-b2b``), owner-only like the lead cards.
Nothing here is estimated: every number is a count or a sum over stored rows, and an empty table
shows zeros. A reply, unsubscribe, meeting or signed deal stops the sequence for that company.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from typing import Any, Awaitable, Callable, Optional
from uuid import uuid4

from sqlalchemy import select

from src.services.narjis_os import leads, offers, sequence

logger = logging.getLogger(__name__)
ACTOR = "narjis-b2b"
EVENT_KINDS = ("reply", "meeting", "signed", "unsubscribe", "closed")
_STATUS_OF = {"reply": "replied", "meeting": "meeting", "signed": "signed", "unsubscribe": "unsubscribed", "closed": "closed"}


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def max_per_day() -> int:
    try:
        return max(0, int(os.getenv("NARJIS_B2B_DAILY_MAX", "20")))
    except ValueError:
        return 20


async def _rows(session, limit: int = 1000) -> list:
    from src.models import Decision

    return list((await session.execute(select(Decision).where(Decision.actor == ACTOR)
                                       .order_by(Decision.created_at.desc()).limit(limit))).scalars().all())


async def get(session, email: str):
    from src.models import Decision

    return (await session.execute(select(Decision).where(
        Decision.actor == ACTOR, Decision.decision == f"b2b:{_norm(email)}"))).scalar_one_or_none()


def _set(row, **changes) -> dict:
    ev = dict(row.evidence or {})
    ev.update(changes)
    row.evidence = ev
    return ev


async def record_sent(session, *, email: str, company: str, sector: str, variant: str, step: int = 1,
                      site: str = "", at: Optional[datetime] = None, via: str = "app") -> Any:
    """Record that email number ``step`` went out to this company (creates the row on step 1)."""
    from src.models import Decision

    e = _norm(email)
    at = at or datetime.now(UTC)
    row = await get(session, e)
    entry = {"step": int(step), "at": at.isoformat(), "variant": variant, "via": via}
    if row is None:
        row = Decision(id=uuid4(), decision=f"b2b:{e}", reason=None, actor=ACTOR, status="b2b", evidence={
            "email": e, "company": company[:160], "sector": sector, "site": site[:300], "variant": variant,
            "status": "active", "step": int(step), "first_sent_at": at.isoformat(), "sent_log": [entry]})
        session.add(row)
    else:
        ev = dict(row.evidence or {})
        log = list(ev.get("sent_log") or []) + [entry]
        _set(row, step=max(int(ev.get("step") or 0), int(step)), sent_log=log, hold=None,
             first_sent_at=ev.get("first_sent_at") or at.isoformat())
    await session.flush()
    return row


async def record_event(session, email: str, kind: str, *, amount_sar: Optional[int] = None, note: str = "",
                       src: str = "") -> dict:
    """Reply / meeting / signed / unsubscribe / closed for one company. Unknown emails still get suppressed on unsubscribe."""
    if kind not in EVENT_KINDS:
        raise ValueError("kind")
    e = _norm(email)
    now = datetime.now(UTC).isoformat()
    row = await get(session, e)
    if kind == "unsubscribe":
        from src.services import suppression

        pairs = [p for p in suppression.fingerprints_for(e) if p[0] == "email"]
        if pairs:
            await suppression.store_fingerprints(session, pairs)
    if row is None:
        return {"found": False, "kind": kind}
    ev = dict(row.evidence or {})
    events = list(ev.get("events") or []) + [{"kind": kind, "at": now, "note": (note or "")[:200], "src": src}]
    changes: dict[str, Any] = {"events": events, "status": _STATUS_OF[kind]}
    if kind == "reply":
        changes["replied_at"] = ev.get("replied_at") or now
    if kind == "meeting":
        changes["replied_at"] = ev.get("replied_at") or now
        changes["meeting_at"] = now
    if kind == "signed":
        changes["replied_at"] = ev.get("replied_at") or now
        changes["signed_at"] = now
        changes["signed_sar"] = max(0, int(amount_sar or 0))
    if kind == "unsubscribe":
        changes["unsubscribed_at"] = now
    _set(row, **changes)
    await session.flush()
    return {"found": True, "kind": kind, "status": changes["status"]}


async def funnel(session, now: Optional[datetime] = None) -> dict:
    """The owner-page numbers. Real data only; zeros when there is nothing."""
    from src.config.settings import settings
    from src.models import Decision

    # Board previews are capped. The displayed totals must include older sends.
    evs = [ev or {} for ev in await session.scalars(select(Decision.evidence).where(Decision.actor == ACTOR))]
    sends = [s for ev in evs for s in (ev.get("sent_log") or [])]
    b2b_today = sum(1 for s in sends if leads.is_today(s.get("at"), now))
    card_sent = (await session.scalars(
        select(Decision.evidence["sent_at"].as_string()).where(
            Decision.actor == leads.ACTOR,
            Decision.evidence["outreach"].as_string().in_((*leads.SENT_STATES, "sent_manual")),
        )
    )).all()
    card_today = sum(1 for at in card_sent if leads.is_today(at, now))
    replies = sum(1 for e in evs if e.get("replied_at"))
    meetings = sum(1 for e in evs if e.get("meeting_at"))
    signed = [e for e in evs if e.get("signed_at")]
    signed_sar = sum(int(e.get("signed_sar") or 0) for e in signed)
    target = int(settings.revenue_target_sar)
    by_variant = []
    for v in sequence.VARIANTS:
        firsts = [e for e in evs if e.get("variant") == v]
        got = sum(1 for e in firsts if e.get("replied_at"))
        by_variant.append({"variant": v, "label_ar": sequence.VARIANT_LABEL_AR[v], "companies": len(firsts), "replies": got,
                           "reply_rate_pct": round(100 * got / len(firsts), 1) if firsts else None})
    waiting = sum(1 for e in evs if e.get("hold") == "reply_check_unavailable"
                  and e.get("status") not in sequence.STOP_STATES)
    return {
        "sent_today": b2b_today + card_today, "sent_total": len(sends) + len(card_sent),
        "b2b": {"companies": len(evs), "sent_today": b2b_today, "sent_total": len(sends),
                "active": sum(1 for e in evs if (e.get("status") or "active") not in sequence.STOP_STATES),
                "unsubscribed": sum(1 for e in evs if e.get("status") == "unsubscribed"),
                "followups_waiting_reply_check": waiting},
        "replies": replies, "meetings": meetings, "signed_deals": len(signed),
        "signed_sar": signed_sar, "target_sar": target, "remaining_sar": max(0, target - signed_sar),
        "progress_pct": round(100 * signed_sar / target, 1) if target else 0.0,
        "by_variant": by_variant,
        "offer": {"name_ar": offers.OFFER_NAME_AR, "trial_hours": offers.TRIAL_HOURS},
    }


# --------------------------------------------------------------------------- follow-ups
ReplyChecker = Callable[[str, datetime], Awaitable[Optional[bool]]]


def _gmail_replied_sync(email: str, since: datetime) -> Optional[bool]:
    """True/False from the Al Narjis Gmail inbox; None when the inbox cannot be read (no read access)."""
    import httpx

    if not all(os.environ.get(k) for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REFRESH_TOKEN")):
        return None
    try:
        tok = httpx.post("https://oauth2.googleapis.com/token", timeout=20, data={
            "client_id": os.environ["GOOGLE_OAUTH_CLIENT_ID"], "client_secret": os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
            "refresh_token": os.environ["GOOGLE_OAUTH_REFRESH_TOKEN"], "grant_type": "refresh_token"})
        tok.raise_for_status()
        r = httpx.get("https://gmail.googleapis.com/gmail/v1/users/me/messages", timeout=20,
                      headers={"Authorization": "Bearer " + tok.json()["access_token"]},
                      params={"q": f"from:{email} after:{int(since.timestamp())}", "maxResults": 1})
        if r.status_code != 200:
            return None
        return bool(r.json().get("messages"))
    except Exception:  # noqa: BLE001 - no verdict is better than a wrong one
        return None


async def gmail_replied(email: str, since: datetime) -> Optional[bool]:
    return await asyncio.to_thread(_gmail_replied_sync, email, since)


async def run_followups(session_factory, *, sender=None, now: Optional[datetime] = None,
                        reply_checker: Optional[ReplyChecker] = None, limit: int = 10) -> dict:
    """Send the follow-ups that are due today. Stops for replies, unsubscribes, meetings and signed deals."""
    from src.services import suppression
    from src.services.narjis_os import audit, memory, outreach

    now = now or datetime.now(UTC)
    rep = {"sent": 0, "due": 0, "held": 0, "stopped": 0, "errors": 0}
    if not outreach.enabled():
        rep["disabled"] = True
        return rep
    if sender is None and not outreach.channel_ready():
        rep["no_channel"] = True
        return rep
    checker = reply_checker or gmail_replied
    blind = os.getenv("NARJIS_FOLLOWUP_BLIND", "").strip() in ("1", "true", "yes")
    async with session_factory() as s:
        for row in reversed(await _rows(s, 500)):
            ev = dict(row.evidence or {})
            step = sequence.next_step_due(ev, now)
            if step is None:
                continue
            rep["due"] += 1
            email = ev["email"]
            if await suppression.is_suppressed(s, email):
                _set(row, status="unsubscribed")
                rep["stopped"] += 1
                continue
            today_b2b = sum(1 for r in await _rows(s, 500) for x in ((r.evidence or {}).get("sent_log") or [])
                            if leads.is_today(x.get("at"), now))
            if today_b2b >= max_per_day() or await leads.sent_today(s, now) + today_b2b >= outreach.daily_cap(now) or rep["sent"] >= limit:
                rep["held"] += 1
                continue
            last = (ev.get("sent_log") or [{}])[-1].get("at") or ev.get("first_sent_at")
            replied = await checker(email, datetime.fromisoformat(last)) if last else None
            if replied is True:
                await record_event(s, email, "reply", note="تم اكتشافه في صندوق البريد")
                rep["stopped"] += 1
                continue
            if replied is None and (not blind or ev.get("growth_demo")):
                _set(row, hold="reply_check_unavailable")
                rep["held"] += 1
                continue
            msg = sequence.compose(variant=ev.get("variant") or "formal", step=step, company=ev.get("company") or "",
                                   sector=ev.get("sector") or "", email=email)
            if ev.get("growth_demo"):
                from src.services import lead_demo
                msg["body"] = lead_demo.with_demo_line(msg["body"], sequence.SITE + ev["growth_demo"])
            verdict = outreach.check(msg)
            if not verdict["passed"]:
                _set(row, hold="message_failed_quality")
                await memory.remember(s, "متابعة B2B توقفت عند الناقد: " + "، ".join(verdict["issues"][:4]),
                                      kind="outreach", role="critic")
                rep["held"] += 1
                continue
            try:
                ok = await (sender or outreach._send)(email, msg)
            except Exception as exc:  # noqa: BLE001
                logger.warning("b2b follow-up failed: %s", type(exc).__name__)
                ok = False
            if not ok:
                _set(row, hold="send_failed")
                rep["errors"] += 1
                continue
            await record_sent(s, email=email, company=ev.get("company") or "", sector=ev.get("sector") or "",
                              variant=ev.get("variant") or "formal", step=step, at=now)
            await audit.log(s, "outreach", f"أُرسلت المتابعة {step} من {len(ev.get('cadence') or sequence.SEQUENCE_DAYS)} لشركة B2B ({ev.get('variant')})",
                            reason="سلسلة متابعة؛ تتوقف عند الرد أو الإيقاف", status="sent")
            rep["sent"] += 1
        await s.commit()
    return rep


# --------------------------------------------------------------------------- emails sent outside the app
SEED_DIR = "data/b2b_batches"


async def import_batches(session_factory, base: Optional[str] = None) -> dict:
    """Read ``data/b2b_batches/*.json``: first emails sent by the assistant from the Al Narjis Gmail, plus replies
    seen there. Idempotent: a step or event already stored is skipped. Format:
    ``{"leads": [{email, company, sector, variant, step, sent_at, site}], "events": [{email, kind, at, amount_sar, note}]}``."""
    import json
    from pathlib import Path

    root = Path(base) if base else Path(__file__).resolve().parents[3] / SEED_DIR
    rep = {"files": 0, "leads": 0, "events": 0}
    if not root.is_dir():
        return rep
    async with session_factory() as s:
        for f in sorted(root.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rep["files"] += 1
            for lead in data.get("leads") or []:
                e = _norm(lead.get("email", ""))
                row = await get(s, e)
                step = int(lead.get("step") or 1)
                if row is not None and any(int(x.get("step") or 0) == step for x in (row.evidence or {}).get("sent_log") or []):
                    continue
                at = datetime.fromisoformat(lead["sent_at"]) if lead.get("sent_at") else datetime.now(UTC)
                await record_sent(s, email=e, company=lead.get("company", ""), sector=lead.get("sector", "estore"),
                                  variant=lead.get("variant", "formal"), step=step, site=lead.get("site", ""), at=at,
                                  via=lead.get("via", "gmail"))
                rep["leads"] += 1
            for ev in data.get("events") or []:
                row = await get(s, ev.get("email", ""))
                key = f"{ev.get('kind')}@{ev.get('at', '')}"
                if row is not None and any(f"{x.get('kind')}@{x.get('src', '')}" == key for x in (row.evidence or {}).get("events") or []):
                    continue
                if row is not None and (row.evidence or {}).get("status") in ("unsubscribed",) and ev.get("kind") != "unsubscribe":
                    continue
                res = await record_event(s, ev["email"], ev["kind"], amount_sar=ev.get("amount_sar"), note=ev.get("note", ""),
                                         src=ev.get("at", ""))
                if res.get("found"):
                    rep["events"] += 1
        await s.commit()
    return rep

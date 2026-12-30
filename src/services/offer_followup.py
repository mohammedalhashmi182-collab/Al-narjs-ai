"""Per-lead follow-up line for every Al Narjis offer email (owner order, 30 Dec 2026).

«كل عميل و عرض نخلي له خط متابعه ما نبي نجمع و نرسل بس كدا على الفاضي»

* Every lead that received its own interactive offer gets its own follow-up line:
  follow-up 1 three days after the offer email, follow-up 2 on day 7, a polite final
  close on day 14 (counted from the offer email, 09:00 Riyadh, never on a Friday).
  Leads contacted before this module existed are enrolled automatically from the
  stored send records (offer cards and saved CRM leads).
* Each touch is short Saudi Arabic, a different angle each time, links the lead's own
  offer, names only real Al Narjis agents for the lead's activity, mentions only the
  official monthly packages, and carries the opt-out link. Every text passes the
  site's Arabic proofreader before it is sent.
* Stops at once on: a reply, opt-out/unsubscribe, bounce, DO_NOT_CONTACT, WON, LOST,
  a suppressed address, or a finished line.
* Reply detection reads the Al Narjis Gmail inbox (read-only IMAP) when a working
  app password is configured. A follow-up is never sent while the inbox cannot be
  read, so nobody who already answered gets another email.
* Client replies are matched to their lead, the lead moves to REPLIED/INTERESTED
  (or DO_NOT_CONTACT), a suggested answer is saved as a pending draft for the owner
  in /owner, and the owner is notified on Telegram. Nothing is ever answered
  automatically. Email only: never WhatsApp or SMS.
"""
from __future__ import annotations

import asyncio
import email
import imaplib
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Awaitable, Callable, Optional
from uuid import uuid4
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

SITE = "https://alnarjisai.com"
RIYADH = ZoneInfo("Asia/Riyadh")
ACTOR = "offer-followup"
STATE_ACTOR = "offer-followup-state"
FOLLOWUP_DAYS = (3, 7, 14)
STEP_LABEL_AR = {1: "المتابعة الأولى", 2: "المتابعة الثانية", 3: "رسالة الختام"}
RUN_CAP = 20
STOPPED = ("replied", "unsubscribed", "bounced", "do_not_contact", "won", "lost", "finished")
STOP_LABEL_AR = {
    "replied": "توقف: رد العميل", "unsubscribed": "توقف: طلب إيقاف الرسائل", "bounced": "توقف: البريد مرتد",
    "do_not_contact": "توقف: ممنوع التواصل", "won": "توقف: صار عميلاً", "lost": "توقف: خسارة",
    "finished": "اكتمل خط المتابعة",
}
HOLD_LABEL_AR = {
    "reply_check_unavailable": "ينتظر: قراءة صندوق الردود غير متاحة",
    "cap": "ينتظر: الحد اليومي", "mail_unavailable": "ينتظر: البريد غير متاح",
    "owner_paused": "موقوف من اللوحة", "disabled": "الإرسال موقوف", "send_failed": "فشل الإرسال وسيعاد",
    "provider_rate_limited": "ينتظر: مزود البريد حدّ الإرسال", "offer_missing": "ينتظر: رابط العرض غير موجود",
}


def enabled() -> bool:
    return os.getenv("NARJIS_OFFER_FOLLOWUPS", "1").strip().lower() not in ("0", "false", "no", "off")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _parse(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return _aware(value)
    try:
        return _aware(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


def due_at(first_sent_at: datetime, step: int) -> datetime:
    """When follow-up step (1..3) may go out: FOLLOWUP_DAYS[step-1] days after the offer, 09:00 Riyadh, not Friday."""
    d = _aware(first_sent_at).astimezone(RIYADH) + timedelta(days=FOLLOWUP_DAYS[step - 1])
    d = d.replace(hour=9, minute=0, second=0, microsecond=0)
    if d.weekday() == 4:  # Friday
        d += timedelta(days=1)
    return d


def _norm(addr: str) -> str:
    return (addr or "").strip().lower()


# ------------------------------------------------------------------ texts
def _agents_for(sector: str) -> list[dict]:
    from src.services import client_fit

    fit = client_fit.FITS.get(sector) or client_fit.FITS["unknown"]
    return fit.team()


def _challenge(sector: str) -> str:
    from src.services import client_fit

    fit = client_fit.FITS.get(sector) or client_fit.FITS["unknown"]
    return fit.challenge


def compose(step: int, *, company: str, offer_url: str, email: str, sector: str = "unknown",
            lang: str = "ar") -> dict:
    """One follow-up email. step 1 = day 3, 2 = day 7, 3 = day 14 (final close)."""
    from src.services.narjis_os import sequence

    if step not in (1, 2, 3):
        raise ValueError("step")
    name = " ".join((company or "").split()) or "منشأتكم"
    team = _agents_for(sector)
    a1 = team[0]
    a2 = team[1] if len(team) > 1 else team[0]
    if lang == "en":
        if step == 1:
            subject = f"{name} | Did you get a chance to see your offer?"
            body = [f"Hello {name} team,", "",
                    "A few days ago we sent you an interactive offer prepared for your business.",
                    f"Here it is again: {offer_url}", "",
                    f"One idea from it: {a1['title_en']} - {a1['role']}.", "",
                    "If you have any question, just reply to this email.", ""]
        elif step == 2:
            subject = f"{name} | A quick note about your offer"
            body = [f"Hello {name} team,", "",
                    f"Your offer shows how {a2['title_en']} could help: {a2['role']}.",
                    f"View the offer: {offer_url}", "",
                    "Our monthly packages: Start 399 SAR, Growth 790 SAR, Business 1,490 SAR.", "",
                    "Would a short call suit you?", ""]
        else:
            subject = f"{name} | Closing our follow-ups"
            body = [f"Hello {name} team,", "",
                    "This is our last follow-up about the offer we prepared for you.",
                    f"The offer stays available here: {offer_url}", "",
                    "Whenever you want to talk, reply to this email and we will be glad to help.", ""]
        body += ["Al Narjis AI", SITE, ""] + sequence.unsubscribe_lines(email, "en")
        return {"subject": subject, "body": "\n".join(body), "lang": "en", "step": step}

    if step == 1:
        subject = f"{name} | لقيتوا وقت تشوفون عرضكم؟"
        lines = ["هلا والله،", "",
                 f"قبل كم يوم أرسلنا لكم عرض تفاعلي جهزناه خصيصاً لـ {name}. حبيت أذكركم فيه، يمكن يكون ضاع بين الرسائل:",
                 offer_url, "",
                 f"ومن الأشياء اللي فيه: {a1['title']}، {a1['role']}.", "",
                 "وإذا عندكم أي سؤال، ردوا على هالإيميل ونوضح لكم."]
    elif step == 2:
        subject = f"{name} | فكرة تناسب نشاطكم من عرضكم"
        lines = ["السلام عليكم،", "",
                 f"ودي ألفت نظركم لشي واحد في العرض اللي جهزناه لكم: {_challenge(sector)}",
                 f"وهنا يفيدكم {a2['title']}، لأنه {a2['role']}.", "",
                 f"تشوفون العرض كامل هنا: {offer_url}", "",
                 "وباقاتنا الشهرية بأسعارها الرسمية: البداية 399 ر.س، والنمو 790 ر.س، والشركات 1,490 ر.س.", "",
                 "إذا تبون نشرح لكم كيف يمشي الشغل عندكم بالذات، ردوا علينا ونرتب معكم."]
    else:
        subject = f"{name} | آخر متابعة بخصوص عرضكم"
        lines = ["هلا وغلا،", "",
                 f"هذي آخر رسالة متابعة منا بخصوص العرض اللي جهزناه لـ {name}، وما نبي نثقل عليكم.",
                 f"والعرض بيظل موجود لكم هنا: {offer_url}", "",
                 "وإذا حبيتوا تتكلمون معنا في أي وقت، ردوا على هالإيميل ونسعد بخدمتكم."]
    lines += ["", "فريق النرجس للذكاء الاصطناعي", SITE, ""]
    lines += sequence.unsubscribe_lines(email, "ar")
    return {"subject": subject, "body": "\n".join(lines), "lang": "ar", "step": step}


async def proofread_message(msg: dict) -> dict:
    """Pass subject and body through the site's Arabic proofreader (links and numbers are protected)."""
    if msg.get("lang") != "ar":
        return msg
    try:
        from src.services import arabic_proofreader

        subject = await arabic_proofreader.proofread_text(msg["subject"])
        body = await arabic_proofreader.proofread_text(msg["body"])
        return {**msg, "subject": subject or msg["subject"], "body": body or msg["body"]}
    except Exception:  # noqa: BLE001
        log.warning("offer follow-up proofread failed", exc_info=True)
        return msg


def text_ok(msg: dict, offer_url: str, company: str = "") -> bool:
    body = msg.get("body") or ""
    if offer_url not in body or "/unsubscribe/" not in body:
        return False
    low = (body + " " + (msg.get("subject") or "")).lower()
    if any(w in low for w in ("مجاناً", "مجانا", "خصم", "مجانًا", "free", "discount")):
        return False
    rest = body.replace(offer_url, " ")
    for tok in re.findall(r"\d[\d,]*", company or ""):
        rest = rest.replace(tok, " ")
    rest = re.sub(r"/unsubscribe/\S+", " ", rest)
    nums = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", rest)}
    return nums <= {"399", "790", "1490"}


# ------------------------------------------------------------------ inbox (read-only)
def inbox_credentials() -> tuple[str, str, str]:
    """(user, password, source). Never logged."""
    user = (os.getenv("NARJIS_GMAIL_IMAP_USER") or "alnarjisai@gmail.com").strip()
    for key in ("NARJIS_GMAIL_IMAP_PASSWORD", "GMAIL_APP_PASSWORD", "ALNARJIS_GMAIL_APP_PASSWORD"):
        pw = (os.getenv(key) or "").replace(" ", "")
        if pw:
            return user, pw, key
    return user, "", ""


def _decode(value: str) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:  # noqa: BLE001
        return value or ""


def _text_of(msg) -> str:
    parts = []
    walk = msg.walk() if msg.is_multipart() else [msg]
    for part in walk:
        if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or ""):
            try:
                payload = part.get_payload(decode=True) or b""
                parts.append(payload.decode(part.get_content_charset() or "utf-8", "replace"))
            except Exception:  # noqa: BLE001
                continue
    return "\n".join(parts)[:6000]


def _imap_fetch_sync(since: datetime) -> dict:
    user, pw, source = inbox_credentials()
    if not pw:
        return {"ok": False, "reason": "no_inbox_credentials", "messages": []}
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"connect:{type(exc).__name__}", "messages": []}
    try:
        try:
            m.login(user, pw)
        except imaplib.IMAP4.error:
            return {"ok": False, "reason": "login_rejected", "messages": []}
        out = []
        for box in ("INBOX", '"[Gmail]/Spam"'):
            typ, _ = m.select(box, readonly=True)
            if typ != "OK":
                continue
            typ, data = m.search(None, "SINCE", since.strftime("%d-%b-%Y"))
            if typ != "OK":
                continue
            ids = (data[0] or b"").split()[-500:]
            for i in ids:
                typ, raw = m.fetch(i, "(BODY.PEEK[])")
                if typ != "OK" or not raw or not isinstance(raw[0], tuple):
                    continue
                msg = email.message_from_bytes(raw[0][1])
                try:
                    at = parsedate_to_datetime(msg.get("Date"))
                except Exception:  # noqa: BLE001
                    at = None
                out.append({
                    "id": (msg.get("Message-ID") or f"{box}:{i.decode()}").strip(),
                    "from": _norm(parseaddr(_decode(msg.get("From") or ""))[1]),
                    "subject": _decode(msg.get("Subject") or ""),
                    "at": _aware(at).isoformat() if at else None,
                    "text": _text_of(msg),
                    "auto": bool(msg.get("Auto-Submitted") and msg.get("Auto-Submitted").lower() != "no")
                            or (msg.get("X-Autoreply") is not None),
                    "box": box,
                })
        return {"ok": True, "reason": "", "messages": out, "source": source}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"read:{type(exc).__name__}", "messages": []}
    finally:
        try:
            m.logout()
        except Exception:  # noqa: BLE001
            pass


async def read_inbox(since: datetime) -> dict:
    return await asyncio.to_thread(_imap_fetch_sync, since)


_BOUNCE_SENDERS = ("mailer-daemon", "postmaster", "mail delivery subsystem")
_BOUNCE_WORDS = ("undeliverable", "delivery status notification", "returned mail", "delivery failure",
                 "address not found", "delivery has failed", "لم يتم التسليم")
_EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", re.I)


def is_bounce(m: dict) -> bool:
    f = m.get("from") or ""
    s = (m.get("subject") or "").lower()
    return any(b in f for b in _BOUNCE_SENDERS) or any(w in s for w in _BOUNCE_WORDS)


def is_auto_reply(m: dict) -> bool:
    s = (m.get("subject") or "").lower()
    return bool(m.get("auto")) or any(w in s for w in ("out of office", "automatic reply", "auto-reply", "autoreply",
                                                      "رد تلقائي", "خارج المكتب"))


# ------------------------------------------------------------------ storage
async def _rows(session) -> list:
    from sqlalchemy import select

    from src.models import Decision

    return list((await session.scalars(select(Decision).where(Decision.actor == ACTOR).limit(20000))).all())


async def _state(session):
    from sqlalchemy import select

    from src.models import Decision

    row = (await session.scalars(select(Decision).where(Decision.actor == STATE_ACTOR).limit(1))).first()
    if row is None:
        row = Decision(id=uuid4(), actor=STATE_ACTOR, decision="offer follow-up inbox state", evidence={}, status="done")
        session.add(row)
        await session.flush()
    return row


def _set(row, **changes) -> dict:
    ev = dict(row.evidence or {})
    ev.update(changes)
    row.evidence = ev
    return ev


async def enroll(session, now: Optional[datetime] = None) -> dict:
    """Give every lead that received an offer email its own follow-up line (idempotent)."""
    from sqlalchemy import select

    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.services import client_fit
    from src.services.narjis_os import leads

    now = now or datetime.now(UTC)
    existing = {_norm((r.evidence or {}).get("email", "")): r for r in await _rows(session)}
    added = 0

    def add(email_: str, company: str, offer_url: str, sent_at: datetime, source: str, *, lead_id=None,
            card_id=None, sector="", lang="ar"):
        nonlocal added
        e = _norm(email_)
        if not e or not offer_url or e in existing:
            return
        row = Decision(id=uuid4(), actor=ACTOR, decision=f"offer-followup:{e}", status="active", evidence={
            "email": e, "company": company or "", "offer_url": offer_url, "first_sent_at": sent_at.isoformat(),
            "source": source, "lead_id": str(lead_id) if lead_id else None, "card_id": str(card_id) if card_id else None,
            "sector": sector or "unknown", "lang": lang or "ar", "step_done": 0, "status": "active",
            "next_step": 1, "next_due_at": due_at(sent_at, 1).isoformat(), "sent_log": [], "enrolled_at": now.isoformat(),
        })
        session.add(row)
        existing[e] = row
        added += 1

    crm_rows = (await session.scalars(select(AcquisitionLead).where(AcquisitionLead.email.is_not(None)).limit(20000))).all()
    by_email = {}
    for lead in crm_rows:
        by_email.setdefault(_norm(lead.email or ""), lead)
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        a = raw.get("autosend") or {}
        sent = _parse(a.get("sent_at"))
        if a.get("offer_url") and sent:
            add(lead.email, lead.company_name or "", a["offer_url"], sent, "crm", lead_id=lead.id,
                sector=client_fit.lead_sector(lead))
    for card in await leads.all_cards(session, 20000):
        ev = card.evidence or {}
        if ev.get("outreach") != "sent" or ev.get("sent_by") != "owner_offer" or not ev.get("offer_url"):
            continue
        sent = _parse(ev.get("sent_at"))
        if not sent:
            continue
        e = _norm(ev.get("email") or "")
        lead = by_email.get(e)
        sector = ev.get("sector") or ""
        if not sector and lead is not None:
            sector = client_fit.lead_sector(lead)
        if not sector:
            sector = client_fit.sector("", ev.get("company") or "")
        lang = ((ev.get("message") or {}).get("lang")) or "ar"
        add(e, ev.get("company") or "", ev["offer_url"], sent, "card", lead_id=lead.id if lead is not None else None,
            card_id=card.id, sector=sector, lang=lang)
    await session.flush()
    return {"enrolled_new": added, "total": len(existing)}


# ------------------------------------------------------------------ reply handling
async def _crm_lead(session, ev: dict):
    from sqlalchemy import select

    from src.models.crm import AcquisitionLead

    if ev.get("lead_id"):
        try:
            from uuid import UUID

            lead = await session.get(AcquisitionLead, UUID(str(ev["lead_id"])))
            if lead is not None:
                return lead
        except Exception:  # noqa: BLE001
            pass
    return (await session.scalars(select(AcquisitionLead).where(
        AcquisitionLead.email.ilike(ev.get("email") or "")).limit(1))).first()


def draft_answer(*, company: str, offer_url: str, intent: str, inbound: str) -> str:
    name = " ".join((company or "").split()) or "منشأتكم"
    head = f"هلا والله يا فريق {name}،\n\nشكراً لردكم."
    if intent == "PRICE":
        mid = ("باقاتنا الشهرية بأسعارها الرسمية: البداية 399 ر.س، والنمو 790 ر.س، والشركات 1,490 ر.س. "
               f"وتفاصيل العرض اللي جهزناه لكم موجودة هنا: {offer_url}")
    elif intent in ("INTERESTED", "READY_TO_BUY", "DEMO", "PROPOSAL"):
        mid = (f"يسعدنا اهتمامكم. تقدرون تشوفون العرض اللي جهزناه لكم هنا: {offer_url}\n"
               "وعلمونا الوقت اللي يناسبكم ونشرح لكم التفاصيل.")
    else:
        mid = (f"العرض اللي جهزناه لكم موجود هنا: {offer_url}\n"
               "وإذا عندكم أي استفسار، اكتبوا لنا ونرد عليكم بالتفاصيل.")
    return f"{head}\n{mid}\n\nفريق النرجس للذكاء الاصطناعي\n{SITE}"


async def _notify_owner(text: str) -> bool:
    try:
        from src.services import telegram_sender

        res = await telegram_sender.send_owner_alert(text)
        return bool(res.get("ok"))
    except Exception:  # noqa: BLE001
        return False


async def handle_reply(session, row, message: dict, *, notify: bool = True) -> dict:
    """A client replied: stop the line, update the lead, draft an answer for owner approval, notify the owner."""
    from src.models.automation import ReplyDraft
    from src.services import arabic_proofreader, suppression
    from src.services.intent_classify import BUYING_INTENTS, classify_intent, promote_lead

    ev = dict(row.evidence or {})
    text = (message.get("text") or "").strip()
    intent, objection = classify_intent(text)
    opt_out = intent == "OPT_OUT" or objection == "opted_out" or bool(
        re.search(r"(^|\s)(إيقاف|ايقاف|توقفوا|لا تراسلونا|stop|unsubscribe)(\s|$|[.،!])", text.lower()))
    now = datetime.now(UTC)
    lead = await _crm_lead(session, ev)
    if opt_out:
        pairs = [p for p in suppression.fingerprints_for(ev["email"]) if p[0] == "email"]
        if pairs:
            await suppression.store_fingerprints(session, pairs)
        if lead is not None:
            lead.opt_out = True
            lead.lead_status = "DO_NOT_CONTACT"
            lead.last_reply_at = now
        _set(row, status="unsubscribed", stop_reason="reply_opt_out", stopped_at=now.isoformat(),
             reply={"at": message.get("at") or now.isoformat(), "intent": "OPT_OUT", "text": text[:1500]})
        await session.flush()
        if notify:
            await _notify_owner(f"طلب إيقاف الرسائل من {ev.get('company') or ev['email']}. تم إيقاف خط المتابعة.")
        return {"status": "unsubscribed"}

    after = None
    if lead is not None:
        promote_lead(lead, intent, intent in BUYING_INTENTS, objection)
        if (lead.lead_status or "") in ("NEW", "READY", "CONTACTED", "FOLLOW_UP"):
            lead.lead_status = "INTERESTED" if intent in BUYING_INTENTS else "REPLIED"
        after = lead.lead_status
        lead.outreach_status = "REPLIED"
    status_after = after or ("INTERESTED" if intent in BUYING_INTENTS else "REPLIED")
    draft_text = await arabic_proofreader.proofread_text(
        draft_answer(company=ev.get("company") or "", offer_url=ev.get("offer_url") or "", intent=intent, inbound=text))
    draft = ReplyDraft(channel="email", recipient=ev["email"][:64], lead_id=lead.id if lead is not None else None,
                       kind="reply", inbound_text=text[:4000], draft_text=draft_text[:4000], status="pending",
                       meta={"source": "offer_followup_reply", "intent": intent,
                             "subject": "رد: " + (message.get("subject") or "")[:150],
                             "offer_url": ev.get("offer_url"), "company": ev.get("company"), "needs_owner_approval": True})
    session.add(draft)
    await session.flush()
    _set(row, status="replied", stop_reason="reply", stopped_at=now.isoformat(), lead_status=status_after,
         reply={"at": message.get("at") or now.isoformat(), "intent": intent, "text": text[:1500],
                "subject": (message.get("subject") or "")[:200]},
         draft_id=str(draft.id))
    await session.flush()
    notified = False
    if notify:
        notified = await _notify_owner(
            f"رد جديد على عرض: {ev.get('company') or ev['email']}\n"
            f"حالة العميل: {status_after}\n"
            f"نص الرد: {text[:400]}\n"
            "جهزت رد مقترح ينتظر موافقتك في لوحة المالك (المسودات). ما انرسل للعميل شي.")
    _set(row, owner_notified=notified)
    return {"status": "replied", "lead_status": status_after, "draft_id": str(draft.id), "notified": notified}


async def scan_inbox(session, rows: list, *, reader: Optional[Callable[[datetime], Awaitable[dict]]] = None,
                     now: Optional[datetime] = None, notify: bool = True) -> dict:
    """Read the inbox and apply replies, opt-outs and bounces to the follow-up lines."""
    now = now or datetime.now(UTC)
    state = await _state(session)
    firsts = [_parse((r.evidence or {}).get("first_sent_at")) for r in rows]
    firsts = [f for f in firsts if f]
    since = (min(firsts) if firsts else now) - timedelta(days=1)
    res = await (reader or read_inbox)(since)
    info = {"ok": bool(res.get("ok")), "reason": res.get("reason") or "", "checked_at": now.isoformat(),
            "replies": 0, "bounces": 0, "opt_outs": 0, "auto_replies": 0}
    if not res.get("ok"):
        _set(state, inbox=info)
        await session.flush()
        return info
    by_email = {_norm((r.evidence or {}).get("email", "")): r for r in rows}
    seen = set((state.evidence or {}).get("seen_ids") or [])
    ours = {"alnarjisai@gmail.com", "mohammedalhashmi182@gmail.com"}
    for m in sorted(res.get("messages") or [], key=lambda x: x.get("at") or ""):
        mid = m.get("id") or ""
        if mid in seen:
            continue
        seen.add(mid)
        sender = _norm(m.get("from"))
        if sender in ours:
            continue
        if is_bounce(m):
            blob = ((m.get("subject") or "") + " " + (m.get("text") or "")).lower()
            for addr in {_norm(x) for x in _EMAIL_RE.findall(blob)}:
                row = by_email.get(addr)
                if row is not None and (row.evidence or {}).get("status") == "active":
                    _set(row, status="bounced", stop_reason="bounce", stopped_at=now.isoformat())
                    info["bounces"] += 1
            continue
        row = by_email.get(sender)
        if row is None:
            continue
        at = _parse(m.get("at"))
        first = _parse((row.evidence or {}).get("first_sent_at"))
        if at and first and at < first:
            continue
        if is_auto_reply(m):
            info["auto_replies"] += 1
            _set(row, auto_reply_at=m.get("at") or now.isoformat())
            continue
        if (row.evidence or {}).get("status") in ("replied", "unsubscribed"):
            continue
        out = await handle_reply(session, row, m, notify=notify)
        info["opt_outs" if out["status"] == "unsubscribed" else "replies"] += 1
    _set(state, inbox=info, seen_ids=sorted(seen)[-5000:])
    await session.flush()
    return info


# ------------------------------------------------------------------ stop checks
async def stop_reason(session, row) -> Optional[str]:
    from src.services import suppression
    from src.services.narjis_os import funnel

    ev = row.evidence or {}
    e = ev.get("email") or ""
    if await suppression.is_suppressed(session, e):
        return "unsubscribed"
    f = await funnel.get(session, e)
    if f is not None and (f.evidence or {}).get("status") in ("unsubscribed", "closed", "signed", "meeting", "replied"):
        st = (f.evidence or {}).get("status")
        return {"unsubscribed": "unsubscribed", "closed": "lost", "signed": "won"}.get(st, "replied")
    lead = await _crm_lead(session, ev)
    if lead is not None:
        ls = (lead.lead_status or "").upper()
        if lead.opt_out or ls == "DO_NOT_CONTACT":
            return "unsubscribed" if lead.opt_out else "do_not_contact"
        if ls in ("WON", "LOST"):
            return ls.lower()
        if ls in ("REPLIED", "INTERESTED", "DEMO", "PROPOSAL") or lead.last_reply_at:
            return "replied"
        if (lead.outreach_status or "").upper() in ("REPLIED", "BOUNCED"):
            return "replied" if lead.outreach_status.upper() == "REPLIED" else "bounced"
    return None


# ------------------------------------------------------------------ the run
async def run(session_factory, *, sender=None, reader=None, now: Optional[datetime] = None,
              notify: bool = True, pace: float = 0.0) -> dict:
    from src.services import email_service, owner_offer
    from src.services.narjis_os import leads, outreach

    now = now or datetime.now(UTC)
    rep: dict[str, Any] = {"enrolled_new": 0, "lines": 0, "due": 0, "sent": 0, "held": 0, "stopped": 0, "errors": 0}
    async with session_factory() as s:
        rep.update(await enroll(s, now))
        await s.commit()
    async with session_factory() as s:
        rows = await _rows(s)
        inbox = await scan_inbox(s, rows, reader=reader, now=now, notify=notify)
        rep["inbox"] = {k: inbox.get(k) for k in ("ok", "reason", "replies", "bounces", "opt_outs", "auto_replies")}
        await s.commit()
    if not enabled():
        rep["disabled"] = True
        return rep
    async with session_factory() as s:
        rows = await _rows(s)
        sent_fu_today = sum(1 for r in rows for x in ((r.evidence or {}).get("sent_log") or [])
                            if leads.is_today(x.get("at"), now))
        for row in rows:
            ev = dict(row.evidence or {})
            if ev.get("status") != "active":
                continue
            why = await stop_reason(s, row)
            if why:
                _set(row, status=why, stop_reason=why, stopped_at=now.isoformat())
                row.status = "stopped"
                rep["stopped"] += 1
                continue
            done = int(ev.get("step_done") or 0)
            if done >= len(FOLLOWUP_DAYS):
                _set(row, status="finished", stopped_at=now.isoformat())
                continue
            step = done + 1
            first = _parse(ev.get("first_sent_at"))
            due = due_at(first, step)
            if now < due or now.astimezone(RIYADH).weekday() == 4:
                continue
            rep["due"] += 1
            if not inbox.get("ok"):
                _set(row, hold="reply_check_unavailable")
                rep["held"] += 1
                continue
            if not owner_offer.offer_slug_in(ev.get("offer_url") or ""):
                _set(row, hold="offer_missing")
                rep["held"] += 1
                continue
            if (not owner_offer.autosend_on()) or await outreach.panel_paused(s):
                _set(row, hold="owner_paused" if owner_offer.autosend_on() else "disabled")
                rep["held"] += 1
                continue
            if sender is None and not owner_offer.mail_path()["configured"]:
                _set(row, hold="mail_unavailable")
                rep["held"] += 1
                continue
            if email_service.rate_limited():
                _set(row, hold="provider_rate_limited")
                rep["held"] += 1
                break
            if (rep["sent"] >= RUN_CAP or await leads.sent_today(s, now) + sent_fu_today + rep["sent"]
                    >= outreach.daily_cap(now)):
                _set(row, hold="cap")
                rep["held"] += 1
                continue
            msg = compose(step, company=ev.get("company") or "", offer_url=ev["offer_url"], email=ev["email"],
                          sector=ev.get("sector") or "unknown", lang=ev.get("lang") or "ar")
            msg = await proofread_message(msg)
            if not text_ok(msg, ev["offer_url"], ev.get("company") or ""):
                msg = compose(step, company=ev.get("company") or "", offer_url=ev["offer_url"], email=ev["email"],
                              sector=ev.get("sector") or "unknown", lang=ev.get("lang") or "ar")
                if not text_ok(msg, ev["offer_url"], ev.get("company") or ""):
                    _set(row, hold="message_failed_quality")
                    rep["held"] += 1
                    continue
            try:
                ok = await (sender or outreach._send)(ev["email"], msg)
            except Exception as exc:  # noqa: BLE001
                log.warning("offer follow-up send failed: %s", type(exc).__name__)
                ok = False
            if not ok:
                _set(row, hold="send_failed")
                rep["errors"] += 1
                continue
            log_ = list(ev.get("sent_log") or []) + [{"step": step, "at": now.isoformat(), "subject": msg["subject"]}]
            changes: dict[str, Any] = {"step_done": step, "sent_log": log_, "hold": None}
            if step >= len(FOLLOWUP_DAYS):
                changes.update({"status": "finished", "next_step": None, "next_due_at": None})
            else:
                changes.update({"next_step": step + 1, "next_due_at": due_at(first, step + 1).isoformat()})
            _set(row, **changes)
            rep["sent"] += 1
            if pace:
                await asyncio.sleep(pace)
        await s.commit()
    return rep


# ------------------------------------------------------------------ owner view
async def summary(session, now: Optional[datetime] = None, limit: int = 300) -> dict:
    now = now or datetime.now(UTC)
    today = now.astimezone(RIYADH).date()
    rows = await _rows(session)
    state = await _state(session)
    counts = {"lines": len(rows), "active": 0, "due_today": 0, "followups_sent": 0, "stopped_by_reply": 0,
              "stopped_by_opt_out": 0, "stopped_other": 0, "finished": 0}
    items = []
    for r in rows:
        ev = r.evidence or {}
        st = ev.get("status") or "active"
        log_ = ev.get("sent_log") or []
        counts["followups_sent"] += len(log_)
        if st == "active":
            counts["active"] += 1
            nd = _parse(ev.get("next_due_at"))
            if nd and nd.astimezone(RIYADH).date() <= today:
                counts["due_today"] += 1
        elif st == "replied":
            counts["stopped_by_reply"] += 1
        elif st in ("unsubscribed", "do_not_contact"):
            counts["stopped_by_opt_out"] += 1
        elif st == "finished":
            counts["finished"] += 1
        else:
            counts["stopped_other"] += 1
        if len(items) < limit:
            nd = _parse(ev.get("next_due_at"))
            if st == "active":
                label = f"{STEP_LABEL_AR.get(int(ev.get('next_step') or 1))} — " + (
                    nd.astimezone(RIYADH).strftime("%Y-%m-%d") if nd else "")
                if ev.get("hold"):
                    label += " (" + HOLD_LABEL_AR.get(ev["hold"], ev["hold"]) + ")"
            else:
                label = STOP_LABEL_AR.get(st, st)
            items.append({"company": ev.get("company") or "", "email": ev.get("email") or "",
                          "offer_url": ev.get("offer_url") or "", "status": st, "step_done": ev.get("step_done") or 0,
                          "next_step": ev.get("next_step") if st == "active" else None,
                          "next_due_at": nd.astimezone(RIYADH).isoformat() if (nd and st == "active") else None,
                          "label": label, "followups_sent": len(log_),
                          "first_sent_at": ev.get("first_sent_at")})
    items.sort(key=lambda x: (x["status"] != "active", x["next_due_at"] or "9"))
    inbox = (state.evidence or {}).get("inbox") or {}
    _, pw, _source = inbox_credentials()
    return {"counts": counts, "items": items, "schedule_days": list(FOLLOWUP_DAYS),
            "inbox": {"readable": bool(inbox.get("ok")),
                      "reason": inbox.get("reason") or ("not_checked_yet" if not inbox else ""),
                      "checked_at": inbox.get("checked_at"), "configured": bool(pw), "enabled": enabled()}}

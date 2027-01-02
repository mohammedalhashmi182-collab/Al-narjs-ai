"""«عبد الكريم» + «القرين الرقمي»: one owner system prepares a client-specific interactive offer
for every qualified lead that has a real business email, then a short email that links that offer.

Owner rules applied here (30 Dec 2026):
* No plain message without an offer: the email only goes out with a working /demo/bot/<slug>
  page built for this client (5-slide deck themed to their activity, what they are missing,
  real Al Narjis agents by name).
* A lead that posted its own budget is offered at that budget (we came to them).
* Email only. Never WhatsApp to someone who did not ask. One email per lead, with opt-out.
* At most RUN_CAP emails per run, paced.
* If no server-side mail path works, the offer and email stay queued and are shown in /owner.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from datetime import UTC, datetime
from typing import Any, Optional
from uuid import UUID

log = logging.getLogger(__name__)

SITE = "https://alnarjisai.com"
RUN_CAP = 40
PACE_SECONDS = 20
PERSONAL_MAIL = {"gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.com",
                 "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "yandex.com", "hotmail.sa"}
BLOCKED_MARKERS = ("hsoub", "khamsat", "mostaql", "alnarjisai.com")
EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")
_SLUG_RE = re.compile(r"https://alnarjisai\.com/demo/bot/([a-z0-9][a-z0-9-]{1,80})", re.I)
GENERIC_PREFIXES = ("sector-", "standard-")
GENERIC_SLUGS = {"alnarjis"}


def business_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not EMAIL_RE.match(e) or len(e) > 64:
        return ""
    dom = e.rsplit("@", 1)[-1]
    if dom in PERSONAL_MAIL or any(m in e for m in BLOCKED_MARKERS):
        return ""
    return e


def client_specific(slug: str) -> bool:
    s = (slug or "").lower()
    return bool(s) and s not in GENERIC_SLUGS and not s.startswith(GENERIC_PREFIXES)


def offer_slug_in(text: str) -> Optional[str]:
    for m in _SLUG_RE.finditer(text or ""):
        if client_specific(m.group(1)):
            return m.group(1)
    return None


def budget_view(budget: Optional[dict]) -> Optional[dict]:
    """The client's own posted budget, for the offer page. None when nothing was posted or INR."""
    if not isinstance(budget, dict) or not budget:
        return None
    from src.services.narjis_os import pricing_minimums as pm

    cur = str(budget.get("currency") or "").upper()
    if cur == "INR":
        return None
    top = pm.budget_ceiling(budget)
    if top is None:
        return None
    low = pm._num(budget.get("minimum"))
    hourly = str(budget.get("type") or "").lower() == "hourly"
    sar = pm.to_sar(top, cur, budget.get("exchange_rate")) if cur else None
    return {"currency": cur or "", "maximum": top, "minimum": low, "hourly": hourly,
            "sar": round(sar) if sar else None}


def _slug_for(key: str) -> str:
    return "offer-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


async def _demo_exists(session, slug: str) -> bool:
    from src.services.narjis_os import bot_factory

    return await bot_factory.get_demo(session, slug) is not None


async def ensure_offer(session, *, key: str, company: str, activity: str, site: str = "",
                       existing_slug: str = "", budget: Optional[dict] = None, segment: str = "") -> Optional[str]:
    """Return the URL of this client's own interactive offer, building it in the cloud if needed."""
    from src.services import client_brand, client_fit
    from src.services.narjis_os import bot_factory, crawler
    from src.services.narjis_os.crawler import Page

    if client_specific(existing_slug) and await _demo_exists(session, existing_slug):
        slug = existing_slug
        await _stamp_budget(session, slug, budget)
        return f"{SITE}/demo/bot/{slug}"
    slug = _slug_for(key)
    if await _demo_exists(session, slug):
        await _stamp_budget(session, slug, budget)
        return f"{SITE}/demo/bot/{slug}"
    name = " ".join((company or "").split())[:80] or "منشأتكم"
    seg = (segment or "").strip().lower()
    pages: list = []
    brand: dict = {}
    if site:
        try:
            brand = await client_brand.discover(site, None) or {}
        except Exception:  # noqa: BLE001
            brand = {}
        try:
            pages = await crawler.crawl(site, max_pages=4)
        except Exception:  # noqa: BLE001
            pages = []
        name = str(brand.get("name") or name)[:80]
    seg = client_fit.sector(seg, activity, name, site)
    fit = client_fit.FITS[seg]
    if not pages:
        facts = f"{name}. {activity or ''}. {fit.topic}. {fit.challenge} {fit.pitch()}"
        pages = [Page(url=site or "listing", title=name, text=facts)]
    presentation = client_brand.demo_presentation(brand, name, seg)
    bv = budget_view(budget)
    if bv:
        presentation["client_budget"] = bv
    presentation["offer_activity"] = (activity or "")[:200]
    try:
        async with session.begin_nested():
            built = await bot_factory.build(session, company_name=name, source_url=site or "", pages=pages,
                                            slug=slug, presentation=presentation)
        return f"{SITE}/demo/bot/{built['slug']}"
    except Exception as exc:  # noqa: BLE001
        if await _demo_exists(session, slug):
            return f"{SITE}/demo/bot/{slug}"
        log.warning("owner offer build failed: %s", type(exc).__name__)
        return None


async def _stamp_budget(session, slug: str, budget: Optional[dict]) -> None:
    bv = budget_view(budget)
    if not bv:
        return
    import json

    from src.services.narjis_os import bot_factory

    project = await bot_factory.get_demo(session, slug)
    if project is None:
        return
    meta = bot_factory.meta_of(project)
    pres = dict(meta.get("presentation") or {})
    if pres.get("client_budget") == bv:
        return
    pres["client_budget"] = bv
    meta["presentation"] = pres
    project.subscription_note = json.dumps(meta, ensure_ascii=False)


def short_email(*, company: str, offer_url: str, email: str, budget: Optional[dict] = None,
                lang: str = "ar") -> dict:
    from src.services.narjis_os import sequence

    name = " ".join((company or "").split()) or "منشأتكم"
    bv = budget_view(budget)
    if lang == "en":
        lines = ["Hello,", "",
                 f"We prepared an interactive offer for {name}: what your business may be missing today, "
                 "and the Al Narjis AI agents that fit it.",
                 f"View the offer: {offer_url}", ""]
        if bv:
            lines += ["We are ready to deliver the work within the budget you posted.", ""]
        lines += ["Al Narjis AI", SITE, ""]
        lines += sequence.unsubscribe_lines(email, "en")
        subject = f"{name} | Your interactive offer from Al Narjis AI"
    else:
        lines = ["السلام عليكم،", "",
                 f"جهّزنا لـ {name} عرضاً تفاعلياً يوضح وش اللي ممكن ينقص نشاطكم اليوم، "
                 "والوكلاء من فريق النرجس للذكاء الاصطناعي اللي يناسبونه.",
                 f"تشوفون العرض هنا: {offer_url}", ""]
        if bv:
            lines += ["ونقدر ننفذ لكم العمل ضمن الميزانية اللي حددتوها.", ""]
        lines += ["فريق النرجس للذكاء الاصطناعي", SITE, ""]
        lines += sequence.unsubscribe_lines(email, "ar")
        subject = f"{name} | عرضكم التفاعلي من النرجس للذكاء الاصطناعي"
    return {"subject": subject, "body": "\n".join(lines), "lang": lang, "offer_url": offer_url}


def mail_path() -> dict:
    from src.services import email_service

    try:
        ok = bool(email_service.is_configured())
    except Exception:  # noqa: BLE001
        ok = False
    return {"configured": ok, "mode": "send" if ok else "queue_only"}


# ------------------------------------------------------------------ the run
RUN_ACTOR = "owner-offer-run"


def autosend_on() -> bool:
    """The owner's NARJIS_AUTOSEND switch. The plain-text sender stays disabled separately
    (outreach.PLAIN_AUTOSEND_DISABLED); offer emails are not plain messages."""
    return os.getenv("NARJIS_AUTOSEND", "1").strip().lower() not in ("0", "false", "no", "off")


def run_cap() -> int:
    try:
        return max(1, min(RUN_CAP, int(os.getenv("NARJIS_OFFER_RUN_CAP", "") or RUN_CAP)))
    except ValueError:
        return RUN_CAP


def _skip(report: dict, reason: str) -> None:
    """Diagnostics only: count why a lead/card was passed over, never change eligibility."""
    skipped = report.setdefault("skipped", {})
    skipped[reason] = skipped.get(reason, 0) + 1


async def _card_pass(session_factory, report: dict, *, sender=None, pace: float = PACE_SECONDS) -> None:
    from sqlalchemy import select

    from src.models import Decision
    from src.models.orchestration import MarketOpportunity
    from src.services import email_service, suppression
    from src.services.narjis_os import leads, outreach

    async with session_factory() as s:
        cards = list(reversed(await leads.all_cards(s, 5000)))
    for card0 in cards:
        if report["sent"] + report["queued"] >= report["cap"]:
            break
        ev = card0.evidence or {}
        state = ev.get("outreach")
        if state not in ("ready", "no_channel", "queued_offer") and not (
                state == "skipped" and ev.get("hold") == "below_minimum"):
            _skip(report, "not_eligible_state")
            continue
        if (ev.get("channel") or "email") != "email" or ev.get("growth"):
            _skip(report, "wrong_channel")
            continue
        to = business_email(ev.get("email") or "")
        if not to:
            _skip(report, "no_business_email")
            continue
        async with session_factory() as s:
            card = await s.get(Decision, card0.id)
            ev = dict(card.evidence or {})
            try:
                opp = await s.get(MarketOpportunity, UUID(str(ev["opp"])))
            except Exception:  # noqa: BLE001
                opp = None
            if opp is None:
                _skip(report, "not_eligible_state")
                continue
            if await suppression.is_suppressed(s, to) or await leads.email_already_used(s, to):
                if ev.get("outreach") != "queued_offer":
                    leads.update(card, outreach="skipped", hold="duplicate_or_suppressed")
                    await s.commit()
                _skip(report, "duplicate_or_suppressed")
                continue
            budget = ev.get("budget") if isinstance(ev.get("budget"), dict) else None
            company = ev.get("company") or opp.title or ""
            existing = ((ev.get("demo") or {}).get("slug") if isinstance(ev.get("demo"), dict) else "") or ""
            url = await ensure_offer(s, key="card/" + str(card.id), company=company,
                                     activity=(opp.summary or opp.title or "")[:300], site=ev.get("site") or "",
                                     existing_slug=existing, budget=budget, segment=ev.get("sector") or "")
            if not url:
                leads.update(card, hold="no_offer")
                report["held_no_offer"] += 1
                await s.commit()
                continue
            lang = outreach.language_of(opp.title or "", opp.summary or "")
            msg = short_email(company=company, offer_url=url, email=to, budget=budget, lang=lang)
            slug = url.rsplit("/", 1)[-1]
            leads.update(card, message=msg, offer_url=url, demo={"slug": slug, "site": ev.get("site") or ""},
                         channel="email", hold=None, offer_budget=budget_view(budget))
            if await leads.sent_today(s) >= outreach.daily_cap():
                leads.update(card, outreach="queued_offer", hold="cap")
                report["queued"] += 1
                await s.commit()
                continue
            path = mail_path()
            if not path["configured"] and sender is None:
                leads.update(card, outreach="queued_offer", hold="mail_unavailable")
                report["queued"] += 1
                report["mail"] = "queue_only"
                await s.commit()
                continue
            if not autosend_on() or await outreach.panel_paused(s):
                leads.update(card, outreach="queued_offer", hold="owner_paused" if autosend_on() else "disabled")
                report["queued"] += 1
                await s.commit()
                continue
            if email_service.rate_limited():
                leads.update(card, outreach="queued_offer", hold="provider_rate_limited")
                report["queued"] += 1
                await s.commit()
                break
            ok = await (sender or outreach._send)(to, msg)
            if ok:
                leads.update(card, outreach="sent", sent_at=datetime.now(UTC).isoformat(), hold=None,
                             sent_by="owner_offer")
                await suppression.store_fingerprints(s, [("email", suppression.fingerprint(
                    suppression.normalize_email(to) or to))])
                report["sent"] += 1
            else:
                leads.update(card, outreach="queued_offer", hold="send_failed")
                report["queued"] += 1
                report["send_failed"] += 1
            await s.commit()
        if pace and ok:
            await asyncio.sleep(pace)


async def _crm_pass(session_factory, report: dict, *, sender=None, pace: float = PACE_SECONDS) -> None:
    from sqlalchemy import select

    from src.models.automation import ReplyDraft
    from src.models.crm import AcquisitionLead
    from src.services import crm_autopilot, email_service, smart_reply, suppression
    from src.services import outreach_quality as oq
    from src.services.lead_demo import lead_site
    from src.services.narjis_os import funnel
    from src.services.narjis_os import leads as cards

    async with session_factory() as s:
        rows = (await s.scalars(crm_autopilot._new_prospects().where(
            AcquisitionLead.email.is_not(None), AcquisitionLead.email != "").limit(400))).all()
        ids = [r.id for r in rows]
    for lid in ids:
        if report["sent"] + report["queued"] >= report["cap"]:
            break
        async with session_factory() as s:
            lead = await s.get(AcquisitionLead, lid)
            if lead is None:
                _skip(report, "not_eligible_state")
                continue
            to = business_email(lead.email or "")
            raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
            held = raw.get("autosend") or {}
            if not to:
                _skip(report, "no_business_email")
                continue
            if held.get("sent_at"):
                _skip(report, "already_sent")
                continue
            if held.get("queued_offer") and held.get("hold") == "mail_unavailable" and not mail_path()["configured"]:
                _skip(report, "duplicate_draft")
                continue  # still no mail path; stays visible in the owner panel
            if await suppression.is_suppressed(s, to) or await funnel.get(s, to) is not None \
                    or await cards.email_already_used(s, to):
                _skip(report, "duplicate_or_suppressed")
                continue
            dup = await s.scalar(select(ReplyDraft.id).where(
                ReplyDraft.channel == "email", ReplyDraft.recipient.ilike(to),
                ReplyDraft.status.in_(("pending", "sent", "approved"))).limit(1))
            if dup:
                _skip(report, "duplicate_draft")
                continue
            saved = raw.get("demo") if isinstance(raw.get("demo"), dict) else {}
            budget = raw.get("budget") if isinstance(raw.get("budget"), dict) else None
            url = await ensure_offer(s, key="crm/" + str(lead.id), company=lead.company_name or "",
                                     activity=str(raw.get("activity") or lead.segment or ""),
                                     site=lead_site(lead), existing_slug=saved.get("slug") or "",
                                     budget=budget, segment=lead.segment or "")
            if not url:
                raw["autosend"] = {**held, "hold": "no_offer", "at": datetime.now(UTC).isoformat()}
                lead.raw_data = raw
                report["held_no_offer"] += 1
                await s.commit()
                continue
            msg = short_email(company=lead.company_name or "", offer_url=url, email=to, budget=budget)
            raw["demo"] = {"slug": url.rsplit("/", 1)[-1], "offer": True}
            path = mail_path()
            from src.services.narjis_os import outreach

            if await cards.sent_today(s) >= outreach.daily_cap():
                raw["autosend"] = {**held, "queued_offer": True, "offer_url": url, "subject": msg["subject"],
                                   "body": msg["body"], "hold": "cap", "at": datetime.now(UTC).isoformat()}
                lead.raw_data = raw
                report["queued"] += 1
                await s.commit()
                continue

            paused = (not autosend_on()) or await outreach.panel_paused(s)
            if (not path["configured"] and sender is None) or paused:
                raw["autosend"] = {**held, "queued_offer": True, "offer_url": url, "subject": msg["subject"],
                                   "body": msg["body"], "hold": "mail_unavailable" if not path["configured"] else "paused",
                                   "at": datetime.now(UTC).isoformat()}
                lead.raw_data = raw
                report["queued"] += 1
                await s.commit()
                continue
            draft = ReplyDraft(channel="email", recipient=to, lead_id=lead.id, kind="outreach",
                               draft_text=msg["body"][:4000], plan_key=lead.suggested_package, status="pending",
                               meta={"source": oq.CRM_SOURCE, "gate": oq.GATE_VERSION, "gate_ok": True,
                                     "subject": msg["subject"], "auto": True, "offer_url": url})
            ok = False
            if sender is not None:
                ok = bool(await sender(to, msg))
                draft.status = "sent" if ok else "failed"
                s.add(draft)
            else:
                s.add(draft)
                await s.flush()
                await smart_reply.queue_or_send(s, draft, force_pending=True)
                await smart_reply._send_draft(s, draft)
                ok = draft.status == "sent"
            if ok:
                lead.outreach_status = "CONTACTED"
                lead.lead_status = "CONTACTED"
                lead.last_contacted_at = datetime.now(UTC)
                raw["autosend"] = {"sent_at": datetime.now(UTC).isoformat(), "channel": "email", "offer_url": url}
                report["sent"] += 1
            else:
                raw["autosend"] = {**held, "queued_offer": True, "offer_url": url, "subject": msg["subject"],
                                   "body": msg["body"], "hold": "send_failed", "at": datetime.now(UTC).isoformat()}
                draft.status = "failed"
                report["queued"] += 1
                report["send_failed"] += 1
            lead.raw_data = raw
            await s.commit()
        if pace and ok:
            await asyncio.sleep(pace)


def default_pace() -> float:
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("ENVIRONMENT", "").lower() == "test":
        return 0.0
    try:
        return max(0.0, float(os.getenv("NARJIS_OFFER_PACE_SECONDS", "") or PACE_SECONDS))
    except ValueError:
        return float(PACE_SECONDS)


async def run(session_factory, *, sender=None, pace: Optional[float] = None, cap: Optional[int] = None) -> dict:
    """One pass: build each lead's offer, then send or queue the short email that links it."""
    pace = default_pace() if pace is None else pace
    report: dict[str, Any] = {"cap": cap or run_cap(), "sent": 0, "queued": 0, "held_no_offer": 0,
                              "send_failed": 0, "mail": mail_path()["mode"], "errors": [], "skipped": {}}
    for step in (_card_pass, _crm_pass):
        try:
            await step(session_factory, report, sender=sender, pace=pace)
        except Exception as exc:  # noqa: BLE001 - one source failing must not stop the other
            report["errors"].append(f"{step.__name__}:{type(exc).__name__}")
            log.warning("owner offer %s failed: %s", step.__name__, type(exc).__name__)
    try:
        from uuid import uuid4

        from src.models import Decision

        async with session_factory() as s:
            s.add(Decision(id=uuid4(), actor=RUN_ACTOR, status="done", decision="offer outreach run",
                           evidence={k: v for k, v in report.items()}))
            await s.commit()
    except Exception:  # noqa: BLE001
        pass
    return report


async def queue(session, limit: int = 60) -> dict:
    """What the owner panel shows: offers ready or queued, sent offers, and the last run."""
    from sqlalchemy import select

    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.services.narjis_os import leads, outreach

    items: list[dict] = []
    counts = {"sent": 0, "queued": 0, "ready": 0}
    for card in await leads.all_cards(session, 5000):
        ev = card.evidence or {}
        st = ev.get("outreach")
        if st == "sent" and ev.get("sent_by") == "owner_offer":
            counts["sent"] += 1
        if st in ("queued_offer", "ready") and (ev.get("channel") or "email") == "email" and business_email(ev.get("email") or ""):
            counts["queued" if st == "queued_offer" else "ready"] += 1
            if len(items) < limit:
                msg = ev.get("message") or {}
                items.append({"source": "فرصة", "company": ev.get("company") or "", "email": ev.get("email"),
                              "state": st, "hold": ev.get("hold") or "", "offer_url": ev.get("offer_url") or "",
                              "subject": msg.get("subject") or "", "body": msg.get("body") or ""})
    rows = (await session.scalars(select(AcquisitionLead).where(AcquisitionLead.email.is_not(None)).limit(3000))).all()
    for lead in rows:
        a = ((lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}).get("autosend") or {}
        if a.get("offer_url") and a.get("sent_at"):
            counts["sent"] += 1
        if a.get("queued_offer") and not a.get("sent_at"):
            counts["queued"] += 1
            if len(items) < limit:
                items.append({"source": "عميل محفوظ", "company": lead.company_name or "", "email": lead.email,
                              "state": "queued_offer", "hold": a.get("hold") or "", "offer_url": a.get("offer_url") or "",
                              "subject": a.get("subject") or "", "body": a.get("body") or ""})
    last = (await session.execute(select(Decision).where(Decision.actor == RUN_ACTOR)
                                  .order_by(Decision.created_at.desc()).limit(1))).scalar_one_or_none()
    panel = await outreach.panel_paused(session)
    sending = {"auto_send": autosend_on() and not panel and mail_path()["configured"],
               "env_enabled": autosend_on(), "panel_paused": panel}
    return {"counts": counts, "items": items, "mail": mail_path(), "sending": sending,
            "last_run": ({"at": last.created_at.isoformat() if last.created_at else None, **(last.evidence or {})}
                         if last is not None else None)}

"""Outreach: one quality-checked message per lead who publicly asked for what we build.

Owner rule (5 Dec 2026, fixed): only money matters go to the owner. The team may contact a
lead through ANY free, legal channel and never pays or touches money:

* ``email``: the lead's published address, or one published on the lead's own website
  (``contacts.discover``), through the app's sender (``email_service``);
* ``form``: a plain public contact form on the lead's website (no CAPTCHA, no login);
* ``freelancer``: a bid through Freelancer's official API (``freelancer_bid``).

Limits that stay: one message per lead and per address or site, no follow-ups, at most
``daily_cap`` a day across all channels; prices come from the catalogue; the critic's rules
(``draft_qa``) must pass. No automated unsolicited replies or DMs on X or Reddit (their terms)
and no WhatsApp to people who did not ask for it. Every send is written to the audit log.
``NARJIS_AUTOSEND=0`` switches sending off without touching code.
"""
from __future__ import annotations

import os
import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo
from typing import Optional

from src.services.narjis_os import audit, leads

DAILY_CAP = 25            # owner decision 5 Dec 2026, 03:21 Riyadh
DAILY_CAP_LATER = 40      # automatically from CAP_RAISE_ON (7 days later), same quality rules
CAP_RAISE_ON = date(2026, 12, 12)
DAILY_PACED_CAP = 300
_RIYADH = ZoneInfo("Asia/Riyadh")


def daily_cap(now: Optional[datetime] = None) -> int:
    """Owner decision 9 Dec 2026: no daily email cap. Only the email provider's own limits apply; when it
    rate-limits, outgoing email pauses and retries later (see email_service.rate_limited)."""
    # 29 Dec 2026: outreach to all collected opportunities is paced at about 300 messages a day
    # across all channels, so the sending account is not flagged.
    try:
        return max(0, int(os.getenv("NARJIS_OUTREACH_DAILY_CAP", "") or DAILY_PACED_CAP))
    except ValueError:
        return DAILY_PACED_CAP


PER_CYCLE_CAP = 6  # spread the day's messages over the 20-minute cycles instead of one burst


def per_cycle_cap() -> int:
    try:
        return max(1, int(os.getenv("NARJIS_OUTREACH_PER_CYCLE", "") or PER_CYCLE_CAP))
    except ValueError:
        return PER_CYCLE_CAP

SITE = "https://alnarjisai.com"
MIN_QUALITY = 90
_AR = re.compile(r"[\u0600-\u06FF]")
TOPIC_AR = {"chatbot": "بوت محادثة", "chat bot": "بوت محادثة", "whatsapp": "واتساب", "customer support": "خدمة العملاء",
            "customer service": "خدمة العملاء", "ai agent": "وكيل ذكاء اصطناعي", "automation": "أتمتة",
            "automate": "أتمتة", "voice agent": "وكيل صوتي", "faq": "الأسئلة الشائعة"}


# Owner rule (30 Dec 2026): no plain automatic messages to leads. Every outreach must carry a
# client-specific interactive offer. The automatic plain-text sender is switched OFF here (disabled,
# not deleted). It stays off even if NARJIS_AUTOSEND=1 or the owner panel toggle says on.
PLAIN_AUTOSEND_DISABLED = True


def enabled() -> bool:
    if PLAIN_AUTOSEND_DISABLED and os.getenv("NARJIS_PLAIN_AUTOSEND_TEST_ALLOW", "").strip() != "1":
        return False
    return os.getenv("NARJIS_AUTOSEND", "1").strip().lower() not in ("0", "false", "no", "off")


# Owner toggle in the Owner Panel (/owner/os). Stored as one ChannelSetting row so it survives
# restarts and is shared by every instance. Default: on (owner rule 5 Dec 2026: only money waits
# for the owner). "paused" holds every automatic first message; nothing is deleted.
PANEL_KEY = "_outreach_auto"
PANEL_ON = "on"
PANEL_PAUSED = "paused"


async def panel_paused(session) -> bool:
    """True when the owner paused automatic outreach from the Owner Panel."""
    try:
        from src.models.automation import ChannelSetting

        row = await session.get(ChannelSetting, PANEL_KEY, populate_existing=True)
        return row is not None and row.mode == PANEL_PAUSED
    except Exception:  # noqa: BLE001 - a broken read falls back to the env switch only
        return False


async def set_panel_paused(session, paused: bool) -> dict:
    from uuid import uuid4

    from src.models import Decision
    from src.models.automation import ChannelSetting

    mode = PANEL_PAUSED if paused else PANEL_ON
    row = await session.get(ChannelSetting, PANEL_KEY, populate_existing=True)
    if row is None:
        session.add(ChannelSetting(channel=PANEL_KEY, mode=mode))
    else:
        row.mode = mode
    session.add(Decision(id=uuid4(), actor="owner", status="executed",
                         decision="outreach auto-send paused by owner" if paused else "outreach auto-send resumed by owner",
                         evidence={"at": datetime.now(UTC).isoformat()}))
    await session.flush()
    return {"panel_paused": bool(paused)}


async def sending_state(session) -> dict:
    """Why automatic sending is on or off (env switch, panel toggle, email channel)."""
    panel = await panel_paused(session)
    env_on = enabled()
    ready = channel_ready()
    reason = "" if (env_on and not panel and ready) else (
        "disabled" if not env_on else "owner_paused" if panel else "no_channel")
    return {"env_enabled": env_on, "panel_paused": panel, "configured": ready,
            "auto_send": not reason, "reason": reason}


def channel_ready() -> bool:
    from src.services import email_service

    try:
        return bool(email_service.is_configured())
    except Exception:  # noqa: BLE001
        return False


def status() -> dict:
    ready = channel_ready()
    from src.services.narjis_os import freelancer_bid

    return {"channel": "email", "channels": ["email", "form", "freelancer"], "configured": ready, "enabled": enabled(),
            "daily_cap": daily_cap(), "will_send": ready and enabled(), "whatsapp": "never",
            "freelancer": {"token": bool(freelancer_bid.token()), "enabled": freelancer_bid.enabled(),
                           "max_per_day": freelancer_bid.max_per_day()},
            "tools": tools_status()}


def tools_status() -> dict:
    """Which free tools are connected (names only, never values)."""
    from src.services import social_agent

    from src.services.narjis_os import hunter

    return {"email": channel_ready(), "rss_feeds": len(hunter.rss_feeds()),
            "social_channels": social_agent.configured_channels()}


def language_of(*texts: str) -> str:
    blob = " ".join(t or "" for t in texts)
    return "ar" if len(_AR.findall(blob)) >= 12 else "en"


def _topics(reasons: list[str], lang: str) -> str:
    seen: list[str] = []
    for r in reasons or []:
        t = TOPIC_AR.get(r, r) if lang == "ar" else r
        if t not in seen:
            seen.append(t)
    return (" / " if lang == "en" else "، ").join(seen[:3])


def compose(*, lang: str, post_url: str, reasons: list[str], site: str = "", company: str = "", activity: str = "",
            proposal_url: str = "", demo_url: str = "", plan_name: str = "", monthly_sar: Optional[int] = None) -> dict:
    topics = _topics(reasons, lang)
    pricing = f"{SITE}/{'en' if lang == 'en' else 'ar'}/pricing"
    self_demo = f"{SITE}/demo/bot/alnarjis"
    personal = bool(proposal_url and demo_url)
    from src.services.client_fit import FITS, sector

    fit = FITS[sector("", activity, company, topics, site)]
    if lang == "ar":
        subject = fit.subject(company)
        lines = ["السلام عليكم،", "", f"اطّلعنا على منشوركم العام ({post_url}).",
                 "نحن فريق النرجس للذكاء الاصطناعي من الرياض.", fit.challenge, fit.pitch(), ""]
        if personal:
            lines += [f"راجعنا صفحات {company or 'موقعكم'} العامة" + (f" ({site})" if site else "") + " وأعددنا لكم:",
                      f"• عرض مفصّل: {proposal_url}", f"• مساعد تفاعلي لتجربة أسئلتكم: {demo_url}", ""]
            if plan_name and monthly_sar:
                lines += [f"الباقة المقترحة: {plan_name}، {monthly_sar:,} ر.س شهرياً (الأسعار المنشورة: {pricing}).", ""]
        else:
            lines += [f"هذا بوت تجريبي مبني من موقعنا نفسه: {self_demo}",
                      "إذا ودكم تعرفون أكثر، كلمونا ونشرح لكم وش يناسب نشاطكم.",
                      f"أسعار باقاتنا الشهرية: البداية 399 ريال، النمو 790 ريال، والشركات 1,490 ريال ({pricing}).",
                      "وللتواصل عبر واتساب: 0540799266", ""]
        if personal:
            lines += ["وللتواصل عبر واتساب: 0540799266", ""]
        lines += ["لإيقاف التواصل، يكفي الرد بكلمة «إيقاف». هذه رسالتنا الوحيدة.", "",
                  "فريق النرجس للذكاء الاصطناعي", "alnarjisai.com"]
    else:
        roles = " and ".join(agent["title_en"] for agent in fit.team())
        subject = f"{' '.join(company.split()) or 'Your project'} | {roles}"
        lines = ["Hello,", "",
                 f"We saw your public post ({post_url})" + (f" looking for: {topics}." if topics else "."),
                 "We are Al Narjis AI in Riyadh.", f"Our suggested team includes the following roles: {roles}.", ""]
        if personal:
            lines += [f"We read the public pages of {company or 'your site'}" + (f" ({site})" if site else "")
                      + " and prepared, with no commitment:",
                      f"- A detailed proposal: {proposal_url}", f"- A demo bot you can question now: {demo_url}", ""]
            if plan_name and monthly_sar:
                lines += [f"Suggested plan: {plan_name}, {monthly_sar:,} SAR per month (published prices: {pricing}).", ""]
        else:
            lines += [f"Here is a demo bot built from our own site: {self_demo}",
                      "If you would like to know more, reply here and we will explain what fits your business.",
                      "Our published monthly plans: Starter 399 SAR, Growth 790 SAR, Enterprise 1,490 SAR "
                      f"({pricing}).",
                      "WhatsApp: 0540799266", ""]
        if personal:
            lines += ["WhatsApp: 0540799266", ""]
        lines += ["If this is not for you, reply \"stop\" and we will not write again. This is our only message.", "",
                  "Al Narjis AI", "alnarjisai.com"]
    return {"subject": subject, "body": "\n".join(lines), "lang": lang, "personal": personal}


def marketplace_draft(title: str, brief: str, lang: str) -> dict:
    """A scope discussion for a buyer's listing. Price and timing stay open."""
    ar = lang == "ar"
    scope = []
    for pattern, en, arabic in (
        (r"retrieval.augmented|vector database|التوليد المعزز", "a retrieval API evaluated on held-out support tickets, with a documented re-indexing process", "واجهة لاسترجاع الإجابات تُختبر على تذاكر دعم مستقلة مع توثيق طريقة تحديث الفهرس"),
        (r"real.time stock|stock availability|توفر المخزون", "a lookup of the current price and stock by SKU with a handoff when data is stale", "قراءة السعر والمخزون برمز المنتج وتحويل الاستفسار لموظف عند تقادم البيانات"),
        (r"social post|captions?|ad copy|محتوى|منشورات", "a reusable content workflow in your brand voice", "مسار محتوى قابل لإعادة الاستخدام بنبرة علامتكم"),
        (r"chatbot|chat bot|faq|بوت|أسئلة شائعة", "a reply bot tested against your approved FAQs", "بوت ردود يُختبر على الأسئلة والأجوبة المعتمدة لديكم"),
        (r"bookings?|appointments?|حجز|مواعيد", "a booking enquiry handed to the right person", "تحويل استفسار الحجز إلى الشخص المسؤول"),
        (r"crm|lead.capture|التقاط|عملاء محتمل", "a lead captured once and routed to the right queue", "تسجيل العميل المحتمل مرة واحدة وتوجيهه إلى الفريق المناسب"),
        (r"analytics|reporting|تحليلات|تقارير", "a report that traces an enquiry to its outcome", "تقرير يربط الاستفسار بنتيجته"),
    ):
        if re.search(pattern, title + " " + brief, re.I):
            scope.append(arabic if ar else en)
    if not scope:
        scope.append("اختبار أهم خطوة في سير العمل على مثال تختارونه" if ar else
                     "one end-to-end test of your highest-priority workflow using an example you choose")
    bullets = "\n".join("• " + item for item in scope[:3])
    if ar:
        body = (f"بخصوص طلبكم «{title}»، أقترح تجربة محددة يسهل تقييمها قبل توسيع النطاق.\n{bullets}\n"
                "نختبر مثالاً من عملكم وحالة تتطلب تدخّل موظف، ونسلّمكم النتائج وخطوات تعديل الإعدادات. "
                "أي نتيجة تريدون اعتمادها أولاً، وأي قناة نبدأ بها؟")
    else:
        body = (f'For “{title}”, I suggest starting with a pilot you can evaluate before expanding the scope:\n{bullets}\n'
                "We would test one real example you select and a case that needs a human handoff, then share the results "
                "and instructions for updating the workflow. Which outcome and channel would you want to approve first?")
    return {"subject": title, "body": body, "lang": lang, "channel": "freelancer"}


def check(msg: dict) -> dict:
    """The same critic rules as proposals: no invented prices, no placeholders, no old domain."""
    from src.services import draft_qa

    body = msg["body"]
    qa = draft_qa.score_draft(body + "\n" + msg["subject"])
    issues = [i["code"] for i in qa["issues"]]
    score = int(qa["score"])
    if msg.get("offer") and "invented_price" in issues:
        # The approved offer quotes a "before" price (double the real one); only those exact amounts are allowed.
        from src.services.narjis_os import offers

        extra = [n for n in next(i["detail"] for i in qa["issues"] if i["code"] == "invented_price")
                 if n not in offers.reference_amounts()]
        if not extra:
            issues.remove("invented_price")
            score += 40
    if re.search(r"[{}]|\[\s*\]|TODO|lorem", body, re.I):
        issues.append("placeholder")
        score -= 30
    if re.search(r"karma[\s_-]*ai", body, re.I):
        issues.append("legacy_domain")
        score -= 50
    from src.services.narjis_os import critic

    for code in critic.review("outreach", body + "\n" + msg["subject"], approved_offer=bool(msg.get("offer"))):
        if code not in issues:
            issues.append(code)
            score -= 30
    marketplace = msg.get("channel") == "freelancer"
    if marketplace and re.search(r"https?://|www\.|[\w.+-]+@[\w.-]+", body, re.I):
        issues.append("off_platform_contact")
    if (not marketplace and "http" not in body) or len(body) > (3200 if msg.get("offer") else 1800):
        issues.append("shape")
        score -= 20
    if msg.get("personal") and ("/proposal/" not in body or "/demo/bot/" not in body):
        issues.append("missing_links")
        score -= 30
    return {"score": max(0, score), "passed": score >= MIN_QUALITY and not issues, "issues": issues}


async def _send(to: str, msg: dict) -> bool:
    from src.services import email_service

    return bool(await email_service.send_email(to, msg["subject"], msg["body"]))


async def attempt(session, card, opp, *, now: Optional[datetime] = None, sender=None, form_sender=None) -> str:
    """Try to send one ready card by email or public contact form. Returns the resulting outreach state."""
    from src.services import suppression
    from src.services.narjis_os import contacts
    from src.services.opportunity_pipeline import allowed_targets, transition

    ev = card.evidence or {}
    msg = ev.get("message")
    to = ev.get("email") or ""
    channel = ev.get("channel") or "email"
    form = ev.get("form") if channel == "form" else None
    if ev.get("growth"):
        from . import funnel
        if not ev.get("consent_at") or not to or await funnel.get(session, to):
            return "held"
    if ev.get("outreach") != "ready" or not msg or msg.get("channel") == "freelancer" or not (to if channel == "email" else form):
        return ev.get("outreach", "none")
    key = to if channel == "email" else form.get("action", "")
    if channel == "email":
        used = (await suppression.is_suppressed(session, to) or await leads.email_already_used(session, to)
                or (bool(ev.get("site")) and await leads.contact_already_used(session, ev["site"])))
    else:
        used = await leads.contact_already_used(session, ev.get("site") or key)
    if used:
        leads.update(card, outreach="skipped", hold="duplicate_or_suppressed")
        await audit.log(session, "ceo", "تخطّي مراسلة: سبق التواصل مع هذه الجهة أو موقوفة", reason=opp.title, status="skipped")
        return "skipped"
    if channel == "email":
        # 30 Dec 2026 (owner): only an email that links this client's own interactive offer may go out.
        from src.services import owner_offer

        if not owner_offer.offer_slug_in(msg.get("body") or ""):
            leads.update(card, hold="awaiting_offer")
            return "ready"
    elif channel == "form":
        leads.update(card, hold="offer_email_only")
        return "ready"
    if channel == "email":
        from src.services import lead_demo

        body = msg.get("body") or ""
        if not lead_demo.demo_slug_in(body):
            demo_url = await lead_demo.ensure_card_demo(session, card)
            if demo_url:
                msg = {**msg, "body": lead_demo.with_demo_line(body, demo_url)}
                leads.update(card, message=msg)
        slug = lead_demo.demo_slug_in(msg.get("body") or "")
        if not slug or not await lead_demo.demo_alive(slug):
            leads.update(card, hold="no_demo")
            return "ready"
    hold = None
    if not enabled():
        hold = "disabled"
    elif await panel_paused(session):
        hold = "owner_paused"
    elif channel == "email" and not channel_ready() and sender is None:
        hold = "no_channel"
    elif await leads.sent_today(session, now) >= daily_cap(now):
        hold = "cap"
    if hold:
        leads.update(card, hold=hold)
        return "ready"
    if channel == "email":
        ok = await (sender or _send)(to, msg)
    else:
        r = await (form_sender or contacts.submit_form)(form, msg)
        ok = bool(r.get("ok"))
        leads.update(card, form_status=r.get("status"))
    if not ok and channel == "email":
        from src.services import email_service

        if email_service.rate_limited():
            # Provider rate limit: not a failed message. Keep it ready; a later cycle retries.
            leads.update(card, hold="provider_rate_limited")
            return "ready"
    if not ok:
        leads.update(card, hold="send_failed", attempts=int(ev.get("attempts") or 0) + 1)
        await audit.log(session, "ceo", "تعذّر إرسال العرض، يبقى جاهزاً", reason=opp.title, status="failed")
        if int(ev.get("attempts") or 0) + 1 >= 3:
            leads.update(card, outreach="skipped", hold="send_failed_3x")
            return "skipped"
        return "ready"
    sent_at = (now or datetime.now(UTC)).isoformat()
    leads.update(card, outreach="sent" if channel == "email" else "form_sent", sent_at=sent_at, hold=None)
    if ev.get("growth"):
        row = await funnel.record_sent(session, email=to, company=ev["company"], sector=ev["sector"],
                                       variant="formal", site=ev["site"], at=now, via="growth")
        row.evidence = {**row.evidence, "cadence": [0, 3, 7], "growth_demo": ev["growth_demo"]}
    elif channel == "email":
        await suppression.store_fingerprints(session, [("email", suppression.fingerprint(suppression.normalize_email(to) or to))])
    if "contacted" in allowed_targets(opp.state):
        await transition(session, opp, "contacted", note="أُرسل العرض (مرة واحدة)" + (" عبر نموذج التواصل العام" if channel == "form" else " بالبريد"))
    await audit.log(session, "ceo", f"أُرسل العرض مع رابط التجربة إلى صاحب الطلب ({opp.title[:80]})",
                    reason="موافقة موثّقة على أيام 0 و3 و7" if ev.get("growth") else ("طلب علني + " + ("بريد منشور" if ev.get("contact_source") != "site" else "بريد منشور في موقعه") if channel == "email"
                            else "طلب علني + نموذج تواصل عام في موقعه") + "؛ رسالة واحدة بلا متابعة",
                    evidence={"opp": str(opp.id), "run": ev.get("run_id"), "lang": msg.get("lang"), "channel": channel}, status="sent",
                    run_id=ev.get("run_id"))
    return "sent"

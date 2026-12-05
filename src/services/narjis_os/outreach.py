"""Outreach: one quality-checked email per lead who publicly asked for what we build.

Rules (owner decision, 5 Dec 2026):
* Only leads that published a contact email in their own public post.
* Email only, through the app's existing sender (``email_service``). Never WhatsApp.
* One message per lead and per address, no follow-ups, at most ``DAILY_CAP`` a day.
* Prices come from the catalogue; the critic's rules (``draft_qa``) must pass.
* Every send is written to the audit log. No sender configured, the cap reached
  or sending switched off: the message waits as «جاهز للإرسال» on ``/owner/os``.
* ``NARJIS_AUTOSEND=0`` switches sending off without touching code.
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
_RIYADH = ZoneInfo("Asia/Riyadh")


def daily_cap(now: Optional[datetime] = None) -> int:
    today = (now or datetime.now(UTC)).astimezone(_RIYADH).date()
    return DAILY_CAP_LATER if today >= CAP_RAISE_ON else DAILY_CAP

SITE = "https://alnarjisai.com"
MIN_QUALITY = 90
_AR = re.compile(r"[\u0600-\u06FF]")
TOPIC_AR = {"chatbot": "بوت محادثة", "chat bot": "بوت محادثة", "whatsapp": "واتساب", "customer support": "خدمة العملاء",
            "customer service": "خدمة العملاء", "ai agent": "وكيل ذكاء اصطناعي", "automation": "أتمتة",
            "automate": "أتمتة", "voice agent": "وكيل صوتي", "faq": "الأسئلة الشائعة"}


def enabled() -> bool:
    return os.getenv("NARJIS_AUTOSEND", "1").strip().lower() not in ("0", "false", "no", "off")


def channel_ready() -> bool:
    from src.services import email_service

    try:
        return bool(email_service.is_configured())
    except Exception:  # noqa: BLE001
        return False


def status() -> dict:
    ready = channel_ready()
    return {"channel": "email", "configured": ready, "enabled": enabled(), "daily_cap": daily_cap(),
            "will_send": ready and enabled(), "whatsapp": "never"}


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


def compose(*, lang: str, post_url: str, reasons: list[str], site: str = "", company: str = "",
            proposal_url: str = "", demo_url: str = "", plan_name: str = "", monthly_sar: Optional[int] = None) -> dict:
    topics = _topics(reasons, lang)
    pricing = f"{SITE}/{'en' if lang == 'en' else 'ar'}/pricing"
    self_demo = f"{SITE}/demo/bot/alnarjis"
    personal = bool(proposal_url and demo_url)
    if lang == "ar":
        subject = ("جهزنا لكم تجربة وكيل ردود من موقعكم" if personal else "بخصوص طلبكم: وكلاء ردود ذكية بالعربية")
        lines = ["السلام عليكم،", "",
                 f"شفنا منشوركم العام ({post_url})" + (f" وفيه تبحثون عن: {topics}." if topics else "."),
                 "نحن النرجس للذكاء الاصطناعي من الرياض، نبني وكلاء ردود وأتمتة بالعربية والإنجليزية.", ""]
        if personal:
            lines += [f"قرأنا صفحات {company or 'موقعكم'} العامة" + (f" ({site})" if site else "") + " وجهزنا لكم بدون أي التزام:",
                      f"• عرض مفصّل: {proposal_url}", f"• بوت تجريبي تسألونه الحين: {demo_url}", ""]
            if plan_name and monthly_sar:
                lines += [f"الباقة المقترحة: {plan_name}، {monthly_sar:,} ر.س شهرياً (الأسعار المنشورة: {pricing}).", ""]
        else:
            lines += [f"هذا بوت تجريبي مبني من موقعنا نفسه: {self_demo}",
                      "أرسلوا لنا رابط موقعكم ونبني لكم نسخة من محتواكم.", f"الأسعار المنشورة: {pricing}", ""]
        lines += ["إذا ما يهمكم الموضوع ردوا بكلمة «إيقاف» ولن نراسلكم مرة ثانية. هذه رسالتنا الوحيدة.", "",
                  "فريق النرجس للذكاء الاصطناعي", "alnarjisai.com"]
    else:
        subject = ("We built a reply-agent demo from your website" if personal
                   else "About your post: AI reply agents in Arabic and English")
        lines = ["Hello,", "",
                 f"We saw your public post ({post_url})" + (f" looking for: {topics}." if topics else "."),
                 "We are Al Narjis AI in Riyadh. We build reply agents and automation in Arabic and English.", ""]
        if personal:
            lines += [f"We read the public pages of {company or 'your site'}" + (f" ({site})" if site else "")
                      + " and prepared, with no commitment:",
                      f"- A detailed proposal: {proposal_url}", f"- A demo bot you can question now: {demo_url}", ""]
            if plan_name and monthly_sar:
                lines += [f"Suggested plan: {plan_name}, {monthly_sar:,} SAR per month (published prices: {pricing}).", ""]
        else:
            lines += [f"Here is a demo bot built from our own site: {self_demo}",
                      "Send us your website link and we will build one from your content.", f"Published prices: {pricing}", ""]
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
    if re.search(r"[{}]|\[\s*\]|TODO|lorem", body, re.I):
        issues.append("placeholder")
        score -= 30
    if re.search(r"karma[\s_-]*ai", body, re.I):
        issues.append("legacy_domain")
        score -= 50
    from src.services.narjis_os import critic

    for code in critic.review("outreach", body + "\n" + msg["subject"]):
        if code not in issues:
            issues.append(code)
            score -= 30
    marketplace = msg.get("channel") == "freelancer"
    if marketplace and re.search(r"https?://|www\.|[\w.+-]+@[\w.-]+", body, re.I):
        issues.append("off_platform_contact")
    if (not marketplace and "http" not in body) or len(body) > 1800:
        issues.append("shape")
        score -= 20
    if msg.get("personal") and ("/proposal/" not in body or "/demo/bot/" not in body):
        issues.append("missing_links")
        score -= 30
    return {"score": max(0, score), "passed": score >= MIN_QUALITY and not issues, "issues": issues}


async def _send(to: str, msg: dict) -> bool:
    from src.services import email_service

    return bool(await email_service.send_email(to, msg["subject"], msg["body"]))


async def attempt(session, card, opp, *, now: Optional[datetime] = None, sender=None) -> str:
    """Try to send one ready card. Returns the resulting outreach state."""
    from src.services import suppression
    from src.services.opportunity_pipeline import allowed_targets, transition

    ev = card.evidence or {}
    msg = ev.get("message")
    to = ev.get("email") or ""
    if ev.get("outreach") != "ready" or not msg or not to or msg.get("channel") == "freelancer":
        return ev.get("outreach", "none")
    if await suppression.is_suppressed(session, to) or await leads.email_already_used(session, to):
        leads.update(card, outreach="skipped", hold="duplicate_or_suppressed")
        await audit.log(session, "ceo", "تخطّي مراسلة: العنوان سبق التواصل معه أو موقوف", reason=opp.title, status="skipped")
        return "skipped"
    hold = None
    if not enabled():
        hold = "disabled"
    elif not channel_ready() and sender is None:
        hold = "no_channel"
    elif await leads.sent_today(session, now) >= daily_cap(now):
        hold = "cap"
    if hold:
        leads.update(card, hold=hold)
        return "ready"
    ok = await (sender or _send)(to, msg)
    if not ok:
        leads.update(card, hold="send_failed", attempts=int(ev.get("attempts") or 0) + 1)
        await audit.log(session, "ceo", "تعذّر إرسال العرض بالبريد، يبقى جاهزاً", reason=opp.title, status="failed")
        if int(ev.get("attempts") or 0) + 1 >= 3:
            leads.update(card, outreach="skipped", hold="send_failed_3x")
            return "skipped"
        return "ready"
    sent_at = (now or datetime.now(UTC)).isoformat()
    leads.update(card, outreach="sent", sent_at=sent_at, hold=None)
    await suppression.store_fingerprints(session, [("email", suppression.fingerprint(suppression.normalize_email(to) or to))])
    if "contacted" in allowed_targets(opp.state):
        await transition(session, opp, "contacted", note="أُرسل العرض بالبريد (مرة واحدة)")
    await audit.log(session, "ceo", f"أُرسل العرض مع رابط التجربة إلى صاحب الطلب ({opp.title[:80]})",
                    reason="طلب علني + بريد منشور من صاحبه؛ رسالة واحدة بلا متابعة",
                    evidence={"opp": str(opp.id), "run": ev.get("run_id"), "lang": msg.get("lang")}, status="sent",
                    run_id=ev.get("run_id"))
    return "sent"

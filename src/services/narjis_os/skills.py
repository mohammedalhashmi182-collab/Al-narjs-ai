"""Seven preparation skills for a client run. They score and draft. They never send.

Wired from ``orchestrator.start`` / ``execute`` and from ``autopilot.run_cycle``.
Prices come from ``catalog`` only. A money or price question is routed to
``money_gate`` and is not answered with a made-up figure. A customer-facing
draft without that customer's working demo (``/demo/bot/<slug>``) is held.
Nothing here delivers a message.
"""
from __future__ import annotations

import re
from typing import Any

from src.services.narjis_os import audit

PASS_SCORE = 90
SKILLS = (
    "analyse_site",
    "build_knowledge",
    "write_offer",
    "check_demo",
    "pick_package",
    "write_followup",
    "critic_review",
)
CRAWL_ERRORS_AR = {
    "empty_url": "لم يُدخل رابط",
    "bad_url": "الرابط غير صالح",
    "bad_port": "منفذ غير مسموح",
    "dns_failed": "اسم الموقع لا يعمل",
    "private_address": "الرابط يشير لعنوان داخلي غير مسموح",
    "too_many_redirects": "تحويلات كثيرة",
    "no_pages": "لم نجد نصاً مقروءاً في الموقع",
}
_MONEY = re.compile(
    r"فلوس|دفع|ادفع|سعر|خصم|تخفيض|فاتور|استرجاع|استرداد|ميزاني|مصروف|refund|discount|price|how\s+much",
    re.I,
)
_DEMO = re.compile(r"/demo/bot/([a-z0-9-]{3,48})")


async def _log(session, role: str, decision: str, **kwargs: Any) -> None:
    if session is None:
        return
    await audit.log(session, role, decision, **kwargs)


def _action(score: int, passed: bool) -> str:
    if passed and score >= PASS_SCORE:
        return "ready"
    if score >= 70:
        return "revise"
    return "hold"


def _slug(demo_path: str | None) -> str | None:
    if not isinstance(demo_path, str):
        return None
    match = _DEMO.search(demo_path)
    return match.group(1) if match else None


async def note_start(session, *, run_id: str, url: str, need: str) -> dict:
    """Record the skill plan on the run. Called from ``orchestrator.start``. Sends nothing."""
    await _log(
        session, "ceo", "خطة المهارات لهذه المهمة",
        reason="تحليل الموقع، قاعدة المعرفة، العرض، جودة الديمو، الباقة، المتابعة، الناقد",
        evidence={"url": (url or "")[:200], "need": (need or "")[:200], "skills": list(SKILLS), "sent": 0},
        run_id=run_id,
    )
    return {"skills": list(SKILLS), "sent": False}


async def analyse_site(session, *, url: str, company_name: str = "", need: str = "",
                       provider: Any = None, run_id: str | None = None) -> dict:
    """(1) Read the client's public site and build an evidence profile."""
    from src.services.narjis_os import analyst, crawler

    try:
        pages = await crawler.crawl(url or "")
    except Exception as exc:  # noqa: BLE001 - mapped to a short Arabic reason, then held
        code = str(exc.args[0]) if getattr(exc, "args", None) else type(exc).__name__
        error = CRAWL_ERRORS_AR.get(code, "تعذّر فتح موقع العميل")
        await _log(session, "analyst", "تعذّر تحليل موقع العميل", reason=error, status="failed", run_id=run_id)
        return {"ok": False, "pages": [], "profile": None, "error_ar": error, "sent": False}
    if not pages:
        error = CRAWL_ERRORS_AR["no_pages"]
        await _log(session, "analyst", "تعذّر تحليل موقع العميل", reason=error, status="failed", run_id=run_id)
        return {"ok": False, "pages": [], "profile": None, "error_ar": error, "sent": False}
    profile = await analyst.analyze(
        pages, url=pages[0].url, hint_name=company_name, need=need, provider=provider)
    await _log(
        session, "analyst",
        f"تحليل {profile['company_name']}: {len(profile['observations'])} ملاحظات بالدليل",
        reason=f"قرأ {len(pages)} صفحة؛ اللغة {profile['language']}",
        evidence={"observations": [o["key"] for o in profile["observations"]], "plan": profile["plan"]},
        run_id=run_id,
    )
    return {"ok": True, "pages": pages, "profile": profile, "error_ar": "", "sent": False}


async def build_knowledge(session, *, company_name: str, source_url: str, pages: list,
                          run_id: str | None = None, lang: str = "ar", segment: str = "") -> dict:
    """(2) Turn the crawled pages into the demo bot's knowledge base."""
    from src.services.narjis_os import bot_factory

    facts: list[str] = []
    for page in pages or []:
        line = (getattr(page, "text", "") or "").strip().splitlines()
        if line:
            facts.append(line[0][:180])
        if len(facts) >= 8:
            break
    from src.services import client_brand

    brand = await client_brand.discover(source_url)
    presentation = client_brand.demo_presentation(brand, company_name, segment)
    demo = await bot_factory.build(
        session, company_name=company_name, source_url=source_url, pages=pages, run_id=run_id, lang=lang,
        presentation=presentation)
    await _log(
        session, "bot_engineer",
        f"قاعدة معرفة من {demo['docs']} صفحة ({demo['chunks']} مقطع) والبوت {demo['path']}",
        reason="من صفحات العميل العامة فقط", evidence={"path": demo["path"]}, run_id=run_id,
    )
    return {
        "ok": True, "sent": False, "demo": demo,
        "knowledge": {"company": company_name, "language": lang, "pages": len(pages or []), "facts": facts,
                      "docs": demo["docs"], "chunks": demo["chunks"], "demo_path": demo["path"]},
    }


async def check_demo(session, project_id, pages, lang: str = "ar", *,
                     run_id: str | None = None) -> dict:
    """(4) Score the demo bot from the client's own pages. Does not publish or send."""
    from src.services.narjis_os import bot_selftest

    test = await bot_selftest.run(session, project_id, pages, lang)
    await _log(
        session, "bot_engineer",
        f"فحص جودة الديمو: {test['answered']}/{test['asked']}" + (" ✓" if test["passed"] else ""),
        reason="إجابات من صفحات العميل فقط", status="done" if test["passed"] else "revise", run_id=run_id,
    )
    test["sent"] = False
    return test


async def pick_package(session, *, text: str = "", plan: str | None = None,
                       monthly_inquiries: int | None = None, discount_percent: float = 0,
                       run_id: str | None = None) -> dict:
    """(5) Choose a catalog package. Money or price questions go to the money gate."""
    from src.services import catalog
    from src.services.narjis_os import money_gate, proposal

    discount = float(discount_percent or 0)
    if _MONEY.search(text or "") or discount > 0:
        shell = {"discount_percent": discount, "custom_price": False, "plan_name": plan or "",
                 "invoice_requested": False}
        asks = money_gate.review_offer(shell) or [
            {"kind": "custom_price", "detail": "سؤال عن السعر أو المال يمر على البوابة المالية"},
        ]
        await _log(session, "ceo", "سؤال مالي: يمر على البوابة بلا سعر مخترع",
                   reason=asks[0]["detail"], evidence={"route": "money_gate"}, status="escalated", run_id=run_id)
        return {"ok": False, "route": "money_gate", "held": True, "plan": None, "offer": None,
                "asks": asks, "sent": False}
    key = plan if plan in catalog.PACKAGES else catalog.PACKAGE_ORDER[0]
    try:
        volume = int(monthly_inquiries) if monthly_inquiries else None
    except (TypeError, ValueError):
        volume = None
    key = proposal.plan_for_volume(key, volume)
    offer = proposal.build_offer(key, discount_percent=0)
    await _log(session, "ceo", f"الباقة من الكتالوج: {offer['plan_name']}",
               reason="سعر منشور فقط", evidence={"plan": key}, run_id=run_id)
    return {"ok": True, "route": "catalog", "held": False, "plan": key, "offer": offer, "asks": [], "sent": False}


def _followup_message(*, lang: str, company: str, demo_url: str, proposal_url: str, activity: str = "",
                      plan_name: str, monthly_sar: int | None) -> dict:
    en = lang == "en"
    pricing = "https://alnarjisai.com/en/pricing" if en else "https://alnarjisai.com/ar/pricing"
    who = company or ("your team" if en else "فريقكم")
    if en:
        lines = ["Hello,", "", f"Following up on the demo built from {who}'s public pages: {demo_url}"]
        if proposal_url:
            lines.append(f"Proposal: {proposal_url}")
        if plan_name and monthly_sar:
            lines.append(f"Suggested package from the published list: {plan_name}, {monthly_sar:,} SAR per month.")
        lines += [f"Published prices: {pricing}", "", "Al Narjis AI", "alnarjisai.com"]
        subject = "Following up on your demo"
    else:
        lines = ["السلام عليكم،", "", f"نتابع معكم بخصوص البوت التجريبي المبني من صفحات {who} العامة: {demo_url}"]
        if proposal_url:
            lines.append(f"العرض: {proposal_url}")
        if plan_name and monthly_sar:
            lines.append(f"الباقة المقترحة من القائمة المنشورة: {plan_name}، {monthly_sar:,} ر.س شهرياً.")
        lines += [f"الأسعار المنشورة: {pricing}", "", "فريق النرجس للذكاء الاصطناعي", "alnarjisai.com"]
        from src.services.client_fit import FITS, sector

        subject = "متابعة | " + FITS[sector("", company, activity)].subject(company)
    return {"subject": subject, "body": "\n".join(lines), "lang": "en" if en else "ar", "channel": "email",
            "personal": bool(proposal_url)}


async def write_followup(session, *, lang: str, company: str = "", context: str = "",
                         demo_path: str | None = None, post_url: str = "", reasons: list | None = None,
                         site: str = "", proposal_url: str = "", plan_name: str = "",
                         monthly_sar: int | None = None, run_id: str | None = None) -> dict:
    """(6) Draft a follow-up. Held unless the customer's own demo link is present and alive."""
    from src.services import lead_demo
    from src.services.narjis_os import bot_factory

    bits = [company, context, site, post_url]
    if reasons:
        bits.append(" ".join(str(item) for item in reasons[:3]))
    hint = " ".join(str(part) for part in bits if part)[:160]
    slug = _slug(demo_path)
    if not slug or slug in lead_demo.GENERIC_SLUGS or not bot_factory.valid_slug(slug):
        await _log(session, "outreach", "متابعة موقوفة: لا ديمو خاص بالعميل", reason=hint,
                   status="hold", run_id=run_id)
        return {"sent": False, "held": True, "hold": "no_demo", "message": None, "review": None}
    if not await lead_demo.demo_alive(slug):
        await _log(session, "outreach", "متابعة موقوفة: الديمو لا يجيب", status="hold", run_id=run_id)
        return {"sent": False, "held": True, "hold": "no_demo", "message": None, "review": None}
    path = demo_path if isinstance(demo_path, str) and demo_path.startswith("/") else f"/demo/bot/{slug}"
    demo_url = f"https://alnarjisai.com{path}"
    message = _followup_message(
        lang=lang, company=company, demo_url=demo_url, proposal_url=proposal_url, activity=context,
        plan_name=plan_name, monthly_sar=monthly_sar)
    if f"/demo/bot/{slug}" not in message["body"]:
        await _log(session, "outreach", "متابعة موقوفة: المسودة بلا رابط الديمو", status="hold", run_id=run_id)
        return {"sent": False, "held": True, "hold": "no_demo", "message": None, "review": None}
    review = await critic_review(session, kind="outreach", message=message, run_id=run_id)
    held = not review["passed"]
    await _log(
        session, "outreach", "مسودة متابعة جاهزة للمراجعة" if not held else "مسودة متابعة تحتاج مراجعة",
        reason=f"{review['score']}/100", status="hold" if held else "done",
        evidence={"score": review["score"], "sent": 0}, run_id=run_id,
    )
    return {"sent": False, "held": held, "hold": "quality" if held else None, "message": message, "review": review}


async def write_offer(session, profile: dict, *, demo_url: str | None, roi_inputs: dict | None,
                      discount_percent: float, provider: Any, on_round, run_id: str | None = None) -> dict:
    """(3) Write the offer in the client's language. A missing demo is held, not sent."""
    from src.services.narjis_os import proposal

    document = await proposal.reflect(
        profile, demo_url=demo_url, roi_inputs=roi_inputs, discount_percent=discount_percent,
        provider=provider, on_round=on_round)
    held = not demo_url
    document["held_without_demo"] = held
    await _log(
        session, "designer",
        f"عرض {document['offer']['plan_name']} بلغة {document.get('lang')}",
        reason="موقوف بلا ديمو خاص" if held else "أسعار الكتالوج فقط",
        status="hold" if held else "done", run_id=run_id,
    )
    return document


async def _score_proposal(document: dict) -> tuple[int, list, bool]:
    from src.services.narjis_os import proposal

    verdict = proposal.critique(document)
    issues = [i["code"] if isinstance(i, dict) else str(i) for i in verdict.get("issues") or []]
    return int(verdict["score"]), issues, bool(verdict["passed"]) and int(verdict["score"]) >= PASS_SCORE


async def _score_message(message: dict) -> tuple[int, list, bool]:
    from src.services.narjis_os import outreach

    verdict = outreach.check(message)
    score = int(verdict["score"])
    issues = list(verdict["issues"])
    return score, issues, bool(verdict["passed"]) and score >= PASS_SCORE


async def _score_text(kind: str, text: str, *, html: str, approved_offer: bool) -> tuple[int, list, bool]:
    from src.services import draft_qa
    from src.services.narjis_os import critic

    qa = draft_qa.score_draft(text)
    issues = [i["code"] for i in qa["issues"]]
    score = int(qa["score"])
    for code in critic.review(kind, text, html=html, approved_offer=approved_offer):
        if code not in issues:
            issues.append(code)
            score = max(0, score - 30)
    return score, issues, score >= PASS_SCORE and not issues


async def critic_review(session, *, kind: str, text: str = "", html: str = "", proposal: dict | None = None,
                        message: dict | None = None, run_id: str | None = None,
                        approved_offer: bool = False) -> dict:
    """(7) Score the draft. Ready only at 90/100 or more; otherwise revise or hold."""
    if proposal is not None:
        score, issues, passed = await _score_proposal(proposal)
    elif message is not None:
        score, issues, passed = await _score_message(message)
    else:
        score, issues, passed = await _score_text(kind, text or "", html=html, approved_offer=approved_offer)
    action = _action(score, passed)
    label = f"مراجعة {kind}: {score}/100"
    if message is not None:
        label = f"مراجعة رسالة التواصل: {score}/100" + (" ✓" if passed else "")
    await _log(
        session, "critic", label, reason="، ".join(issues[:8]) or "لا ملاحظات",
        evidence={"score": score, "action": action, "threshold": PASS_SCORE},
        status="done" if passed else action, run_id=run_id,
    )
    return {"score": score, "passed": passed, "action": action, "issues": issues,
            "threshold": PASS_SCORE, "sent": False}


async def on_cycle(session) -> dict:
    """Prepare follow-up drafts for ready cards. Called from the autopilot cycle. Sends nothing."""
    from src.services.narjis_os import leads

    followups = 0
    held = 0
    checked = 0
    for card in await leads.all_cards(session, 80):
        ev = card.evidence or {}
        if ev.get("outreach") != "ready" or ev.get("followup_preview"):
            continue
        demo = ev.get("demo") if isinstance(ev.get("demo"), dict) else {}
        slug = demo.get("slug") if isinstance(demo.get("slug"), str) else None
        path = f"/demo/bot/{slug}" if slug else None
        msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
        result = await write_followup(
            session, lang=msg.get("lang") or "ar", company="", demo_path=path, run_id=ev.get("run_id"))
        checked += 1
        held += int(bool(result["held"]))
        followups += int(not result["held"])
        leads.update(card, followup_preview={"held": bool(result["held"]), "sent": False,
                                             "score": (result.get("review") or {}).get("score")})
    await _log(session, "ceo", "مراجعة مهارات الدورة بلا إرسال",
               reason=f"مسودات متابعة {followups}، موقوفة {held}",
               evidence={"followups": followups, "held": held, "checked": checked, "sent": 0})
    return {"followups": followups, "held": held, "checked": checked, "sent": 0}

"""The owner's single command box: one casual Saudi-dialect request in, one complete Arabic answer out.

How it works (the experts' methods, kept small and deterministic where possible):

* route first, with plain rules (Horthy, 12-Factor Agents: own your control flow; small focused agents);
* every route hands a structured paper to the agents it calls (``handoff.make``) and reads the
  shared memory first (Chase: context engineering, a shared scratchpad between sub-agents);
* writers draft -> the critic reviews -> one rewrite with the critic's notes (Ng: reflection);
* real data only: prices from ``catalog``, numbers from stored rows, target from ``REVENUE_TARGET``;
* money is the only thing that stops and waits for the owner (``money_gate``), everything else runs.

The optional outside platform (n8n or any webhook tool) is a bridge, not a second brain: the same
orchestrator decides, the same memory is shared, and results come back into this page.
"""
from __future__ import annotations

import math
import os
import re
from datetime import UTC, datetime
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy import select

from src.services.narjis_os import critic, handoff, llm, memory, team

ACTOR = "narjis-command"
MAX_TEXT = 1200
_URL = re.compile(r"https?://[^\s،,]+|(?<![@\w])(?:www\.)?[a-z0-9-]+\.(?:com|net|org|sa|ae|io|co|store|shop)(?:/[^\s،,]*)?", re.I)

# Order matters: money first (it is the owner's), then the most specific asks.
ROUTES: list[tuple[str, re.Pattern, list[str]]] = [
    ("money", re.compile(r"فلوس|دفع|ادفع|سعر\s*خاص|خصم|تخفيض|فاتور|استرجاع|استرداد|تحويل\s*مبلغ|ميزاني|مصروف|refund|discount", re.I),
     ["money_guard", "ceo"]),
    ("target", re.compile(r"هدف|تارقت|target|50\s*(?:الف|ألف)|٥٠|خمسين\s*(?:الف|ألف)|مبيعات|دخل|إيراد|ايراد", re.I),
     ["ceo", "analyst", "hunter"]),
    ("bids", re.compile(r"فريلانسر|freelancer|بيد|bids?\b", re.I), ["outreach", "critic"]),
    ("proposal", re.compile(r"عرض|بروبوزل|proposal|اقتراح\s*(?:لل)?عميل|اوفر|أوفر|offer", re.I),
     ["analyst", "bot_engineer", "designer", "critic"]),
    ("reply", re.compile(r"رد\s*(?:على|ل)|ردّ|جاوب|رسالة\s*(?:ل|الى|إلى)|ايميل\s*(?:ل|الى|إلى)|إيميل|صيغ(?:لي)?\s*رسالة", re.I),
     ["outreach", "critic"]),
    ("marketing", re.compile(r"منشور|بوست|تسويق|اعلان|إعلان|محتوى|تغريد|انستا|تيك\s*توك|سناب|post|كابشن", re.I),
     ["marketer", "critic"]),
    ("hunt", re.compile(r"عملاء|زبائن|صيد|اصطد|دور(?:لي)?|ابحث|فرص|ليدز|leads?", re.I), ["hunter", "analyst", "outreach"]),
    ("platform", re.compile(r"n8n|منصة\s*(?:الربط|الأتمتة|الاتمتة)|ربط|تكامل|integration|webhook|أتمت|اتمت", re.I),
     ["platform_expert", "ceo"]),
    ("report", re.compile(r"تقرير|وش\s*صار|ايش\s*صار|إيش\s*صار|الوضع|وضع|ارقام|أرقام|ملخص|اليوم|كم", re.I), ["ceo"]),
]
INTENT_AR = {"money": "قرار مالي", "target": "خطة الهدف", "bids": "عروض Freelancer", "proposal": "عرض لعميل",
             "reply": "رد لعميل", "marketing": "محتوى تسويقي", "hunt": "صيد عملاء", "platform": "منصة الربط",
             "report": "تقرير الفريق", "advice": "استشارة إدارية"}

# One button per owner route. ``text`` is what the command box runs; order matches ROUTES.
QUICK = (
    {"intent": "report", "text": "وش صار اليوم", "label": "وش صار اليوم؟"},
    {"intent": "target", "text": "كيف نوصل للهدف", "label": "كيف نوصل للهدف؟"},
    {"intent": "hunt", "text": "دور لي عملاء", "label": "دوّر لي عملاء"},
    {"intent": "target", "text": "وش المبيعات مقابل الهدف", "label": "المبيعات مقابل الهدف"},
    {"intent": "money", "text": "وش قرارات الفلوس المعلقة", "label": "قرارات الفلوس"},
    {"intent": "bids", "text": "وش وضع عروض فريلانسر", "label": "عروض Freelancer"},
    {"intent": "proposal", "text": "سوّ عرض من صفحة واحدة", "label": "عرض من صفحة"},
    {"intent": "reply", "text": "صيغلي رسالة رد على العميل", "label": "رد لعميل"},
    {"intent": "marketing", "text": "ابي ٣ منشورات", "label": "٣ منشورات"},
    {"intent": "platform", "text": "وش وضع منصة الربط", "label": "منصة الربط"},
    {"intent": "advice", "text": "وش توصية الفريق الحين", "label": "توصية الفريق"},
)


def quick_commands() -> list[dict]:
    return [dict(item) for item in QUICK]


def route(text: str) -> tuple[str, list[str]]:
    for key, pattern, agents in ROUTES:
        if pattern.search(text or ""):
            return key, agents
    return "advice", ["ceo", "analyst", "marketer"]


def find_url(text: str) -> Optional[str]:
    m = _URL.search(text or "")
    if not m:
        return None
    url = m.group(0).rstrip(".)")
    return url if url.lower().startswith("http") else "https://" + url


def _count(text: str, default: int = 3, top: int = 7) -> int:
    m = re.search(r"\d+|[٠-٩]+", text or "")
    if not m:
        words = [(r"ين\b|اثنين|ثنين|إثنين", 2), (r"ثلاث", 3), (r"[أا]ربع", 4), (r"خمس", 5), (r"ست\b|ستة", 6), (r"سبع", 7), (r"واحد", 1)]
        for pattern, n in words:
            if re.search(r"(منشور|بوست|تغريد|اعلان|إعلان)\S*\s*" + pattern if n == 2 else pattern, text or ""):
                return n
        return default
    n = int(m.group(0).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    return max(1, min(top, n))


def _sar(h: int) -> str:
    return f"{h / 100:,.0f}"


def price_list_ar() -> str:
    from src.services import catalog

    rows = []
    for k in catalog.PACKAGE_ORDER:
        p = catalog.PACKAGES[k]
        setup = int(p.get("setup_fee") or 0)
        rows.append(f"«{p['name']}» {_sar(p['amount'])} ريال شهرياً" + (f" + تجهيز {_sar(setup)} ريال مرة واحدة" if setup else ""))
    rows.append(f"وكيل إضافي {_sar(catalog.ADDON_AGENT['amount'])} ريال شهرياً")
    return "، ".join(rows)


def target_plan(progress: dict) -> dict:
    """How many real deals close the gap to REVENUE_TARGET, per package, from catalog prices only."""
    from src.services import catalog

    remaining = int(progress.get("remaining_halalas") or 0)
    per = []
    for k in catalog.PACKAGE_ORDER:
        p = catalog.PACKAGES[k]
        first = int(p["amount"]) + int(p.get("setup_fee") or 0)  # first invoice = month + setup
        per.append({"plan": k, "name": p["name"], "first_invoice_halalas": first,
                    "deals_needed": math.ceil(remaining / first) if remaining else 0})
    return {"target_halalas": progress.get("target_halalas"), "net_halalas": progress.get("net_halalas"),
            "remaining_halalas": remaining, "per_plan": per}


def _plan_lines(tp: dict) -> list[str]:
    lines = [f"الهدف: {_sar(tp['target_halalas'] or 0)} ريال. المحقق آخر 24 ساعة: {_sar(tp['net_halalas'] or 0)} ريال. "
             f"المتبقي: {_sar(tp['remaining_halalas'])} ريال."]
    if tp["remaining_halalas"]:
        lines.append("عدد الصفقات الحقيقية اللي تقفل الفجوة (أول فاتورة = الشهر + التجهيز):")
        lines += [f"{r['name']}: {r['deals_needed']} صفقة (أول فاتورة {_sar(r['first_invoice_halalas'])} ريال)" for r in tp["per_plan"]]
    else:
        lines.append("الهدف محقق في آخر 24 ساعة.")
    return lines


SYSTEM_AR = (
    "أنت فريق وكلاء «النرجس للذكاء الاصطناعي» (alnarjisai.com) تكتب للمالك أو لعملائه. اكتب بالعربية الفصحى المهنية "
    "الواضحة، بجمل قصيرة وعناوين مرتبة، بلا مبالغة. قواعد ثابتة: لا أسعار إلا من هذه القائمة: {prices}. "
    "لا خصومات ولا عروض مجانية ولا ضمانات. لا أرقام عملاء أو شهادات أو نتائج مخترعة. لا تعد بميزة غير جاهزة. "
    "لا تذكر واتساب إلا إذا طلبه العميل. الروابط فقط من alnarjisai.com. أي قرار فيه فلوس يرجع للمالك. "
    "دروس الفريق الأخيرة: {lessons}"
)


async def _write(provider: Any, session, kind: str, prompt: str, fallback: str) -> tuple[str, list[str], str]:
    """Draft -> critic -> one rewrite with the critic's notes. Falls back to the deterministic text."""
    lessons = "؛ ".join(l["lesson"] for l in await memory.recall(session, limit=5)) or "لا يوجد"
    system = SYSTEM_AR.format(prices=price_list_ar(), lessons=lessons)
    text, _ = await llm.ask(provider, system, prompt, max_tokens=900)
    source = "model"
    for _round in range(2):
        if not text:
            break
        issues = critic.review(kind, text)
        if not issues:
            return _plain(text), [], source
        text, _ = await llm.ask(provider, system, prompt + "\n\nالناقد رفض المسودة لهذه الأسباب: " + "، ".join(issues)
                                + ". أعد الكتابة وأصلحها كلها.", max_tokens=900)
    return fallback, critic.review(kind, fallback), "template"


async def _today(session) -> dict:
    from src.services.narjis_os import autopilot

    return await autopilot.today(session)


def _clock(iso: Optional[str]) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%H:%M")
    except (TypeError, ValueError):
        return "—"


def _plain(text: str) -> str:
    """Model markdown -> clean text for the page (no ** or # marks)."""
    text = re.sub(r"\*\*|__|^#{1,6}\s*", "", text or "", flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _report_lines(t: dict) -> list[str]:
    c = t.get("counts") or {}
    f = t.get("freelancer") or {}
    lc = t.get("last_cycle") or {}
    return [
        f"دورات اليوم: {t.get('cycles_today', 0)}، الدورة الجاية: {_clock(t.get('next_run'))} بتوقيت الرياض.",
        f"فرص جديدة اليوم: {c.get('leads', 0)}، ديمو: {c.get('demos', 0)}، عروض: {c.get('proposals', 0)}.",
        f"إرسال اليوم (بريد + نماذج + عروض Freelancer): {c.get('sent_total', 0)} (بدون حد يومي).",
        f"Freelancer: قُدّم اليوم {f.get('placed_today', 0)} من {f.get('max_per_day', 0)}، في الطابور {len(f.get('queue') or [])}.",
        f"جاهز للإرسال: {c.get('ready_to_send', 0)}." + (f" آخر دورة: {lc.get('summary')}" if isinstance(lc, dict) and lc.get("summary") else ""),
    ]


async def run(session_factory, provider: Any, text: str, *, background: Optional[set] = None) -> dict:
    import asyncio

    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        raise ValueError("empty")
    intent, agents = route(text)
    url = find_url(text)
    paper = handoff.make(frm="owner", to=",".join(agents), need=text, evidence=[text], done=["routed:" + intent],
                         acceptance="جواب عربي مهني كامل يجتاز الناقد، بأرقام حقيقية فقط", language="ar")
    out: dict = {"intent": intent, "intent_ar": INTENT_AR[intent],
                 "agents": [{"key": a, "name_ar": team.ROLE_NAMES_AR.get(a, a)} for a in agents],
                 "title": "", "answer": "", "items": [], "links": [], "run_id": None, "quality": {"passed": True, "issues": []},
                 "source": "data", "handoff": paper}

    def bg(coro) -> None:
        task = asyncio.create_task(coro)
        if background is not None:
            background.add(task)
            task.add_done_callback(background.discard)

    async with session_factory() as session:
        if intent == "money":
            from src.services.narjis_os import money_gate, skills

            await skills.pick_package(session, text=text)
            q = await money_gate.queue(session)
            out["title"] = "هذا قرار مالي، والقرار لك"
            out["answer"] = ("الفريق ما يلمس الفلوس: أي خصم أو سعر خارج الباقات أو دفع أو استرجاع ينتظر اعتمادك. "
                             f"عندك الآن {len(q)} طلب مالي بانتظارك في قسم «قرارات الفلوس» بالأسفل.")
            out["items"] = [str(i.get("title") or i.get("kind_ar") or i.get("kind") or "طلب") for i in q[:8]]
        elif intent == "target":
            t = await _today(session)
            tp = target_plan(t.get("revenue") or {})
            out["title"] = "خطة الفريق للوصول للهدف"
            out["items"] = _plan_lines(tp)[1:] + [
                "كيف يشتغل الفريق عليها كل ساعة: صيد طلبات علنية ← ديمو من موقع العميل ← عرض بأسعار الكتالوج ← تواصل مجاني واحد.",
                "الأولوية للفرص الأعلى ملاءمة والأقرب لباقة «النمو» و«الشركات» لأن الفاتورة الأولى أكبر.",
            ] + _report_lines(t)
            out["answer"] = "\n".join(out["items"][:1])
            out["target_plan"] = tp
        elif intent == "bids":
            t = await _today(session)
            f = t.get("freelancer") or {}
            out["title"] = "عروض Freelancer"
            out["answer"] = (f"قُدّم اليوم {f.get('placed_today', 0)} عرض من حد {f.get('max_per_day', 0)} يومياً"
                             f"، وفي الطابور {len(f.get('queue') or [])}. التوكن {'مفعّل' if f.get('token') else 'غير مضبوط'}.")
            out["items"] = [f"{(b.get('title') or '')[:80]} — {(b.get('bid') or {}).get('amount', '')} {(b.get('bid') or {}).get('currency', '')}".strip(" —")
                            for b in (f.get("placed") or [])[:8]]
            out["links"] = [{"label": (b.get("title") or "مشروع")[:50], "url": b["url"]} for b in (f.get("placed") or [])[:5] if b.get("url")]
        elif intent == "proposal" and url:
            from src.services.narjis_os import orchestrator

            run_id = await orchestrator.start(session_factory, provider, url=url, company_name="", need=text)
            out.update(title="الفريق بدأ العرض", run_id=run_id,
                       answer=("المحلل يقرأ الموقع، مهندس البوتات يبني ديمو من محتواه، المصمم يكتب العرض بهوية النرجس، "
                               "والناقد ما يمرّره إلا بدرجة 90 أو أكثر. الرابط يظهر هنا لما يجهز."))
        elif intent == "proposal":
            fallback = ("عرض النرجس المختصر\n"
                        "وكيل ردود ذكي يُبنى من محتوى موقعكم، يجيب عملاءكم على مدار الساعة ويحوّل ما لا يعرفه لفريقكم.\n"
                        f"الباقات: {price_list_ar()}.\n"
                        "الخطوات: نقرأ صفحاتكم العامة، نبني نسخة تجريبية، تجرّبونها، ثم نطلق الخدمة.\n"
                        "للبدء: https://alnarjisai.com/ar/contact")
            body, issues, src = await _write(provider, session, "proposal",
                                             "اكتب عرضاً مختصراً من صفحة واحدة لخدمات النرجس استجابةً لطلب المالك: " + text, fallback)
            out.update(title="عرض من صفحة واحدة", answer=body, source=src, quality={"passed": not issues, "issues": issues},
                       links=[{"label": "شكل العرض الكامل بهوية الموقع", "url": "/proposal/sample"}])
            out["items"] = ["لعرض مخصص بديمو من موقع العميل: اكتب «سوّ عرض» مع رابط موقعه."]
        elif intent == "marketing":
            from src.services import social_agent

            n = _count(text)
            themes = ["problem_solution", "how_it_works", "plan_spotlight", "addon", "vision2030"]
            posts = []
            for i in range(n):
                theme = themes[i % len(themes)]
                fb = social_agent.compose_post(theme, "bidaya" if theme in ("plan_spotlight", "problem_solution") else None)
                body, issues, src = await _write(provider, session, "post",
                                                 f"اكتب منشوراً قصيراً جذاباً للسوشال ميديا (رقم {i + 1} من {n}) عن خدمات النرجس، "
                                                 f"بلهجة سعودية خفيفة ومهنية، مع الرابط alnarjisai.com. اكتب نص المنشور نفسه فقط: بدون مقدمة أو ترقيم "
                                                 f"أو شرح، وبدون علامات تنسيق. طلب المالك: {text}", fb)
                posts.append({"text": body, "issues": issues, "source": src})
            out.update(title=f"{n} منشورات جاهزة", items=[p["text"] for p in posts], source=posts[0]["source"] if posts else "data",
                       answer="كل منشور مرّ على الناقد. تقدر تنسخها أو تخليها في جدول النشر المجاني.",
                       quality={"passed": all(not p["issues"] for p in posts), "issues": sorted({i for p in posts for i in p["issues"]})})
        elif intent == "reply":
            fallback = ("السلام عليكم ورحمة الله،\nشكراً لتواصلكم مع النرجس للذكاء الاصطناعي. اطّلعنا على طلبكم، "
                        "ونقترح البدء بنسخة تجريبية تُبنى من محتوى موقعكم لتروا الردود بأنفسكم قبل أي قرار.\n"
                        f"الباقات المتاحة: {price_list_ar()}.\nيسعدنا الرد على أي سؤال عبر https://alnarjisai.com/ar/contact\n"
                        "مع التحية، فريق النرجس")
            body, issues, src = await _write(provider, session, "outreach",
                                             "اكتب رداً مهنياً كاملاً جاهزاً للإرسال باسم فريق النرجس على هذا الطلب: " + text, fallback)
            out.update(title="رد جاهز", answer=body, source=src, quality={"passed": not issues, "issues": issues})
        elif intent == "hunt":
            from src.services.narjis_os import autopilot

            bg(autopilot.run_cycle(session_factory, provider, force_hunt=True))
            t = await _today(session)
            out.update(title="الفريق بدأ دورة صيد الحين",
                       answer="الصيّاد يمر على كل المصادر المجانية، والمحلل والناقد يراجعون، والتواصل ضمن الحد اليومي. الأرقام تتحدث بعد دقائق.",
                       items=_report_lines(t))
        elif intent == "platform":
            from src.services.narjis_os import platform_bridge

            res = await platform_bridge.forward({"text": text, "intent": intent, "handoff": paper})
            out.update(title="منصة الربط", answer=res["answer_ar"], items=res.get("items") or [])
        elif intent == "report":
            t = await _today(session)
            tp = target_plan(t.get("revenue") or {})
            out.update(title="تقرير الفريق الحين", items=_report_lines(t) + _plan_lines(tp)[:1], answer="أرقام من سجلات المنصة نفسها.")
        else:
            t = await _today(session)
            facts = " ".join(_report_lines(t) + _plan_lines(target_plan(t.get("revenue") or {}))[:1])
            fallback = ("خلاصة الفريق:\n" + "\n".join(_report_lines(t)) +
                        "\nاكتب طلبك بكلمات مثل: «سوّ عرض لـ رابط»، «ابي ٣ منشورات»، «وش صار اليوم»، «دور لي عملاء»، «خطة الهدف».")
            body, issues, src = await _write(provider, session, "proposal",
                                             f"المالك طلب: {text}\nحقائق اليوم من السجلات: {facts}\n"
                                             "قدّم جواباً إدارياً كاملاً ومرتباً (الوضع، التوصية، الخطوات التالية) بلا أرقام غير المذكورة.", fallback)
            out.update(title="رأي الفريق", answer=body, source=src, quality={"passed": not issues, "issues": issues})

        await save(session, text, out)
        await session.commit()
    return out


async def save(session, text: str, out: dict) -> None:
    from src.models import Decision

    session.add(Decision(id=uuid4(), decision=f"command:{out['intent']}", reason=text[:240], actor=ACTOR, status="done",
                         evidence={"text": text, "intent": out["intent"], "agents": [a["key"] for a in out["agents"]],
                                   "title": out["title"], "answer": (out["answer"] or "")[:3000], "items": out["items"][:12],
                                   "run_id": out["run_id"], "quality": out["quality"], "handoff": out["handoff"],
                                   "at": datetime.now(UTC).isoformat()}))
    await session.flush()


async def history(session, limit: int = 10) -> list[dict]:
    from src.models import Decision

    rows = (await session.execute(select(Decision).where(Decision.actor == ACTOR)
                                  .order_by(Decision.created_at.desc()).limit(limit))).scalars().all()
    return [{**(r.evidence or {}), "intent_ar": INTENT_AR.get((r.evidence or {}).get("intent"), "")} for r in rows]


def platform_configured() -> bool:
    return bool(os.environ.get("NARJIS_PLATFORM_WEBHOOK", "").strip())

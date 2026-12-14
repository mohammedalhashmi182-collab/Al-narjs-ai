"""Proposal designer + quality critic (the reflection loop) + branded rendering.

Rules the critic enforces before anything can be shared with a client:

* prices come ONLY from ``catalog`` (plan, add-ons, setup fee, VAT from
  ``payments``); a discount or a custom price is a money decision for the owner;
* the return-on-investment block exists only when the inputs were given, is
  computed from them, and is labelled as an estimate;
* no invented prices, guarantees, unbuilt features or placeholders
  (``draft_qa.score_draft``), no hype superlatives, no legacy domain;
* complete: client name, evidence-based observations, steps, offer, call to action.

Loop: designer writes -> critic scores and lists issues -> designer rewrites
(deterministic fixes, plus a model rewrite when one is configured) -> up to
``MAX_ROUNDS``. Passing = score >= ``PASS_SCORE`` and no blocking issue.
"""
from __future__ import annotations

import math
import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from src.services.narjis_os import llm

PASS_SCORE = 90
MAX_ROUNDS = 3
VALID_DAYS = 14
SITE = "https://alnarjisai.com"
SUPPORT_EMAIL = "AlNarjisai@gmail.com"
CONTACT_PAGE = "https://alnarjisai.com/ar/contact"  # WhatsApp lives on the contact page (site policy)
_HYPE = re.compile(r"الأفضل في العالم|رقم\s*(?:1|١|واحد)\s*في|لا منافس|best in the world|number one|#1\b|"
                   r"guaranteed|مضمون(?:ة)?\s*100", re.I)
_LEGACY = re.compile(r"karma\s*ai", re.I)
_AR = re.compile(r"[\u0600-\u06FF]")
BLOCKING = {"invented_price", "offer_not_catalog", "unbuilt_feature", "store_write_claim", "legacy_domain",
            "roi_unlabelled", "placeholder_or_empty", "unsupported_claim", "missing_client", "no_demo",
            "observation_without_evidence", "no_observations", "wrong_language",
            "discount_or_free_offer", "invented_testimonial_or_count", "unsolicited_whatsapp", "off_palette"}


def _sar(halalas: int) -> float:
    return round(halalas / 100, 2)


def _fmt(n: float) -> str:
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:,.2f}"


# ------------------------------------------------------------------ offer + ROI
def plan_for_volume(plan: str, monthly_inquiries: Optional[int]) -> str:
    """Never quote a plan whose conversation allowance is below the stated volume."""
    from src.services import catalog

    if not monthly_inquiries:
        return plan
    order = catalog.PACKAGE_ORDER
    start = order.index(plan) if plan in order else 0
    for key in order[start:]:
        if catalog.PACKAGES[key]["limits"]["conversations"] >= monthly_inquiries:
            return key
    return order[-1]


def build_offer(plan: str, addons: int = 0, *, discount_percent: float = 0.0) -> dict:
    from src.services import catalog, payments

    key = catalog.purchasable_plan_key(plan)
    pkg = catalog.PACKAGES[key]
    monthly = catalog.plan_amount(key, "monthly", addons)
    setup = catalog.setup_fee(key, "monthly")
    vat_on = payments.vat_enabled()
    first = monthly + setup
    return {
        "plan_key": key, "plan_name": pkg["name"], "plan_name_en": pkg["name_en"], "addons": addons,
        "monthly_halalas": monthly, "setup_halalas": setup, "first_month_halalas": first,
        "monthly_sar": _sar(payments.total_with_vat(monthly) if vat_on else monthly),
        "setup_sar": _sar(payments.total_with_vat(setup) if vat_on else setup),
        "first_month_sar": _sar(payments.total_with_vat(first) if vat_on else first),
        "vat_included": vat_on, "vat_percent": payments.vat_percent() if vat_on else 0,
        "conversations": pkg["limits"]["conversations"], "scope": list(pkg.get("scope") or [])[:6],
        "scope_en": list(pkg.get("scope_en") or [])[:6], "coming": list(pkg.get("coming") or []),
        "discount_percent": float(discount_percent or 0), "custom_price": False,
        "checkout_url": f"{SITE}/portal?pkg={key}&checkout=1",
    }


def compute_roi(inputs: dict, offer: dict, currency: Optional[str]) -> Optional[dict]:
    """Estimate from the given inputs only. Missing input -> no ROI block at all."""
    try:
        inquiries = float(inputs.get("monthly_inquiries") or 0)
        minutes = float(inputs.get("minutes_per_inquiry") or 0)
        share = float(inputs.get("automatable_percent") or 0)
        hourly = float(inputs.get("hourly_cost") or 0)
    except (TypeError, ValueError):
        return None
    if min(inquiries, minutes, share, hourly) <= 0 or share > 100:
        return None
    cur = (inputs.get("currency") or currency or "SAR").upper()[:3]
    hours = inquiries * minutes / 60 * share / 100
    value = hours * hourly
    roi = {
        "label": "تقدير محسوب من مدخلاتكم، وليس وعداً بنتيجة",
        "label_en": "An estimate computed from your inputs, not a promised result",
        "inputs": {"monthly_inquiries": int(inquiries), "minutes_per_inquiry": minutes,
                   "automatable_percent": share, "hourly_cost": hourly, "currency": cur},
        "hours_saved": round(hours, 1), "value_saved": round(value, 2), "currency": cur,
        "formula": "الاستفسارات × الدقائق ÷ 60 × نسبة الأسئلة المتكررة × تكلفة الساعة",
        "net_vs_plan": None,
    }
    if cur == "SAR":
        roi["net_vs_plan"] = round(value - offer["monthly_sar"], 2)
    return roi


# ------------------------------------------------------------------ designer
def _steps(lang: str, has_demo: bool) -> list[str]:
    if lang == "en":
        steps = ["We load your public pages and FAQs into the agent's knowledge base.",
                 "You review the answers in a test window before any customer sees them.",
                 "We connect the agent to your channel, and every reply stays grounded in your content.",
                 "Each week you get a short report of questions answered and questions it passed to your team."]
        if has_demo:
            steps.insert(0, "Try the live demo built from your own website (link below).")
        return steps
    steps = ["نحمّل صفحاتكم العامة وأسئلتكم الشائعة في قاعدة معرفة الوكيل.",
             "تراجعون الإجابات في نافذة تجربة قبل أن يراها أي عميل.",
             "نربط الوكيل بقناتكم، وكل رد يبقى مستنداً إلى محتواكم.",
             "يصلكم تقرير أسبوعي مختصر بالأسئلة التي أجابها والتي حوّلها لفريقكم."]
    if has_demo:
        steps.insert(0, "جرّبوا النسخة التجريبية المبنية من موقعكم أنتم (الرابط أدناه).")
    return steps


def draft(profile: dict, *, demo_url: Optional[str], roi_inputs: Optional[dict] = None,
          discount_percent: float = 0.0, lang: Optional[str] = None, sample: bool = False) -> dict:
    lang = lang or ("en" if profile.get("language") == "en" else "ar")
    plan = plan_for_volume(profile.get("plan") or "bidaya", (roi_inputs or {}).get("monthly_inquiries")
                           and int(float((roi_inputs or {}).get("monthly_inquiries"))))
    offer = build_offer(plan, int(profile.get("addons") or 0), discount_percent=discount_percent)
    name = (profile.get("company_name") or "").strip()
    obs = list(profile.get("observations") or [])[:4]
    if lang == "en":
        headline = f"A reply agent built from {name}'s own content"
        summary = (f"We read {profile.get('pages_read', 0)} public pages of {name}. "
                   "Here are the pages we reviewed and the plan we recommend.")
    else:
        headline = f"وكيل ردود ذكي مبني من محتوى {name} نفسه"
        summary = (f"قرأنا {profile.get('pages_read', 0)} صفحة عامة من موقع {name}. "
                   "جمعنا الملاحظات من صفحاتكم وأرفقنا الباقة المقترحة.")
    now = datetime.now(UTC)
    return {
        "token": secrets.token_urlsafe(12), "lang": lang, "sample": sample,
        "client": {"name": name, "url": profile.get("url"), "country": profile.get("country"),
                   "currency": profile.get("currency")},
        "headline": headline, "summary": summary, "summary_source": "template",
        "business": profile.get("summary") or "", "services": list(profile.get("services") or [])[:6],
        "observations": obs, "steps": _steps(lang, bool(demo_url)),
        "team": [a.get("title") for a in profile.get("agents") or []][:6],
        "offer": offer, "roi": compute_roi(roi_inputs or {}, offer, profile.get("currency")),
        "demo_url": demo_url,
        "cta": {"voice": f"{SITE}/{'en' if lang == 'en' else 'ar'}/voice", "email": SUPPORT_EMAIL,
                "contact": f"{SITE}/{lang}/contact", "checkout": offer["checkout_url"]},
        "created_at": now.isoformat(), "valid_until": (now + timedelta(days=VALID_DAYS)).date().isoformat(),
    }


def text_of(p: dict) -> str:
    parts = [p.get("headline", ""), p.get("summary", ""), p.get("business", "")]
    parts += [o.get("title", "") + " " + o.get("text", "") for o in p.get("observations", [])]
    parts += p.get("steps", []) + p.get("services", [])
    return "\n".join(str(x) for x in parts if x)


# ------------------------------------------------------------------ critic
def critique(p: dict) -> dict:
    from src.services import catalog, draft_qa

    issues: list[dict] = []
    score = 100
    body = text_of(p)
    qa = draft_qa.score_draft(body, [p.get("business", "")] + p.get("services", []))
    if qa["issues"]:
        score -= 100 - qa["score"]
        issues += qa["issues"]
    if not (p.get("client") or {}).get("name"):
        score -= 20
        issues.append({"code": "missing_client"})
    if not p.get("observations"):
        issues.append({"code": "no_observations"})
    if len(p.get("observations") or []) < 2:
        score -= 8
        issues.append({"code": "few_observations"})
    if any(not o.get("evidence") for o in p.get("observations") or []):
        score -= 10
        issues.append({"code": "observation_without_evidence"})
    if len(p.get("steps") or []) < 3:
        score -= 10
        issues.append({"code": "few_steps"})
    offer = p.get("offer") or {}
    expected = build_offer(offer.get("plan_key", ""), int(offer.get("addons") or 0)) if offer.get("plan_key") in catalog.PACKAGES else None
    if expected is None or any(offer.get(k) != expected[k] for k in ("monthly_halalas", "setup_halalas", "first_month_halalas")):
        score -= 40
        issues.append({"code": "offer_not_catalog"})
    roi = p.get("roi")
    if roi and not roi.get("label"):
        score -= 30
        issues.append({"code": "roi_unlabelled"})
    if _LEGACY.search(body + str(p.get("cta"))):
        score -= 30
        issues.append({"code": "legacy_domain"})
    if _HYPE.search(body):
        score -= 10
        issues.append({"code": "hype"})
    if len(p.get("headline") or "") > 90:
        score -= 5
        issues.append({"code": "headline_long"})
    if len(p.get("summary") or "") > 600:
        score -= 5
        issues.append({"code": "summary_long"})
    summary = p.get("summary") or ""
    if ((p.get("lang") == "ar" and not _AR.search(summary))
            or (p.get("lang") == "en" and not re.search(r"[A-Za-z]{2,}", summary))):
        score -= 10
        issues.append({"code": "wrong_language"})
    if not (p.get("cta") or {}).get("email") or not (p.get("cta") or {}).get("voice"):
        score -= 10
        issues.append({"code": "missing_cta"})
    if not p.get("demo_url"):
        score -= 3
        issues.append({"code": "no_demo"})
    from src.services.narjis_os import critic

    try:
        page = render_html(p)
    except Exception:  # noqa: BLE001 - the text rules still run
        page = ""
    for code in critic.review("proposal", body, html=page):
        if code == "legacy_domain" and any(i["code"] == "legacy_domain" for i in issues):
            continue
        if code == "discount_or_free_offer" and float(offer.get("discount_percent") or 0) > 0:
            continue  # an explicit discount already waits for the owner at the money gate
        score -= 30
        issues.append({"code": code})
    score = max(0, score)
    blocking = [i["code"] for i in issues if i["code"] in BLOCKING]
    return {"score": score, "issues": issues, "blocking": blocking,
            "passed": score >= PASS_SCORE and not blocking}


def _fix(p: dict, issues: list[dict], profile: dict) -> dict:
    codes = {i["code"] for i in issues}
    fresh = draft(profile, demo_url=p.get("demo_url"), roi_inputs=(p.get("roi") or {}).get("inputs"),
                  discount_percent=(p.get("offer") or {}).get("discount_percent", 0), lang=p.get("lang"),
                  sample=p.get("sample", False))
    if codes & {"invented_price", "unsupported_claim", "unbuilt_feature", "store_write_claim", "hype",
                "placeholder_or_empty", "summary_long", "wrong_language", "legacy_domain"}:
        p["summary"], p["summary_source"] = fresh["summary"], "template"
        p["headline"] = fresh["headline"]
        p["business"] = re.sub(_LEGACY, "", re.sub(_HYPE, "", p.get("business") or ""))
        p["business"] = "" if codes & {"invented_price", "unsupported_claim"} else p["business"]
    if "headline_long" in codes:
        p["headline"] = fresh["headline"][:90]
    if "offer_not_catalog" in codes:
        p["offer"] = fresh["offer"]
        p["roi"] = fresh["roi"]
    if "roi_unlabelled" in codes and p.get("roi"):
        p["roi"]["label"] = fresh["roi"]["label"] if fresh.get("roi") else "تقدير محسوب من مدخلاتكم"
    if "few_steps" in codes:
        p["steps"] = fresh["steps"]
    if "missing_cta" in codes:
        p["cta"] = fresh["cta"]
    if "observation_without_evidence" in codes:
        p["observations"] = [o for o in p["observations"] if o.get("evidence")]
    return p


async def _model_polish(p: dict, provider: Any, feedback: list[str]) -> Optional[str]:
    ar = p.get("lang") != "en"
    system = ("أنت مصمم عروض في النرجس للذكاء الاصطناعي. أعد كتابة ملخص العرض في جملتين أو ثلاث، "
              "مقنعة ومهنية ومحددة لهذا العميل، بلا أي سعر أو رقم أو وعد بنتيجة غير موجود في المعطيات. "
              "أعد JSON فقط: {\"summary\": \"...\"}") if ar else (
              "You are Al Narjis AI's proposal designer. Rewrite the proposal summary in 2-3 specific, professional "
              "sentences for this client. No price, number or promised result that is not in the facts. "
              "Return JSON only: {\"summary\": \"...\"}")
    facts = {"client": p["client"]["name"], "business": p.get("business"), "observations":
             [o["title"] for o in p.get("observations", [])], "plan": p["offer"]["plan_name" if ar else "plan_name_en"],
             "demo": bool(p.get("demo_url")), "critic_feedback": feedback}
    text, _meta = await llm.ask(provider, system, str(facts), max_tokens=350)
    data = llm.parse_json(text)
    cand = str((data or {}).get("summary") or "").strip()
    return cand[:600] or None


async def model_critique(p: dict, provider: Any) -> list[str]:
    """Optional model critic: specific weaknesses, never a score override."""
    if not llm.ready(provider):
        return []
    system = ("أنت ناقد جودة صارم في النرجس. هاجم هذا العرض واذكر حتى 3 ثغرات محددة في الإقناع أو الدقة أو الوضوح. "
              "أعد JSON فقط: {\"feedback\": [\"...\"]}")
    text, _meta = await llm.ask(provider, system, text_of(p)[:4000], max_tokens=300)
    data = llm.parse_json(text) or {}
    fb = data.get("feedback")
    return [str(x)[:200] for x in fb[:3]] if isinstance(fb, list) else []


async def reflect(profile: dict, *, demo_url: Optional[str], roi_inputs: Optional[dict] = None,
                  discount_percent: float = 0.0, provider: Any = None, on_round=None) -> dict:
    """Write -> attack -> rewrite, at most MAX_ROUNDS. Returns the final proposal with ``quality``."""
    p = draft(profile, demo_url=demo_url, roi_inputs=roi_inputs, discount_percent=discount_percent)
    rounds = []
    feedback: list[str] = []
    for n in range(1, MAX_ROUNDS + 1):
        if llm.ready(provider) and (n == 1 or feedback):
            polished = await _model_polish(p, provider, feedback)
            if polished:
                p["summary"], p["summary_source"] = polished, "model"
        verdict = critique(p)
        feedback = await model_critique(p, provider) if verdict["passed"] and n == 1 else []
        rounds.append({"round": n, "score": verdict["score"], "issues": [i["code"] for i in verdict["issues"]],
                       "passed": verdict["passed"], "model_feedback": feedback})
        if on_round is not None:
            await on_round(rounds[-1])
        if verdict["passed"] and not feedback:
            break
        if not verdict["passed"]:
            p = _fix(p, verdict["issues"], profile)
            feedback = [i["code"] for i in verdict["issues"]]
    final = critique(p)
    p["quality"] = {"score": final["score"], "passed": final["passed"], "rounds": rounds,
                    "issues": [i["code"] for i in final["issues"]], "threshold": PASS_SCORE}
    return p


# ------------------------------------------------------------------ rendering
_STATIC = Path(__file__).resolve().parents[2] / "web" / "static"
_FONTS = Path(__file__).resolve().parents[1] / "docgen" / "fonts"


_INTERNAL_KEYS = ("summary_source", "quality", "meta", "qa", "critic", "rounds")
_ROI_INPUTS = ("monthly_inquiries", "minutes_per_inquiry", "automatable_percent", "hourly_cost")


def public_view(p: dict) -> dict:
    """Customer serialization: internal fields never leave the building."""
    out = {k: v for k, v in (p or {}).items() if k not in _INTERNAL_KEYS}
    if isinstance(out.get("roi"), dict):
        roi = out["roi"]
        out["roi"] = {k: v for k, v in roi.items() if k not in ("meta", "inputs")}
        inputs = roi.get("inputs")
        if isinstance(inputs, dict):
            public = {k: v for k, v in inputs.items() if k in _ROI_INPUTS
                      and (type(v) is int or (type(v) is float and math.isfinite(v)))}
            if public:
                out["roi"]["inputs"] = public
    return out


def render_html(p: dict, *, pdf: bool = False) -> str:
    from src.main import templates

    tpl = templates.env.get_template("narjis_proposal.html")
    view = public_view(p)
    # The estimate template needs every input. Omit incomplete legacy estimates.
    roi = view.get("roi")
    if not isinstance(roi, dict) or len(roi.get("inputs", {})) != len(_ROI_INPUTS):
        view.pop("roi", None)
    return tpl.render(p=view, pdf=pdf, fmt=_fmt, mark_url=(_STATIC / "brand/approved-2026-11-27/mark.svg").as_uri()
                      if pdf else "/static/brand/approved-2026-11-27/mark.svg?v=20261204",
                      font_dir=_FONTS.as_uri() if pdf else "", site=SITE)


def render_pdf(p: dict) -> bytes:
    from weasyprint import HTML

    return HTML(string=render_html(p, pdf=True), base_url=str(_STATIC)).write_pdf()


def sample() -> dict:
    """The public sample: a clearly labelled fictional client and example inputs."""
    profile = {
        "company_name": "متجر المثال (نموذج)", "url": SITE, "language": "ar", "country": "السعودية",
        "currency": "SAR", "pages_read": 6, "plan": "bidaya", "addons": 0,
        "summary": "نشاط افتراضي يبيع منتجات عناية عبر متجر إلكتروني، استُخدم هنا لعرض شكل العرض فقط.",
        "services": ["منتجات العناية بالبشرة", "الشحن داخل المملكة", "سياسة الاستبدال والاسترجاع"],
        "observations": [
            {"key": "manual_whatsapp", "title": "واتساب موجود بلا رد آلي ظاهر",
             "text": "يوجد رابط واتساب، ولم نجد رداً آلياً ظاهراً. الأسئلة المتكررة يمكن أن يجيبها وكيل من محتواكم فوراً.",
             "evidence": "مثال توضيحي"},
            {"key": "store_questions", "title": "متجر إلكتروني بأسئلة متكررة",
             "text": "أسئلة المنتجات والشحن والاستبدال تتكرر في المتاجر، وتصلح لرد آلي مبني على صفحات متجركم.",
             "evidence": "مثال توضيحي"},
            {"key": "no_faq", "title": "لا توجد أسئلة شائعة واضحة",
             "text": "لم نجد صفحة أسئلة شائعة، فكل سؤال متكرر يصل لفريقكم يدوياً. الوكيل يبني الإجابات من صفحاتكم الحالية.",
             "evidence": "مثال توضيحي"},
        ],
        "agents": [{"slug": "customer_service", "title": "موظف خدمة العملاء"},
                   {"slug": "store_manager", "title": "مدير المتجر الإلكتروني"}],
    }
    p = draft(profile, demo_url="/demo/bot/alnarjis", roi_inputs={"monthly_inquiries": 600, "minutes_per_inquiry": 4,
                                                           "automatable_percent": 60, "hourly_cost": 40,
                                                           "currency": "SAR"}, sample=True)
    p["token"] = "sample"
    verdict = critique(p)
    p["quality"] = {"score": verdict["score"], "passed": verdict["passed"], "rounds": [],
                    "issues": [i["code"] for i in verdict["issues"]], "threshold": PASS_SCORE}
    return p

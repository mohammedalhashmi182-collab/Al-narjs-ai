"""Client analyst: an evidence-based profile from the client's own pages.

Every observation carries the evidence it came from (which signal, how many
pages were read). Nothing is guessed about revenue, traffic or staff: those
numbers only enter a proposal when the owner or the client provides them.
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlsplit

from src.services.narjis_os import llm
from src.services.narjis_os.crawler import Page

_AR = re.compile(r"[\u0600-\u06FF]")
_LATIN = re.compile(r"[A-Za-z]")
TLD_COUNTRY = {
    "sa": ("السعودية", "SAR"), "ae": ("الإمارات", "AED"), "kw": ("الكويت", "KWD"), "qa": ("قطر", "QAR"),
    "bh": ("البحرين", "BHD"), "om": ("عُمان", "OMR"), "eg": ("مصر", "EGP"), "jo": ("الأردن", "JOD"),
    "ma": ("المغرب", "MAD"), "uk": ("المملكة المتحدة", "GBP"), "de": ("ألمانيا", "EUR"), "fr": ("فرنسا", "EUR"),
    "us": ("الولايات المتحدة", "USD"), "ca": ("كندا", "CAD"), "au": ("أستراليا", "AUD"), "in": ("الهند", "INR"),
    "tr": ("تركيا", "TRY"), "pk": ("باكستان", "PKR"),
}
CITY_COUNTRY = {
    "الرياض": "السعودية", "جدة": "السعودية", "الدمام": "السعودية", "مكة": "السعودية", "riyadh": "السعودية",
    "jeddah": "السعودية", "دبي": "الإمارات", "dubai": "الإمارات", "abu dhabi": "الإمارات", "أبوظبي": "الإمارات",
    "الكويت": "الكويت", "doha": "قطر", "الدوحة": "قطر", "cairo": "مصر", "القاهرة": "مصر", "london": "المملكة المتحدة",
}
_FAQ = re.compile(r"faq|الأسئلة الشائعة|اسئلة شائعة|أسئلة شائعة|frequently asked", re.I)


def _name(pages: list[Page], fallback: str) -> str:
    from src.services.client_brand import _clean_name

    for p in pages[:1]:
        if p.title:
            name = _clean_name(p.title)
            if name:
                return name[:80]
    return fallback[:80]


def language(text: str) -> str:
    ar, la = len(_AR.findall(text)), len(_LATIN.findall(text))
    return "ar" if ar >= la * 0.6 else "en"


def country(url: str, text: str) -> tuple[str, Optional[str]]:
    host = (urlsplit(url).hostname or "").lower()
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    if tld in TLD_COUNTRY:
        return TLD_COUNTRY[tld]
    low = text.lower()
    for city, ctry in CITY_COUNTRY.items():
        if city in low:
            cur = next((c for k, (n, c) in TLD_COUNTRY.items() if n == ctry), None)
            return ctry, cur
    return "غير محدد", None


def _merge_signals(pages: list[Page]) -> dict:
    merged: dict[str, bool] = {}
    for p in pages:
        for k, v in p.signals.items():
            merged[k] = merged.get(k, False) or bool(v)
    merged["faq"] = any(_FAQ.search(p.url + " " + " ".join(p.headings)) for p in pages)
    return merged


def observations(sig: dict, pages_read: int) -> list[dict]:
    """Observations worded as what we saw, each with its evidence."""
    seen = f"من {pages_read} صفحة فحصناها في موقعكم"
    out: list[dict] = []
    if not sig.get("chat_widget") and not sig.get("whatsapp"):
        out.append({"key": "no_instant_reply", "title": "لا توجد قناة رد فوري ظاهرة",
                    "text": "لم نجد محادثة مباشرة أو رابط واتساب، فالزائر الذي يسأل خارج الدوام ينتظر أو يغادر.",
                    "evidence": seen})
    elif sig.get("whatsapp") and not sig.get("chat_widget"):
        out.append({"key": "manual_whatsapp", "title": "واتساب موجود بلا رد آلي ظاهر",
                    "text": "يوجد رابط واتساب، ولم نجد رداً آلياً ظاهراً. الأسئلة المتكررة يمكن أن يجيبها وكيل من محتواكم فوراً.",
                    "evidence": seen})
    if sig.get("store"):
        out.append({"key": "store_questions", "title": "متجر إلكتروني بأسئلة متكررة",
                    "text": "أسئلة المنتجات والشحن والاستبدال تتكرر في المتاجر، وتصلح لرد آلي مبني على صفحات متجركم.",
                    "evidence": "وجدنا علامات متجر (زر شراء أو منصة متاجر) " + seen})
    if sig.get("booking"):
        out.append({"key": "booking", "title": "حجوزات ومواعيد",
                    "text": "الوكيل يجيب أسئلة ما قبل الحجز ويجمع بيانات الطلب ثم يحوّله لفريقكم للتأكيد.",
                    "evidence": "وجدنا عبارات حجز أو مواعيد " + seen})
    if sig.get("faq"):
        out.append({"key": "faq_ready", "title": "أسئلتكم الشائعة جاهزة كقاعدة معرفة",
                    "text": "لديكم أسئلة شائعة مكتوبة، وهي مادة جاهزة يبدأ منها الوكيل بلا كتابة من الصفر.",
                    "evidence": "وجدنا صفحة أو قسم أسئلة شائعة " + seen})
    else:
        out.append({"key": "no_faq", "title": "لا توجد أسئلة شائعة واضحة",
                    "text": "لم نجد صفحة أسئلة شائعة، فكل سؤال متكرر يصل لفريقكم يدوياً. الوكيل يبني الإجابات من صفحاتكم الحالية.",
                    "evidence": seen})
    return out


def services(pages: list[Page], limit: int = 8) -> list[str]:
    out: list[str] = []
    for p in pages:
        for h in p.headings + p.items:
            h = h.strip(" -•·|")
            if 4 <= len(h) <= 70 and h not in out and not re.search(r"cookie|copyright|©|login|تسجيل الدخول", h, re.I):
                out.append(h)
            if len(out) >= limit:
                return out
    return out


def summary(pages: list[Page]) -> str:
    for p in pages:
        if p.meta_description:
            return p.meta_description[:300]
    for p in pages:
        for line in p.text.splitlines():
            if len(line) > 60:
                return line[:300]
    return ""


async def analyze(pages: list[Page], *, url: str, hint_name: str = "", need: str = "", provider: Any = None) -> dict:
    """Profile shared with the rest of the team (shared state ``profile``)."""
    from src.services import catalog, ceo_advisor

    text = "\n".join(p.text for p in pages)
    sig = _merge_signals(pages)
    obs = observations(sig, len(pages))
    lang = language(text) if text else "ar"
    ctry, currency = country(url, text)
    # Agents come from the stated need plus what we observed, never from the whole site text.
    need_text = " ".join(filter(None, [need, "خدمة العملاء ردود واتساب استفسار",
                                         "متجر منتج" if sig.get("store") else "",
                                         "مبيعات عرض سعر" if sig.get("booking") else ""]))
    diag = ceo_advisor.diagnose_rules(need_text)
    agents = [a for a in diag.agents if a in catalog.EMPLOYEES][:6] or ["customer_service"]
    plan, addons = ceo_advisor.recommend_offer(len(agents), agents=agents)
    profile = {
        "company_name": hint_name.strip()[:80] or _name(pages, urlsplit(url).hostname or "العميل"),
        "url": url, "language": lang, "country": ctry, "currency": currency,
        "pages_read": len(pages), "page_urls": [p.url for p in pages][:12],
        "signals": sig, "observations": obs, "services": services(pages),
        "summary": summary(pages), "summary_source": "site",
        "need": need.strip()[:600], "needs": [n.label_ar for n in diag.needs][:5],
        "agents": [{"slug": a, "title": (catalog.EMPLOYEES[a].get("title_ar") or catalog.EMPLOYEES[a].get("name") or a)}
                   for a in agents],
        "plan": plan, "addons": addons,
    }
    if text and llm.ready(provider):
        refined, meta = await llm.ask(
            provider,
            "أنت محلل أعمال في النرجس. لخّص نشاط العميل في جملتين بالعربية من النص المعطى فقط. "
            "لا تضف أرقاماً أو ادعاءات غير موجودة في النص. أعد JSON: {\"summary\": \"...\"}",
            text[:6000], max_tokens=300)
        data = llm.parse_json(refined)
        cand = str((data or {}).get("summary") or "").strip()
        if cand and _grounded(cand, text):
            profile["summary"], profile["summary_source"] = cand[:400], "model"
        profile["model_meta"] = meta
    return profile


def _grounded(candidate: str, source: str) -> bool:
    """A model summary may not introduce numbers that are not in the source."""
    nums = set(re.findall(r"\d[\d,.]*", candidate))
    return all(n in source for n in nums) and len(candidate) <= 500

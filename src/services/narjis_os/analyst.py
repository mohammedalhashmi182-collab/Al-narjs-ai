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


def observations(pages: list[Page], lang: str) -> list[dict]:
    """Tie each observation to the page where its signal was observed."""
    signals = _merge_signals(pages)
    out = []

    def add(key, source, arabic, english):
        title, text = english if lang == "en" else arabic
        out.append({"key": key, "title": title, "text": text, "evidence": source.url})

    def first(signal):
        return next(p for p in pages if p.signals.get(signal))

    if not signals.get("chat_widget"):
        if signals.get("whatsapp"):
            add("manual_whatsapp", first("whatsapp"),
                ("رابط واتساب ظاهر", "يمكن تجربة إجابة سؤال متكرر من صفحة منشورة قبل تحويله للفريق."),
                ("WhatsApp is listed", "Test an answer to a common question from a published page before handing it to your team."))
        else:
            add("no_instant_reply", pages[0],
                ("قنوات الرد في الصفحات المفحوصة", "لم نرَ رابط واتساب أو نافذة محادثة ضمن الصفحات التي قرأناها."),
                ("Contact options on the pages reviewed", "We found no chat widget or WhatsApp link on the pages we read."))
    if signals.get("store"):
        add("store_questions", first("store"),
            ("المتجر الإلكتروني", "نقترح تجربة سؤال عن منتج ومراجعة الإجابة مقابل صفحته."),
            ("Online store", "Try a product question and check the answer against the product page."))
    if signals.get("booking"):
        add("booking", first("booking"),
            ("الحجوزات", "يمكن للوكيل شرح خطوات الحجز المنشورة وتحويل طلب التأكيد لفريقكم."),
            ("Bookings", "The assistant can explain the published booking steps and hand confirmation to your team."))
    if signals.get("faq"):
        source = next(p for p in pages if _FAQ.search(p.url + " " + " ".join(p.headings)))
        add("faq_ready", source,
            ("أسئلة شائعة منشورة", "نستخدم هذه الصفحة لاختبار دقة الإجابات ومراجعتها معكم."),
            ("Published FAQs", "These questions give us an initial set of answers to test with your team."))
    else:
        add("no_faq", pages[0],
            ("تغطية الأسئلة الشائعة", "لم يظهر قسم للأسئلة الشائعة ضمن الصفحات التي فحصناها. نبدأ من محتوى موقعكم."),
            ("FAQ coverage", "We found no FAQ section on the pages reviewed. The first answers can use your existing site content."))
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
    from src.services import catalog, ceo_advisor, client_fit

    text = "\n".join(p.text for p in pages)
    sig = _merge_signals(pages)
    lang = language(text) if text else "ar"
    obs = observations(pages, lang)
    ctry, currency = country(url, text)
    # Prefer the stated need and business identity, using public text as a fallback.
    need_text = " ".join(filter(None, [
        need, "متجر منتج" if sig.get("store") else "", "مبيعات عرض سعر" if sig.get("booking") else "",
    ]))
    diag = ceo_advisor.diagnose_rules(need_text)
    sector = client_fit.sector("", need, hint_name, *(p.title for p in pages[:2]), text)
    fit = client_fit.FITS[sector]
    agents = list(dict.fromkeys([*fit.roles, *(a for a in diag.agents if a in catalog.EMPLOYEES)]))[:6]
    plan, addons = ceo_advisor.recommend_offer(len(agents), agents=agents)
    profile = {
        "sector": sector,
        "company_name": hint_name.strip()[:80] or _name(pages, urlsplit(url).hostname or "العميل"),
        "url": url, "language": lang, "country": ctry, "currency": currency,
        "pages_read": len(pages), "page_urls": [p.url for p in pages][:12],
        "signals": sig, "observations": obs, "services": services(pages),
        "summary": summary(pages), "summary_source": "site",
        "need": need.strip()[:600], "needs": [n.label_ar for n in diag.needs][:5],
        "agents": [{"slug": a, "title": (catalog.EMPLOYEES[a].get("title_" + lang) or catalog.EMPLOYEES[a].get("name") or a)}
                   for a in agents],
        "plan": plan, "addons": addons,
    }
    if text and llm.ready(provider):
        refined, meta = await llm.ask(
            provider,
            f"Summarise the business in two sentences in {lang}, using only the supplied public text. "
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

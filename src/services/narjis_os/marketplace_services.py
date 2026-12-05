"""Extra income lines the team bids on ONLY on Freelancer and other free marketplaces.

Owner decision (5 Dec 2026, 19:38 Riyadh): store building, Arabic content/translation and AI ads/videos
with a Saudi voice are offered on marketplaces only. They are NOT services of alnarjisai.com: they
never appear on the site, its catalog, checkout or posts.

Prices are a money matter. Each line reads its starting price from a Render env var
(``NARJIS_PRICE_STORE_SAR`` / ``NARJIS_PRICE_CONTENT_SAR`` / ``NARJIS_PRICE_ADS_SAR``). Until the owner sets
it, matching projects wait with ``needs_price`` and one money request asks him for it; nothing is invented.
"""
from __future__ import annotations

import os
import re
from typing import Optional

LINES: dict[str, dict] = {
    "store": {
        "name_ar": "بناء المتاجر (Shopify / سلة / زد)", "name_en": "Online store build (Shopify / Salla / Zid)",
        "env": "NARJIS_PRICE_STORE_SAR", "period": 10, "agent": "store_builder",
        "queries": ("shopify store", "salla store", "zid store", "shopify arabic", "ecommerce store setup", "متجر سلة", "متجر زد"),
        "match": re.compile(r"\b(shopify|salla|zid)\b|سلة|زد|متجر\s+(إلكتروني|الكتروني)|\b(online|e-?commerce)\s+store\b", re.I),
        "relax": {"build_site"},
        "samples": ("https://wahaj-store.onrender.com",),
        "deliver_en": ["Store set up on your platform with theme, pages and navigation",
                       "Products, categories, shipping and payment settings entered (you keep all accounts)",
                       "Arabic and English store copy", "A recorded walkthrough so your team can run it"],
        "deliver_ar": ["تجهيز المتجر على منصتكم بالقالب والصفحات والقوائم", "إدخال المنتجات والتصنيفات وإعدادات الشحن والدفع (الحسابات باسمكم)",
                       "نصوص المتجر بالعربي والإنجليزي", "شرح مسجّل لفريقكم لتشغيل المتجر"],
    },
    "content": {
        "name_ar": "كتابة المحتوى العربي والترجمة", "name_en": "Arabic content writing and translation",
        "env": "NARJIS_PRICE_CONTENT_SAR", "period": 5, "agent": "content_writer",
        "queries": ("arabic content writer", "arabic translation", "english to arabic", "arabic copywriting",
                    "arabic product descriptions", "كتابة محتوى", "ترجمة عربي"),
        "match": re.compile(r"\barabic\b.{0,40}\b(content|copy|copywrit\w*|writer|writing|translat\w*|descriptions?|posts?|captions?)\b|"
                            r"\btranslat\w*\b.{0,30}\barabic\b|كتابة\s+محتوى|ترجمة|وصف\s+(المنتجات|منتجات)", re.I),
        "relax": set(),
        "samples": (),
        "deliver_en": ["Native Saudi/Gulf Arabic copy written for your audience, not machine output",
                       "Social posts, product descriptions or web pages as listed in your brief",
                       "One revision round included", "Delivered in Google Docs or your CMS"],
        "deliver_ar": ["نصوص عربية بلهجة وجمهور مناسبين، مراجعة بشرية لا ترجمة آلية", "منشورات أو أوصاف منتجات أو صفحات موقع حسب طلبكم",
                       "جولة تعديل واحدة", "التسليم في مستند Google أو في نظامكم"],
    },
    "ads": {
        "name_ar": "إعلانات وفيديوهات بالذكاء الاصطناعي بصوت سعودي", "name_en": "AI ads and videos with a Saudi voice",
        "env": "NARJIS_PRICE_ADS_SAR", "period": 7, "agent": "ad_producer",
        "queries": ("arabic voice over", "saudi voice over", "arabic video ad", "ai video ad arabic", "restaurant video ad",
                    "إعلان فيديو", "تعليق صوتي سعودي"),
        "match": re.compile(r"\b(saudi|arabic|khaleeji|gulf)\b.{0,40}\b(voice\s*-?\s*over|voiceover|video|ads?|commercial|reels?)\b|"
                            r"\b(voice\s*-?\s*over|video\s+ads?|commercial|reels?)\b.{0,40}\b(saudi|arabic|khaleeji)\b|"
                            r"تعليق\s+صوتي|إعلان\s+(فيديو|مصور)|فيديو\s+إعلاني", re.I),
        "relax": {"voice_calls"},
        "samples": (),
        "deliver_en": ["Script in Saudi dialect for your store or restaurant", "AI-generated visuals and a Saudi-accent voiceover",
                       "Vertical (Reels/TikTok/Snap) and square versions", "One revision round included"],
        "deliver_ar": ["سكربت باللهجة السعودية لمتجركم أو مطعمكم", "مشاهد مولّدة بالذكاء الاصطناعي وتعليق صوتي سعودي",
                       "نسخة طولية (ريلز/تيك توك/سناب) ونسخة مربعة", "جولة تعديل واحدة"],
    },
}
_TELEPHONY = re.compile(r"\b(cold\s+call|dialer|telephony|ivr|call\s+center|sip)\b", re.I)


def queries() -> tuple[str, ...]:
    return tuple(q for line in LINES.values() for q in line["queries"])


def detect(text: str) -> Optional[str]:
    for key, line in LINES.items():
        if line["match"].search(text or ""):
            if key == "ads" and _TELEPHONY.search(text or ""):
                continue
            return key
    return None


def price_sar(key: str) -> Optional[int]:
    raw = os.environ.get(LINES[key]["env"], "").strip()
    try:
        value = int(float(raw))
    except ValueError:
        return None
    return value if value > 0 else None


def status() -> list[dict]:
    return [{"key": k, "name_ar": v["name_ar"], "price_set": price_sar(k) is not None, "env": v["env"], "agent": v["agent"]}
            for k, v in LINES.items()]


def compose(key: str, title: str, amount: int, code: str, lang: str) -> list[str]:
    line = LINES[key]
    if lang == "ar":
        out = ["السلام عليكم،", "", f"قرأت طلبكم «{title}». أنا محمد من النرجس للذكاء الاصطناعي في الرياض.", "",
               f"عرضي: {line['name_ar']} بمبلغ {amount:,} {code}، والتسليم خلال {line['period']} أيام.", "", "ما أسلّمه:"]
        out += [f"• {d}" for d in line["deliver_ar"]]
        out += ["", "أرسلوا التفاصيل والمواد المتوفرة، ونبدأ فور الاتفاق داخل المنصة."]
    else:
        out = ["Hello,", "", f"I read your project, “{title}”. I am Mohammed from Al Narjis AI in Riyadh.", "",
               f"My bid: {line['name_en']} for {amount:,} {code}, delivered in {line['period']} days.", "", "What I deliver:"]
        out += [f"• {d}" for d in line["deliver_en"]]
        if line["samples"]:
            out += ["", "A store we built is available as a sample on request through this chat."]
        out += ["", "Send the details and any material you have, and we start as soon as we agree here on the platform."]
    return out


def delivery_plan(key: str) -> dict:
    """What the delivery agent does once a bid is awarded (shown on /owner/os, run by the team)."""
    line = LINES[key]
    return {"agent": line["agent"], "service": line["name_ar"], "days": line["period"], "toolkit": TOOLKIT[key],
            "steps": ["استلام المتطلبات والمواد من العميل داخل المنصة", *line["deliver_ar"], "مراجعة الناقد قبل التسليم", "التسليم داخل المنصة وطلب التقييم"]}


# ------------------------------------------------------------------ delivery skills (free / open-source only)
# What each delivery agent uses to hit top quality. Every item is free to use; notes say where a free tier has limits.
TOOLKIT: dict[str, list[dict]] = {
    "store": [
        {"name": "Shopify CLI + Theme Check", "use": "تطوير وفحص قوالب Shopify محلياً (shopify theme dev / theme check)", "url": "https://shopify.dev/docs/api/shopify-cli", "free": "مجاني"},
        {"name": "Shopify Dawn", "use": "قالب مرجعي سريع كنقطة بداية (رخصة Shopify، مصدر متاح)", "url": "https://github.com/Shopify/dawn", "free": "مجاني"},
        {"name": "Salla CLI + Theme Raed (React)", "use": "قالب سلة الرسمي وتطويره محلياً بدون حساب", "url": "https://github.com/SallaApp/theme-raed-react", "free": "MIT"},
        {"name": "Zid Partners themes", "use": "قوالب زد عبر بوابة الشركاء", "url": "https://partner.zid.sa", "free": "حساب شريك مجاني"},
        {"name": "Lighthouse", "use": "فحص السرعة وإمكانية الوصول وSEO قبل التسليم", "url": "https://github.com/GoogleChrome/lighthouse", "free": "Apache-2.0"},
        {"name": "Playwright", "use": "اختبار مسار الشراء آلياً بلقطات شاشة", "url": "https://playwright.dev", "free": "Apache-2.0"},
    ],
    "content": [
        {"name": "فاحص النرجس للعربية (arabic_qa)", "use": "يكشف بقايا لاتينية، علامات ترقيم إنجليزية، تكرار، جمل طويلة وعلامات الترجمة الآلية", "url": "", "free": "داخل المنصة"},
        {"name": "LanguageTool (Arabic)", "use": "تدقيق نحوي وإملائي للعربية", "url": "https://github.com/languagetool-org/languagetool", "free": "LGPL، يشتغل محلياً"},
        {"name": "CAMeL Tools", "use": "تحليل صرفي وتمييز اللهجات (فصحى/خليجي)", "url": "https://github.com/CAMeL-Lab/camel_tools", "free": "MIT"},
        {"name": "Argos Translate", "use": "ترجمة عكسية محلية للتأكد من المعنى", "url": "https://github.com/argosopentech/argos-translate", "free": "MIT"},
        {"name": "markitdown", "use": "تحويل ملفات العميل (Word/PDF) إلى نص للعمل عليه", "url": "https://github.com/microsoft/markitdown", "free": "MIT"},
    ],
    "ads": [
        {"name": "فاحص السكربت (script_fit)", "use": "يتأكد أن السكربت يناسب مدة الإعلان (15/30/60 ثانية) وفيه خطاف ودعوة", "url": "", "free": "داخل المنصة"},
        {"name": "Gemini TTS (gemini-2.5-flash-preview-tts)", "use": "تعليق صوتي عربي؛ اللهجة السعودية بالتوجيه داخل النص",
         "url": "https://ai.google.dev/gemini-api/docs/speech-generation", "free": "طبقة مجانية: حوالي 15 طلب يومياً، والبيانات تُستخدم لتحسين Google"},
        {"name": "FFmpeg", "use": "تركيب الفيديو والصوت والترجمة النصية وتصدير ريلز/مربع", "url": "https://ffmpeg.org", "free": "LGPL"},
        {"name": "MoviePy", "use": "مونتاج آلي بالبايثون (نصوص متحركة، انتقالات)", "url": "https://github.com/Zulko/moviepy", "free": "MIT"},
        {"name": "خط IBM Plex Sans Arabic", "use": "خط عربي واضح للنصوص على الفيديو", "url": "https://github.com/IBM/plex", "free": "OFL"},
    ],
}

_LATIN = re.compile(r"[A-Za-z]{3,}")
_EN_PUNCT = re.compile(r"[\u0600-\u06FF]\s*[,?;]")
_MT_TELLS = re.compile(r"قم\s+ب|يتم\s+\S+\s+(?:من\s+قبل)|من\s+قبل\s+\S+|بشكل\s+فعال|في\s+هذا\s+الصدد", re.I)


def arabic_qa(text: str, *, allow_latin: tuple[str, ...] = ()) -> list[str]:
    """Deterministic Arabic copy checks the content writer passes before delivery."""
    t = text or ""
    issues: list[str] = []
    letters = re.findall(r"[A-Za-z\u0600-\u06FF]", t)
    if letters and sum(1 for ch in letters if "\u0600" <= ch <= "\u06FF") / len(letters) < 0.7:
        issues.append("not_mostly_arabic")
    if any(w not in allow_latin for w in _LATIN.findall(t)):
        issues.append("latin_leftovers")
    if _EN_PUNCT.search(t):
        issues.append("english_punctuation")
    words = re.findall(r"[\u0600-\u06FF]+", t)
    if any(a == b for a, b in zip(words, words[1:])):
        issues.append("repeated_word")
    if any(len(s.split()) > 35 for s in re.split(r"[.!؟\n]", t)):
        issues.append("sentence_too_long")
    if len(_MT_TELLS.findall(t)) >= 2:
        issues.append("machine_translation_tells")
    return issues


AR_WORDS_PER_SECOND = 2.2  # comfortable Arabic voiceover pace


def script_fit(script: str, seconds: int) -> dict:
    words = len(re.findall(r"\S+", script or ""))
    limit = int(seconds * AR_WORDS_PER_SECOND)
    issues = []
    if words > limit:
        issues.append("too_long_for_duration")
    lines = [l for l in (script or "").splitlines() if l.strip()]
    if not lines or len(lines[0].split()) > 12:
        issues.append("weak_hook")
    if not re.search(r"اطلب|زور|زر|احجز|تواصل|حمّل|حمل|جرّب|جرب|اطلبه|order|visit|book", script or "", re.I):
        issues.append("no_call_to_action")
    return {"words": words, "max_words": limit, "issues": issues, "ok": not issues}

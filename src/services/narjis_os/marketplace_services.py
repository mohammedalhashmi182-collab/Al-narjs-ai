"""Extra income lines the team bids on ONLY on Freelancer and other free marketplaces.

Owner decision (5 Dec 2026, 19:38 Riyadh): store building, Arabic content/translation and AI ads/videos
with a Saudi voice are offered on marketplaces only. They are NOT services of alnarjisai.com: they
never appear on the site, its catalog, checkout or posts.

Prices are a money matter. Each line reads its starting price from a Render env var
(``NARJIS_PRICE_STORE_SAR`` / ``NARJIS_PRICE_CONTENT_SAR`` / ``NARJIS_PRICE_ADS_SAR``).
Owner delegated the starting prices on 5 Dec 2026, 22:03 Riyadh: store 1,500 SAR, content 350 SAR, ads 600 SAR.
If a project's scope is larger than the pack below, the bid may go above that starting price; it never goes below.
Until a var is set, matching projects wait with ``needs_price`` and one money request asks for it; nothing is invented.
Update (owner approval, 23 Dec 2026): every line now has an approved minimum in ``pricing_minimums``
(store 1,490, content 350, copy 350, ads 790, web design 1,490, document 299 SAR). The env var can only
raise the starting price above that minimum, so projects no longer wait with ``needs_price``.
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
        "scope_en": "full store setup on Shopify, Salla or Zid: theme, up to 20 products, payment and shipping settings guidance, and Arabic pages (you keep the accounts)",
        "scope_ar": "تجهيز متجر كامل على Shopify أو سلة أو زد: القالب، حتى 20 منتجاً، إرشاد لإعدادات الدفع والشحن، وصفحات بالعربية (الحسابات تبقى باسمكم)",
        "deliver_en": ["Full store setup on Shopify, Salla or Zid: theme, up to 20 products, payment and shipping settings guidance, and Arabic pages",
                       "You keep all store and payment accounts"],
        "deliver_ar": ["تجهيز متجر كامل على Shopify أو سلة أو زد: القالب، حتى 20 منتجاً، إرشاد لإعدادات الدفع والشحن، وصفحات بالعربية",
                       "الحسابات تبقى باسمكم"],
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
        "scope_en": "a pack of 10 social posts, or about 1,500 words of Arabic copy or translation, native-reviewed (not raw machine output)",
        "scope_ar": "حزمة 10 منشورات، أو نحو 1,500 كلمة كتابة أو ترجمة بالعربية، بمراجعة بشرية (ليست ترجمة آلية خام)",
        "deliver_en": ["A pack of 10 social posts, or about 1,500 words of Arabic copy or translation",
                       "Native Saudi/Gulf review, not raw machine output"],
        "deliver_ar": ["حزمة 10 منشورات، أو نحو 1,500 كلمة كتابة أو ترجمة بالعربية",
                       "مراجعة بشرية بلهجة مناسبة، ليست ترجمة آلية خام"],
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
        "scope_en": "one 30-second AI ad video with a Saudi-dialect script and voice, and two revision rounds",
        "scope_ar": "إعلان فيديو واحد بالذكاء الاصطناعي مدته 30 ثانية، بسكربت وتعليق صوتي باللهجة السعودية، وجولتا تعديل",
        "deliver_en": ["One 30-second AI ad video with a Saudi-dialect script and voice",
                       "Two revision rounds included"],
        "deliver_ar": ["إعلان فيديو واحد بالذكاء الاصطناعي مدته 30 ثانية، بسكربت وتعليق صوتي باللهجة السعودية",
                       "جولتا تعديل مشمولتان"],
    },
}
_TELEPHONY = re.compile(r"\b(cold\s+call|dialer|telephony|ivr|call\s+center|sip)\b", re.I)


# A copy assignment uses the existing content pack, including its price and word limit.
# New deliverables require their own configured prices before they can be sent.
LINES["copy"] = {
    **LINES["content"],
    "name_ar": "تحرير محتوى إنجليزي", "name_en": "English editorial copy",
    "queries": ("article writing", "website copywriting", "blog writing"),
    "match": re.compile(
        r"^(?:write clear,? engaging content|(?:creative |freelance |english )*(?:content writer|copywriter|blog writing|article writing|website copywriting)\b)"
        r"|\bwriting support for a content project\b|\bcreative writer\b.{0,60}\b(?:article|blog)\b", re.I),
    "scope_en": "one English draft of up to 1,500 words using your brief and reference materials",
    "scope_ar": "مسودة إنجليزية واحدة حتى 1,500 كلمة استناداً إلى موجزكم ومراجعكم",
    "deliver_en": ["An outline aligned with the reader's goal", "Edited copy checked for clarity, grammar and consistency"],
    "deliver_ar": ["تصور يناسب الجمهور المستهدف", "نسخة محررة مع تدقيق اللغة والاتساق"],
}
LINES["web_design"] = {
    "name_ar": "تصميم موقع خدمات", "name_en": "Service website design",
    "env": "NARJIS_PRICE_WEB_DESIGN_SAR", "period": 10, "agent": "store_builder",
    "queries": ("business website design", "service website design", "تصميم موقع تعريفي"),
    "match": re.compile(r"\b(?:services?|business|company|portfolio) website design\b|تصميم موقع تعريفي", re.I),
    "relax": {"build_site"}, "samples": (),
    "scope_en": "responsive design for a service business, with up to four page layouts",
    "scope_ar": "تصميم متجاوب لموقع خدمات حتى أربعة تخطيطات للصفحات",
    "deliver_en": ["Mobile and desktop layouts", "Service, team and quote-request journeys"],
    "deliver_ar": ["تصميم للجوال والكمبيوتر", "مسار تصفح الخدمات والفريق وطلب عرض"],
}
LINES["document"] = {
    "name_ar": "تنسيق مستندات", "name_en": "Document formatting",
    "env": "NARJIS_PRICE_DOCUMENT_SAR", "period": 5, "agent": "content_writer",
    "queries": ("editable PDF", "document formatting", "تنسيق مستندات"),
    "match": re.compile(r"\b(?:retype pdf|typing support needed|document formatting|editable pdf)\b|تنسيق مستندات", re.I),
    "relax": set(), "samples": (),
    "scope_en": "a clean editable document of up to ten pages from your supplied material",
    "scope_ar": "تنسيق ملف قابل للتعديل حتى عشر صفحات من المواد التي تزودوننا بها",
    "deliver_en": ["Editable layout", "Page-by-page text and formatting checks"],
    "deliver_ar": ["ملف قابل للتعديل", "مطابقة النص والتنسيق صفحة بصفحة"],
}


def excludes_ai(text: str) -> bool:
    return bool(re.search(
        r"\b(?:no|without|do not want|don't want|not accept|must not (?:be|use))\b.{0,28}\b(?:a\.?i\b|chatgpt)"
        r"|\bhuman[- ]only\b|ممنوع استخدام الذكاء الاصطناعي", text, re.I))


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
    """Starting price in SAR: the approved hunting minimum for the line (23 Dec 2026).

    A Render env var may raise it, never lower it below the approved minimum, so no line waits
    with ``needs_price`` any more.
    """
    from src.services.narjis_os import pricing_minimums as pm

    floor = pm.MINIMUMS[key]["sar"] if key in pm.MINIMUMS else None
    raw = os.environ.get(LINES[key]["env"], "").strip()
    try:
        value = int(float(raw))
    except ValueError:
        value = 0
    value = value if value > 0 else 0
    if floor is None:
        return value or None
    return max(value, int(floor))


def status() -> list[dict]:
    return [{"key": k, "name_ar": v["name_ar"], "price_set": price_sar(k) is not None, "env": v["env"], "agent": v["agent"],
             "base_sar": price_sar(k)}
            for k, v in LINES.items()]


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _qty(text: str, units: str, *, gap: int = 3) -> Optional[int]:
    """Largest whole number sitting next to one of the unit words. Ignores years and versions."""
    t = (text or "").translate(_DIGITS)
    mid = rf"(?:[\s\-]+(?:\w+[\s\-]+){{0,{gap}}})?" if gap else r"[\s\-]*"
    pat = rf"(?:(\d[\d,]*){mid}(?:{units})|(?:{units})\s*(?:of\s*)?(\d[\d,]*))"
    nums: list[int] = []
    for m in re.finditer(pat, t, re.I):
        raw = (m.group(1) or m.group(2) or "").replace(",", "")
        if raw.isdigit():
            n = int(raw)
            if 1 <= n <= 100_000:
                nums.append(n)
    return max(nums) if nums else None


def quote(key: str, text: str) -> dict:
    """Starting pack price in SAR, raised when the brief is clearly bigger, never lowered.

    Store pack = 20 products. Content pack = 10 posts or 1,500 words. Ads pack = one 30-second video, 2 revisions.
    """
    base = price_sar(key)
    if base is None:
        return {"sar": None, "base_sar": None, "factor": 1, "extras": []}
    factor = 1
    extras: list[str] = []
    t = text or ""
    if key == "store":
        n = _qty(t, r"products?|items?|skus?|منتج(?:ات)?|صنف|أصناف")
        if n and n > 20:
            factor = max(factor, -(-n // 20))  # ceil
            extras.append(f"{n} products (pack is 20)")
    elif key in ("content", "copy"):
        posts = _qty(t, r"posts?|captions?|منشور(?:ات)?")
        words = _qty(t, r"words?|كلمة|كلمات")
        if posts and posts > 10:
            factor = max(factor, -(-posts // 10))
            extras.append(f"{posts} posts (pack is 10)")
        if words and words > 1500:
            factor = max(factor, -(-words // 1500))
            extras.append(f"{words} words (pack is 1,500)")
    elif key == "ads":
        seconds = _qty(t, r"seconds?|secs?|ثانية|ثوان")
        minutes = _qty(t, r"minutes?|دقيقة|دقائق")
        if minutes and not seconds:
            seconds = minutes * 60
        videos = _qty(t, r"videos?|commercials?|\bads\b|فيديوهات|إعلانات", gap=0)
        revisions = _qty(t, r"revisions?|edits?|تعديل(?:ات)?|مراجعات")
        if seconds and seconds > 30:
            factor = max(factor, -(-seconds // 30))
            extras.append(f"{seconds}-second video (pack is 30 seconds)")
        if videos and videos > 1:
            factor = max(factor, videos)
            extras.append(f"{videos} videos (pack is 1)")
        if revisions and revisions > 2:
            factor = max(factor, -(-revisions // 2))
            extras.append(f"{revisions} revisions (pack is 2)")
    return {"sar": base * factor, "base_sar": base, "factor": factor, "extras": extras}


def compose(key: str, title: str, amount: int, code: str, lang: str, *, extras: Optional[list[str]] = None) -> list[str]:
    line = LINES[key]
    extras = extras or []
    if lang == "ar":
        out = ["السلام عليكم،", "", f"قرأت طلبكم «{title}». أنا محمد من النرجس للذكاء الاصطناعي في الرياض.", "",
               f"عرضي: {line['name_ar']} بمبلغ {amount:,} {code}، والتسليم خلال {line['period']} أيام.",
               f"يشمل العرض: {line['scope_ar']}."]
        if extras:
            out.append("المبلغ أعلى من سعر البداية لأن نطاق طلبكم أكبر: " + "؛ ".join(extras) + ".")
        out += ["", "ما أسلّمه:"]
        out += [f"• {d}" for d in line["deliver_ar"]]
        out += ["", "أرسلوا التفاصيل والمواد المتوفرة، ونبدأ فور الاتفاق داخل المنصة."]
    else:
        out = ["Hello,", "", f"I read your project, “{title}”. I am Mohammed from Al Narjis AI in Riyadh.", "",
               f"My bid: {line['name_en']} for {amount:,} {code}, delivered in {line['period']} days.",
               f"This bid covers: {line['scope_en']}."]
        if extras:
            out.append("The amount is above the starting price because your brief is larger: " + "; ".join(extras) + ".")
        out += ["", "What I deliver:"]
        out += [f"• {d}" for d in line["deliver_en"]]
        if line["samples"]:
            out += ["", "A store we built is available as a sample on request through this chat."]
        out += ["", "Send the details and any material you have, and we start as soon as we agree here on the platform."]
    return out


async def close_answered_price_asks(session) -> int:
    """Drop money-queue price asks once the starting price is set on Render (owner delegated the amounts)."""
    from src.services.narjis_os import money_gate

    closed = 0
    for item in await money_gate.queue(session):
        title = item.get("title") or ""
        for key, line in LINES.items():
            if line["name_ar"] not in title:
                continue
            sar = price_sar(key)
            if sar is None:
                continue
            await money_gate.decide(
                session, item["id"], approve=True,
                note=f"المالك فوّض تحديد السعر، وحُدّد {sar} ريال في {line['env']}.")
            closed += 1
    return closed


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

TOOLKIT["copy"] = TOOLKIT["content"]
TOOLKIT["document"] = [{"name": "LibreOffice Draw", "use": "PDF layout and editing", "free": "مجاني", "url": "https://www.libreoffice.org/"}]
TOOLKIT["web_design"] = [{"name": "Penpot", "use": "Responsive design", "free": "مفتوح المصدر", "url": "https://penpot.app/"}]

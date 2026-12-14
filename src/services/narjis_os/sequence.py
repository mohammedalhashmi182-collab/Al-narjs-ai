"""B2B outbound: a 5-email follow-up sequence with 3 message variants, objection replies, unsubscribe.

Owner decision (6 Dec 2026): annual contracts for LARGE companies, sold through the catalogue
packages with the approved offer in ``offers``. This module only holds the words and the rules;
sending goes through ``outreach``/``email_service`` and the critic, and every send is audited.

* Sequence: days 1, 3, 5, 8, 12 counted from the first email (day 1 = the first send), never on a
  Friday, and it STOPS the moment a reply, unsubscribe, meeting or signed deal is recorded.
* Variants (A/B, rotated one by one so reply rates are comparable): ``formal`` Arabic for big
  companies, ``dialect`` Saudi dialect for shop owners, ``value`` results/value from catalogue numbers.
* Every email ends with an unsubscribe line and a one-click link (PDPL: only the company name and
  the email the company published for business contact are kept; it is deleted from the sequence on request).
* No invented numbers or testimonials: the only figures are catalogue prices and limits.
"""
from __future__ import annotations

import base64
import re
from datetime import UTC, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from src.services import catalog
from src.services.narjis_os import offers

SITE = "https://alnarjisai.com"
RIYADH = ZoneInfo("Asia/Riyadh")
SEQUENCE_DAYS = (1, 3, 5, 8, 12)
VARIANTS = ("formal", "dialect", "value")
VARIANT_LABEL_AR = {"formal": "رسمية للشركات الكبيرة", "dialect": "لهجة سعودية لأصحاب المحلات", "value": "نتائج وقيمة"}
STOP_STATES = ("replied", "unsubscribed", "meeting", "signed", "closed")

SECTORS: dict[str, dict] = {
    "clinic": {"ar": "العيادات والمجمعات الطبية الخاصة الكبيرة",
               "pain": "استفسارات المواعيد والأسعار والفروع المتكررة على الموقع وواتساب"},
    "accounting": {"ar": "مكاتب المحاسبة والاستشارات",
                   "pain": "أسئلة العملاء المتكررة عن الخدمات والمستندات المطلوبة والمواعيد"},
    "realestate": {"ar": "شركات العقار",
                   "pain": "استفسارات العقارات المتكررة وفرز المهتمين الجادين قبل وصولهم للمبيعات"},
    "restaurants": {"ar": "المطاعم والكافيهات متعددة الفروع",
                    "pain": "أسئلة الفروع وساعات العمل والحجوزات والقائمة"},
    "estore": {"ar": "المتاجر الإلكترونية المتوسطة",
               "pain": "أسئلة الطلبات والشحن والاسترجاع التي تتكرر كل يوم"},
}


# --------------------------------------------------------------------------- unsubscribe
def unsub_token(email: str) -> str:
    """URL-safe form of the address. Not signed on purpose: the only effect of a forged link is that we stop
    writing to that address, and it lets emails sent from outside the app (Gmail) carry a working link."""
    e = (email or "").strip().lower()
    return base64.urlsafe_b64encode(e.encode()).decode().rstrip("=")


def read_unsub_token(token: str) -> Optional[str]:
    try:
        e = base64.urlsafe_b64decode((token or "") + "=" * (-len(token or "") % 4)).decode().strip().lower()
    except Exception:  # noqa: BLE001 - any malformed token is simply invalid
        return None
    return e if 5 <= len(e) <= 160 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None


def unsub_url(email: str) -> str:
    return f"{SITE}/unsubscribe/{unsub_token(email)}"


def unsubscribe_lines(email: str, lang: str = "ar") -> list[str]:
    url = unsub_url(email)
    if lang == "ar":
        return ["—",
                "نراسلكم لأن بريدكم منشور للتواصل التجاري. لإيقاف رسائلنا ردّوا بكلمة «إيقاف» أو افتحوا الرابط وسنتوقف فوراً:",
                url,
                "نحتفظ فقط باسم الشركة وبريدها المنشور، وتُحذف عند طلبكم (نظام حماية البيانات الشخصية)."]
    return ["—", "We write because your email is published for business contact. To stop our emails reply \"stop\" or open the link:",
            url, "We keep only the company name and its published email, and delete them on request (PDPL)."]


# --------------------------------------------------------------------------- copy
def _per_conversation_halalas() -> dict[str, int]:
    out = {}
    for _, key, _ in offers.PLAN_MAP:
        pkg = catalog.PACKAGES[key]
        out[key] = round(int(pkg["amount"]) / int(pkg["limits"]["conversations"]))  # halalas per conversation at full use
    return out


def _subjects(variant: str, step: int, company: str) -> str:
    c = company
    table = {
        "formal": ["عرض خاص لـ {c}: وكيل ذكاء اصطناعي يخدم عملاءكم بالعربية",
                   "متابعة: نموذج تجريبي لوكيل {c}",
                   "اقتراح موعد قصير مع {c}",
                   "تذكير لطيف بشأن عرض {c}",
                   "رسالتنا الأخيرة لـ {c}"],
        "dialect": ["{c}: وكيل يرد على عملائك بدالك",
                    "جرّب الوكيل على موقع {c}",
                    "نتكلم عشر دقايق عن {c}؟",
                    "تذكير بسيط من النرجس لـ {c}",
                    "آخر رسالة لك من النرجس"],
        "value": ["ردود أسرع لعملاء {c} بتكلفة ثابتة",
                  "كم تكلفكم المحادثة الواحدة؟ حسبة لـ {c}",
                  "سؤال سريع عن خدمة عملاء {c}",
                  "حسبة التكلفة لـ {c} ما زالت جاهزة",
                  "نقفل ملف {c} بعد هذه الرسالة"],
    }
    return table[variant][step - 1].format(c=c)


def _body(variant: str, step: int, company: str, sector_key: str) -> list[str]:
    s = SECTORS.get(sector_key) or SECTORS["estore"]
    pain, c = s["pain"], company
    per = _per_conversation_halalas()
    growth = offers.plan("numuw")
    demo = f"{SITE}/demo/bot/alnarjis"
    samples = f"{SITE}/ar/samples"
    pricing = f"{SITE}/ar/pricing"
    if variant == "formal":
        hello = f"السادة {c} المحترمين،\nالسلام عليكم ورحمة الله،"
        steps = {
            1: [f"نحن النرجس للذكاء الاصطناعي، شركة سعودية في الرياض تبني وكلاء ذكاء اصطناعي يردّون على عملاء المنشآت بالعربية والإنجليزية.",
                f"في قطاعكم عادةً ما يستهلك فريق خدمة العملاء وقته في {pain}. الوكيل يتولى هذه الأسئلة ويحوّل الحالات الخاصة إلى موظف مختص.",
                f"هذا وكيل تجريبي مبني من موقعنا نفسه لتروا الأسلوب: {demo}", ""] + offers.offer_block("ar"),
            2: [f"نتابع رسالتنا السابقة. أسعارنا منشورة وثابتة بالريال، فتعرفون التكلفة قبل أي اتصال بنا. ويمكنكم رؤية نماذج تفاعلية لوكلاء وأتمتة صممناها كعروض توضيحية: {samples}",
                f"وإذا رغبتم نبني لـ {c} نسخة تجريبية من محتوى موقعكم، وتجربونها 24 ساعة بدون التزام ({offers.OFFER_NAME_AR} ما زال ساريًا): {pricing}"],
            3: [f"هل يناسبكم اجتماع قصير (15 دقيقة) هذا الأسبوع لنعرض على {c} كيف يعمل الوكيل على أسئلة عملائكم الفعلية؟",
                "يكفي أن تردوا بالوقت المناسب لكم وسنرتب الباقي."],
            4: [f"تذكير لطيف بعرضنا لـ {c}. باقة النمو مثلاً تتسع لـ {growth['conversations']:,} محادثة شهرياً بسعر {growth['sale_monthly_sar']:,} ر.س شهرياً بفوترة سنوية ضمن {offers.OFFER_NAME_AR}.",
                f"التفاصيل والأسعار الكاملة: {pricing}"],
            5: [f"هذه رسالتنا الأخيرة بخصوص {c} حتى لا نزعجكم. العرض والتجربة التي مدتها 24 ساعة متاحان متى رغبتم بالرد على هذا البريد.",
                f"نتمنى لكم التوفيق، ويسعدنا خدمتكم في أي وقت: {SITE}"],
        }
        sign = ["مع التحية،", "فريق النرجس للذكاء الاصطناعي", "alnarjisai.com"]
    elif variant == "dialect":
        hello = f"السلام عليكم يا فريق {c}،"
        steps = {
            1: [f"احنا النرجس للذكاء الاصطناعي من الرياض، نسوي وكيل يرد على عملاءك بالعربي ويشيل عنك {pain}.",
                f"جرّب بنفسك بوت تجريبي مبني من موقعنا: {demo}", ""] + offers.offer_block("ar"),
            2: [f"رجعنا لك بسرعة: هذي نماذج تفاعلية نسوّيها (للعرض فقط): {samples}",
                f"ولو تبي نبني لـ {c} نسخة من محتوى موقعكم وتجربها 24 ساعة بدون التزام، بس رد علينا. {offers.OFFER_NAME_AR} للحين شغّال: {pricing}"],
            3: [f"تبي نتكلم عشر دقايق ونوريك الوكيل على أسئلة عملاء {c} الحقيقية؟ قل لنا الوقت اللي يناسبك."],
            4: [f"تذكير خفيف بعرضنا. باقة النمو تكفي {growth['conversations']:,} محادثة بالشهر بـ {growth['sale_monthly_sar']:,} ر.س شهرياً (فوترة سنوية) ضمن {offers.OFFER_NAME_AR}.",
                f"الأسعار كلها هنا: {pricing}"],
            5: [f"هذي آخر رسالة لك منا عشان ما نزعجك. العرض والتجربة 24 ساعة بدون التزام باقيين لو غيّرت رايك، بس رد على هالإيميل.",
                f"الله يوفقك: {SITE}"],
        }
        sign = ["تحياتي،", "فريق النرجس", "alnarjisai.com"]
    else:
        hello = f"السلام عليكم،\nإلى المسؤول عن خدمة العملاء في {c}،"
        steps = {
            1: [f"الفكرة بسيطة: وكيل ذكاء اصطناعي يرد على {pain} بالعربية، بتكلفة شهرية ثابتة بدل تكلفة تكبر مع كل محادثة.",
                f"من أرقام باقاتنا نفسها: باقة النمو تتسع لـ {growth['conversations']:,} محادثة شهرياً بسعر {growth['sale_monthly_sar']:,} ر.س شهرياً، أي نحو {per['numuw']} هللة للمحادثة عند استخدام كامل الحد.",
                f"جربوا وكيلاً تجريبياً الآن: {demo}", ""] + offers.offer_block("ar"),
            2: [f"للحسبة: قسموا تكلفة موظف الرد الشهرية (راتب وتأمين وإجازات) على عدد محادثاتكم الشهرية، وقارنوها بـ {per['numuw']} هللة للمحادثة في باقة النمو، {per['sharikat']} هللة في باقة الشركات، {per['bidaya']} هللة في البداية (عند استخدام كامل الحد).",
                f"نبني لـ {c} نسخة تجريبية من محتوى موقعكم وتجربونها 24 ساعة بدون التزام. الأسعار: {pricing}"],
            3: [f"سؤال سريع: كم محادثة تقريباً تصل {c} شهرياً؟ بالرقم نقول لكم أي باقة تكفي وكم يوفر لكم الوكيل على الورق، بدون وعود نتائج لا نقدر نثبتها."],
            4: [f"الحسبة ما زالت جاهزة لـ {c}. العرض الحالي {offers.OFFER_NAME_AR}: السعر المعروض الآن هو سعر الباقة المنشور، والفوترة سنوية.",
                f"الأسعار: {pricing}"],
            5: [f"نقفل ملف {c} بعد هذه الرسالة. العرض والتجربة 24 ساعة بدون التزام متاحان إذا حبيتم ترجعون لنا، يكفي ردّ على هذا البريد.",
                f"{SITE}"],
        }
        sign = ["مع التحية،", "فريق النرجس للذكاء الاصطناعي", "alnarjisai.com"]
    return [hello, ""] + steps[step] + [""] + sign


def compose(*, variant: str, step: int, company: str, sector: str, email: str) -> dict:
    """One sequence email. Arabic only (large Saudi companies), with the unsubscribe line and the critic's fields."""
    if variant not in VARIANTS or step not in range(1, 6):
        raise ValueError("variant/step")
    company = (company or "").strip() or "شركتكم"
    lines = _body(variant, step, company, sector) + [""] + unsubscribe_lines(email, "ar")
    return {"subject": _subjects(variant, step, company), "body": "\n".join(lines), "lang": "ar", "personal": False,
            "channel": "email", "offer": offers.OFFER_KEY, "variant": variant, "step": step, "sector": sector}


def pick_variant(index: int) -> str:
    """Strict rotation so each variant gets the same number of first emails."""
    return VARIANTS[int(index) % len(VARIANTS)]


# --------------------------------------------------------------------------- objections
_GROWTH_OFFER = offers.plan("numuw")
_GROWTH_PER_CONVERSATION = _per_conversation_halalas()["numuw"]
OBJECTIONS = {
    "expensive": {
        "when_ar": "«غالي»",
        "reply_ar": ("نفهم ذلك. الأفضل تحسبونها هكذا: كم يكلفكم موظف الرد شهرياً (راتب وتأمين وإجازات) وكم محادثة يتعامل معها؟ "
                     f"باقة النمو تتسع لـ {_GROWTH_OFFER['conversations']:,} محادثة شهرياً "
                     f"بـ {_GROWTH_OFFER['sale_monthly_sar']:,} ر.س شهرياً، أي نحو "
                     f"{_GROWTH_PER_CONVERSATION} هللة للمحادثة عند استخدام كامل الحد، "
                     "والوكيل لا يغني عن الموظف في الحالات الخاصة بل يخفف عنه المتكرر. السعر المعروض الآن هو سعر باقتنا المنشور، "
                     "ولا نقدر نخفضه أكثر."),
    },
    "trust": {
        "when_ar": "«ما أثق / ما أعرفكم»",
        "reply_ar": ("حقكم. شوفوا بأنفسكم بدل الكلام: وكيل تجريبي مبني من موقعنا https://alnarjisai.com/demo/bot/alnarjis ونماذج تفاعلية "
                     "https://alnarjisai.com/ar/samples (نماذج توضيحية، ليست عملاء). وإذا حبيتم نبني لكم نسخة من موقعكم وتجربونها 24 ساعة بدون التزام."),
    },
    "time": {
        "when_ar": "«ما عندي وقت»",
        "reply_ar": ("ما تحتاجون تجهزون شي: نبني التجربة من محتوى موقعكم المنشور، وتأخذ منكم رداً واحداً فقط. "
                     "وبعد التجربة تقررون، وإذا مناسب نكمل الإعداد معكم خطوة خطوة."),
    },
    "want_more": {
        "when_ar": "«أبي أشوف أكثر»",
        "reply_ar": ("أكيد. جرّبوا الوكيل التجريبي الحين https://alnarjisai.com/demo/bot/alnarjis وتصفحوا النماذج https://alnarjisai.com/ar/samples. "
                     "ولو تبون نسجل لكم شاشة قصيرة تشرح كيف يرد الوكيل على أسئلة قطاعكم، قولوا لنا القطاع ونرسلها."),
    },
}


def objection_for(text: str) -> Optional[str]:
    t = text or ""
    rules = (("expensive", ("غالي", "مكلف", "التكلفة", "expensive", "costly")),
             ("trust", ("ما أثق", "ما اثق", "ما أعرفكم", "موثوق", "trust")),
             ("time", ("ما عندي وقت", "مشغول", "ما عندنا وقت", "no time", "busy")),
             ("want_more", ("أبي أشوف", "ابي اشوف", "أكثر", "فيديو", "show me more", "demo")))
    for key, words in rules:
        if any(w in t for w in words):
            return key
    return None


# --------------------------------------------------------------------------- schedule
def due_at(first_sent_at: datetime, step: int) -> datetime:
    """When step N may go out: day SEQUENCE_DAYS[N-1] counted from the first send, moved off Friday."""
    first = first_sent_at if first_sent_at.tzinfo else first_sent_at.replace(tzinfo=UTC)
    d = first.astimezone(RIYADH) + timedelta(days=SEQUENCE_DAYS[step - 1] - 1)
    if d.weekday() == 4:  # Friday
        d += timedelta(days=1)
    return d.replace(hour=9, minute=0, second=0, microsecond=0) if step > 1 else d


def next_step_due(ev: dict, now: Optional[datetime] = None) -> Optional[int]:
    """The next step to send for one lead, or None (finished, stopped, or not yet due)."""
    if (ev.get("status") or "active") in STOP_STATES:
        return None
    done = int(ev.get("step") or 0)
    if done < 1 or done >= len(SEQUENCE_DAYS) or not ev.get("first_sent_at"):
        return None
    now = now or datetime.now(UTC)
    if now.astimezone(RIYADH).weekday() == 4:
        return None
    first = datetime.fromisoformat(str(ev["first_sent_at"]))
    return done + 1 if now >= due_at(first, done + 1) else None

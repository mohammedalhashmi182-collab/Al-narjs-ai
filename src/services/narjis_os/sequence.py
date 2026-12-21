"""B2B outbound: a 5-email follow-up sequence with 3 message variants, objection replies, unsubscribe.

Activity-specific first contact and follow-ups use published links without promotional copy.
Sending goes through ``outreach``/``email_service`` and the critic, and every send is audited.

* Sequence: days 1, 3, 5, 8, 12 counted from the first email (day 1 = the first send), never on a
  Friday, and it STOPS the moment a reply, unsubscribe, meeting or signed deal is recorded.
* Variants (A/B, rotated one by one so reply rates are comparable): ``formal`` Arabic for big
  companies, ``dialect`` Saudi dialect for shop owners, ``value`` business priorities.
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


def compose(*, variant: str, step: int, company: str, sector: str, email: str) -> dict:
    from src.services.client_fit import FITS, sector as match_sector

    if variant not in VARIANTS or step not in range(1, 6):
        raise ValueError("variant/step")
    company = " ".join((company or "").split()) or "شركتكم"
    fit = FITS[match_sector(sector, company)]
    intro = {
        "formal": f"السادة في {company}، السلام عليكم ورحمة الله،",
        "dialect": f"حيّاكم الله يا فريق {company}،",
        "value": f"السلام عليكم يا فريق {company}، ما أولوياتكم في هذا المجال؟",
    }
    prefix, body = [
        ("", f"{fit.challenge}\n{fit.pitch()}\nهل يناسبكم أن نعدّ نموذجًا من محتوى موقعكم؟"),
        ("نماذج تطبيقية", f"يمكنكم الاطلاع على نماذج العمل هنا {SITE}/ar/samples"),
        ("موعد مقترح", f"هل يناسبكم لقاء قصير لمناقشة {fit.topic}؟"),
        ("متابعة", f"يمكنكم مراجعة الباقات المنشورة هنا {SITE}/ar/pricing"),
        ("رسالة أخيرة", "نختتم مراسلاتنا هنا، ويسعدنا الرد على أسئلتكم متى رغبتم."),
    ][step - 1]
    subject = fit.subject(company)
    lines = [intro[variant], "", body, "", "فريق النرجس للذكاء الاصطناعي", SITE, ""] + unsubscribe_lines(email, "ar")
    return {"subject": f"{prefix} | {subject}" if prefix else subject, "body": "\n".join(lines),
            "lang": "ar", "personal": False, "channel": "email", "variant": variant, "step": step, "sector": sector}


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
    growth = ev.get("cadence") == [0, 3, 7]
    if done < 1 or done >= (3 if growth else len(SEQUENCE_DAYS)) or not ev.get("first_sent_at"):
        return None
    now = now or datetime.now(UTC)
    if now.astimezone(RIYADH).weekday() == 4:
        return None
    first = datetime.fromisoformat(str(ev["first_sent_at"]))
    due = first + timedelta(days=ev["cadence"][done]) if growth else due_at(first, done + 1)
    return done + 1 if now >= due else None

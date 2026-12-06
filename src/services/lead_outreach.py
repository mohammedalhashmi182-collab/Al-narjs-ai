"""Arabic-first, personalized outreach draft generation.

Templates are deterministic and driven by the lead's real attributes (segment, package), so
messages are specific rather than generic spam. Rules that never bend (owner, 6 Dec 2026):

* no history we cannot prove: the text never says the company asked for a quote, was a customer,
  or that we "noticed" anything about it, whatever flags the imported sheet carries;
* the company name appears once, as whole words (``outreach_quality.clean_company_name`` trims a
  name the sheet cut mid-word), and a name that cannot be trusted is left out;
* Arabic only (no «AI» or «Demo» inside Arabic text) and no offer, price or discount;
* it offers a short personalised trial and never claims the AI already did work for them.
"""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from src.services import catalog
from src.services.outreach_quality import clean_company_name
from src.services.lead_normalize import normalize_mobile_e164

VARIANT_QUOTE = "quote_followup"
VARIANT_CUSTOMER = "customer_reengage"
VARIANT_COLD = "cold_intro"

# Drafts are copied and sent by a person. Customer contact is the site assistant,
# AlNarjisai@gmail.com and 0540799266.
CONTACT_EMAIL = "AlNarjisai@gmail.com"

VARIANT_LABELS_AR = {
    VARIANT_QUOTE: "متابعة عرض سعر",
    VARIANT_CUSTOMER: "عميل سابق",
    VARIANT_COLD: "تعريف أول",
}

# What the AI team can take over for this segment.
VALUE_BY_SEGMENT_AR = {
    "ecommerce": "وصف المنتجات، الرد على استفسارات العملاء، ومتابعة الطلبات",
    "retail": "تجديد العروض والمحتوى أسبوعياً على قنواتك وجذب زيارات لمتجرك",
    "restaurant_food": "منشورات وعروض وأسعار تتجدّد أسبوعياً وتفاعل مع عملائك",
    "beauty": "محتوى تجميل يجذب العميلات وتنظيم المواعيد والردود",
    "real_estate": "وصف العقارات، محتوى تسويقي، ومتابعة العملاء المحتملين",
    "healthcare": "محتوى توعوي، ردود على الاستفسارات، وتنظيم المواعيد",
    "education": "محتوى تعليمي، رسائل لأولياء الأمور، وإعلانات التسجيل",
    "professional_services": "محتوى يبني الثقة وردود احترافية على استفسارات العملاء",
    "services": "عروض ومحتوى وردود سريعة على العملاء بشكل مستمر",
    "other": "إنتاج المحتوى والتسويق ومتابعة العملاء بشكل مستمر",
    "unknown": "إنتاج المحتوى والتسويق ومتابعة العملاء بشكل مستمر",
}

VALUE_BY_SEGMENT_EN = {
    "ecommerce": "product descriptions, customer replies, and order follow-ups around the clock",
    "retail": "weekly offers and content that drive footfall to your store",
    "restaurant_food": "weekly posts, offers and prices, and steady engagement with your customers",
    "beauty": "content that attracts clients plus booking and reply automation",
    "real_estate": "property listings, marketing content, and prospect follow-up",
    "healthcare": "awareness content, inquiry replies, and appointment organization",
    "education": "educational content, parent messages, and enrollment ads",
    "professional_services": "trust-building content and professional client replies",
    "services": "offers, content and fast customer replies on a continuous basis",
    "other": "content production, marketing and customer follow-up on a continuous basis",
    "unknown": "content production, marketing and customer follow-up on a continuous basis",
}


def _val(lead: Any, key: str, default: Any = None) -> Any:
    if isinstance(lead, dict):
        return lead.get(key, default)
    return getattr(lead, key, default)


def determine_variant(lead: Any) -> str:
    if _val(lead, "quotation_without_purchase"):
        return VARIANT_QUOTE
    if _val(lead, "historical_customer"):
        return VARIANT_CUSTOMER
    return VARIANT_COLD


def _package_name(package_key: Optional[str], lang: str) -> str:
    pkg = catalog.DOMAINS.get(package_key or "") or catalog.PACKAGES.get(package_key or "")
    if not pkg:
        return "النرجس" if lang == "ar" else "Al-Narjis"
    return pkg["name"] if lang == "ar" else pkg["name_en"]


def _package_value(package_key: Optional[str], lang: str) -> str:
    taglines = {
        "social": ("إدارة السوشيال ميديا والمحتوى اليومي", "social media management and daily content"),
        "ecommerce": ("تشغيل المتجر ووصف المنتجات وخدمة العملاء", "store operations, product copy and customer service"),
        "content": ("إنتاج محتوى تسويقي مستمر", "continuous marketing content production"),
        "growth": ("خطط النمو والتحليلات ومتابعة المشاريع", "growth plans, analytics and project follow-up"),
    }
    ar, en = taglines.get(package_key or "", ("فريق وكلاء ذكاء اصطناعي متخصص", "a specialist AI-agent team"))
    return ar if lang == "ar" else en


# Who we offer to, and what the AI-agent team takes over, per segment (Arabic, whole phrases).
PITCH_AR = {
    "ecommerce": ("للمتاجر الإلكترونية", "كتابة وصف المنتجات والرد على استفسارات العملاء ومتابعة الطلبات"),
    "retail": ("لمتاجر التجزئة", "تجديد العروض والمحتوى كل أسبوع وجذب الزوار إلى المتجر"),
    "restaurant_food": ("للمطاعم والمقاهي", "نشر العروض والأسعار كل أسبوع والتفاعل مع العملاء"),
    "beauty": ("لصالونات ومراكز التجميل", "إعداد المحتوى الذي يجذب العميلات وتنظيم المواعيد والرد على الاستفسارات"),
    "real_estate": ("للمكاتب العقارية", "كتابة وصف العقارات وإعداد المحتوى التسويقي ومتابعة المهتمين"),
    "healthcare": ("للعيادات والمراكز الطبية", "إعداد المحتوى التوعوي والرد على الاستفسارات وتنظيم المواعيد"),
    "education": ("للمراكز التعليمية", "إعداد المحتوى التعليمي والتواصل مع أولياء الأمور وتجهيز إعلانات التسجيل"),
    "professional_services": ("للمكاتب والشركات المهنية", "إعداد محتوى يبني الثقة والرد باحترافية على استفسارات العملاء"),
    "services": ("لشركات الخدمات", "إعداد العروض والمحتوى والرد السريع على العملاء"),
    "other": ("للشركات والمؤسسات", "إعداد المحتوى التسويقي ومتابعة العملاء والرد على استفساراتهم"),
    "unknown": ("للشركات والمؤسسات", "إعداد المحتوى التسويقي ومتابعة العملاء والرد على استفساراتهم"),
}
PITCH_EN = {
    "ecommerce": "product descriptions, customer replies and order follow-up",
    "retail": "weekly offers and content that bring shoppers to the store",
    "restaurant_food": "weekly posts, offers and prices, and steady engagement with customers",
    "beauty": "content that attracts clients, plus booking and replies",
    "real_estate": "property descriptions, marketing content and follow-up with interested buyers",
    "healthcare": "awareness content, enquiry replies and appointment scheduling",
    "education": "learning content, messages to parents and enrolment announcements",
    "professional_services": "trust-building content and professional replies to enquiries",
    "services": "offers, content and quick replies to customers",
    "other": "marketing content, customer follow-up and replies to enquiries",
    "unknown": "marketing content, customer follow-up and replies to enquiries",
}


def generate_message(
    lead: Any,
    *,
    variant: Optional[str] = None,
    lang: str = "ar",
) -> dict:
    """Return ``{variant, message, tg_link, lead_mobile, package}`` for a lead.

    The ``variant`` only labels the lead's type for reporting; the wording is the same for all of
    them because none of them may claim history (see the module docstring).
    """
    variant = variant or determine_variant(lead)
    company = _val(lead, "company_name") or ""
    contact = (_val(lead, "contact_name") or "").strip()
    if len(contact) >= 24 or contact.count(" ") > 3:  # a cut or run-on contact name is never trusted
        contact = ""
    segment = _val(lead, "segment") or "unknown"
    package = _val(lead, "suggested_package") or "social"

    name = clean_company_name(company)
    if lang == "en":
        pitch = PITCH_EN.get(segment, PITCH_EN["unknown"])
        who = contact or (name["name"] if name["usable"] else "")
        hello = f"Hello {who}," if who else "Hello,"
        message = (
            f"{hello} this is the Al-Narjis AI team in Riyadh.\n"
            f"We offer businesses a dedicated AI-agent team that takes care of {pitch}.\n"
            "If it would help, we can prepare a short trial tailored to your business and send it to you. "
            "Would that suit you?"
        )
        signature = "— Al-Narjis AI team, Riyadh"
    else:
        audience, value = PITCH_AR.get(segment, PITCH_AR["unknown"])
        if contact:
            hello = f"السلام عليكم ورحمة الله، الأستاذ {contact} المحترم"
            hello += f" في {name['name']}." if name["usable"] else "."
        elif name["usable"]:
            hello = f"السلام عليكم ورحمة الله، الإخوة الكرام في {name['name']}."
        else:
            hello = "السلام عليكم ورحمة الله، الإخوة الكرام."
        message = (
            f"{hello}\n"
            "معكم فريق النرجس للذكاء الاصطناعي من الرياض.\n"
            f"نقدّم {audience} فريقاً من الوكلاء الأذكياء يتولى {value}.\n"
            "تحبون نجهّز لكم عرضاً تجريبياً قصيراً على نشاطكم ونرسله لكم؟"
        )
        signature = "— فريق النرجس للذكاء الاصطناعي، الرياض"

    message = f"{message}\n{signature}"

    phone = _val(lead, "phone")
    reachable = normalize_mobile_e164(phone) if phone else None
    tg_link = (
        f"mailto:{CONTACT_EMAIL}?body={quote(message)}"
        if reachable
        else None
    )

    return {
        "variant": variant,
        "variant_label": VARIANT_LABELS_AR.get(variant, variant),
        "message": message,
        "tg_link": tg_link,
        "lead_mobile": reachable,
        "package": package,
        "package_name": _package_name(package, lang),
        "lang": lang,
        "company_display": name["name"] or None,
    }

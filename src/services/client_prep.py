"""Per-client preparation kit for the owner studio.

Given a lead's business type (segment), the system it sells on, and the
suggested plan, return what to ask the client for and an ordered checklist
where every step is owned by one of the seven team roles in
``team_specialists``. Nothing here sends a message or touches a client
system: it is a plan the owner reviews.

Integration wording stays honest: Salla and Zid connections are listed as
"coming soon" in the catalog, so their steps use exported data, not a live
link.
"""
from __future__ import annotations

from typing import Optional

from src.services import catalog
from src.services.lead_outreach import VALUE_BY_SEGMENT_AR, VALUE_BY_SEGMENT_EN
from src.services.lead_segmentation import SEGMENT_LABELS_AR

SYSTEMS: dict[str, dict[str, str]] = {
    "salla": {"ar": "سلة", "en": "Salla"},
    "zid": {"ar": "زد", "en": "Zid"},
    "shopify": {"ar": "شوبيفاي", "en": "Shopify"},
    "woocommerce": {"ar": "ووكومرس", "en": "WooCommerce"},
    "website": {"ar": "موقع خاص", "en": "Custom website"},
    "whatsapp": {"ar": "واتساب فقط", "en": "WhatsApp only"},
    "instagram": {"ar": "إنستغرام وتيك توك", "en": "Instagram / TikTok"},
    "none": {"ar": "بدون نظام بعد", "en": "No system yet"},
}

SEGMENT_LABELS_EN = {
    "ecommerce": "E-commerce", "retail": "Retail", "restaurant_food": "Restaurants & food",
    "services": "Services", "professional_services": "Professional services",
    "education": "Education", "beauty": "Beauty & care", "real_estate": "Real estate",
    "healthcare": "Healthcare", "other": "Other", "unknown": "Unspecified",
}

# What to collect from the client, by system.
_ASK: dict[str, list[tuple[str, str]]] = {
    "salla": [("ملف تصدير المنتجات من لوحة سلة (CSV)", "Product export from the Salla dashboard (CSV)"),
              ("سياسة الشحن والاسترجاع كما في المتجر", "Shipping and return policy as published"),
              ("رقم واتساب المتجر", "The store's WhatsApp number")],
    "zid": [("ملف تصدير المنتجات من لوحة زد (CSV)", "Product export from the Zid dashboard (CSV)"),
            ("سياسة الشحن والاسترجاع كما في المتجر", "Shipping and return policy as published"),
            ("رقم واتساب المتجر", "The store's WhatsApp number")],
    "shopify": [("ملف تصدير المنتجات من شوبيفاي (CSV)", "Shopify product export (CSV)"),
                ("صفحات السياسات (الشحن، الاسترجاع)", "Policy pages (shipping, returns)"),
                ("رقم واتساب المتجر", "The store's WhatsApp number")],
    "woocommerce": [("ملف تصدير المنتجات من ووكومرس (CSV)", "WooCommerce product export (CSV)"),
                    ("صفحات السياسات (الشحن، الاسترجاع)", "Policy pages (shipping, returns)"),
                    ("رقم واتساب المتجر", "The store's WhatsApp number")],
    "website": [("رابط الموقع وأهم الصفحات", "Site URL and key pages"),
                ("قائمة الخدمات أو المنتجات والأسعار المعلنة", "Published list of services or products and prices"),
                ("رقم واتساب للتواصل", "WhatsApp contact number")],
    "whatsapp": [("رقم واتساب الأعمال", "WhatsApp Business number"),
                 ("أكثر 10 أسئلة يرسلها العملاء", "The 10 questions customers ask most"),
                 ("قائمة الأسعار أو الكتالوج", "Price list or catalogue")],
    "instagram": [("رابط الحساب", "Account link"),
                  ("أمثلة لأفضل منشورات سابقة", "Examples of the best past posts"),
                  ("أكثر الأسئلة في الرسائل الخاصة", "Most common DM questions")],
    "none": [("وصف النشاط والجمهور المستهدف", "Business and target audience description"),
             ("قائمة المنتجات أو الخدمات", "List of products or services"),
             ("القناة التي يتواصل منها العملاء اليوم", "The channel customers use today")],
}

_STORE_SYSTEMS = {"salla", "zid", "shopify", "woocommerce"}


def _step(role: str, ar: str, en: str) -> dict:
    return {"role": role, "ar": ar, "en": en}


def _steps(segment: str, system: str, plan_name_ar: str, plan_name_en: str) -> list[dict]:
    steps = [
        _step("director", "تحديد هدف أول 30 يومًا مع العميل وتوزيع المهام على الفريق",
              "Agree the first-30-day goal with the client and assign the team"),
        _step("sales", f"تجهيز عرض باقة {plan_name_ar} وإرساله للمراجعة",
              f"Prepare the {plan_name_en} offer and send it for review"),
    ]
    if system in _STORE_SYSTEMS:
        name_ar, name_en = SYSTEMS[system]["ar"], SYSTEMS[system]["en"]
        coming = system in ("salla", "zid")
        steps.append(_step(
            "support",
            f"استلام ملف منتجات {name_ar} ومراجعته" + (" (الربط الآلي مع " + name_ar + " قريبًا)" if coming else ""),
            f"Receive and check the {name_en} product file" + (f" (automatic {name_en} link coming soon)" if coming else ""),
        ))
        steps.append(_step("execution", "كتابة ردود الشحن والاسترجاع وتوفر المنتجات من بيانات المتجر",
                           "Write shipping, returns and stock replies from the store data"))
    elif system == "whatsapp":
        steps.append(_step("support", "تجهيز رقم واتساب الأعمال وقواعد التحويل للمالك",
                           "Set up the WhatsApp Business number and owner hand-off rules"))
        steps.append(_step("execution", "تحويل أكثر الأسئلة تكرارًا إلى ردود جاهزة",
                           "Turn the most frequent questions into ready replies"))
    elif system == "instagram":
        steps.append(_step("execution", "خطة محتوى أسبوعية وردود الرسائل الخاصة",
                           "Weekly content plan and DM replies"))
        steps.append(_step("support", "تحديد ما يُحوَّل من الرسائل إلى واتساب",
                           "Decide which DMs move to WhatsApp"))
    else:
        steps.append(_step("support", "مراجعة القنوات الحالية واقتراح القناة الأولى",
                           "Review current channels and propose the first one"))
        steps.append(_step("execution", "تجهيز وصف النشاط والردود الأساسية",
                           "Prepare the business description and core replies"))
    if segment in ("ecommerce", "retail"):
        steps.append(_step("execution", "رسائل متابعة السلال والطلبات المتروكة (مسودات)",
                           "Abandoned cart and order follow-up messages (drafts)"))
    elif segment in ("healthcare", "beauty", "education"):
        steps.append(_step("execution", "ردود حجز المواعيد والتذكير (مسودات)",
                           "Booking and reminder replies (drafts)"))
    elif segment == "real_estate":
        steps.append(_step("execution", "وصف العقارات ومتابعة المهتمين (مسودات)",
                           "Property descriptions and prospect follow-up (drafts)"))
    steps += [
        _step("projects", "تثبيت نطاق العمل وموعد التسليم كتابيًا", "Fix scope and delivery date in writing"),
        _step("billing", "إصدار الفاتورة بعد موافقة العميل على العرض", "Issue the invoice once the client accepts the offer"),
        _step("quality", "مراجعة كل الردود قبل التشغيل وعدم إرسال شيء دون موافقة المالك",
              "Review every reply before go-live; nothing is sent without owner approval"),
    ]
    return steps


def prep_kit(segment: Optional[str], system: Optional[str], package: Optional[str]) -> dict:
    seg = segment if segment in SEGMENT_LABELS_AR else "unknown"
    sys_key = system if system in SYSTEMS else "none"
    key = package if package in catalog.PACKAGES else catalog.RECOMMENDED_PACKAGE
    plan = catalog.PACKAGES[key]
    return {
        "segment": seg,
        "segment_ar": SEGMENT_LABELS_AR.get(seg, seg),
        "segment_en": SEGMENT_LABELS_EN.get(seg, seg),
        "system": sys_key,
        "system_ar": SYSTEMS[sys_key]["ar"],
        "system_en": SYSTEMS[sys_key]["en"],
        "value_ar": VALUE_BY_SEGMENT_AR.get(seg, VALUE_BY_SEGMENT_AR["unknown"]),
        "value_en": VALUE_BY_SEGMENT_EN.get(seg, VALUE_BY_SEGMENT_EN["unknown"]),
        "plan": {"key": key, "name_ar": plan["name"], "name_en": plan["name_en"], "price": plan["price"],
                 "agents": plan.get("display_agents", plan.get("agents"))},
        "ask": [{"ar": a, "en": e} for a, e in _ASK[sys_key]],
        "steps": _steps(seg, sys_key, plan["name"], plan["name_en"]),
    }

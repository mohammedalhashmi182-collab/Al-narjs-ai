"""The Al-Narjis OS team: six roles with one shared state and a fixed hand-off.

The CEO agent owns the run. Each member reads the shared state, adds its part
and hands off. The critic can send the proposal back to the designer (the
reflection loop). Only money decisions leave the team and wait for the owner.
"""
from __future__ import annotations

ROLES: list[dict] = [
    {
        "key": "ceo",
        "name_ar": "المدير التنفيذي",
        "title_ar": "يقود الفريق ويوزّع المهام ويقرّر",
        "skills_ar": ["تخطيط المهمة وتفويضها", "متابعة الحالة المشتركة", "قرار الإرسال للمالك (فلوس فقط)"],
        "hands_to": ["hunter", "analyst"],
    },
    {
        "key": "hunter",
        "name_ar": "صيّاد العملاء",
        "title_ar": "يبحث عالمياً عن من يحتاج خدماتنا",
        "skills_ar": ["بحث في مصادر عامة مجانية حول العالم", "تقييم مدى الاحتياج والملاءمة", "منع التكرار"],
        "hands_to": ["analyst"],
    },
    {
        "key": "analyst",
        "name_ar": "محلل العملاء",
        "title_ar": "يفهم العميل من موقعه بدقة وبالأدلة",
        "skills_ar": ["قراءة موقع العميل", "استخراج الخدمات ونقاط الاحتكاك بدليل", "تحديد اللغة والسوق"],
        "hands_to": ["bot_engineer", "designer"],
    },
    {
        "key": "bot_engineer",
        "name_ar": "مهندس البوتات",
        "title_ar": "يبني بوت ردود من محتوى العميل ويجهّز رابط تجربة",
        "skills_ar": ["بناء قاعدة معرفة من صفحات الموقع", "بحث هجين (كلمات + معنى)", "ردود مستندة للمصدر فقط"],
        "hands_to": ["designer"],
    },
    {
        "key": "designer",
        "name_ar": "مصمم العروض",
        "title_ar": "يكتب عرضاً بهوية النرجس بأسعار الكتالوج فقط",
        "skills_ar": ["صياغة مقنعة بلغة العميل", "حساب العائد من مدخلات حقيقية (تقدير)", "إخراج صفحة وPDF"],
        "hands_to": ["critic"],
    },
    {
        "key": "critic",
        "name_ar": "ناقد الجودة",
        "title_ar": "يهاجم العرض ويكشف ثغراته قبل أن يراه العميل",
        "skills_ar": ["فحص الأسعار المخترعة والوعود", "فحص اكتمال العرض ودقته", "إعادة العرض للتحسين"],
        "hands_to": ["designer", "ceo"],
    },
]

ROLE_KEYS = [r["key"] for r in ROLES]
ROLE_NAMES_AR = {r["key"]: r["name_ar"] for r in ROLES}


def team() -> list[dict]:
    return [dict(r) for r in ROLES]

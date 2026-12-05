"""The Al-Narjis OS team: role cards grouped in teams, one shared state, a fixed hand-off.

Each card says what the role is for (goal), what it reads, what it must hand over
(output) and how the next role checks it (acceptance). Ideas applied:
roles/goals/expected output (CrewAI, João Moura), small focused agents and
"contact a human" as a tool (12-Factor Agents, Dex Horthy), shared state with
checkpoints (LangGraph, Harrison Chase), reflection + multi-agent (Andrew Ng),
deterministic steps where possible and an audit trail (UiPath, Daniel Dines).
Only money decisions leave the team and wait for the owner.
"""
from __future__ import annotations

TEAMS: list[dict] = [
    {"key": "hunt", "name_ar": "فريق صيد العملاء", "every": "كل ساعة"},
    {"key": "understand", "name_ar": "فريق فهم العميل", "every": "لكل فرصة مؤهلة"},
    {"key": "offer", "name_ar": "فريق العروض والديمو", "every": "لكل فرصة مؤهلة"},
    {"key": "build", "name_ar": "خبراء بناء البوتات", "every": "لكل ديمو"},
    {"key": "marketing", "name_ar": "فريق التسويق المجاني", "every": "أسبوعياً"},
    {"key": "management", "name_ar": "الإدارة", "every": "كل ساعة"},
]

ROLES: list[dict] = [
    {"key": "ceo", "team": "management", "name_ar": "المدير التنفيذي", "title_ar": "يقود الفريق ويوزّع المهام ويقرّر",
     "goal_ar": "تحويل كل فرصة مؤهلة إلى عرض جاهز أو قرار واضح خلال الدورة",
     "skills_ar": ["تخطيط المهمة وتفويضها", "متابعة الحالة المشتركة", "قرار الإرسال للمالك (فلوس فقط)"],
     "output_ar": "تقرير الدورة", "acceptance_ar": "كل فرصة لها نتيجة مسجلة", "hands_to": ["hunter", "analyst"]},
    {"key": "hunter", "team": "hunt", "name_ar": "صيّاد العملاء", "title_ar": "يبحث عالمياً عن من يحتاج خدماتنا",
     "goal_ar": "أكبر عدد من الطلبات العلنية الحقيقية لبوتات وأتمتة وردود ذكية",
     "skills_ar": ["مصادر عامة مجانية حول العالم عبر بوابة المصادر", "تقييم الاحتياج والملاءمة", "منع التكرار"],
     "output_ar": "بطاقة فرصة: الرابط، النص، الدرجة، وسيلة التواصل المنشورة",
     "acceptance_ar": "طالب خدمة فعلي، حديث، غير مكرر", "hands_to": ["analyst"]},
    {"key": "analyst", "team": "understand", "name_ar": "محلل العملاء", "title_ar": "يفهم العميل من طلبه وموقعه بالأدلة",
     "goal_ar": "فهم دقيق لاحتياج العميل مع دليل لكل ملاحظة",
     "skills_ar": ["قراءة موقع العميل", "استخراج الخدمات ونقاط الاحتكاك بدليل", "تحديد اللغة والسوق"],
     "output_ar": "ورقة تسليم: الاحتياج، الأدلة، معيار القبول", "acceptance_ar": "دليل واحد على الأقل ومعيار قبول",
     "hands_to": ["bot_engineer", "designer"]},
    {"key": "bot_engineer", "team": "build", "name_ar": "مهندس البوتات", "title_ar": "يبني بوت ردود من محتوى العميل",
     "goal_ar": "ديمو يجاوب من محتوى العميل فقط ويجتاز اختبار 20 سؤال",
     "skills_ar": ["قاعدة معرفة من صفحات الموقع", "بحث هجين (كلمات + معنى)", "ردود مستندة للمصدر فقط"],
     "output_ar": "رابط ديمو + نتيجة اختبار 20 سؤال", "acceptance_ar": "6 من 20 على الأقل بإجابة من المصدر",
     "hands_to": ["designer"]},
    {"key": "designer", "team": "offer", "name_ar": "مصمم العروض", "title_ar": "عرض بهوية النرجس وبأسعار الكتالوج فقط",
     "goal_ar": "عرض واضح ومقنع بلغة العميل وبشكل الموقع الرئيسي",
     "skills_ar": ["صياغة بلغة العميل", "عائد تقديري من مدخلات حقيقية فقط", "صفحة وPDF بألوان الموقع"],
     "output_ar": "عرض (صفحة + PDF)", "acceptance_ar": "يجتاز الناقد بدرجة 90 أو أكثر", "hands_to": ["critic"]},
    {"key": "critic", "team": "offer", "name_ar": "ناقد الجودة", "title_ar": "يهاجم كل مخرج قبل أن يراه أحد",
     "goal_ar": "صفر أسعار مخترعة، صفر وعود كاذبة، صفر خصومات، ألوان الموقع فقط",
     "skills_ar": ["فحص الأسعار والوعود والشهادات", "فحص الدومين والألوان", "إعادة المخرج للتحسين (3 جولات)"],
     "output_ar": "قرار: ناجح أو يرجع مع الأسباب", "acceptance_ar": "قواعد المالك كلها", "hands_to": ["designer", "ceo"]},
    {"key": "platform_expert", "team": "build", "name_ar": "خبير المنصات", "title_ar": "واتساب، إنستغرام، المواقع، سلة وزد، تيليجرام",
     "goal_ar": "تصميم الردود المناسبة لكل منصة بدون وعد بميزة غير جاهزة",
     "skills_ar": ["ردود ذكية لكل منصة", "تحويل للموظف عند الحاجة", "ما لم يُبنَ يُكتب «قريباً»"],
     "output_ar": "ملاحظات المنصة في العرض", "acceptance_ar": "لا ميزة غير جاهزة كأنها جاهزة", "hands_to": ["designer"]},
    {"key": "outreach", "team": "offer", "name_ar": "مسؤول التواصل", "title_ar": "رسالة واحدة لمن طلب الخدمة علناً",
     "goal_ar": "رسالة قصيرة مخصصة مع الديمو والعرض، مرة واحدة لكل شخص",
     "skills_ar": ["أول سطر عن طلب العميل نفسه", "بريد منشور أو نموذج تواصل عام أو عرض Freelancer عبر API", "الحد اليومي"],
     "output_ar": "رسالة مرسلة أو جاهزة", "acceptance_ar": "يجتاز الناقد ولا تكرار", "hands_to": ["ceo"]},
    {"key": "marketer", "team": "marketing", "name_ar": "مسوّق المحتوى", "title_ar": "منشورات مجانية لـ X وتيك توك وإنستغرام وفيسبوك",
     "goal_ar": "محتوى من الكتالوج الحقيقي فقط، بلا أرقام ولا شهادات مخترعة",
     "skills_ar": ["جدول أسبوعي", "نصوص عربية قصيرة", "يمر على الناقد قبل النشر"],
     "output_ar": "مسودات منشورات", "acceptance_ar": "يجتاز الناقد", "hands_to": ["critic"]},
    {"key": "money_guard", "team": "management", "name_ar": "حارس المال", "title_ar": "الوحيد الذي يرجع للمالك",
     "goal_ar": "أي سعر خارج الباقات أو خصم أو دفع أو مصروف ينتظر المالك",
     "skills_ar": ["بوابة القرارات المالية"], "output_ar": "طلب اعتماد مالي",
     "acceptance_ar": "لا شيء مالي يتم بدون المالك", "hands_to": ["ceo"]},
]

ROLE_KEYS = [r["key"] for r in ROLES]
ROLE_NAMES_AR = {r["key"]: r["name_ar"] for r in ROLES}


def team() -> list[dict]:
    return [dict(r) for r in ROLES]


def teams() -> list[dict]:
    return [{**t, "members": [r["key"] for r in ROLES if r["team"] == t["key"]]} for t in TEAMS]

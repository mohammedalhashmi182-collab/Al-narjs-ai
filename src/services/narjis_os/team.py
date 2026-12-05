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
    {"key": "marketplace", "name_ar": "فريق خدمات المنصات (Freelancer فقط)", "every": "لكل مشروع مُرسى"},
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
    {"key": "store_builder", "team": "marketplace", "name_ar": "منفّذ المتاجر", "title_ar": "يبني متاجر Shopify وسلة وزد لعملاء المنصات",
     "goal_ar": "متجر جاهز بحسابات العميل نفسه خلال مدة العرض",
     "skills_ar": ["Shopify CLI وTheme Check وقالب Dawn", "Salla CLI وقالب رائد، وقوالب زد للشركاء", "فحص Lighthouse واختبار الشراء بـ Playwright", "نماذج سابقة مثل متجر وهج"],
     "output_ar": "متجر منشور + شرح مسجّل", "acceptance_ar": "قائمة التسليم كاملة ويجتاز الناقد", "hands_to": ["critic"]},
    {"key": "content_writer", "team": "marketplace", "name_ar": "كاتب المحتوى والمترجم", "title_ar": "محتوى عربي وترجمة لعملاء المنصات",
     "goal_ar": "نصوص عربية طبيعية لجمهور العميل، بلا ترجمة آلية حرفية",
     "skills_ar": ["منشورات وأوصاف منتجات وصفحات مواقع", "ترجمة إنجليزي ↔ عربي مع ترجمة عكسية (Argos)", "فاحص العربية + LanguageTool + CAMeL Tools للهجة", "جولة تعديل واحدة"],
     "output_ar": "مستند التسليم", "acceptance_ar": "يجتاز الناقد ومطابق للطلب", "hands_to": ["critic"]},
    {"key": "ad_producer", "team": "marketplace", "name_ar": "منتج الإعلانات", "title_ar": "إعلانات وفيديوهات بالذكاء الاصطناعي بصوت سعودي",
     "goal_ar": "إعلان قصير للمتاجر والمطاعم بسكربت ولهجة سعودية",
     "skills_ar": ["سكربت باللهجة السعودية بفاحص المدة والخطاف", "تعليق صوتي بـ Gemini TTS (طبقة مجانية)", "مونتاج FFmpeg وMoviePy بخط عربي حر", "نسخ طولية ومربعة"],
     "output_ar": "ملفات الفيديو", "acceptance_ar": "يجتاز الناقد ومطابق للطلب", "hands_to": ["critic"]},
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


# ------------------------------------------------------------------ expert playbooks
# Each method is a concrete behavior the role follows, with the public source it comes from.
SOURCES = {
    "horthy": "https://github.com/humanlayer/12-factor-agents",
    "chase": "https://www.langchain.com/blog/deep-agents",
    "chase_fs": "https://www.langchain.com/blog/how-agents-can-use-filesystems-for-context-engineering",
    "moura": "https://docs.crewai.com/en/guides/agents/crafting-effective-agents",
    "ng": "https://www.deeplearning.ai/the-batch/how-agents-can-improve-llm-performance",
    "karpathy": "https://simonwillison.net/2025/jun/27/context-engineering/",
    "khattab": "https://dspy.ai/",
    "dines": "https://ddines.substack.com/p/the-human-at-the-gate",
    "herk": "https://pickscribe.com/v/FcAAlOw6KZ8/",
    "oberhauser": "https://n8n.io/workflows/11123-generate-ai-sales-proposals-from-transcripts-using-azure-openai-pandadoc-and-slack-approval/",
}
# (area, behavior, source key). Areas: إنتاجية، تواصل، تسويق، عروض، إدارة.
PLAYBOOKS: dict[str, list[tuple[str, str, str]]] = {
    "ceo": [("إدارة", "يوجّه كل طلب للمالك بقواعد ثابتة أولاً ثم يستدعي النموذج داخل حلقة صغيرة من 3 إلى 10 خطوات", "horthy"),
            ("إدارة", "يكتب خطة قصيرة (قائمة مهام) قبل أي مهمة طويلة ويرجع لها كل خطوة", "chase"),
            ("إدارة", "يتابع هدف المبيعات ويحسب الصفقات اللازمة من أسعار الكتالوج فقط", "dines"),
            ("تواصل", "الإنسان عند البوابة فقط في الفلوس؛ غيرها ينفَّذ ويُسجَّل للمراجعة", "dines")],
    "hunter": [("إنتاجية", "مصادر ثابتة تعمل كل ساعة بلا تدخل، وكل فشل مصدر يُكتب درساً في الذاكرة المشتركة", "horthy"),
               ("إنتاجية", "يأخذ من كل مصدر الحد الأدنى الكافي من النص (سياق كثيف لا طويل)", "karpathy")],
    "analyst": [("تواصل", "يسلّم ورقة منظمة: الاحتياج، الأدلة، معيار القبول؛ المستلم يرفض ورقة بلا دليل", "horthy"),
                ("إنتاجية", "يحفظ نتائج القراءة في الحالة المشتركة بدل تمريرها كلها في المحادثة", "chase_fs")],
    "bot_engineer": [("إنتاجية", "الديمو يُختبر بـ 20 سؤالاً من محتوى العميل قبل أن يراه أحد", "ng")],
    "designer": [("عروض", "الأسعار والنطاق من الكتالوج بشكل ثابت، والنموذج يكتب السرد فقط", "oberhauser"),
                 ("عروض", "مسودة ← نقد ← إعادة كتابة حتى 3 جولات (التأمل الذاتي)", "ng"),
                 ("تسويق", "يفتح العرض بمشكلة العميل نفسه بكلماته ثم الحل ثم خطوة واحدة واضحة", "herk"),
                 ("عروض", "قوالب الصياغة تُحسَّن خارج الخادم بمقياس الناقد (DSPy) لا بالتخمين", "khattab")],
    "critic": [("إدارة", "يرجع المخرج مع أسباب مكتوبة، والأسباب تُحفظ دروساً يقرأها الكتّاب لاحقاً", "ng"),
               ("إدارة", "اختبارات ثابتة (promptfoo) تمنع أي تراجع في جودة العروض والرسائل", "khattab")],
    "platform_expert": [("إنتاجية", "أي منصة خارجية (n8n وغيرها) تُربط كوكيل عبر ويب هوك بنفس الذاكرة ونفس صندوق الأوامر", "oberhauser")],
    "outreach": [("تواصل", "رسالة واحدة قصيرة، أول سطر عن طلب العميل، وقناة مجانية واحدة لكل جهة", "herk"),
                 ("تواصل", "يمر على الناقد قبل الإرسال، ويحترم الحد اليومي وحدود Freelancer", "dines")],
    "marketer": [("تسويق", "محتوى من الكتالوج الحقيقي بخطاف عن مشكلة واحدة ودعوة واحدة للموقع", "herk"),
                 ("تسويق", "يجرّب صيغاً مختلفة ويحتفظ بما يجتاز الناقد كأمثلة للمرات الجاية", "khattab")],
    "store_builder": [("إنتاجية", "يشتغل من قائمة تسليم ثابتة لكل منصة ويشيك كل بند قبل التسليم", "horthy"),
                      ("عروض", "يرفق نموذجاً حقيقياً سابقاً بدل الوعود", "herk")],
    "content_writer": [("تسويق", "يكتب لجمهور العميل بلهجته، ويعيد الكتابة بعد ملاحظات الناقد", "ng")],
    "ad_producer": [("تسويق", "خطاف في أول 3 ثوانٍ، ميزة واحدة، دعوة واحدة؛ والسكربت يمر على الناقد قبل التوليد", "herk")],
    "money_guard": [("إدارة", "كل خصم أو سعر خاص أو دفع يتوقف كطلب اعتماد مكتوب ويكمل الفريق الباقي", "dines")],
}
for _r in ROLES:
    _r["playbook"] = [{"area": a, "behavior": b, "source": SOURCES[s]} for a, b, s in PLAYBOOKS.get(_r["key"], [])]

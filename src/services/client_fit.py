"""Shared, deterministic activity matching for outreach and public demos."""
from dataclasses import dataclass

from src.services.catalog import EMPLOYEES


@dataclass(frozen=True)
class Fit:
    keywords: str
    colour: str
    topic: str
    challenge: str
    roles: dict[str, str]

    def team(self) -> list[dict[str, str]]:
        return [dict(slug=key, title=EMPLOYEES[key]["title_ar"].removesuffix(" SEO"), title_en=EMPLOYEES[key]["title_en"], role=role)
                for key, role in self.roles.items()]

    def subject(self, name: str) -> str:
        name = " ".join((name or "").split())[:70]
        return f"{name} | {self.topic}" if name else self.topic

    def pitch(self) -> str:
        return "نقترح لفريقكم التعاون مع الوكلاء الآتين:\n" + "\n".join(
            f"• {a['title']} — {a['role']}." for a in self.team())


FITS = {
    "healthcare": Fit("رعاية صحية|مركز صحي|مجمع صحي|عيادة|عيادات|مجمع طبي|الطبي|مستشفى|أسنان|clinic|medical", "#08776F",
        "تنظيم طلبات المواعيد في العيادة", "قد تتزاحم أسئلة المراجعين عن التخصصات والمواعيد لدى الاستقبال.",
        {"customer_service": "يوضح التخصصات وساعات العمل المنشورة", "time_manager": "يرتب طلبات المواعيد ليؤكدها فريق الاستقبال"}),
    "beauty": Fit("صالون|تجميل|مشغل نسائي|beauty|salon", "#90557A",
        "توضيح خدمات العناية ومواعيدها", "قد تحتاج العميلة إلى مقارنة الخدمات قبل طلب الموعد.",
        {"content_writer": "يشرح نطاق كل خدمة وخطواتها", "time_manager": "ينظم طلبات المواعيد حسب الخدمة المطلوبة"}),
    "real_estate": Fit("عقار|وساطة عقارية|real estate|realestate|property", "#456690",
        "مطابقة طلبات الباحثين عن عقارات مع الوحدات المتاحة", "قد تصل طلبات المعاينة دون تحديد الحي أو الميزانية.",
        {"customer_manager": "ينظم تفضيلات الباحثين حسب الحي والميزانية", "sales_closer": "يصوغ متابعة للمهتمين بمعاينة الوحدات المناسبة"}),
    "government": Fit("وزارة|هيئة|بلدية|أمانة|حكوم|government|public_sector", "#136D59",
        "توضيح متطلبات الخدمات للمستفيدين", "قد يتعذر على المستفيد تحديد الوثائق اللازمة لكل معاملة.",
        {"arabic_ocr": "يستخرج بنود النماذج العربية المنشورة", "policy_guardian": "يراجع إرشادات التقديم وفق الإجراءات المعتمدة"}),
    "training": Fit("تدريب|تعليم|دورات|معهد|أكاديمية|جامعة|training|education|academy", "#6952AC",
        "تيسير اختيار الدورات والتسجيل فيها", "قد يصعب على المتدرب مقارنة شروط الالتحاق بالبرامج.",
        {"content_writer": "يلخص أهداف كل برنامج ومتطلباته", "email_writer": "يصوغ رسائل التسجيل والتذكير بالمواعيد"}),
    "marketing": Fit("تسويق|دعاية|إعلان|marketing|advertising", "#963B78",
        "تخطيط الحملات وصياغة الإعلانات", "قد تتباين رسائل الحملة بين القنوات.",
        {"marketing_agent": "يحدد جمهور الحملة وأهدافها", "ad_writer": "يكتب لكل قناة إعلانًا يراعي هوية العلامة"}),
    "automation": Fit("أتمتة|اتمتة|تكامل الأنظمة|automation|integration", "#365AB8",
        "ربط الأنظمة وأتمتة نقل الطلبات", "قد يتكرر إدخال بيانات الطلب في أكثر من نظام.",
        {"integrations_engineer": "يحدد مسار نقل الطلب بين الأنظمة", "qa_engineer": "يختبر اكتمال البيانات ويكشف التكرار"}),
    "restaurant_food": Fit("مطعم|مطاعم|مقهى|مقاهي|restaurant|cafe", "#91466C",
        "تبسيط اختيار الوجبات وطلبات الحجز", "قد تختلط استفسارات القائمة بطلبات الحجز بين الفروع.",
        {"product_describer": "يكتب وصفًا للأطباق وفق القائمة المعتمدة", "customer_service": "يوضح أوقات الفروع ويجمع تفاصيل الحجز"}),
    "ecommerce": Fit("متجر|متاجر|تجزئة|تجارة إلكترونية|estore|retail|store|ecommerce|e-commerce", "#325DB5",
        "تحسين وصف المنتجات ومتابعة الطلبات", "قد يتردد المتسوق عند غياب تفاصيل المنتج أو شروط الشحن.",
        {"product_describer": "يبرز الفروق بين المنتجات", "store_manager": "ينظم معلومات الشحن والاستبدال لكل طلب"}),
    "professional_services": Fit("محاسب|استشار|accounting|consulting", "#486781",
        "تنظيم مستندات العملاء ومتابعة الملفات", "قد يتأخر بدء العمل بسبب نقص المستندات.",
        {"arabic_ocr": "يستخرج الحقول من الوثائق العربية", "project_manager": "يحدد النواقص ومراحل مراجعة الملف"}),
    "social_media": Fit("تواصل اجتماعي|سوشيال|social media", "#5758A6",
        "تنظيم نشر المحتوى على المنصات", "قد تتكرر المنشورات من دون مراعاة اختلاف جمهور كل منصة.",
        {"social_media": "يرتب جدول النشر لكل منصة", "content_ideas": "يقترح موضوعات تناسب اهتمامات المتابعين"}),
    "publishing": Fit("دار نشر|صحيفة|تحرير المقالات|publishing", "#395899",
        "تخطيط المقالات ومراجعة النشر", "قد تتداخل مواعيد تسليم المقالات ومراجعتها.",
        {"article_writer": "يعد مسودات المقالات من المصادر المحددة", "content_manager": "ينظم المراجعة ومواعيد النشر"}),
    "research": Fit("دراسة جدوى|أبحاث السوق|دراسات السوق|market research", "#397683",
        "تحليل السوق ومقارنة المنافسين", "قد تتفرق مؤشرات السوق بين مصادر متعددة.",
        {"market_analyst": "يلخص مؤشرات الطلب المتاحة", "competitor_analyst": "يقارن عروض المنافسين وفق معايير موحدة"}),
    "incubator": Fit("حاضنة|ريادة الأعمال|مسرعة أعمال|incubator", "#5263A4",
        "تقييم أفكار المشاريع وتنظيم العمل", "قد يصعب تحديد أول خطوة لاختبار فكرة المشروع.",
        {"business_ideas": "يقترح فرضيات لاختبار الفكرة", "orchestrator": "ينسق مهام الفريق حسب مرحلة المشروع"}),
    "analytics": Fit("تحليل البيانات|ذكاء الأعمال|analytics", "#37699E",
        "مراجعة البيانات وإعداد التقارير", "قد تؤثر السجلات الناقصة في دقة التقارير.",
        {"data_analyst": "يحدد الأنماط في البيانات المتاحة", "quality_gate": "يفحص اتساق النتائج قبل اعتماد التقرير"}),
    "careers": Fit("توظيف|سيرة ذاتية|recruitment", "#426B8C",
        "تحسين ملفات المتقدمين للوظائف", "قد يصعب تمييز الخبرات المرتبطة بمتطلبات الوظيفة.",
        {"cv_writer": "ينظم الخبرات الواردة في السيرة الذاتية", "text_improver": "يراجع وضوح وصف المهارات دون إضافة معلومات"}),
    "software": Fit("برمجيات|تطوير تطبيقات|software", "#4459AD",
        "تحويل المتطلبات إلى نموذج قابل للاختبار", "قد تختلف توقعات المستخدمين عن تصور فريق التطوير.",
        {"product_designer": "يرسم خطوات المستخدم", "prototype_engineer": "يبني نموذجًا للمراجعة", "software_engineer": "يحدد متطلبات التنفيذ"}),
    "privacy": Fit("أمن سيبراني|حماية البيانات|cybersecurity|privacy", "#41607A",
        "مراجعة إجراءات حماية البيانات", "قد يصعب تتبع متطلبات الخصوصية عبر إجراءات العمل.",
        {"security_compliance": "يراجع ضوابط الوصول إلى البيانات", "legal_privacy": "يلخص بنود الخصوصية للمراجعة القانونية"}),
    "nonprofit": Fit("جمعية|خيرية|أوقاف|مؤسسة أهلية|غير ربحية|تطوع|nonprofit|charity", "#0E6B5E",
        "تيسير تواصل المستفيدين والمتبرعين مع الجمعية", "قد تتكرر استفسارات المستفيدين عن البرامج وشروط التسجيل وساعات التواصل.",
        {"customer_service": "يجيب عن أسئلة البرامج والخدمات المنشورة فورًا", "content_writer": "يلخص مبادرات الجمعية وخطوات الاستفادة بوضوح"}),
    "maintenance": Fit("تشغيل|صيانة|مقاولات|مرافق|هندسية|facilities|maintenance|contracting", "#1D4E89",
        "تنظيم طلبات التشغيل والصيانة وعروض المشاريع", "قد تتأخر الاستجابة لطلبات عروض الأسعار واستفسارات الصيانة خارج أوقات الدوام.",
        {"customer_service": "يستقبل طلبات الصيانة والاستفسارات ويصنفها حسب الأولوية", "project_manager": "يرتب بيانات المشروع المطلوب ليبدأ الفريق التنفيذ بسرعة"}),
    "finance": Fit("تخطيط مالي|خدمات مالية|financial", "#246D66",
        "إعداد سيناريوهات التخطيط المالي", "قد يصعب تقدير أثر تغير التكاليف على الميزانية.",
        {"finance_pricing": "يحلل بنود التكلفة المعتمدة", "financial_forecast": "يقارن التوقعات وفق الفرضيات المقدمة"}),
    "localization": Fit("ترجمة|تعريب|translation|localization", "#6C5199",
        "توحيد المصطلحات في المحتوى المترجم", "قد تختلف الصياغة بين مواد العلامة المنشورة بلغات متعددة.",
        {"localization": "يكيّف النصوص مع لغة الجمهور", "style_memory": "يحفظ المصطلحات المعتمدة لاستخدامها في النصوص التالية"}),
    "seo": Fit("تحسين محركات البحث|اكتساب العملاء|search engine|seo", "#326985",
        "تحسين ظهور الخدمات في البحث", "قد لا تتطابق عبارات البحث مع وصف الخدمات المنشور.",
        {"search_discovery": "يراجع عناوين صفحات الخدمات", "lead_acquisition": "يقترح قنوات للوصول إلى الجمهور المناسب"}),
    "quality": Fit("ضمان الجودة|تقييم الجودة|quality assurance", "#426FA3",
        "متابعة جودة الخدمة", "قد تتكرر الملاحظات دون قياس أثر التصحيح.",
        {"quality_gate": "يفحص المخرجات وفق ضوابط الخدمة", "evaluation_loop": "يقارن نتائج التقييم قبل التحسين وبعده"}),
    "services": Fit("خدمات|صيانة|services", "#436292",
        "تنظيم طلبات الخدمة ومتابعة التنفيذ", "قد تتوزع تفاصيل الطلب بين فريق الاستقبال وفريق التنفيذ.",
        {"customer_manager": "يجمع متطلبات كل عميل في ملف واحد", "project_manager": "يحدد مهام التنفيذ ويرتب أولوياتها"}),
    "unknown": Fit("", "#5163A3", "ترتيب الاستفسارات وتنسيق المتابعة",
        "قد تحتاج الاستفسارات الواردة إلى توجيهها لأكثر من فريق.",
        {"customer_service": "يصنف الأسئلة حسب موضوعها", "customer_manager": "يرتب متابعة الطلبات مع الفريق المختص"}),
}


def sector(segment: str | None = "", *signals: str | None) -> str:
    segment = (segment or "").strip().lower()
    if segment in FITS and segment not in {"services", "unknown"}:
        return segment
    generic = "unknown"
    for signal in (*signals, segment):
        if isinstance(signal, str):
            value = signal[:1500].lower().strip()
            if value in FITS and value not in {"services", "unknown"}:
                return value
            for key, fit in FITS.items():
                if fit.keywords and any(word in value for word in fit.keywords.split("|")):
                    if key == "services":
                        generic = key
                    else:
                        return key
    return generic


def lead_sector(lead) -> str:
    get = lead.get if isinstance(lead, dict) else lambda key: getattr(lead, key, None)
    raw = get("raw_data")
    raw = raw if isinstance(raw, dict) else {}
    demo = raw.get("demo") if isinstance(raw.get("demo"), dict) else {}
    return sector(get("segment"), raw.get("activity"), raw.get("industry"), raw.get("category"), get("company_name"),
                  raw.get("description"), raw.get("about"), raw.get("post_text"), demo.get("segment"))

"""Interactive demo prototypes (نماذج أعمالنا) and the page that lists them.

Each demo is one self-contained HTML file under ``src/web/static/demos/pages``
served at ``/demos/<slug>``. They are client-side simulations with sample data:
no API keys, no external calls, no client names, no results or testimonials.
Demos that were built for a specific kind of client are shown here with a
generic business name and Al Narjis branding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

PAGES_DIR = Path(__file__).resolve().parent.parent / "web" / "static" / "demos" / "pages"
IMAGE_DIR = "/static/img/samples"

DEMOS: tuple[dict[str, Any], ...] = (
    {
        "slug": "odoo-salla-whatsapp-zkteco",
        "name_ar": "لوحة ربط المتجر والواتساب والبصمة مع Odoo",
        "name_en": "Store, WhatsApp and attendance dashboard for Odoo",
        "niche_ar": "تكامل الأنظمة",
        "niche_en": "System integration",
        "desc_ar": "لوحة عربية تعرض طلبات المتجر وهي تدخل Odoo، وإشعارات واتساب للعملاء، وسجلات حضور الموظفين بلا تكرار.",
        "desc_en": "An Arabic dashboard showing store orders flowing into Odoo, WhatsApp notifications and employee attendance logs without duplicates.",
        "alt_ar": "لوحة تكامل عربية فيها مؤشرات الطلبات والرسائل والبصمات وسجل أحداث حي",
        "alt_en": "Arabic integration dashboard with order, message and attendance counters and a live event feed",
    },
    {
        "slug": "rag-support-chatbot",
        "name_ar": "مساعد دعم فني يجيب من قاعدة معرفتك",
        "name_en": "Support assistant that answers from your knowledge base",
        "niche_ar": "شات بوت دعم",
        "niche_en": "Support chatbot",
        "desc_ar": "شات يجيب من مقالات المساعدة مع ذكر المصدر، ولوحة تقييم توضح طريقة قياس صحة الإجابات.",
        "desc_en": "A chat that answers from help articles and cites its sources, plus an evaluation panel that shows how answers are scored.",
        "alt_ar": "محادثة دعم فني مع مصادر مذكورة ولوحة فحص للمقاطع المسترجعة",
        "alt_en": "Support chat with cited sources next to a retrieval inspector",
    },
    {
        "slug": "limousine-assistant",
        "name_ar": "مساعد حجوزات لشركة سيارات فاخرة",
        "name_en": "Booking assistant for a limousine company",
        "niche_ar": "حجوزات ونشر",
        "niche_en": "Bookings and posting",
        "desc_ar": "يجمع تفاصيل الرحلة ثم يعطي عرض سعر ويحجز، ويعدّل الحجز أو يلغيه، ومعه جدول لنشر المنشورات.",
        "desc_en": "Collects trip details, gives a quote and books, handles changes and cancellations, with a post scheduler.",
        "alt_ar": "محادثة حجز مع عرض سعر مفصّل ولوحة بالبيانات المجمّعة",
        "alt_en": "Booking chat with an itemised quote and a panel of collected details",
    },
    {
        "slug": "gym-whatsapp-assistant",
        "name_ar": "مساعد واتساب لنادٍ رياضي",
        "name_en": "WhatsApp assistant for a gym",
        "niche_ar": "واتساب",
        "niche_en": "WhatsApp",
        "desc_ar": "يجاوب عن الاشتراكات والأسعار وطريقة الانضمام، والمالك يحدّث المعلومات من جواله بأمر واحد.",
        "desc_en": "Answers membership, price and joining questions, and the owner updates the info from their phone with one command.",
        "alt_ar": "ثلاثة جوالات: محادثة عميل، وخط المالك لتحديث الأسعار، وصفحة تعديل المعلومات",
        "alt_en": "Three phones: a customer chat, the owner line for price updates and an edit page",
    },
    {
        "slug": "social-autoreply-id",
        "name_ar": "رد آلي على رسائل التواصل بالإندونيسية",
        "name_en": "Social media auto-reply in Bahasa Indonesia",
        "niche_ar": "ردود آلية",
        "niche_en": "Auto-replies",
        "desc_ar": "بوت رسائل خاصة يفهم لغة الدردشة العامية ويجاوب عن السعر والمنتج والمخزون من جدول تعدّله بنفسك.",
        "desc_en": "A direct-message bot that understands casual chat and answers price, product and stock from a sheet you edit yourself.",
        "alt_ar": "محادثة إنستغرام بالإندونيسية بجانب جدول المنتجات والمخزون",
        "alt_en": "Indonesian Instagram-style chat next to the product and stock sheet",
    },
    {
        "slug": "social-content-agent",
        "name_ar": "وكيل مسودات للمنشورات بموافقتك",
        "name_en": "Draft-only social content agent",
        "niche_ar": "محتوى",
        "niche_en": "Content",
        "desc_ar": "يجمع الصور ويتعلم نبرة العلامة ويكتب مسودات إنستغرام وفيسبوك تنتظر موافقتك، ولا ينشر أي شيء.",
        "desc_en": "Gathers media, learns the brand voice and writes Instagram and Facebook drafts that wait for your approval. It never publishes.",
        "alt_ar": "طابور مراجعة مسودات المنشورات مع عدّاد الحروف والوسوم",
        "alt_en": "Draft approval queue with character and hashtag counters",
    },
    {
        "slug": "freight-dispatch-portal",
        "name_ar": "موقع وبوابة تسجيل لشركة شحن وإرسال",
        "name_en": "Freight dispatch website and carrier portal",
        "niche_ar": "مواقع وبوابات",
        "niche_en": "Websites and portals",
        "desc_ar": "موقع تعريفي، ونماذج تسجيل بتوقيع إلكتروني ورفع مستندات، وبوابة تتبّع الحالة مع لوحة إدارة.",
        "desc_en": "A website, signed onboarding forms with document upload, a status-tracking portal and an admin view.",
        "alt_ar": "موقع شركة إرسال شحن مع أقسام الخدمات ونموذج طلب مكالمة",
        "alt_en": "Dispatch company website with service sections and a call-request form",
    },
    {
        "slug": "windows-ai-agent-hub",
        "name_ar": "واجهة واحدة للكتابة والوسائط وأتمتة الكمبيوتر",
        "name_en": "One interface for writing, media and PC automation",
        "niche_ar": "وكلاء ذكاء اصطناعي",
        "niche_en": "AI agents",
        "desc_ar": "شرح مبسّط لبنية النظام، ولوحة تحكم تجريبية تشغّل الكتابة والصور والصوت ومهام سطح المكتب بأمان.",
        "desc_en": "A walkthrough of the architecture and a mock control panel for writing, images, audio and safe desktop tasks.",
        "alt_ar": "مخطط يوضح المسار من الأمر إلى المهارة المناسبة ثم النتيجة",
        "alt_en": "Diagram from command to the right skill and back to the result",
    },
)

_SLUGS = {d["slug"] for d in DEMOS}
_HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
}

router = APIRouter()


def demo_cards() -> list[dict[str, Any]]:
    return [{**d, "url": f"/demos/{d['slug']}", "image": f"{IMAGE_DIR}/{d['slug']}.svg"} for d in DEMOS]


@router.get("/samples", response_class=HTMLResponse, include_in_schema=False)
async def samples_page(request: Request):
    # The app's own template environment carries the shared globals (analytics, voice launcher).
    from src.main import _page_lang, templates

    return templates.TemplateResponse(
        request, "samples.html", {"ar": _page_lang(request) == "ar", "demos": demo_cards()}
    )


@router.api_route("/demos", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/demos/", methods=["GET", "HEAD"], include_in_schema=False)
async def demos_index():
    return RedirectResponse("/ar/samples", status_code=302)


@router.api_route("/demos/{slug}", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/demos/{slug}/", methods=["GET", "HEAD"], include_in_schema=False)
async def demo_page(slug: str):
    if slug not in _SLUGS:
        raise HTTPException(404, "Not Found")
    path = PAGES_DIR / f"{slug}.html"
    if not path.is_file():
        raise HTTPException(404, "Not Found")
    return FileResponse(path, media_type="text/html; charset=utf-8", headers=_HEADERS)

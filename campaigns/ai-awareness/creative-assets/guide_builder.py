# -*- coding: utf-8 -*-
"""
Al-Narjis guide — "خطة 30 يوماً" (30-Day AI Quick-Start).
Renders 12 branded 1080x1350 pages (RTL Arabic) and outputs a PDF and PNG set.
Pillow's Raqm layout shapes the original Arabic text directly.
"""
import os
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont, features

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
OUT = os.path.join(HERE, "guide")
PUBLIC = os.path.abspath(os.path.join(HERE, "..", "..", "..", "src", "web", "static", "guide"))
GOLD = (230, 198, 101)
INK = (10, 11, 14)
PAPER = (250, 248, 242)
GREEN = (14, 92, 63)
MUTED = (150, 144, 130)

W, H = 1080, 1350
MARGIN = 96
RIGHT = W - MARGIN

PRICING_URL = "https://alnarjisai.com/ar/pricing"
CONTACT_URL = "https://alnarjisai.com/ar/contact"
PRICES = [
    ("البداية", "399"),
    ("النمو", "790"),
    ("الشركات", "1,490"),
]


def font(name, size):
    if not features.check("raqm"):
        raise RuntimeError("Raqm is required to render Arabic correctly")
    return ImageFont.truetype(os.path.join(FONTS, name + ".ttf"), size, layout_engine=ImageFont.Layout.RAQM)


def direction(text):
    return "rtl" if any("\u0600" <= c <= "\u06ff" for c in text) else "ltr"


def width(text, f):
    return f.getlength(text, direction=direction(text))


def draw_text(d, xy, text, f, fill, align="right"):
    # Use a middle vertical anchor for consistent placement.
    anchor = {"right": "rm", "center": "mm", "left": "lm"}[align]
    d.text(xy, text, font=f, fill=fill, anchor=anchor, direction=direction(text))
    box = d.textbbox(xy, text, font=f, anchor=anchor, direction=direction(text))
    if box[0] < 50 or box[2] > W - 50 or box[1] < 0 or box[3] > H:
        raise ValueError(f"Text outside page bounds: {text!r} {box}")
    return box


def wrap(text, f, max_w):
    words = text.split()
    lines = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if not cur or width(trial, f) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def new_canvas(color=PAPER):
    img = Image.new("RGB", (W, H), color)
    d = ImageDraw.Draw(img)
    # right accent rail
    d.rectangle((0, 0, 22, H), fill=GOLD)
    d.rectangle((22, 0, 40, H), fill=GREEN)
    return img, d


def footer(d, page, total, accent=GREEN):
    draw_text(d, (MARGIN, H - 88), "النرجس للذكاء الاصطناعي  •  alnarjisai.com",
              font("Tajawal-Bold", 30), accent, "left")
    draw_text(d, (RIGHT, H - 88), f"{page:02d} / {total:02d}",
              font("Tajawal-Regular", 30), MUTED, "right")


def kicker(d, text):
    draw_text(d, (RIGHT, 70), text, font("Tajawal-Bold", 40), GREEN)
    d.line((RIGHT - 170, 120, RIGHT, 120), fill=GOLD, width=4)


def title(d, text):
    f = font("Tajawal-Black", 74)
    lines = wrap(text, f, W - 2 * MARGIN)
    if len(lines) > 1:
        f = font("Tajawal-Black", 60)
        lines = wrap(text, f, W - 2 * MARGIN)
    for i, line in enumerate(lines):
        draw_text(d, (RIGHT, 215 + i * 85), line, f, INK)


def bullets(d, items, start_y=420, size=44):
    f = font("Tajawal-Regular", size)
    y = start_y
    for it in items:
        d.ellipse((RIGHT - 17, y - 7, RIGHT - 3, y + 7), fill=GOLD)
        for ln in wrap(it, f, W - 2 * MARGIN - 60):
            draw_text(d, (RIGHT - 48, y), ln, f, (40, 36, 30))
            y += int(size * 1.55)
        y += 40
    if y > H - 110:
        raise ValueError(f"Bullets overlap footer: {items}")


def cta_page(total):
    img, d = new_canvas(INK)
    draw_text(d, (W // 2, 145), "جاهز تبدأ خطوتك الأولى؟", font("Tajawal-Black", 76), (255, 255, 244), "center")
    draw_text(d, (W // 2, 250), "اختر الباقة اللي تناسب مشروعك", font("Tajawal-Regular", 44), (214, 210, 200), "center")

    for i, (name, price) in enumerate(PRICES):
        top = 330 + i * 170
        d.rounded_rectangle((MARGIN, top, RIGHT, top + 140), radius=28, outline=GOLD, width=3)
        draw_text(d, (RIGHT - 48, top + 70), "باقة " + name, font("Tajawal-Bold", 48), (255, 255, 244))
        draw_text(d, (MARGIN + 48, top + 70), price + " ريال شهرياً", font("Tajawal-Bold", 48), GOLD, "left")

    draw_text(d, (W // 2, 895), "شوف تفاصيل الباقات", font("Tajawal-Bold", 38), (255, 255, 244), "center")
    draw_text(d, (W // 2, 950), PRICING_URL, font("Tajawal-Regular", 36), GOLD, "center")
    draw_text(d, (W // 2, 1045), "اطلب عرض سعر أو تواصل معنا", font("Tajawal-Bold", 38), (255, 255, 244), "center")
    draw_text(d, (W // 2, 1100), CONTACT_URL, font("Tajawal-Regular", 36), GOLD, "center")
    draw_text(d, (W // 2, 1180), "https://alnarjisai.com", font("Tajawal-Bold", 34), GOLD, "center")
    footer(d, total, total, accent=GOLD)
    return img


PAGES = [
    {
        "cover": True,
        "title": "خطة 30 يوماً",
        "sub": "طوّر أعمالك بالذكاء الاصطناعي، خطوة بخطوة وبالعربي.",
        "cta": "خطة واضحة تطبقها من اليوم الأول",
    },
    {
        "kicker": "لماذا الآن",
        "title": "ابدأ باستخدام الذكاء الاصطناعي",
        "bullets": [
            "تقدر تستخدم الذكاء الاصطناعي في مهام مشروعك اليومية من الجوال.",
            "يساعدك في تجهيز المحتوى المتكرر، والرد على العملاء، وكتابة وصف المنتجات.",
            "ابدأ بخطوة صغيرة اليوم، وراجع النتيجة قبل ما توسّع استخدامك.",
        ],
    },
    {
        "kicker": "فريقك الرقمي",
        "title": "وكيل لكل مهمة في مشروعك",
        "bullets": [
            "وكيل التواصل الاجتماعي: يخطط لمحتواك ويجدول نشره.",
            "وكيل المتاجر: يساعدك في رفع المنتجات وتحديث بياناتها.",
            "وكيل التسويق: يساعدك في تخطيط الحملات الإعلانية ومتابعتها.",
            "وكيل المحتوى: يكتب نصوصاً وردوداً بأسلوب علامتك التجارية.",
        ],
    },
    {
        "kicker": "قبل البدء",
        "title": "وش تحتاج عشان تبدأ؟",
        "bullets": [
            "حساب على النرجس، والمنصات اللي تستخدمها في مشروعك.",
            "هدف واحد واضح لكل أسبوع، مثل المحتوى أو الردود أو المبيعات.",
            "ما تحتاج تعرف البرمجة عشان تبدأ.",
            "خصّص وقتاً يومياً لمراجعة النتائج، وابدأ بمهمة واحدة.",
        ],
    },
    {
        "kicker": "الأسبوع الأول",
        "title": "1) ابدأ تشغيل فريقك",
        "bullets": [
            "اليومان 1 و2: أنشئ حسابك وفعّل وكيل المحتوى.",
            "اليوم 3: عرّف الوكيل على مشروعك وأسلوب علامتك التجارية.",
            "الأيام 4 و5: راجع ثلاثة منشورات، وعدّل عليها قبل نشرها.",
            "اليومان 6 و7: جهّز جدول الأسبوع، وسجّل الوقت اللي وفّرته.",
        ],
    },
    {
        "kicker": "الأسبوع الثاني",
        "title": "2) الردود وخدمة العملاء",
        "bullets": [
            "جهّز ردوداً على الأسئلة الشائعة عن الأسعار والمواعيد والتوصيل.",
            "أضف إجاباتك الخاصة عشان يرد الوكيل بنفس أسلوبك.",
            "حدّد الحالات اللي يحوّل فيها الوكيل العميل إلى أحد الموظفين.",
            "اضبط أوقات العمل بما يناسب دوامك وأيام إجازتك.",
        ],
    },
    {
        "kicker": "الأسبوع الثالث",
        "title": "3) تنظيم المتجر والمنتجات",
        "bullets": [
            "جهّز بيانات منتجاتك وراجع أوصافها قبل نشرها.",
            "رتّب تحديث بيانات المنتجات حسب سياسة متجرك.",
            "اكتب رسالة شكر للعميل بعد إتمام عملية الشراء.",
            "تابع المنتجات الأكثر طلباً، وراجع ترتيبها في متجرك.",
        ],
    },
    {
        "kicker": "الأسبوع الرابع",
        "title": "4) القياس والتحسين",
        "bullets": [
            "راجع نتائج المنشورات والردود والزيارات والمبيعات.",
            "استمر في الأشياء اللي نجحت، وعدّل اللي ما أعطتك النتيجة المطلوبة.",
            "زد مهام الوكلاء بالتدريج بعد مراجعة جودة عملهم.",
            "حدّد هدفك للشهر القادم بناءً على نتائج هذا الشهر.",
        ],
    },
    {
        "kicker": "قواعد النجاح",
        "title": "5 عادات لتحسين شغلك",
        "bullets": [
            "الاستمرارية: العمل المنتظم أفضل من الحماس ليوم واحد.",
            "القياس: تابع نتائجك أسبوعياً بنفس المقياس.",
            "الوضوح: راجع الردود وتأكد إنها تعبّر عن أسلوبك.",
            "الوقت: خصّص الوقت اللي توفّره لتطوير مشروعك.",
            "التحسين: صحّح الأخطاء بسرعة، ولا تنتظر الكمال.",
        ],
    },
    {
        "kicker": "خريطة 30 يوماً",
        "title": "الجدول السريع",
        "bullets": [
            "الأسبوع الأول: تجهيز المحتوى ونشر أول ثلاثة منشورات.",
            "الأسبوع الثاني: ردود آلية بأسلوب واحد يمثل مشروعك.",
            "الأسبوع الثالث: تنظيم بيانات المتجر والمنتجات.",
            "الأسبوع الرابع: تحسين العمل بناءً على النتائج.",
            "النهاية: قارن النتائج، واختر المهمة التالية اللي تبي تطوّرها.",
        ],
    },
    {
        "kicker": "وين تحصل كل هذا؟",
        "title": "كل فريقك في منصة واحدة",
        "bullets": [
            "تقدر تدير وكلاءك من لوحة واحدة بالعربي.",
            "جدول مهامك بتوقيت الرياض، وأوقف العمل متى ما احتجت.",
            "ضع قواعد واضحة لفريقك: وش يرد عليه، ومتى يحتاج موافقتك.",
            "وسّع فريقك تدريجياً حسب احتياج مشروعك.",
        ],
    },
]

TOTAL = len(PAGES) + 1


def add_links(pdf):
    from pypdf import PdfReader, PdfWriter
    from pypdf.annotations import Link

    reader = PdfReader(pdf)
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    page = writer.pages[TOTAL - 1]
    sx = float(page.mediabox.width) / W
    sy = float(page.mediabox.height) / H

    def link(box, url):
        x0, top, x1, bottom = box
        rect = (x0 * sx, (H - bottom) * sy, x1 * sx, (H - top) * sy)
        writer.add_annotation(page_number=TOTAL - 1, annotation=Link(rect=rect, url=url))

    for i in range(len(PRICES)):
        top = 330 + i * 170
        link((MARGIN, top, RIGHT, top + 140), PRICING_URL)
    link((MARGIN, 860, RIGHT, 985), PRICING_URL)
    link((MARGIN, 1010, RIGHT, 1135), CONTACT_URL)
    link((MARGIN, 1150, RIGHT, 1210), "https://alnarjisai.com")
    writer.add_metadata({"/Title": "خطة 30 يوماً للذكاء الاصطناعي — النرجس للذكاء الاصطناعي"})
    with open(pdf, "wb") as fh:
        writer.write(fh)


def build():
    os.makedirs(OUT, exist_ok=True)
    imgs = []
    for i, p in enumerate(PAGES, start=1):
        if p.get("cover"):
            img, d = new_canvas(INK)
            draw_text(d, (W // 2, 240), "النرجس للذكاء الاصطناعي", font("Tajawal-Bold", 58), GOLD, "center")
            draw_text(d, (W // 2, 330), "AL-NARJIS AI • RIYADH", font("Tajawal-Regular", 34), (214, 210, 200), "center")
            d.rectangle((MARGIN, 560, RIGHT, 568), fill=GOLD)
            draw_text(d, (W // 2, 720), p["title"], font("Tajawal-Black", 132), (255, 255, 244), "center")
            subf = font("Tajawal-Regular", 48)
            lines = wrap(p["sub"], subf, W - 2 * MARGIN - 60)
            for j, ln in enumerate(lines):
                draw_text(d, (W // 2, 940 + j * 78), ln, subf, (214, 210, 200), "center")
            draw_text(d, (W // 2, 1180), p["cta"], font("Tajawal-Bold", 44), GOLD, "center")
            footer(d, 1, TOTAL, accent=GOLD)
        else:
            img, d = new_canvas(PAPER)
            kicker(d, p["kicker"])
            title(d, p["title"])
            bullets(d, p.get("bullets", []))
            footer(d, i, TOTAL)
        out = os.path.join(OUT, f"page_{i:02d}.png")
        img.save(out, "PNG")
        imgs.append(img.convert("RGB"))

    back = cta_page(TOTAL)
    back.save(os.path.join(OUT, f"page_{TOTAL:02d}.png"), "PNG")
    imgs.append(back.convert("RGB"))

    pdf = os.path.join(OUT, "narjis-30day-ai-guide.pdf")
    imgs[0].save(pdf, "PDF", save_all=True, append_images=imgs[1:], resolution=150)
    add_links(pdf)

    os.makedirs(PUBLIC, exist_ok=True)
    for name in [f"page_{i:02d}.png" for i in range(1, TOTAL + 1)] + ["narjis-30day-ai-guide.pdf"]:
        shutil.copyfile(os.path.join(OUT, name), os.path.join(PUBLIC, name))
    print(f"Slides: {TOTAL} pages → {pdf}")


if __name__ == "__main__":
    sys.exit(build())

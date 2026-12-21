"""Riyadh daily calendar and one durable publishing claim per account/day."""

import asyncio
import base64
import logging
import subprocess
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from src.models import Decision
from src.services import social_publisher as social
from src.services import social_video_channels as video

from . import growth, leads

SCENES = (
    ("متجرك", "وين وصل طلبي؟", "اطلب رقم الطلب، وتحقّق من حالة الشحنة قبل الرد"),
    ("عيادتك", "كيف أغيّر موعدي؟", "وضّح طريقة التعديل، وخلّ تأكيد الموعد لفريق الحجز"),
    ("مطعمك", "عندكم توصيل لحيّنا؟", "اسأل عن الحي، وراجع نطاق التوصيل قبل التأكيد"),
    ("مكتبك العقاري", "هل الشقة متاحة؟", "حدّد العقار المقصود، وراجع آخر تحديث للتوفّر"),
    ("فريق التسويق", "وش أنسب خدمة لمشروعي؟", "اسأل عن النشاط والهدف قبل ما تقترح الخدمة"),
    ("خدمة العملاء", "كيف أتابع بلاغي؟", "اطلب مرجع البلاغ، ووجّه العميل للفريق المسؤول"),
    ("متجرك", "كيف أرجع المنتج؟", "ارجع لسياسة الاسترجاع، ووضّح خطوات تقديم الطلب"),
)
HOOKS = (
    "وش ترد لو سألك عميل",
    "تخيّل وصلك هالسؤال",
    "جرّب تسأل فريقك",
    "كيف تختصر الرد على سؤال",
    "وش أول خطوة لو قال لك العميل",
    "قبل ما تنشغل، جهّز ردك على سؤال",
    "خلّنا نجرّب موقفًا بسيطًا",
)
TIPS = (
    "إذا نقصت معلومة، حوّل السؤال لشخص من الفريق.",
    "خلّ الخطوة الجاية واضحة للعميل.",
    "راجع الرد مع فريقك قبل ما تعتمده.",
    "لا تعطِ موعدًا إلا بعد التأكد.",
    "اكتب الرد بلغة يفهمها العميل.",
)
LOG = logging.getLogger(__name__)


def plan(day, source, performance):
    n = day.toordinal() + growth.CHANNELS.index(source)
    winner = max(range(len(SCENES)), key=lambda i: performance[source, i])
    idea = winner if n % 3 == 0 and performance[source, winner] else n % len(SCENES)
    business, question, answer = SCENES[idea]
    hook = HOOKS[(n // 7) % len(HOOKS)] + " «" + question + "»"
    tip = TIPS[(n // 49 + n) % len(TIPS)]
    cta = "شوف كيف يرد وكيل مشروعك. اكتب اسم المشروع ونشاطه وجرّب المحادثة بنفسك."
    url = f"{growth.SITE}/try-demo?src={source}&idea={idea}"
    frames = [hook, f"في {business}، ابدأ بخطوة بسيطة. {answer}.", tip, cta]
    text = "\n".join(frames) + "\n" + url
    reply = ""
    if source == "x":
        text = f"{hook}\n{answer}.\n{tip}\nجرّبها على مشروعك 👇\n{url}"
        if n % 2:
            reply = f"وش أكثر سؤال يتكرّر في {business}؟ جرّب تكتبه بطريقتين وشف كيف يختلف الرد.\n{cta}\n{url}"
    return dict(
        source=source,
        idea=idea,
        text=text,
        reply=reply,
        frames=frames,
        day=day.isoformat(),
        hour=10 + 2 * growth.CHANNELS.index(source),
        state="scheduled",
    )


def render(frames):
    import imageio_ffmpeg
    from PIL import Image, ImageDraw, ImageFont

    font_path = Path(__file__).parents[1] / "docgen/fonts/Cairo-Bold.ttf"
    font = ImageFont.truetype(str(font_path), 43)
    small = ImageFont.truetype(str(font_path), 29)
    with TemporaryDirectory() as temp:
        for i, text in enumerate(frames):
            img = Image.new("RGB", (720, 1280), "#163951")
            draw = ImageDraw.Draw(img)
            draw.ellipse((430, -260, 960, 270), fill="#205467")
            draw.text(
                (360, 185), "النرجس  /  دليل صاحب المشروع", font=small, anchor="mm", fill="#92EFE1"
            )
            lines = [""]
            for word in text.split():
                line = (lines[-1] + " " + word).strip()
                if font.getlength(line) > 590:
                    lines.append(word)
                else:
                    lines[-1] = line
            draw.multiline_text(
                (360, 615),
                "\n".join(lines),
                anchor="mm",
                align="center",
                spacing=20,
                font=font,
                fill="white",
                direction="rtl",
            )
            draw.rounded_rectangle((65, 1000, 655, 1095), 28, fill="#92EFE1")
            draw.text(
                (360, 1045), "alnarjisai.com/try-demo", anchor="mm", font=small, fill="#163951"
            )
            draw.rectangle((65, 1160, 65 + 147 * (i + 1), 1167), fill="#92EFE1")
            img.save(Path(temp) / f"{i}.png")
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-framerate",
                "1/6",
                "-i",
                "%d.png",
                "-vf",
                "fps=25",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "clip.mp4",
            ],
            cwd=temp,
            check=True,
            timeout=60,
        )
        return (Path(temp) / "clip.mp4").read_bytes()


async def publish(post, media):
    text = post["text"]
    match post["source"]:
        case "facebook":
            return await social.publish_to_facebook(text)
        case "x":
            result = await social.publish_to_twitter(text)
            if result.get("success") and post["reply"]:
                return await social.publish_to_twitter(
                    post["reply"], reply_to=result["url"].split("/")[-1]
                )
            return result
        case "instagram":
            return await video.publish_to_instagram(text, media, "video")
        case "youtube":
            return await video.publish_to_youtube(post["frames"][0], text, media)
        case "tiktok":
            return await video.publish_to_tiktok(text, media)
    raise ValueError("channel")


def connected():
    return {**video.channel_status(), "x": social.check_config()["twitter"]}


async def metrics(session, now):
    counts, scores = Counter(), Counter()
    rows = await session.execute(
        select(Decision.status, Decision.evidence).where(
            Decision.actor == growth.ACTOR,
            Decision.status.in_(["click", "demo", "lead"]),
            Decision.created_at >= now - timedelta(days=30),
        )
    )
    for kind, data in rows:
        source = data["source"]
        counts[source, kind] += 1
        if data.get("idea") is not None:
            scores[source, data["idea"]] += {"click": 1, "demo": 4, "lead": 8}[kind]
    return counts, scores


async def dispatch(factory, row_id):
    async with factory() as s:
        row = await s.get(Decision, row_id, with_for_update=True)
        post = row.evidence
        if post["state"] != "scheduled":
            return
        row.evidence = {**post, "state": "publishing"}
        await s.commit()
    state = "failed"
    try:
        media = None
        if post["source"] not in {"facebook", "x"}:
            clip = await asyncio.to_thread(render, post["frames"])
            async with factory() as s:
                asset = growth.event("clip", {"data": base64.b64encode(clip).decode()})
                s.add(asset)
                await s.flush()
                media = f"{growth.SITE}/growth-media/{asset.id}.mp4"
                await s.commit()
        result = await publish(post, media)
        if result.get("success"):
            state = "submitted"
    except Exception as exc:
        LOG.warning("Growth publishing failed (%s)", type(exc).__name__)
    async with factory() as s:
        row = await s.get(Decision, row_id)
        row.evidence = {**post, "state": state}
        await s.commit()


async def tick(factory, now=None):
    now = now or datetime.now(leads.RIYADH)
    async with factory() as s:
        settings = await s.get(Decision, growth.key("settings"))
        config = settings.evidence if settings else {}
        _, scores = await metrics(s, now)
        await s.execute(
            delete(Decision).where(
                Decision.actor == growth.ACTOR,
                Decision.status == "clip",
                Decision.created_at < now - timedelta(days=2),
            )
        )
        await s.commit()
    channels = connected()
    for source in growth.CHANNELS:
        identity = f"{now.date()}/{source}"
        async with factory() as s:
            row = await s.get(Decision, growth.key(identity))
            if not row:
                post = plan(now.date(), source, scores)
                recent = (
                    await s.scalars(
                        select(Decision.evidence).where(
                            Decision.actor == growth.ACTOR,
                            Decision.status == "post",
                            Decision.created_at >= now - timedelta(days=30),
                        )
                    )
                ).all()
                if any(p["text"] == post["text"] for p in recent):
                    post = plan(now.date(), source, Counter())
                if any(p["reply"] and p["reply"] == post["reply"] for p in recent):
                    post["reply"] = ""
                if any(p["text"] == post["text"] for p in recent):
                    post["state"] = "duplicate"
                row = growth.event("post", post, identity)
                s.add(row)
                try:
                    await s.commit()
                except IntegrityError:
                    continue
            else:
                post = row.evidence
        if config.get("publish") and channels[source]["configured"] and now.hour == post["hour"]:
            await dispatch(factory, growth.key(identity))
    if config.get("hunt"):
        async with factory() as s:
            identity = f"hunt/{now.date()}/{now.hour}"
            if await s.get(Decision, growth.key(identity)):
                return
            s.add(growth.event("hunt", {}, identity))
            try:
                await s.commit()
            except IntegrityError:
                return
        await growth.discover(factory, int(now.timestamp() // 3600))

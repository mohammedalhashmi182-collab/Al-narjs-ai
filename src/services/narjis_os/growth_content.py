"""Riyadh calendar for the daily 8-part suspense film and one durable claim per part/account."""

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
from src.services.heavy_tasks import heavy_task

from . import growth, leads
from .growth_film import X_FINALE, HOOKS, PART_HOURS, PARTS, STORIES, part_at, slot_start

# Kept for attribution: the ?idea= of each story link is its index in STORIES.
SCENES = STORIES

LOG = logging.getLogger(__name__)


CTA_FINAL = "كلّمنا واتساب 0540799266 أو زور alnarjisai.com"
NEXT = "ترقّب البارت الجاي بعد 3 ساعات ⏳"
FINALE = "خلصت القصة ✅ وبكرة قصة جديدة"


def choose_story(day, learning=None):
    """The day's film: rotate through the stories, unless reviews retired one or crowned a winner."""
    learning = learning or {}
    retired = set(learning.get("retired_stories", ()))
    pool = [i for i in range(len(STORIES)) if i not in retired] or list(range(len(STORIES)))
    idea = pool[day.toordinal() % len(pool)]
    best = learning.get("best_story")
    if best is not None and best in pool and day.toordinal() % 3 == 0:
        idea = best
    return idea


def choose_hook(day, part, source, learning=None):
    """Hook variant for this part/platform, skipping variants the review log flagged as weak."""
    weak = set((learning or {}).get("weak_hooks", ()))
    variant = (day.toordinal() + part + growth.CHANNELS.index(source)) % 2
    if source in (learning or {}).get("weak_platforms", ()):
        # A platform that keeps bringing nothing gets the other hook style for this part.
        variant = 1 - variant
    if f"{source}:{part}:{variant}" in weak and f"{source}:{part}:{1 - variant}" not in weak:
        variant = 1 - variant
    return variant


def x_weight(text):
    """X counts every link as 23 characters and emoji as 2."""
    import re

    total = 0
    for piece in re.split(r"(https://\S+)", text):
        if piece.startswith("https://"):
            total += 23
        else:
            total += sum(2 if ord(ch) >= 0x2300 else 1 for ch in piece)
    return total


def plan(day, source, performance, part=1, learning=None, story=None):
    part = min(max(int(part), 1), PARTS)
    # story locks parts 2-8 to the film that opened the day in part 1.
    idea = story if story is not None else choose_story(day, learning)
    if story is None and performance and performance[source, idea] == 0:
        ranked = sorted(range(len(STORIES)), key=lambda i: -performance[source, i])
        if performance[source, ranked[0]] > 0 and day.toordinal() % 3 == 0:
            idea = ranked[0]
    story = STORIES[idea]
    beat, cliff = story["parts"][part - 1]
    variant = choose_hook(day, part, source, learning)
    hook = HOOKS[part - 1][variant]
    label = f"🎬 {story['title']} | البارت {part} من {PARTS}"
    url = f"{growth.SITE}/try-demo?src={source}&idea={idea}"
    tail = FINALE if part == PARTS else NEXT
    if part == PARTS:
        frames = [label, beat, cliff, CTA_FINAL]
        text = "\n".join([label, beat, cliff, story["keywords"], CTA_FINAL, tail]) + "\n" + url
    else:
        frames = [label, f"{hook} {beat}", cliff, tail]
        text = "\n".join([label, f"{hook} {beat}", cliff, story["keywords"], tail]) + "\n" + url
    reply = ""
    if source == "x":
        head = f"🎬 البارت {part}/{PARTS} | {story['title']}"
        if part == PARTS:
            finale = X_FINALE[story["key"]]
            text = f"{head}\n{finale}\n{CTA_FINAL}\n{url}"
            if x_weight(text) > 280:
                text = f"🎬 البارت {part}/{PARTS}\n{finale}\n{CTA_FINAL}\n{url}"
            reply = f"{story['keywords']}\n{cliff}\nالنرجس: 39 وكيل في 9 أقسام."
        else:
            text = f"{head}\n{hook} {beat}\n{cliff}\n{NEXT}\n{url}"
            for shorter in (
                f"{head}\n{beat}\n{cliff}\n{NEXT}\n{url}",
                f"🎬 البارت {part}/{PARTS}\n{beat}\n{cliff}\n{NEXT}\n{url}",
                f"🎬 البارت {part}/{PARTS}\n{cliff}\n{beat}\n{url}",
            ):
                if x_weight(text) <= 280:
                    break
                text = shorter
            reply = f"{story['keywords']}\nشوف كيف النرجس تحلها في آخر القصة 👇"
    return dict(
        source=source,
        idea=idea,
        story=story["key"],
        part=part,
        parts=PARTS,
        hook=variant,
        text=text,
        reply=reply,
        frames=frames,
        day=day.isoformat(),
        hour=PART_HOURS[part - 1],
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
                (360, 185), "النرجس  /  فلم اليوم التشويقي", font=small, anchor="mm", fill="#92EFE1"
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
        # Keep the encode inside the 512Mi web instance. The old ``-vf fps=25``
        # filter buffered frames and pushed the ffmpeg child alone to ~458MiB;
        # ``-r 25`` writes the same 25fps slideshow without that buffer.
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-framerate",
                "1/6",
                "-i",
                "%d.png",
                "-r",
                "25",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-tune",
                "stillimage",
                "-threads",
                "1",
                "-x264-params",
                "ref=1:bframes=0:rc-lookahead=0:sync-lookahead=0",
                "-crf",
                "28",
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
    clip = None
    media = None
    try:
        if post["source"] not in {"facebook", "x"}:
            # ffmpeg encode is the heaviest job here: never beside PDF/OCR/docgen.
            async with heavy_task():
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
        media = None
        clip = None
    except Exception as exc:
        LOG.warning("Growth publishing failed (%s)", type(exc).__name__)
    finally:
        from src.services.memory_release import release_memory

        release_memory()
    async with factory() as s:
        row = await s.get(Decision, row_id)
        row.evidence = {**post, "state": state}
        await s.commit()


OPPORTUNITY_KINDS = ("click", "demo", "lead")
WEAK_AFTER = 2  # a hook/story is swapped out after this many reviewed parts with no opportunity


async def learning_state(session):
    """What the review log learned: weak hooks, weak platforms, retired stories, best story."""
    rows = (
        await session.scalars(
            select(Decision.evidence)
            .where(Decision.actor == growth.ACTOR, Decision.status == "review")
            .order_by(Decision.created_at.desc())
            .limit(400)
        )
    ).all()
    weak_hooks, platforms, stories = Counter(), Counter(), Counter()
    story_hits = Counter()
    for r in rows:
        if r.get("underperforming_hook"):
            weak_hooks[r["underperforming_hook"]] += 1
        if r.get("underperforming_platform"):
            platforms[r["underperforming_platform"]] += 1
        story_hits[r["idea"]] += r.get("opportunities", 0)
        if not r.get("opportunities"):
            stories[r["idea"]] += 1
    totals = Counter(story_hits)
    totals.update(stories)
    retired = [i for i, misses in stories.items() if misses >= WEAK_AFTER * PARTS and not story_hits[i]]
    best = max(story_hits, key=story_hits.get) if story_hits and max(story_hits.values()) > 0 else None
    return {
        "weak_hooks": sorted(k for k, n in weak_hooks.items() if n >= 1),
        "weak_platforms": sorted(k for k, n in platforms.items() if n >= WEAK_AFTER),
        "retired_stories": retired,
        "best_story": best,
        "reviews": len(rows),
    }


async def _window_results(session, source, idea, start, end):
    counts = Counter()
    rows = await session.execute(
        select(Decision.status, Decision.evidence).where(
            Decision.actor == growth.ACTOR,
            Decision.status.in_(OPPORTUNITY_KINDS),
            Decision.created_at >= start,
            Decision.created_at < end,
        )
    )
    for kind, data in rows:
        if data.get("source") == source and data.get("idea") in (None, idea):
            counts[kind] += 1
    return counts


async def review_part(factory, day, part, now):
    """Close the 3-hour window of one part: log results per platform and flag weak hooks."""
    from datetime import UTC

    start = slot_start(day, part)
    end = start + timedelta(hours=3)
    if now < end:
        return []
    written = []
    for source in growth.CHANNELS:
        identity = f"review/{day}/{part}/{source}"
        async with factory() as s:
            if await s.get(Decision, growth.key(identity)):
                continue
            row = await s.get(Decision, growth.key(f"{day}/{part}/{source}"))
            if not row:
                continue
            post = row.evidence
            # SQLite stores naive UTC; compare in UTC.
            counts = await _window_results(
                s, source, post["idea"], start.astimezone(UTC), end.astimezone(UTC)
            )
            opportunities = sum(counts.values())
            leads_n = counts["lead"] + counts["demo"]
            previous = (
                await s.scalars(
                    select(Decision.evidence)
                    .where(Decision.actor == growth.ACTOR, Decision.status == "review")
                    .order_by(Decision.created_at.desc())
                    .limit(400)
                )
            ).all()
            earlier = [
                p for p in previous if p.get("source") == source and p.get("day") == str(day)
            ]
            before = sum(p.get("opportunities", 0) for p in earlier)
            last = max(earlier, key=lambda p: p["part"], default=None)
            # Only a part that really went out can be judged on its hook.
            weak = opportunities == 0 and post.get("state") == "submitted"
            hook_key = f"{source}:{part}:{post.get('hook', 0)}"
            changed = []
            if weak:
                changed.append(f"الخطّاف {post.get('hook', 0) + 1} للبارت {part} على {source} ما جاب فرص؛ بينبدل في الدورة الجاية")
            elif post.get("state") == "submitted":
                changed.append(f"البارت {part} على {source} جاب {opportunities} فرصة؛ يثبت نفس الأسلوب")
            if last is not None and last.get("hook") != post.get("hook", 0):
                changed.append(
                    f"الخطّاف تبدّل من {last.get('hook', 0) + 1} إلى {post.get('hook', 0) + 1} بعد مراجعة البارت السابق"
                )
            if post.get("state") != "submitted":
                changed.append(f"حالة النشر: {post.get('state')}")
            entry = {
                "day": str(day),
                "part": part,
                "hour": PART_HOURS[part - 1],
                "source": source,
                "idea": post["idea"],
                "story": post.get("story"),
                "hook": post.get("hook", 0),
                "state": post.get("state"),
                "clicks": counts["click"],
                "demos": counts["demo"],
                "leads": counts["lead"],
                "opportunities": opportunities,
                "generated_opportunity": opportunities > 0,
                "generated_lead": leads_n > 0,
                "earlier_today_on_platform": before,
                "changed": changed,
                "underperforming_hook": hook_key if weak else None,
                "underperforming_platform": source if weak else None,
                "swap_next_cycle": bool(weak),
                "reviewed_at": now.isoformat(),
            }
            s.add(growth.event("review", entry, identity))
            try:
                await s.commit()
            except IntegrityError:
                continue
            written.append(entry)
    return written


async def review_due(factory, now):
    """Review every part whose 3-hour window has closed (today's earlier parts and yesterday's)."""
    out = []
    today = now.date()
    yesterday = today - timedelta(days=1)
    for part in range(1, PARTS + 1):
        out += await review_part(factory, yesterday, part, now)
        if now >= slot_start(today, part) + timedelta(hours=3):
            out += await review_part(factory, today, part, now)
    return out


async def tick(factory, now=None):
    now = now or datetime.now(leads.RIYADH)
    if now.tzinfo is None:
        now = now.replace(tzinfo=leads.RIYADH)
    else:
        now = now.astimezone(leads.RIYADH)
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
    await review_due(factory, now)
    async with factory() as s:
        learning = await learning_state(s)
    part = part_at(now.hour)
    channels = connected()
    for source in growth.CHANNELS:
        identity = f"{now.date()}/{part}/{source}"
        async with factory() as s:
            row = await s.get(Decision, growth.key(identity))
            if not row:
                locked = None
                if part > 1:
                    for src in (source, "tiktok"):
                        first = await s.get(Decision, growth.key(f"{now.date()}/1/{src}"))
                        if first is not None:
                            locked = first.evidence["idea"]
                            break
                post = plan(now.date(), source, scores, part, learning, locked)
                recent = (
                    await s.scalars(
                        select(Decision.evidence).where(
                            Decision.actor == growth.ACTOR,
                            Decision.status == "post",
                            Decision.created_at >= now - timedelta(days=30),
                        )
                    )
                ).all()
                if any(p["reply"] and p["reply"] == post["reply"] for p in recent):
                    post["reply"] = ""
                row = growth.event("post", post, identity)
                s.add(row)
                try:
                    await s.commit()
                except IntegrityError:
                    continue
            else:
                post = row.evidence
        live = slot_start(now.date(), part) <= now < slot_start(now.date(), part) + timedelta(hours=3)
        if config.get("publish") and channels[source]["configured"] and live:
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

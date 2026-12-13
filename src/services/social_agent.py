"""Social media agent: Arabic ad posts + a weekly posting schedule, saved as drafts.

Deterministic copy built from the live catalog (prices, agent counts), so a post
can never quote a price or a result that is not real. Nothing is published:
rows land in ``automation_social_posts`` with status ``draft`` for the owner.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.automation import SocialPostDraft
from src.services import catalog

RIYADH = ZoneInfo("Asia/Riyadh")
BASE_TAGS = ["#النرجس_للذكاء_الاصطناعي", "#رؤية_2030", "#ريادة_الأعمال", "#السعودية"]

# (weekday 0=Mon, local hour, platform, theme, plan) — Saudi evening peak, Fri lighter.
WEEKLY_SLOTS: tuple[tuple[int, int, str, str, str | None], ...] = (
    (6, 20, "instagram", "problem_solution", "bidaya"),  # Sunday
    (0, 21, "linkedin", "vision2030", None),               # Monday
    (1, 20, "x", "plan_spotlight", "bidaya"),              # Tuesday
    (2, 21, "instagram", "how_it_works", None),            # Wednesday
    (3, 20, "tiktok", "plan_spotlight", "numuw"),          # Thursday
    (4, 16, "x", "addon", None),                           # Friday (after prayers)
    (5, 21, "linkedin", "plan_spotlight", "sharikat"),     # Saturday
)


def _sar(halalas: int) -> str:
    return f"{halalas // 100:,}"


def compose_post(theme: str, plan_key: str | None = None) -> str:
    link = "alnarjisai.com"
    if theme == "plan_spotlight" and plan_key in catalog.PACKAGES:
        pkg = catalog.PACKAGES[plan_key]
        return (f"باقة «{pkg['name']}» 🌟\n"
                f"{_sar(pkg['amount'])} ريال شهرياً، أو {_sar(catalog.plan_amount(plan_key, 'annual'))} ريال سنوياً.\n"
                f"تشمل {pkg['limits']['conversations']:,} محادثة شهرياً، ورسوم ميتا حتى {pkg['limits']['meta_cap'] // 100} ريال.\n"
                f"اكتب لنا مشكلتك ويرشّح لك الرئيس التنفيذي الباقة المناسبة.\n{link}")
    if theme == "problem_solution":
        pkg = catalog.PACKAGES[plan_key or catalog.PACKAGE_ORDER[0]]
        return ("ردود العملاء متأخرة؟ المحتوى متقطّع؟ الإعلانات ما تجيب نتيجة؟ 🤔\n"
                f"ابدأ بباقة «{pkg['name']}» بـ {_sar(pkg['amount'])} ريال شهرياً.\n"
                f"وصف مشكلتك بكلماتك على {link}")
    if theme == "vision2030":
        prices = "، ".join(
            f"«{catalog.PACKAGES[k]['name']}» {_sar(catalog.PACKAGES[k]['amount'])} ريال"
            for k in catalog.PACKAGE_ORDER
        )
        return ("التحول الرقمي من مستهدفات رؤية 2030 🇸🇦\n"
                "في «النرجس» نوفّر للمنشآت الصغيرة والمتوسطة اشتراكاً بالعربي وفاتورة.\n"
                f"الباقات: {prices} شهرياً.\n{link}")
    if theme == "how_it_works":
        return ("كيف نشتغل؟ 3 خطوات:\n1️⃣ تكتب مشكلتك بكلماتك\n2️⃣ الرئيس التنفيذي يشخّصها ويرشّح الباقة\n"
                f"3️⃣ تشترك ونبدأ التجهيز\nجرّبها الحين على {link}")
    if theme == "addon":
        add = _sar(catalog.ADDON_AGENT["amount"])
        return (f"فريقك يحتاج يد زيادة؟ 💪 أضف أي وكيل ذكاء اصطناعي لباقتك بـ {add} ريال شهرياً فقط، بدون تغيير باقتك.\n{link}")
    raise ValueError(f"unknown theme {theme}")


def week_start(today: date | None = None) -> date:
    """The coming Sunday (Saudi week start), or today if it is Sunday."""
    today = today or datetime.now(RIYADH).date()
    return today + timedelta(days=(6 - today.weekday()) % 7)


def weekly_schedule(start: date | None = None) -> list[dict]:
    start = start or week_start()
    out = []
    for weekday, hour, platform, theme, plan in WEEKLY_SLOTS:
        day = start + timedelta(days=(weekday - 6) % 7)
        local = datetime.combine(day, time(hour, 0), tzinfo=RIYADH)
        out.append({
            "platform": platform, "theme": theme, "plan_key": plan,
            "scheduled_for": local.astimezone(UTC), "local_time": local.strftime("%A %Y-%m-%d %H:%M"),
            "text": compose_post(theme, plan), "hashtags": list(BASE_TAGS),
        })
    return sorted(out, key=lambda r: r["scheduled_for"])


async def generate_week(session: AsyncSession, start: date | None = None) -> list[SocialPostDraft]:
    """Save one week of posts as drafts (idempotent per slot time + platform)."""
    rows = []
    for item in weekly_schedule(start):
        existing = (await session.execute(select(SocialPostDraft).where(
            SocialPostDraft.scheduled_for == item["scheduled_for"], SocialPostDraft.platform == item["platform"]
        ))).scalars().first()
        if existing is not None:
            rows.append(existing)
            continue
        from src.services.narjis_os import critic

        held = critic.review("post", item["text"])
        post = SocialPostDraft(platform=item["platform"], plan_key=item["plan_key"], theme=item["theme"],
                               text=item["text"], hashtags=item["hashtags"], scheduled_for=item["scheduled_for"],
                               status="held" if held else "draft")
        session.add(post)
        rows.append(post)
    await session.flush()
    return rows


def post_to_dict(p: SocialPostDraft) -> dict:
    return {"id": str(p.id), "platform": p.platform, "plan_key": p.plan_key, "theme": p.theme, "text": p.text,
            "hashtags": p.hashtags or [], "status": p.status,
            "scheduled_for": p.scheduled_for.isoformat() if p.scheduled_for else None}


PUBLISHABLE_PLATFORMS = frozenset({"linkedin", "x", "facebook", "telegram", "bluesky", "mastodon",
                                  "instagram", "youtube", "tiktok"})
# Media platforms: Instagram/YouTube/TikTok cannot take a text-only post.
MEDIA_PLATFORMS = frozenset({"instagram", "youtube", "tiktok"})
DEFAULT_MEDIA_ENV = {"instagram": ("SOCIAL_DEFAULT_IMAGE_URL", "SOCIAL_DEFAULT_VIDEO_URL"),
                     "youtube": ("SOCIAL_DEFAULT_VIDEO_URL",), "tiktok": ("SOCIAL_DEFAULT_VIDEO_URL",)}


async def publish_approved(post: SocialPostDraft) -> dict:
    """Publish one owner-approved draft. Refuses anything that is not approved."""
    if post.status != "approved":
        return {"published": False, "blocker_code": "approval_required", "status": post.status}
    from src.services.narjis_os import critic

    issues = critic.review("post", post.text or "")
    if issues:
        return {"published": False, "blocker_code": "critic_" + issues[0], "status": post.status}
    if post.platform not in PUBLISHABLE_PLATFORMS:
        return {
            "published": False,
            "blocker_code": "no_publisher",
            "platform": post.platform,
            "status": post.status,
        }
    from src.services import social_publisher

    tags = " ".join(post.hashtags or [])
    body = f"{post.text}\n{tags}".strip()
    if post.platform == "linkedin":
        result = await social_publisher.publish_to_linkedin(body, "https://alnarjisai.com")
    elif post.platform == "facebook":
        result = await social_publisher.publish_to_facebook(body, "https://alnarjisai.com")
    elif post.platform == "telegram":
        result = await social_publisher.publish_to_telegram(body)
    elif post.platform == "bluesky":
        result = await social_publisher.publish_to_bluesky(body)
    elif post.platform == "mastodon":
        result = await social_publisher.publish_to_mastodon(body)
    elif post.platform in MEDIA_PLATFORMS:
        result = await publish_media_channel(post.platform, body, default_media_url(post.platform))
    else:
        result = await social_publisher.publish_to_twitter(body)
    published = bool(result.get("success"))
    err = str(result.get("error") or "")
    return {
        "published": published,
        "blocker_code": "" if published else ("no_publisher" if err.endswith("_not_configured") else "provider_rejected"),
        "error": str(result.get("error") or "")[:300],
        "url": str(result.get("url") or ""),
        "status": "published" if published else post.status,
    }


def default_media_url(channel: str) -> str | None:
    for name in DEFAULT_MEDIA_ENV.get(channel, ()):
        url = os.environ.get(name, "").strip()
        if url:
            return url
    return None


async def publish_media_channel(channel: str, text: str, media_url: str | None, media_type: str | None = None) -> dict:
    """Post to Instagram / YouTube / TikTok. Inert (``*_not_configured``) until that channel's env vars exist."""
    from src.services import social_video_channels as vc

    if channel == "instagram":
        kind = media_type or ("video" if media_url and not os.environ.get("SOCIAL_DEFAULT_IMAGE_URL", "").strip()
                              and media_url == os.environ.get("SOCIAL_DEFAULT_VIDEO_URL", "").strip() else "image")
        return await vc.publish_to_instagram(text, media_url, kind)
    if channel == "youtube":
        title = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "النرجس للذكاء الاصطناعي")
        return await vc.publish_to_youtube(title, text, media_url)
    if channel == "tiktok":
        return await vc.publish_to_tiktok(text, media_url)
    return {"success": False, "error": "unknown_channel"}


def _media_publisher(channel: str):
    async def _pub(text: str, link: str | None = None) -> dict:
        return await publish_media_channel(channel, text, default_media_url(channel))

    return _pub


CROSS_POST_ACTOR = "narjis-social-post"


def configured_channels() -> list[str]:
    """Free organic channels the team may post to on its own: set by env vars only."""
    import os

    out = []
    if os.environ.get("FB_PAGE_ID") and os.environ.get("FB_PAGE_TOKEN"):
        out.append("facebook")
    if os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHANNEL_ID"):
        out.append("telegram")
    if os.environ.get("BLUESKY_HANDLE") and os.environ.get("BLUESKY_APP_PASSWORD"):
        out.append("bluesky")
    if os.environ.get("MASTODON_ACCESS_TOKEN"):
        out.append("mastodon")
    from src.services import social_video_channels

    for name, cfg in social_video_channels.channel_status().items():
        # A media channel only joins the daily cross-post when it is configured AND a default
        # public media file is set; otherwise every cycle would fail with "*_media_required".
        if name in MEDIA_PLATFORMS and cfg["configured"] and default_media_url(name):
            out.append(name)
    return out


async def cross_post(session: AsyncSession, now: datetime | None = None, publishers: dict | None = None) -> dict:
    """Owner rule (5 Dec 2026): free channels run by the agents. One catalogue-based, critic-checked post a day
    on each configured channel (Facebook Page, Telegram channel), taken from the week's due drafts. No ads, no spend."""
    from uuid import uuid4

    from src.models import Decision
    from src.services import social_publisher
    from src.services.narjis_os import critic, leads

    now = now or datetime.now(UTC)
    result: dict = {"channels": configured_channels(), "posted": []}
    if not result["channels"]:
        return result
    # Generate the week containing `now` (plus the previous one, so the 2-day due
    # window is covered early in the week) — not the coming week from the real
    # clock, which left cross_post with no due drafts on first run mid-week and
    # made the injected-`now` path depend on the wall-clock time of day.
    riyadh_today = now.astimezone(RIYADH).date()
    current_week = riyadh_today - timedelta(days=(riyadh_today.weekday() + 1) % 7)
    await generate_week(session, start=current_week - timedelta(days=7))
    await generate_week(session, start=current_week)
    done = (await session.execute(select(Decision).where(Decision.actor == CROSS_POST_ACTOR))).scalars().all()
    seen = {((d.evidence or {}).get("post"), (d.evidence or {}).get("channel")) for d in done}
    today = {(d.evidence or {}).get("channel") for d in done if leads.is_today((d.evidence or {}).get("at"), now)}
    due = (await session.execute(select(SocialPostDraft).where(
        SocialPostDraft.status.in_(("draft", "approved", "published")), SocialPostDraft.scheduled_for <= now,
        SocialPostDraft.scheduled_for >= now - timedelta(days=2)).order_by(SocialPostDraft.scheduled_for.desc()))).scalars().all()
    pubs = publishers or {"facebook": social_publisher.publish_to_facebook, "telegram": social_publisher.publish_to_telegram,
                          "bluesky": social_publisher.publish_to_bluesky, "mastodon": social_publisher.publish_to_mastodon}
    for media_channel in MEDIA_PLATFORMS:
        pubs.setdefault(media_channel, _media_publisher(media_channel))
    for channel in result["channels"]:
        if channel in today:
            continue
        for post in due:
            if (str(post.id), channel) in seen or critic.review("post", post.text or ""):
                continue
            body = f"{post.text}\n{' '.join(post.hashtags or [])}".strip()
            r = await pubs[channel](body, "https://alnarjisai.com")
            ok = bool(r.get("success"))
            if ok:
                session.add(Decision(id=uuid4(), decision="cross_post", actor=CROSS_POST_ACTOR, status="done",
                                     evidence={"post": str(post.id), "channel": channel, "at": now.isoformat(),
                                               "url": str(r.get("url") or ""), "id": str(r.get("id") or "")}))
                result["posted"].append({"channel": channel, "post": str(post.id)})
            else:
                result.setdefault("errors", []).append({"channel": channel, "error": str(r.get("error") or "")[:120]})
            break
    await session.flush()
    return result

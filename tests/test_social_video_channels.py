"""Instagram / YouTube / TikTok publishers: inert without env vars, correct official-API calls when set."""

from __future__ import annotations

import json

import httpx
import pytest

from src.services import social_agent, social_video_channels as vc

ALL_VARS = ("IG_USER_ID", "IG_ACCESS_TOKEN", "FB_PAGE_ID", "FB_PAGE_TOKEN", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
            "YOUTUBE_REFRESH_TOKEN", "TIKTOK_ACCESS_TOKEN", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET",
            "TIKTOK_REFRESH_TOKEN", "TIKTOK_PRIVACY_LEVEL", "SOCIAL_DEFAULT_IMAGE_URL", "SOCIAL_DEFAULT_VIDEO_URL",
            "TELEGRAM_CHANNEL_ID", "BLUESKY_HANDLE", "MASTODON_ACCESS_TOKEN")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ALL_VARS:
        monkeypatch.delenv(k, raising=False)


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(vc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))


async def test_all_media_publishers_are_inert_without_env(monkeypatch):
    def boom(request):
        raise AssertionError("no network call without credentials")

    _mock(monkeypatch, boom)
    assert (await vc.publish_to_instagram("x", "https://cdn.example.com/a.jpg"))["error"] == "instagram_not_configured"
    assert (await vc.publish_to_youtube("t", "d", "https://cdn.example.com/a.mp4"))["error"] == "youtube_not_configured"
    assert (await vc.publish_to_tiktok("x", "https://cdn.example.com/a.mp4"))["error"] == "tiktok_not_configured"
    st = vc.channel_status()
    assert st["instagram"]["missing"] == ["IG_USER_ID", "IG_ACCESS_TOKEN"]
    assert st["youtube"]["missing"] == ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]
    assert social_agent.configured_channels() == []


async def test_instagram_image_post_creates_container_then_publishes(monkeypatch):
    monkeypatch.setenv("IG_USER_ID", "1789")
    monkeypatch.setenv("FB_PAGE_TOKEN", "pagetok")  # the Page token is accepted as a fallback
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, request.content.decode()))
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "cont1"})
        if request.method == "GET":
            return httpx.Response(200, json={"status_code": "FINISHED"})
        return httpx.Response(200, json={"id": "media9"})

    _mock(monkeypatch, handler)
    r = await vc.publish_to_instagram("مرحبا", "https://cdn.example.com/a.jpg")
    assert r["success"] and r["id"] == "media9"
    assert calls[0][1] == "/v21.0/1789/media" and "image_url=https" in calls[0][2]
    assert calls[-1][1] == "/v21.0/1789/media_publish" and "creation_id=cont1" in calls[-1][2]


async def test_instagram_needs_a_public_https_media_url(monkeypatch):
    monkeypatch.setenv("IG_USER_ID", "1")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "t")
    assert (await vc.publish_to_instagram("x"))["error"] == "instagram_media_required"
    assert (await vc.publish_to_instagram("x", "http://localhost/a.jpg"))["error"] == "instagram_media_required"


async def test_youtube_refreshes_token_and_uploads_resumably(monkeypatch):
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "v")
    seen = []

    def handler(request):
        seen.append((request.method, str(request.url)))
        if "oauth2.googleapis.com" in str(request.url):
            return httpx.Response(200, json={"access_token": "at"})
        if request.url.host == "cdn.example.com":
            return httpx.Response(200, content=b"\x00\x00video", headers={"content-type": "video/mp4"})
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["snippet"]["title"] == "عنوان"
            return httpx.Response(200, headers={"location": "https://upload.example.com/session"})
        return httpx.Response(200, json={"id": "abc123"})

    _mock(monkeypatch, handler)
    r = await vc.publish_to_youtube("عنوان", "وصف", "https://cdn.example.com/v.mp4")
    assert r.get("success"), (r, seen)
    assert r["url"] == "https://www.youtube.com/watch?v=abc123"
    assert [m for m, _ in seen] == ["POST", "GET", "POST", "PUT"]


async def test_tiktok_direct_post_pulls_from_url_and_defaults_to_private(monkeypatch):
    monkeypatch.setenv("TIKTOK_ACCESS_TOKEN", "tt")
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        assert request.headers["authorization"] == "Bearer tt"
        return httpx.Response(200, json={"data": {"publish_id": "p1"}, "error": {"code": "ok"}})

    _mock(monkeypatch, handler)
    r = await vc.publish_to_tiktok("cap", "https://cdn.example.com/v.mp4")
    assert r["success"] and r["id"] == "p1"
    assert bodies[0]["post_info"]["privacy_level"] == "SELF_ONLY"
    assert bodies[0]["source_info"] == {"source": "PULL_FROM_URL", "video_url": "https://cdn.example.com/v.mp4"}


def test_media_channel_joins_autopilot_only_with_credentials_and_default_media(monkeypatch):
    monkeypatch.setenv("IG_USER_ID", "1")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "t")
    assert "instagram" not in social_agent.configured_channels()
    monkeypatch.setenv("SOCIAL_DEFAULT_IMAGE_URL", "https://cdn.example.com/a.jpg")
    assert "instagram" in social_agent.configured_channels()


async def test_approved_instagram_draft_uses_media_publisher(monkeypatch):
    from types import SimpleNamespace

    post = SimpleNamespace(status="approved", platform="instagram", text="منشور", hashtags=[])
    out = await social_agent.publish_approved(post)
    assert out["published"] is False and out["error"] == "instagram_not_configured"


@pytest.fixture
async def maker():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from src.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _owner_client(maker, owner=True):
    from src.core.owner_auth import make_session_token
    from src.main import app

    app.state.session_factory = maker
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                             cookies={"narjis_owner": make_session_token()} if owner else {})


async def test_owner_channel_endpoints_report_names_only_and_stay_inert(maker):
    async with _owner_client(maker, owner=False) as anon:
        assert (await anon.get("/api/owner/automation/social/channels")).status_code in (401, 403)
    async with _owner_client(maker) as api:
        r = await api.get("/api/owner/automation/social/channels")
        assert r.status_code == 200
        body = r.json()
        assert set(body["channels"]) == {"facebook", "instagram", "youtube", "tiktok"}
        assert body["channels"]["tiktok"]["configured"] is False and body["autopilot_channels"] == []
        p = await api.post("/api/owner/automation/social/channels/youtube/publish", json={"text": "فيديو"})
        assert p.status_code == 200 and p.json()["published"] is False
        assert p.json()["error"] == "youtube_not_configured"
        assert (await api.post("/api/owner/automation/social/channels/x/publish", json={"text": "a"})).status_code == 404

"""Organic posting to Instagram, YouTube and TikTok through their official free APIs.

Every publisher is inert until its own env vars are set: it returns
``{"success": False, "error": "<platform>_not_configured"}`` and makes no network call.
Nothing here spends money or runs ads.

Env vars (names only):
  Instagram  IG_USER_ID (the Instagram professional account id linked to the Facebook Page)
             + IG_ACCESS_TOKEN, or the Page token in FB_PAGE_TOKEN
  YouTube    YOUTUBE_CLIENT_ID + YOUTUBE_CLIENT_SECRET + YOUTUBE_REFRESH_TOKEN
             (Google Cloud OAuth client, YouTube Data API v3 enabled, scope youtube.upload)
  TikTok     TIKTOK_ACCESS_TOKEN (user token with scope video.publish), or
             TIKTOK_CLIENT_KEY + TIKTOK_CLIENT_SECRET + TIKTOK_REFRESH_TOKEN
             optional TIKTOK_PRIVACY_LEVEL (default SELF_ONLY; unaudited apps can only post privately)
"""

from __future__ import annotations

import asyncio
import os
import re
from urllib.parse import urlparse

import httpx

META_GRAPH = "https://graph.facebook.com/v21.0"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
TIKTOK_API = "https://open.tiktokapis.com/v2"
MAX_VIDEO_BYTES = 200 * 1024 * 1024
_PUBLIC_HOST = re.compile(r"^(?!localhost$)(?!.*\.local$)[a-z0-9.-]+\.[a-z]{2,}$")
_PRIVATE_IP = re.compile(r"^(127\.|10\.|192\.168\.|169\.254\.|0\.|172\.(1[6-9]|2\d|3[01])\.)")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def is_public_https_url(url: str | None) -> bool:
    """Only https URLs on a public hostname (the platforms fetch the media themselves)."""
    if not url:
        return False
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and bool(_PUBLIC_HOST.match(host)) and not _PRIVATE_IP.match(host)


def _err(resp: httpx.Response, prefix: str) -> str:
    detail = ""
    try:
        j = resp.json() or {}
        e = j.get("error")
        if isinstance(e, dict):
            detail = str(e.get("message") or e.get("code") or "")
        elif isinstance(e, str):
            detail = e
    except ValueError:
        detail = ""
    return f"{prefix}_http_{resp.status_code}" + (f": {detail[:160]}" if detail else "")


# --------------------------------------------------------------------------- config (names only)

def instagram_config() -> dict:
    missing = [] if _env("IG_USER_ID") else ["IG_USER_ID"]
    if not (_env("IG_ACCESS_TOKEN") or _env("FB_PAGE_TOKEN")):
        missing.append("IG_ACCESS_TOKEN")
    return {"configured": not missing, "missing": missing}


def youtube_config() -> dict:
    names = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
    missing = [n for n in names if not _env(n)]
    return {"configured": not missing, "missing": missing}


def tiktok_config() -> dict:
    if _env("TIKTOK_ACCESS_TOKEN"):
        return {"configured": True, "missing": []}
    names = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REFRESH_TOKEN")
    missing = [n for n in names if not _env(n)]
    return {"configured": not missing, "missing": missing}


def facebook_config() -> dict:
    missing = [n for n in ("FB_PAGE_ID", "FB_PAGE_TOKEN") if not _env(n)]
    return {"configured": not missing, "missing": missing}


def channel_status() -> dict[str, dict]:
    return {"facebook": facebook_config(), "instagram": instagram_config(),
            "youtube": youtube_config(), "tiktok": tiktok_config()}


# --------------------------------------------------------------------------- Instagram (Graph API)

async def publish_to_instagram(caption: str, media_url: str | None = None, media_type: str = "image") -> dict:
    """Publish one image or Reel on the Instagram professional account (Content Publishing API).

    Instagram has no text-only posts: a public https image_url (JPEG) or video_url is required.
    """
    if not instagram_config()["configured"]:
        return {"success": False, "error": "instagram_not_configured"}
    if not is_public_https_url(media_url):
        return {"success": False, "error": "instagram_media_required"}
    ig_id = _env("IG_USER_ID")
    token = _env("IG_ACCESS_TOKEN") or _env("FB_PAGE_TOKEN")
    create: dict[str, str] = {"caption": (caption or "").strip()[:2200], "access_token": token}
    if media_type == "video":
        create.update(media_type="REELS", video_url=media_url or "")
    else:
        create["image_url"] = media_url or ""
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(f"{META_GRAPH}/{ig_id}/media", data=create)
            if r.status_code != 200:
                return {"success": False, "error": _err(r, "instagram_container")}
            container = str((r.json() or {}).get("id") or "")
            if not container:
                return {"success": False, "error": "instagram_no_container"}
            for attempt in range(12):  # videos (Reels) are processed asynchronously before publishing
                st = await client.get(f"{META_GRAPH}/{container}", params={"fields": "status_code", "access_token": token})
                code = str((st.json() or {}).get("status_code") or "") if st.status_code == 200 else ""
                if code in ("", "FINISHED"):
                    break
                if code == "ERROR":
                    return {"success": False, "error": "instagram_media_processing_error"}
                if attempt == 11:
                    return {"success": False, "error": "instagram_media_still_processing"}
                await asyncio.sleep(5)
            p = await client.post(f"{META_GRAPH}/{ig_id}/media_publish",
                                  data={"creation_id": container, "access_token": token})
    except httpx.HTTPError as exc:
        return {"success": False, "error": type(exc).__name__}
    if p.status_code != 200:
        return {"success": False, "error": _err(p, "instagram_publish")}
    media_id = str((p.json() or {}).get("id") or "")
    return {"success": bool(media_id), "id": media_id, "url": ""}


# --------------------------------------------------------------------------- YouTube (Data API v3)

async def _google_access_token(client: httpx.AsyncClient) -> tuple[str, str]:
    r = await client.post(GOOGLE_TOKEN_URL, data={
        "client_id": _env("YOUTUBE_CLIENT_ID"), "client_secret": _env("YOUTUBE_CLIENT_SECRET"),
        "refresh_token": _env("YOUTUBE_REFRESH_TOKEN"), "grant_type": "refresh_token"})
    if r.status_code != 200:
        return "", _err(r, "youtube_oauth")
    return str((r.json() or {}).get("access_token") or ""), ""


async def _download(client: httpx.AsyncClient, url: str) -> tuple[bytes, str]:
    async with client.stream("GET", url, follow_redirects=True) as r:
        if r.status_code != 200:
            return b"", f"media_download_http_{r.status_code}"
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) > MAX_VIDEO_BYTES:
                return b"", "media_too_large"
        return bytes(buf), ""


async def publish_to_youtube(title: str, description: str = "", video_url: str | None = None,
                             privacy: str = "public") -> dict:
    """Upload one video to the channel (resumable upload). YouTube has no text-only posts."""
    if not youtube_config()["configured"]:
        return {"success": False, "error": "youtube_not_configured"}
    if not is_public_https_url(video_url):
        return {"success": False, "error": "youtube_video_required"}
    privacy = privacy if privacy in ("public", "unlisted", "private") else "private"
    meta = {"snippet": {"title": (title or "Al Narjis").strip()[:100], "description": (description or "")[:4900],
                        "categoryId": "28"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            token, err = await _google_access_token(client)
            if not token:
                return {"success": False, "error": err or "youtube_oauth_failed"}
            video, derr = await _download(client, video_url or "")
            if derr:
                return {"success": False, "error": derr}
            init = await client.post(YOUTUBE_UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                                     headers={"Authorization": f"Bearer {token}",
                                              "X-Upload-Content-Type": "video/*",
                                              "X-Upload-Content-Length": str(len(video))}, json=meta)
            if init.status_code != 200 or not init.headers.get("location"):
                return {"success": False, "error": _err(init, "youtube_init")}
            up = await client.put(init.headers["location"], content=video,
                                  headers={"Authorization": f"Bearer {token}", "Content-Type": "video/*"})
    except httpx.HTTPError as exc:
        return {"success": False, "error": type(exc).__name__}
    if up.status_code not in (200, 201):
        return {"success": False, "error": _err(up, "youtube_upload")}
    vid = str((up.json() or {}).get("id") or "")
    return {"success": bool(vid), "id": vid, "url": f"https://www.youtube.com/watch?v={vid}" if vid else ""}


# --------------------------------------------------------------------------- TikTok (Content Posting API)

async def _tiktok_token(client: httpx.AsyncClient) -> tuple[str, str]:
    if _env("TIKTOK_ACCESS_TOKEN"):
        return _env("TIKTOK_ACCESS_TOKEN"), ""
    r = await client.post(f"{TIKTOK_API}/oauth/token/", data={
        "client_key": _env("TIKTOK_CLIENT_KEY"), "client_secret": _env("TIKTOK_CLIENT_SECRET"),
        "grant_type": "refresh_token", "refresh_token": _env("TIKTOK_REFRESH_TOKEN")},
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    tok = str((r.json() or {}).get("access_token") or "") if r.status_code == 200 else ""
    return tok, "" if tok else _err(r, "tiktok_oauth")


async def publish_to_tiktok(caption: str, video_url: str | None = None) -> dict:
    """Direct-post one video from a public https URL (PULL_FROM_URL; the URL's domain must be verified
    in the TikTok developer app). Unaudited apps can only post SELF_ONLY (private)."""
    if not tiktok_config()["configured"]:
        return {"success": False, "error": "tiktok_not_configured"}
    if not is_public_https_url(video_url):
        return {"success": False, "error": "tiktok_video_required"}
    privacy = _env("TIKTOK_PRIVACY_LEVEL") or "SELF_ONLY"
    if privacy not in ("SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR"):
        privacy = "SELF_ONLY"
    body = {"post_info": {"title": (caption or "").strip()[:2200], "privacy_level": privacy},
            "source_info": {"source": "PULL_FROM_URL", "video_url": video_url}}
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            token, err = await _tiktok_token(client)
            if not token:
                return {"success": False, "error": err}
            r = await client.post(f"{TIKTOK_API}/post/publish/video/init/", json=body,
                                  headers={"Authorization": f"Bearer {token}",
                                           "Content-Type": "application/json; charset=UTF-8"})
    except httpx.HTTPError as exc:
        return {"success": False, "error": type(exc).__name__}
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    code = str(((j or {}).get("error") or {}).get("code") or "")
    if r.status_code != 200 or code not in ("", "ok"):
        return {"success": False, "error": f"tiktok_http_{r.status_code}" + (f": {code}" if code else "")}
    pid = str(((j or {}).get("data") or {}).get("publish_id") or "")
    return {"success": bool(pid), "id": pid, "url": ""}

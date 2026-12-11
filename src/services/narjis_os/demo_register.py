"""Register one customer demo for an external caller (Al-Qareen).

``POST /api/demo/bot`` checks the platform ``CRON_SECRET`` (header
``x-cron-secret``) and calls ``bot_factory.build``. The same company and
source URL return the existing slug. The body, the secret, and query
tokens are not logged. Nothing here is fetched from the network.

An optional ``showcase`` carries the copy Al-Qareen's quality checker passed for this prospect;
when it validates, ``/demo/bot/<slug>`` shows the approved demo layout (``bot_showcase.html``).
Registering again with a showcase updates it on the same slug.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from src.services.client_brand import HEX_RE, BrandFetchError, normalize_url
from src.utils.net import client_ip
from src.utils.rate_limit import SlidingWindowLimiter

PUBLIC_ORIGIN = "https://alnarjisai.com"
MAX_BODY_BYTES = 64_000
MAX_PAGE_CHARS = 12_000

# Lookups are cheap and idempotent; creating a demo indexes a page, so new
# builds have a separate, tighter window.
ip_limiter = SlidingWindowLimiter(max_requests=120, window_seconds=600)
build_limiter = SlidingWindowLimiter(max_requests=60, window_seconds=3600)

_locks: dict[str, asyncio.Lock] = {}
_locks_guard = asyncio.Lock()
_NO_STORE = {"Cache-Control": "no-store"}


class DemoBotIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    company_name: str = Field(min_length=1, max_length=80)
    source_url: str = Field(min_length=4, max_length=300)
    page_text: str = Field(min_length=40, max_length=MAX_PAGE_CHARS)
    language: str = Field(default="ar", pattern="^(ar|en)$")
    brand_color: str | None = Field(default=None, max_length=32)
    logo_url: str | None = Field(default=None, max_length=300)
    showcase: dict | None = None


def reset_limits() -> None:
    ip_limiter.reset()
    build_limiter.reset()


def rate_limit(request: Request) -> None:
    ok, retry = ip_limiter.check(f"{client_ip(request)}:/api/demo/bot")
    if not ok:
        raise HTTPException(
            status_code=429,
            detail={"error": "Too many requests", "retry_after_seconds": retry},
            headers={"Retry-After": str(retry)},
        )


def _limit_build() -> None:
    ok, retry = build_limiter.check("demo-register-build")
    if not ok:
        raise HTTPException(
            status_code=429,
            detail={"error": "Too many requests", "retry_after_seconds": retry},
            headers={"Retry-After": str(retry)},
        )


def _host_blocked(host: str) -> bool:
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        return True
    if host.endswith((".localhost", ".local", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not ip.is_global


def _canon(raw: str) -> str | None:
    """Public http(s) URL: lower host, www folded, no query, no fragment."""
    try:
        normalized = normalize_url((raw or "").strip())
    except (BrandFetchError, ValueError):
        return None
    parts = urlsplit(normalized)
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or _host_blocked(host):
        return None
    path = (parts.path or "").rstrip("/")
    url = f"{parts.scheme}://{host}{path}"
    if len(url) > 300:
        return None
    return url


def _source_key(raw: str) -> str:
    url = _canon(raw)
    if not url:
        return ""
    parts = urlsplit(url)
    return f"{parts.hostname}{parts.path}"


def _company_key(name: str) -> str:
    return " ".join((name or "").split()).casefold()[:80]


def _require_url(raw: str, code: str) -> str:
    url = _canon(raw)
    if not url:
        raise HTTPException(422, code)
    return url


def _company(raw: str) -> str:
    name = " ".join(raw.replace("\x00", "").split())
    if not 2 <= len(name) <= 80:
        raise HTTPException(422, "company_name")
    return name


def _page(raw: str) -> str:
    text = raw.replace("\x00", "").strip()
    if not 40 <= len(text) <= MAX_PAGE_CHARS:
        raise HTTPException(422, "page_text")
    return text


def _color(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    color = raw.strip()
    if HEX_RE.fullmatch(color) is None:
        raise HTTPException(422, "bad_color")
    return color


async def _payload(request: Request) -> dict:
    declared = request.headers.get("content-length") or ""
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise HTTPException(413, "body_too_large")
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(413, "body_too_large")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(422, "bad_json") from None
    if not isinstance(data, dict):
        raise HTTPException(422, "bad_json")
    return data


def _model(payload: dict) -> DemoBotIn:
    try:
        return DemoBotIn.model_validate(payload)
    except ValidationError:
        raise HTTPException(422, "invalid_input") from None


async def _lock_for(key: str) -> asyncio.Lock:
    async with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            if len(_locks) > 400:
                for stale in [k for k, item in _locks.items() if not item.locked()]:
                    _locks.pop(stale, None)
            lock = asyncio.Lock()
            _locks[key] = lock
        return lock


async def _existing(session, *, source_url: str, company_name: str) -> str | None:
    from src.models import ClientProject
    from src.services.narjis_os import bot_factory

    want_url = _source_key(source_url)
    want_company = _company_key(company_name)
    if not want_url or not want_company:
        return None
    rows = (await session.execute(select(ClientProject).where(
        ClientProject.status == "demo",
        ClientProject.email.like(f"{bot_factory.EMAIL_PREFIX}%{bot_factory.EMAIL_DOMAIN}"),
    ))).scalars().all()
    for project in rows:
        meta = bot_factory.meta_of(project)
        if _source_key(str(meta.get("source_url") or "")) != want_url:
            continue
        if _company_key(str(meta.get("company") or "")) != want_company:
            continue
        slug = str(meta.get("slug") or "")
        if await bot_factory.get_demo(session, slug) is not None:
            return slug
    return None


async def _stamp(session, slug: str, color: str | None, logo: str | None) -> None:
    from src.services.narjis_os import bot_factory

    project = await bot_factory.get_demo(session, slug)
    if project is None:
        return
    meta = bot_factory.meta_of(project)
    if color:
        meta["brand_color"] = color
    if logo:
        meta["logo_url"] = logo
    project.subscription_note = json.dumps(meta, ensure_ascii=False)
    await session.flush()


async def _stamp_showcase(session, slug: str, showcase: dict) -> None:
    from src.services.narjis_os import bot_factory

    project = await bot_factory.get_demo(session, slug)
    if project is None:
        return
    meta = bot_factory.meta_of(project)
    meta["showcase"] = showcase
    project.subscription_note = json.dumps(meta, ensure_ascii=False)
    await session.flush()


def _ok(slug: str) -> JSONResponse:
    from src.services.narjis_os import bot_factory

    if not bot_factory.valid_slug(slug):
        raise HTTPException(500, "demo_failed")
    return JSONResponse(
        {"slug": slug, "url": f"{PUBLIC_ORIGIN}/demo/bot/{slug}"},
        headers=_NO_STORE,
    )


async def register(request: Request, session_factory) -> JSONResponse:
    """Build a demo, or return the live one for this company and source URL."""
    body = _model(await _payload(request))
    name = _company(body.company_name)
    text = _page(body.page_text)
    url = _require_url(body.source_url, "bad_url")
    color = _color(body.brand_color)
    logo = _require_url(body.logo_url, "bad_logo") if body.logo_url and body.logo_url.strip() else None
    showcase = None
    if body.showcase is not None:
        from src.services.narjis_os import demo_showcase

        showcase = demo_showcase.parse(body.showcase)
        if showcase is None:
            raise HTTPException(422, "bad_showcase")
    lock = await _lock_for(f"{_source_key(url)}|{_company_key(name)}")
    async with lock:
        async with session_factory() as session:
            found = await _existing(session, source_url=url, company_name=name)
            if found:
                if showcase:
                    await _stamp_showcase(session, found, showcase)
                    await session.commit()
                return _ok(found)
            _limit_build()
            from src.services.narjis_os import bot_factory
            from src.services.narjis_os.crawler import Page

            try:
                built = await bot_factory.build(
                    session,
                    company_name=name,
                    source_url=url,
                    pages=[Page(url=url, title=name[:255], text=text)],
                    lang=body.language,
                )
            except ValueError as exc:
                code = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
                if code == "demo_limit":
                    raise HTTPException(429, "demo_limit") from None
                if code in {"empty_knowledge_base", "no_pages"}:
                    raise HTTPException(422, "empty_page") from None
                raise HTTPException(422, "invalid_input") from None
            if color or logo:
                await _stamp(session, built["slug"], color, logo)
            if showcase:
                await _stamp_showcase(session, built["slug"], showcase)
            await session.commit()
            return _ok(built["slug"])

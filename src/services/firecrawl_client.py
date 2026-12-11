"""Read a lead's public website through Firecrawl (https://firecrawl.dev) when FIRECRAWL_API_KEY is set.

``scrape`` returns the page text, logo, brand colours and services as a ``SiteProfile``, or None. It never
raises and never logs the key or the page: callers fall back to the built-in crawler and the lead's stored
listing facts.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

log = logging.getLogger(__name__)

SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
TIMEOUT_S = 45.0
MAX_TEXT = 6000
MAX_SERVICES = 8
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_URLS = re.compile(r"https?://\S+")
_LEAD = re.compile(r"^(?:#{1,6}|>|[-*+]|\d+[.)])\s+")
_MARKS = re.compile(r"[*_`|]+")
_COLOR_KEYS = ("primary", "accent", "secondary")


def api_key() -> str:
    return (os.environ.get("FIRECRAWL_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


@dataclass
class SiteProfile:
    url: str
    title: str = ""
    text: str = ""
    logo_url: str | None = None
    colors: list[str] = field(default_factory=list)
    services: list[str] = field(default_factory=list)

    def facts(self) -> str:
        return facts_of(asdict(self))

    def as_dict(self) -> dict:
        return asdict(self)


def facts_of(profile: dict) -> str:
    """The demo's source text: the page text, then its services."""
    parts = [str(profile.get("text") or "")]
    services = [s for s in profile.get("services") or [] if isinstance(s, str)]
    if services:
        parts.append("Services: " + "; ".join(services))
    return "\n".join(p for p in parts if p)[:MAX_TEXT]


def _lines(markdown: str) -> list[tuple[bool, str]]:
    """(is_heading_or_bullet, plain line) for every non-empty markdown line."""
    out = []
    for raw in markdown.splitlines():
        stripped = _LEAD.sub("", raw.strip())
        if _IMAGE.fullmatch(stripped):
            continue
        marked = bool(_LEAD.match(raw.strip())) and not _LINK.fullmatch(stripped)  # a bare link is navigation
        line = _URLS.sub("", _MARKS.sub("", _LINK.sub(r"\1", stripped))).strip()
        if len(line) >= 2:
            out.append((marked, " ".join(line.split())))
    return out


def _logo(branding: dict) -> str | None:
    images = branding.get("images") if isinstance(branding.get("images"), dict) else {}
    for raw in (branding.get("logo"), images.get("logo")):
        if not isinstance(raw, str):
            continue
        url = raw.strip()
        if (url.startswith("https://") and len(url) <= 300 and not re.search(r"[\s\"'<>]", url)
                and not url.lower().split("?")[0].endswith(".svg")):
            return url
    return None


def _colors(branding: dict) -> list[str]:
    colors = branding.get("colors") if isinstance(branding.get("colors"), dict) else {}
    out: list[str] = []
    for key in _COLOR_KEYS:
        value = colors.get(key)
        if isinstance(value, str) and _HEX.fullmatch(value.strip()) and value.strip().upper() not in out:
            out.append(value.strip().upper())
    return out


def parse(payload: Any, url: str) -> SiteProfile | None:
    """A Firecrawl v2 scrape response as a SiteProfile; None when it carries no usable text."""
    if not isinstance(payload, dict) or payload.get("success") is False:
        return None
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("markdown"), str):
        return None
    lines = _lines(data["markdown"])
    text = "\n".join(line for _, line in lines)[:MAX_TEXT]
    if len(text) < 40:
        return None
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    title = str(meta.get("title") or "").strip()[:160]
    services: list[str] = []
    for marked, line in lines:
        if marked and 3 <= len(line) <= 60 and line != title and line not in services:
            services.append(line)
        if len(services) >= MAX_SERVICES:
            break
    branding = data.get("branding") if isinstance(data.get("branding"), dict) else {}
    return SiteProfile(url=url, title=title, text=text, logo_url=_logo(branding), colors=_colors(branding),
                       services=services)


async def scrape(url: str, *, http: httpx.AsyncClient | None = None) -> SiteProfile | None:
    """Scrape one page with its branding. None without a key, on any failure, or without usable text."""
    key = api_key()
    if not key or not url.startswith(("https://", "http://")):
        return None
    headers = {"Authorization": f"Bearer {key}"}
    body = {"url": url, "formats": ["markdown", "branding"], "onlyMainContent": True}
    client = http or httpx.AsyncClient(timeout=TIMEOUT_S)
    try:
        response = await client.post(SCRAPE_URL, json=body, headers=headers)
        if response.status_code == 400:  # a plan or API version without the branding format: text only
            response = await client.post(SCRAPE_URL, json={**body, "formats": ["markdown"]}, headers=headers)
        if response.status_code != 200:
            log.warning("firecrawl scrape refused: HTTP %s", response.status_code)
            return None
        return parse(response.json(), url)
    except Exception as exc:  # noqa: BLE001 - never break the demo build; the type is enough to debug
        log.warning("firecrawl scrape failed: %s", type(exc).__name__)
        return None
    finally:
        if http is None:
            await client.aclose()

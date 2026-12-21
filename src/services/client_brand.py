"""Pull a client's brand (name, logo, colour) from their store or website.

Used by the owner to personalise the demo and the proposal. The result lives
in ``AcquisitionLead.raw_data["brand"]`` so no schema change is needed.

Safety: http(s) only, public addresses on every hop, small body caps and short timeouts.
Only the display name, logo and theme are needed in a public demo.
"""

from __future__ import annotations

import asyncio
import io
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit

import httpx

MAX_HTML = 1_500_000
MAX_IMAGE = 1_000_000
TIMEOUT = httpx.Timeout(8.0, connect=5.0)
MAX_REDIRECTS = 3
UA = "Mozilla/5.0 (compatible; AlNarjisBrandBot/1.0; +https://alnarjisai.com)"
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}){1,2}$")


class BrandFetchError(ValueError):
    """The URL can't be fetched safely or returned nothing usable."""


# ---------------------------------------------------------------- URL safety
def normalize_url(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        raise BrandFetchError("empty_url")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BrandFetchError("bad_url")
    if parts.username or parts.password:
        raise BrandFetchError("bad_url")
    if parts.port not in (None, 80, 443):
        raise BrandFetchError("bad_port")
    return raw


async def _assert_public(host: str) -> None:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise BrandFetchError("dns_failed") from exc
    if not infos:
        raise BrandFetchError("dns_failed")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise BrandFetchError("private_address")


async def _get(client: httpx.AsyncClient, url: str, cap: int) -> tuple[str, bytes, str]:
    """GET with manual, re-validated redirects. Returns (final_url, body, content_type)."""
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise BrandFetchError("bad_url")
        await _assert_public(parts.hostname)
        async with client.stream("GET", url) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise BrandFetchError("bad_redirect")
                url = urljoin(url, loc)
                continue
            if resp.status_code >= 400:
                raise BrandFetchError(f"http_{resp.status_code}")
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) > cap:
                    break
            return str(resp.url), bytes(body[:cap]), resp.headers.get("content-type", "")
    raise BrandFetchError("too_many_redirects")


# ---------------------------------------------------------------- HTML parsing
class _HeadParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.icons: list[tuple[int, str, str]] = []  # (size, rel, href)
        self.title = ""
        self._in_title = False
        self._in_ld = False
        self._ld: list[str] = []
        self.img_logos: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"].strip())
        elif tag == "link":
            rel = a.get("rel", "").lower()
            href = a.get("href", "")
            if href and ("icon" in rel):
                size = 0
                m = re.match(r"(\d+)x\d+", a.get("sizes", ""))
                if m:
                    size = int(m.group(1))
                elif "apple-touch-icon" in rel:
                    size = 180
                self.icons.append((size, rel, href))
        elif tag == "title":
            self._in_title = True
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_ld = True
            self._ld.append("")
        elif tag == "img":
            hint = " ".join([a.get("class", ""), a.get("id", ""), a.get("alt", ""), a.get("src", "")]).lower()
            if "logo" in hint and a.get("src") and len(self.img_logos) < 3:
                self.img_logos.append(a["src"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            self._in_ld = False

    def handle_data(self, data: str) -> None:
        if self._in_title and len(self.title) < 300:
            self.title += data
        elif self._in_ld:
            self._ld[-1] += data

    def ld_logo_and_name(self) -> tuple[Optional[str], Optional[str]]:
        def walk(node: Any):
            if isinstance(node, list):
                for n in node:
                    yield from walk(n)
            elif isinstance(node, dict):
                yield node
                for v in node.values():
                    if isinstance(v, (list, dict)):
                        yield from walk(v)

        for raw in self._ld:
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                continue
            for node in walk(data):
                types = node.get("@type")
                types = types if isinstance(types, list) else [types]
                if any(t in ("Organization", "Store", "OnlineStore", "LocalBusiness", "Brand", "WebSite") for t in types):
                    logo = node.get("logo")
                    if isinstance(logo, dict):
                        logo = logo.get("url")
                    name = node.get("name") if isinstance(node.get("name"), str) else None
                    if isinstance(logo, str) and logo:
                        return logo, name
        return None, None


def _clean_name(title: str) -> str:
    title = re.sub(r"\s+", " ", title or "").strip()
    for sep in (" | ", " - ", " – ", " — ", " :: "):
        if sep in title:
            parts = [p.strip() for p in title.split(sep) if p.strip()]
            if parts:
                title = min(parts, key=len) if len(parts[0]) > 40 else parts[0]
            break
    return title[:80]


def _hex(value: str) -> Optional[str]:
    value = (value or "").strip()
    if not HEX_RE.match(value):
        return None
    if len(value) == 4:
        value = "#" + "".join(c * 2 for c in value[1:])
    return value.upper()


def _https(url: Optional[str], base: str) -> Optional[str]:
    if not url or url.startswith("data:"):
        return None
    full = urljoin(base, url.strip())
    if full.startswith("//"):
        full = "https:" + full
    parts = urlsplit(full)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return full.replace("http://", "https://", 1) if parts.scheme == "http" else full


# ---------------------------------------------------------------- colour
def dominant_colour(image_bytes: bytes) -> Optional[str]:
    """Most common saturated colour in a logo, ignoring white, black and grey."""
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover
        return None
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img = img.convert("RGBA")
        img.thumbnail((64, 64))
    except Exception:
        return None
    buckets: dict[tuple[int, int, int], int] = {}
    for r, g, b, a in img.getdata():
        if a < 128:
            continue
        mx, mn = max(r, g, b), min(r, g, b)
        if mx < 40 or mn > 225 or (mx - mn) < 40:
            continue
        key = (r // 24 * 24, g // 24 * 24, b // 24 * 24)
        buckets[key] = buckets.get(key, 0) + 1
    if not buckets:
        return None
    r, g, b = max(buckets, key=buckets.get)
    return "#{:02X}{:02X}{:02X}".format(min(r + 12, 255), min(g + 12, 255), min(b + 12, 255))


def ink_on(colour: Optional[str]) -> str:
    """Readable text colour on a brand background."""
    c = _hex(colour or "")
    if not c:
        return "#FFFFFF"
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
    return "#102039" if lum > 0.21 else "#FFFFFF"


# ---------------------------------------------------------------- public API
async def fetch_brand(url: str, *, client: Optional[httpx.AsyncClient] = None) -> dict:
    url = normalize_url(url)
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, headers={"User-Agent": UA, "Accept-Language": "ar,en;q=0.8"})
    try:
        final, body, ctype = await _get(client, url, MAX_HTML)
        if "html" not in ctype.lower() and not body.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
            raise BrandFetchError("not_html")
        parser = _HeadParser()
        try:
            parser.feed(body.decode("utf-8", errors="ignore"))
        except Exception:
            pass
        m = parser.meta
        ld_logo, ld_name = parser.ld_logo_and_name()
        name = (m.get("og:site_name") or ld_name or m.get("application-name") or _clean_name(parser.title)).strip()[:80]
        icons = sorted(parser.icons, key=lambda t: t[0], reverse=True)
        logo_candidates = [ld_logo, *parser.img_logos, *(h for s, _, h in icons if s >= 96), m.get("og:logo")]
        logo = next((u for u in (_https(c, final) for c in logo_candidates) if u), None)
        if not logo and icons:
            logo = _https(icons[0][2], final)
        image = _https(m.get("og:image") or m.get("twitter:image"), final)
        colour = _hex(m.get("theme-color", "")) or _hex(m.get("msapplication-tilecolor", ""))
        if colour in ("#FFFFFF", "#000000"):
            colour = None
        if not colour and logo and not logo.lower().endswith(".svg"):
            try:
                _, img, _ = await _get(client, logo, MAX_IMAGE)
                colour = dominant_colour(img)
            except BrandFetchError:
                pass
        if not (name or logo or colour):
            raise BrandFetchError("nothing_found")
        return {
            "name": name or None,
            "logo_url": logo,
            "image_url": image,
            "color": colour,
            "site_url": final,
            "source": "auto",
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    except httpx.HTTPError as exc:
        raise BrandFetchError("fetch_failed") from exc
    finally:
        if own:
            await client.aclose()


def merge_manual(brand: dict, *, name: Optional[str] = None, logo_url: Optional[str] = None, color: Optional[str] = None) -> dict:
    out = dict(brand or {})
    if name and name.strip():
        out["name"] = name.strip()[:80]
    if logo_url and logo_url.strip():
        safe = _https(logo_url.strip(), "https://example.invalid/")
        if not safe:
            raise BrandFetchError("bad_logo_url")
        out["logo_url"] = safe
    if color and color.strip():
        hx = _hex(color)
        if not hx:
            raise BrandFetchError("bad_color")
        out["color"] = hx
    if name or logo_url or color:
        out["source"] = "manual" if out.get("source") != "auto" else "auto+manual"
    return out


def brand_view(lead_raw: Any, fallback_name: str, segment: str = "") -> dict:
    """What the demo/proposal templates read. Always returns usable values."""
    b = lead_raw.get("brand") if isinstance(lead_raw, dict) else None
    b = b if isinstance(b, dict) else {}
    from src.services.client_fit import FITS, sector

    colour = _hex(str(b.get("color") or ""))
    if colour in {"#000000", "#111111", "#FFFFFF"}:
        colour = None
    fallback = FITS[sector(segment, fallback_name)].colour
    try:
        logo = _https(str(b.get("logo_url") or ""), "")
        if logo:
            parts = urlsplit(normalize_url(logo))
            logo = parts._replace(query="", fragment="").geturl()
    except ValueError:
        logo = None
    return {
        "has": bool(logo or colour),
        "name": b.get("name") or fallback_name,
        "logo_url": logo,
        "image_url": b.get("image_url"),
        "color": colour or fallback,
        "ink": ink_on(colour) if colour else "#FFFFFF",
        "site_url": b.get("site_url"),
    }


async def discover(site: str, existing: Any = None) -> dict:
    """Keep manual overrides, bound the total fetch time, and tolerate unavailable sites."""
    cached = existing if isinstance(existing, dict) else {}
    if cached and cached.get("source") != "auto" and all(cached.get(k) for k in ("color", "name", "logo_url")):
        return cached
    if cached.get("source") == "auto" and cached.get("site_url") == site:
        return cached
    overrides = cached if cached.get("source") != "auto" else {}
    try:
        fetched = await asyncio.wait_for(fetch_brand(site), timeout=9)
    except Exception:  # A failing third-party parser or host must not block the demo.
        return overrides
    return {**fetched, **{k: v for k, v in overrides.items() if v}}


def demo_presentation(brand: dict, name: str, segment: str) -> dict:
    view = brand_view({"brand": brand}, name, segment)
    return {"segment": segment, "brand": {key: view[key] for key in ("logo_url", "color")}}

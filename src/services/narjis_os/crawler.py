"""Small, polite, SSRF-safe crawler for a client's public website.

* Same host only (``www.`` folded), http(s) only, every hop re-validated to a
  public address (``client_brand._get``), body caps and short timeouts.
* Honours ``robots.txt`` for our user agent and ``*``.
* At most ``MAX_PAGES`` HTML pages; scripts, styles, nav and footers dropped.

Pages are read once to build the client's demo knowledge base and profile.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional
from urllib import robotparser
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx

from src.services import client_brand

MAX_PAGES = 8
MAX_HTML = 900_000
MAX_TEXT_PER_PAGE = 12_000
UA = "Mozilla/5.0 (compatible; AlNarjisBot/1.0; +https://alnarjisai.com)"
_SKIP_EXT = re.compile(r"\.(?:jpe?g|png|gif|webp|svg|pdf|zip|mp4|mp3|css|js|ico|xml|json|woff2?)$", re.I)
_PRIORITY = re.compile(r"about|service|product|price|pricing|faq|contact|menu|shop|store|book|"
                       r"من-نحن|خدمات|منتجات|اسعار|أسعار|الأسئلة|تواصل|اتصل", re.I)

# Detects a WhatsApp click-to-chat link on the *client's* site (signal only, never rendered).
_WA_LINK = re.compile(r"(^|//)(wa\.me|api\.whatsapp\.com|web\.whatsapp\.com)/|whatsapp", re.I)


@dataclass
class Page:
    url: str
    title: str = ""
    text: str = ""
    headings: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    meta_description: str = ""
    links: list[str] = field(default_factory=list)
    signals: dict = field(default_factory=dict)


class _Extract(HTMLParser):
    _DROP = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
    _BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "section", "article", "br", "tr", "td", "th", "dd", "dt"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self.links: list[str] = []
        self.parts: list[str] = []
        self.headings: list[str] = []
        self.items: list[str] = []
        self.hrefs_raw: list[str] = []
        self._drop = 0
        self._in_title = False
        self._chrome = 0
        self._cur: Optional[str] = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"].strip())
        if tag == "title":
            self._in_title = True
        if tag in self._DROP and tag != "head":
            self._drop += 1
        if tag in ("nav", "footer"):
            self._chrome += 1
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
            self.hrefs_raw.append(a["href"].lower())
        if tag in ("h1", "h2", "h3", "li"):
            self._cur, self._buf = tag, []
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._DROP and tag != "head" and self._drop:
            self._drop -= 1
        if tag in ("nav", "footer") and self._chrome:
            self._chrome -= 1
        if tag == self._cur:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if 2 < len(text) < 160 and not self._chrome:
                (self.items if tag == "li" else self.headings).append(text)
            self._cur = None
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._drop or self._chrome:
            return
        self.parts.append(data)
        if self._cur:
            self._buf.append(data)


def clean_text(parts: list[str]) -> str:
    text = "".join(parts)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in text.splitlines()]
    out, seen = [], set()
    for ln in lines:
        if len(ln) < 3 or ln in seen:
            continue
        seen.add(ln)
        out.append(ln)
    return "\n".join(out)[:MAX_TEXT_PER_PAGE]


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _signals(hrefs: list[str], html: str) -> dict:
    low = html.lower()
    return {
        "whatsapp": any(_WA_LINK.search(h) for h in hrefs),
        "phone_link": any(h.startswith("tel:") for h in hrefs),
        "email_link": any(h.startswith("mailto:") for h in hrefs),
        "instagram": any("instagram.com" in h for h in hrefs),
        "chat_widget": any(w in low for w in ("intercom", "tawk.to", "crisp.chat", "zendesk", "livechat",
                                               "drift.com", "tidio", "botpress", "chatbot", "hubspot-messages")),
        "store": any(w in low for w in ("add to cart", "أضف للسلة", "اضف للسلة", "cdn.shopify", "woocommerce",
                                         "salla.sa", "zid.store", "/cart")),
        "booking": any(w in low for w in ("book now", "احجز", "حجز موعد", "appointment", "calendly", "booking")),
        "form": "<form" in low,
    }


def parse_page(url: str, html: str) -> Page:
    p = _Extract()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001 - broken HTML still gives partial text
        pass
    title = re.sub(r"\s+", " ", p.title).strip()[:200]
    return Page(url=url, title=title, text=clean_text(p.parts), headings=p.headings[:40], items=p.items[:80],
                meta_description=(p.meta.get("description") or p.meta.get("og:description") or "")[:400],
                links=p.links, signals=_signals(p.hrefs_raw, html))


async def _robots(client: httpx.AsyncClient, base: str) -> Optional[robotparser.RobotFileParser]:
    rp = robotparser.RobotFileParser()
    try:
        _url, body, _ct = await client_brand._get(client, urljoin(base, "/robots.txt"), 200_000)
        rp.parse(body.decode("utf-8", "replace").splitlines())
        return rp
    except Exception:  # noqa: BLE001 - no robots.txt means allowed
        return None


async def crawl(url: str, *, max_pages: int = MAX_PAGES, client: Optional[httpx.AsyncClient] = None) -> list[Page]:
    """Fetch up to ``max_pages`` same-site HTML pages, home page first."""
    start = client_brand.normalize_url(url)
    own = client is None
    client = client or httpx.AsyncClient(timeout=client_brand.TIMEOUT, follow_redirects=False,
                                         headers={"User-Agent": UA, "Accept-Language": "ar,en;q=0.8"})
    pages: list[Page] = []
    try:
        rp = await _robots(client, start)
        queue, seen = [start], set()
        site = _host(start)
        while queue and len(pages) < max_pages:
            target = queue.pop(0)
            key = urldefrag(target)[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            if rp is not None and not (rp.can_fetch("AlNarjisBot", target) and rp.can_fetch("*", target)):
                continue
            try:
                final, body, ctype = await client_brand._get(client, target, MAX_HTML)
            except client_brand.BrandFetchError:
                if not pages and target == start:
                    raise
                continue
            if "html" not in (ctype or "").lower() or _host(final) != site:
                continue
            page = parse_page(final, body.decode("utf-8", "replace"))
            if page.text:
                pages.append(page)
            found = []
            for href in page.links:
                nxt = urldefrag(urljoin(final, href))[0]
                parts = urlsplit(nxt)
                if parts.scheme in ("http", "https") and _host(nxt) == site and not _SKIP_EXT.search(parts.path):
                    if nxt.rstrip("/") not in seen and nxt not in queue and nxt not in found:
                        found.append(nxt)
            found.sort(key=lambda u: 0 if _PRIORITY.search(u) else 1)
            queue.extend(found[:30])
    finally:
        if own:
            await client.aclose()
    return strip_boilerplate(pages)


def strip_boilerplate(pages: list[Page]) -> list[Page]:
    """Drop short lines repeated on most pages (header chrome, language switch, slogans)."""
    if len(pages) < 3:
        return pages
    counts: dict[str, int] = {}
    for page in pages:
        for line in {ln.strip() for ln in page.text.splitlines() if ln.strip()}:
            counts[line] = counts.get(line, 0) + 1
    limit = max(3, len(pages) // 3)
    chrome = {ln for ln, n in counts.items() if n >= limit and len(ln) <= 80}
    for page in pages:
        kept = [ln for ln in page.text.splitlines() if ln.strip() and ln.strip() not in chrome]
        if kept:
            page.text = "\n".join(kept)
    return pages

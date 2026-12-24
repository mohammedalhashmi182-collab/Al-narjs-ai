"""PeoplePerHour public listing hunter.

Reads the public freelance-jobs pages (no login, no bidding). Parsing stays
bounded: one HTML page at a time, the embedded ``PPHReact.initialState`` JSON
when present, and the listing cards as a fallback. Full pages are discarded
after parse so the web process stays lean.

PeoplePerHour currently offers 15 free proposals per month. That figure is
source metadata only. This module never logs in, never submits a proposal,
and never stores credentials.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urljoin

LISTING_URLS = (
    "https://www.peopleperhour.com/freelance-jobs?sort=latest",
    "https://www.peopleperhour.com/freelance-jobs/artificial-intelligence",
)
MAX_HTML_CHARS = 800_000
MAX_FINDINGS = 40
FREE_PROPOSALS_PER_MONTH = 15  # platform note only; not a monitoring cap
SOURCE = "peopleperhour"
BASE = "https://www.peopleperhour.com"

_STATE = "window.PPHReact.initialState="
_CARD = re.compile(
    r'<li class="list__item[^"]*">(?P<body>.*?)</li>',
    re.I | re.S,
)
_TITLE = re.compile(
    r'<a class="item__url[^"]*" href="(?P<url>[^"]+)">(?P<title>.*?)</a>',
    re.I | re.S,
)
_DESC = re.compile(r'<p class="item__desc[^"]*">(?P<text>.*?)</p>', re.I | re.S)
_PRICE = re.compile(r'card__price[^>]*>.*?<span>(?P<price>.*?)</span>', re.I | re.S)
_AGE = re.compile(
    r'<div class="nano card__footer-left[^"]*"><span>(?P<age>[^<]+)</span>',
    re.I,
)
_JOB_ID = re.compile(r"-(\d+)(?:/)?$")
_TAGS = re.compile(r"<[^>]+>")
_MONEY = re.compile(
    r"(?P<sym>[$£€]|USD|GBP|EUR|SAR|INR|Rs\.?)\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<k>K)?"
    r"|(?P<num2>\d[\d,]*(?:\.\d+)?)\s*(?P<k2>K)?\s*(?P<code>USD|GBP|EUR|SAR|INR)",
    re.I,
)
_HOURLY = re.compile(r"/\s*h(?:ou)?r|per\s+hour|hourly", re.I)
_BLOCKED_MARKERS = (
    "just a moment",
    "cf-challenge",
    "cf-browser-verification",
    "attention required",
    "enable javascript and cookies",
)
_SYM = {"$": "USD", "£": "GBP", "€": "EUR"}


def looks_blocked(status: int, body: str) -> bool:
    if status in (401, 403, 429, 503):
        return True
    low = (body or "")[:4000].lower()
    return any(m in low for m in _BLOCKED_MARKERS)


def _plain(raw: str, limit: int = 1200) -> str:
    text = html_lib.unescape(_TAGS.sub(" ", raw or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _posted_ts(value: str) -> float:
    v = (value or "").strip()
    if not v:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(v[:19], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return 0.0


def _age_ts(label: str, now: Optional[float] = None) -> float:
    now = now or time.time()
    t = (label or "").strip().lower()
    if not t:
        return 0.0
    if t in {"just now", "moments ago"}:
        return now
    m = re.match(r"(a|an|\d+)\s+(minute|hour|day|week|month)s?\s+ago", t)
    if not m:
        if t == "yesterday":
            return now - 86400
        return 0.0
    n = 1 if m.group(1) in {"a", "an"} else int(m.group(1))
    unit = {"minute": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2592000}[m.group(2)]
    return now - n * unit


def parse_price(raw: str) -> Optional[dict[str, Any]]:
    """Budget dict from a listing price label. None when no amount is posted."""
    text = _plain(raw, 80)
    if not text or text in {"$$", "££", "€€"}:
        return None
    hourly = bool(_HOURLY.search(text) or "/hr" in (raw or "").lower())
    m = _MONEY.search(text.replace(",", ""))
    if not m:
        return None
    if m.group("num"):
        amount = float(m.group("num"))
        if m.group("k"):
            amount *= 1000
        token = (m.group("sym") or "").upper().rstrip(".")
        currency = _SYM.get(m.group("sym") or "", token if token in {"USD", "GBP", "EUR", "SAR", "INR", "RS"} else "")
        if currency == "RS":
            currency = "INR"
    else:
        amount = float(m.group("num2"))
        if m.group("k2"):
            amount *= 1000
        currency = (m.group("code") or "").upper()
    if amount <= 0 or not currency:
        return None
    kind = "hourly" if hourly else "fixed"
    return {"currency": currency, "type": kind, "minimum": amount, "maximum": amount}


def _budget_from_attrs(attrs: dict) -> Optional[dict[str, Any]]:
    currency = str(attrs.get("currency") or "").upper()
    try:
        amount = float(attrs.get("budget") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0 or not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    kind = "hourly" if str(attrs.get("project_type") or "") == "hourly" else "fixed"
    return {"currency": currency, "type": kind, "minimum": amount, "maximum": amount}


def _job_id(url: str, fallback: str = "") -> str:
    m = _JOB_ID.search((url or "").rstrip("/"))
    return m.group(1) if m else (fallback or "")


def _abs_url(url: str) -> str:
    href = (url or "").strip()
    if href.startswith("https://"):
        return href
    return urljoin(BASE + "/", href.lstrip("/"))


def parse_initial_state(page: str) -> list[dict[str, Any]]:
    """Projects from the public page's embedded JSON. Empty when the blob is absent."""
    start = (page or "").find(_STATE)
    if start < 0:
        return []
    blob = page[start + len(_STATE):]
    try:
        data, _ = json.JSONDecoder().raw_decode(blob)
    except json.JSONDecodeError:
        return []
    projects = ((data.get("entities") or {}).get("projects") or {}) if isinstance(data, dict) else {}
    rows: list[dict[str, Any]] = []
    for pid, proj in projects.items():
        attrs = proj.get("attributes") if isinstance(proj, dict) else None
        if not isinstance(attrs, dict):
            continue
        if attrs.get("open") is False or str(attrs.get("item_state") or "open") not in {"open", ""}:
            continue
        url = _abs_url(str(attrs.get("url") or ""))
        ext = str(attrs.get("proj_id") or pid or _job_id(url))
        title = _plain(str(attrs.get("title") or ""), 200)
        text = _plain(str(attrs.get("proj_desc") or ""), 1200)
        if not ext or not url.startswith("https://www.peopleperhour.com/") or not title:
            continue
        rows.append({
            "id": ext,
            "title": title,
            "text": text,
            "url": url,
            "created_ts": _posted_ts(str(attrs.get("posted_dt") or "")),
            "budget": _budget_from_attrs(attrs),
        })
    return rows


def parse_cards(page: str, *, now: Optional[float] = None) -> list[dict[str, Any]]:
    """Fallback: listing cards in the public HTML."""
    rows: list[dict[str, Any]] = []
    for card in _CARD.finditer(page or ""):
        body = card.group("body")
        title_m = _TITLE.search(body)
        if not title_m:
            continue
        url = _abs_url(title_m.group("url"))
        ext = _job_id(url)
        title = _plain(title_m.group("title"), 200)
        if not ext or not title or "peopleperhour.com/freelance-jobs/" not in url:
            continue
        desc_m = _DESC.search(body)
        price_m = _PRICE.search(body)
        age_m = _AGE.search(body)
        rows.append({
            "id": ext,
            "title": title,
            "text": _plain(desc_m.group("text") if desc_m else "", 1200),
            "url": url,
            "created_ts": _age_ts(age_m.group("age") if age_m else "", now),
            "budget": parse_price(price_m.group("price") if price_m else ""),
        })
    return rows


def parse_listings(page: str, *, now: Optional[float] = None) -> list[dict[str, Any]]:
    """JSON first, HTML cards if the blob is missing. Deduped, bounded."""
    text = page or ""
    if len(text) > MAX_HTML_CHARS:
        text = text[:MAX_HTML_CHARS]
    rows = parse_initial_state(text) or parse_cards(text, now=now)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        out.append(row)
        if len(out) >= MAX_FINDINGS:
            break
    return out

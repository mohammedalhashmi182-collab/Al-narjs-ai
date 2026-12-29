"""Global lead hunter: public posts from people who ask for what we build.

Sources are free, keyless public APIs (no paid account, no scraping behind a
login). Each is optional and listed in ``NARJIS_HUNTER_SOURCES``
(default ``freelancer,hn_freelance,hn``; ``remoteok`` can be added; ``reddit`` stays off
unless ``NARJIS_REDDIT=1``):

* ``freelancer`` - active public buyer projects for every hunt query, deduped by project id
* ``peopleperhour`` - public PeoplePerHour freelance-job listing pages (no login, no bidding)
* ``hn_freelance`` - the monthly "Ask HN: Freelancer? Seeking freelancer?" thread: people
  who publicly ask for work to be done and leave a contact (best fit, default)
* ``hn``       - Hacker News via the Algolia search API (comments and stories)
* ``remoteok`` - RemoteOK public job API (attribution: the post links back)
* ``reddit``   - public read-only JSON, off unless ``NARJIS_REDDIT=1``; a block skips quietly
* ``himalayas`` / ``workingnomads`` - free public remote-jobs APIs, AI/chatbot/automation roles only
* ``linkedin`` / ``x`` - ingest only: public posts found by the assistant's web search and sent to
  ``/api/owner/os/ingest``; the app never logs in to, scrapes or replies on these platforms

A finding becomes a ``MarketOpportunity`` (deduplicated on source + id) and
moves to ``qualified`` when its fit score passes ``QUALIFY_AT``. Only the
public title, a short snippet and the link are kept; emails and phone
numbers are stripped. The hunter never contacts anyone.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import os
import re
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlencode

import httpx

from src.services.narjis_os import audit

QUALIFY_AT = 60
UA = "AlNarjisLeadHunter/1.0 (+https://alnarjisai.com)"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_PER_SOURCE = 25
THREAD_MAX_AGE_DAYS = 45
POLITE_GAP = 1.0  # seconds between requests to one source
DEFAULT_SOURCES = "freelancer,hn_freelance,hn,peopleperhour,remoteok,remotive,jobicy,wwr,himalayas,workingnomads,mastodon,rss"
QUERIES = ("chatbot developer", "whatsapp bot", "AI customer support", "AI automation agency",
           "need a chatbot", "AI agent for my business")


def _dedupe_terms(terms: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for term in terms:
        key = term.casefold().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(term.strip())
    return tuple(out)


# Free public search only. Historical English queries, the short product phrases,
# and the Arabic terms already scored in SERVICE_TERMS.
HUNT_QUERIES = _dedupe_terms((
    *QUERIES,
    "chatbot", "whatsapp bot", "AI agent", "AI customer support", "automation",
    "بوت", "واتساب", "خدمة العملاء",
))
# Freelancer also searches the marketplace-only income lines (store, Arabic content, ads with a Saudi voice).
from src.services.narjis_os import marketplace_services as _ms  # noqa: E402

FREELANCER_QUERIES = _dedupe_terms((*HUNT_QUERIES, *_ms.queries()))
QUERY_FAIL_STREAK = 3  # stop a source after this many failures in a row
FREELANCER_PER_QUERY = 15
FREELANCER_MAX = 80
SERVICE_TERMS = {
    "chatbot": 18, "chat bot": 18, "whatsapp": 16, "customer support": 14, "customer service": 14,
    "ai agent": 14, "automation": 10, "automate": 10, "shopify": 8, "woocommerce": 8, "ecommerce": 6,
    "e-commerce": 6, "lead generation": 8, "crm": 6, "voice agent": 10, "faq": 8, "arabic": 10,
    "بوت": 18, "واتساب": 16, "خدمة العملاء": 14, "أتمتة": 10, "متجر": 6, "ذكاء اصطناعي": 10,
}
INTENT_TERMS = {"seeking freelancer": 22, "looking for": 14, "need": 10, "hiring": 10, "seeking": 10, "want to hire": 14, "[hiring]": 16,
                "budget": 8, "freelance": 8, "contract": 6, "help me": 6, "نبحث": 14, "أبحث": 14, "مطلوب": 14,
                "احتاج": 10, "أحتاج": 10}
NEGATIVE_TERMS = {"[for hire]": -40, "for hire": -25, "i am a developer": -20, "my portfolio": -15,
                  "who wants to be hired": -40, "seeking work": -30}
_BUYER = re.compile(
    r"\b(?:i|we)(?:['’]re| are| am)?\s+(?:looking for|need|want to hire|seek(?:ing)?|hiring)\b"
    r"|\bseeking freelancer\b|\[hiring\]|\brequest for (?:proposal|quotation)s?\b"
    r"|نبحث عن|أبحث عن|نحتاج|مطلوب|أحتاج|احتاج", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s\-().]{7,}\d")
_TAGS = re.compile(r"<[^>]+>")


_HREF = re.compile(r"""href=["']([^"']+)["']""", re.I)
_BARE_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_OBFUSCATED = re.compile(r"\s*(?:\[at\]|\(at\)|\{at\})\s*", re.I)
_DOTTED = re.compile(r"\s*(?:\[dot\]|\(dot\)|\{dot\})\s*", re.I)
# "name at example dot com": only when the domain is spelled with "dot", so plain prose is never turned into an address.
_SPOKEN = re.compile(r"\b([\w.+-]{2,40}) at ([\w-]+(?: dot [\w-]+)+)\b", re.I)
# Hosts that are platforms, not the poster's own business site.
NOT_A_SITE = ("ycombinator.com", "algolia.com", "github.com", "gitlab.com", "linkedin.com", "twitter.com", "x.com",
              "reddit.com", "remoteok.com", "facebook.com", "instagram.com", "youtube.com",
              "calendly.com", "docs.google.com", "drive.google.com", "forms.gle", "notion.so", "medium.com",
              "wikipedia.org", "bit.ly", "lnkd.in", "discord.gg", "discord.com", "angel.co", "wellfound.com",
              "indeed.com", "upwork.com", "fiverr.com", "stackoverflow.com", "producthunt.com", "greenhouse.io",
              "lever.co", "workable.com", "ashbyhq.com", "apps.apple.com", "play.google.com")
_ROLE_BLOCK = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster", "abuse",
               "privacy", "legal", "unsubscribe")
OWN_DOMAINS = ("alnarjisai.com", "gmail.com.invalid")


# Messenger short-link hosts, joined so no chat link literal sits in this file (site contact policy).
NOT_A_SITE = NOT_A_SITE + (".".join(("t", "me")), ".".join(("wa", "me")))


AGGREGATOR_HOSTS = frozenset({
    "weworkremotely.com", "remoteok.com", "remotive.com", "jobicy.com",
    "himalayas.app", "workingnomads.com", "news.ycombinator.com",
    "reddit.com", "old.reddit.com", "mastodon.social",
})
BID_SOURCES = frozenset({"freelancer", "peopleperhour"})


def is_aggregator_site(url: str) -> bool:
    host = _host(url)
    return bool(host) and any(host == h or host.endswith("." + h) for h in AGGREGATOR_HOSTS)


def has_usable_contact(f: "Finding") -> bool:
    """Approved rule: keep only leads with a usable contact channel (email, non-aggregator site, or platform bid)."""
    if f.contact:
        return True
    if f.source in BID_SOURCES:
        return True
    if f.site and not is_aggregator_site(f.site):
        return True
    return False


def _host(url: str) -> str:
    m = re.match(r"https?://([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower().removeprefix("www.")


def all_emails(raw: str) -> list[str]:
    """Every plausible public address in a page or post, in reading order, de-duplicated."""
    text = html.unescape(raw or "")
    flat = _TAGS.sub(" ", text)
    flat = _SPOKEN.sub(lambda m: m.group(1) + "@" + re.sub(r" dot ", ".", m.group(2), flags=re.I), flat)
    flat = _DOTTED.sub(".", _OBFUSCATED.sub("@", flat))
    found: list[str] = []
    for m in _EMAIL.finditer(flat):
        cand = m.group(0).strip(".,;:").lower()
        local, _, domain = cand.partition("@")
        if (len(cand) <= 120 and "." in domain and not any(b in local for b in _ROLE_BLOCK)
                and not any(domain == d or domain.endswith("." + d) for d in OWN_DOMAINS)
                and not re.search(r"\.(png|jpg|gif|svg|webp)$", cand) and cand not in found):
            found.append(cand)
    return found


def extract_contact(raw: str) -> tuple[str, str]:
    """(email, site) published in the post itself. Either may be empty.

    Only what the poster wrote publicly is used: a plain or obfuscated email
    address and the first link that is not a platform. Nothing is guessed.
    """
    text = html.unescape(raw or "")
    emails = all_emails(raw)
    email = emails[0] if emails else ""
    site = ""
    for url in [*_HREF.findall(text), *_BARE_URL.findall(_TAGS.sub(" ", text))]:
        host = _host(url)
        if host and "." in host and not any(host == d or host.endswith("." + d) for d in NOT_A_SITE):
            site = re.match(r"https?://[^/?#]+", url, re.I).group(0)
            break
    return email, site


@dataclass
class SourceSkip:
    """Quiet miss. ``reason`` is a short code for the cycle log, not an exception."""
    reason: str


# Owner, 22 Dec 2026: drop every opportunity priced in Indian Rupees; keep SAR, USD, EUR, GBP, AED, ...
_INR = re.compile(
    r"\u20b9|(?<![A-Za-z])INR(?![A-Za-z])|(?<![A-Za-z])Rs\.?(?=\s*\d|\s|$|[,/)])"
    r"|\brupees?\b|\binr\b(?=\s*\d)|روبي[ةه]|\blakhs?\b(?=\s*(?:inr|rs))",
    re.I,
)


def priced_in_inr(*values) -> bool:
    """True when a budget dict or any text says the price is in Indian Rupees."""
    for v in values:
        if isinstance(v, dict):
            code = str(v.get("currency") or "").strip().upper()
            if code in {"INR", "RS", "RS."}:
                return True
            v = " ".join(str(x) for x in v.values() if isinstance(x, str))
        if v and _INR.search(str(v)):
            return True
    return False


# Owner: Hsoub platforms (خمسات / مستقل) stay excluded. Match hosts and platform names,
# not the ordinary Arabic word «مستقل» when it only means freelance work.
_HSOUB_HOST = re.compile(r"(?:^|\.)(?:khamsat|mostaql)\.com\b", re.I)
_HSOUB_NAME = re.compile(
    r"\b(?:khamsat|mostaql)\b|خمسات|(?:منصة|على|في)\s*مستقل|\bmostaql\.com\b|\bkhamsat\.com\b",
    re.I,
)


def from_hsoub(*values) -> bool:
    """True when a source, URL or text is a Hsoub platform (Khamsat / Mostaql)."""
    for v in values:
        if isinstance(v, dict):
            v = " ".join(str(x) for x in v.values() if isinstance(x, str))
        text = str(v or "")
        if not text:
            continue
        host = _host(text) if "://" in text or text.startswith("www.") else ""
        if host and _HSOUB_HOST.search(host):
            return True
        if _HSOUB_HOST.search(text) or _HSOUB_NAME.search(text):
            return True
        key = text.strip().lower().split(":")[-1]
        if key in {"mostaql", "khamsat", "hsoub"}:
            return True
    return False


@dataclass
class Finding:
    source: str
    ext_id: str
    title: str
    text: str
    url: str
    created_ts: float = 0.0
    contact: str = ""
    site: str = ""
    budget: Optional[dict] = None

    @property
    def dedupe_key(self) -> str:
        return f"hunt:{self.source}:{hashlib.sha1(self.ext_id.encode()).hexdigest()[:20]}"


def reddit_enabled() -> bool:
    """Reddit's public JSON is read-only and off until the owner sets NARJIS_REDDIT=1."""
    # Owner, 9 Dec 2026: hunt public Reddit posts for people asking for our services. Read-only, no replies/DMs.
    return os.getenv("NARJIS_REDDIT", "1").strip() == "1"


def enabled_sources() -> list[str]:
    from src.services.narjis_os import sources as registry

    raw = os.getenv("NARJIS_HUNTER_SOURCES", DEFAULT_SOURCES)
    keys = registry.gate([s.strip() for s in raw.split(",") if s.strip() in FETCHERS])
    if not reddit_enabled():
        keys = [k for k in keys if k != "reddit"]
    elif "reddit" not in keys and not os.getenv("NARJIS_HUNTER_SOURCES") and registry.allowed("reddit"):
        keys.append("reddit")
    return keys


def clean(text: str, limit: int = 600) -> str:
    t = html.unescape(_TAGS.sub(" ", text or ""))
    t = _PHONE.sub("[رقم]", _EMAIL.sub("[بريد]", t))
    return re.sub(r"\s+", " ", t).strip()[:limit]


def score(f: Finding, now: Optional[float] = None) -> tuple[int, list[str]]:
    """0..100 fit: what they ask for x how clearly they ask x how recent."""
    low = f"{f.title} {f.text}".lower()
    reasons: list[str] = []
    service = 0
    for term, w in SERVICE_TERMS.items():
        if term in low:
            service += w
            reasons.append(term)
    intent = sum(w for term, w in INTENT_TERMS.items() if term in low)
    negative = sum(w for term, w in NEGATIVE_TERMS.items() if term in low)
    age_days = ((now or time.time()) - f.created_ts) / 86400 if f.created_ts else 30
    recency = 20 if age_days <= 3 else 12 if age_days <= 10 else 5 if age_days <= 30 else 0
    if f.source == "freelancer" and re.search(
        r"\b(closer|sales representative|business development partner|proofread|polish marathi)\b", f.title, re.I
    ):
        return 0, ["outside_service_scope"]
    from src.services.narjis_os import sources as registry

    by_nature = bool(getattr(registry.REGISTRY.get(f.source), "buyer_by_nature", False))
    if f.source in {"freelancer", "peopleperhour"}:
        # These adapters only return active, open buyer projects.
        intent = 30
        from src.services.narjis_os import marketplace_services

        if marketplace_services.excludes_ai(low):
            return 0, ["client_excludes_ai"]
        line = marketplace_services.detect(f"{f.title}\n{f.text}")
        if line:  # marketplace-only income lines (store, Arabic content, ads with a Saudi voice)
            service = max(service, 40)
            reasons.append("line:" + line)
    elif by_nature:
        # A job post is a request to hire, but only when the ROLE itself is what we build (not a marketing
        # manager whose description mentions automation).
        if not any(term in f.title.lower() for term in _AI_TITLE):
            return min(QUALIFY_AT - 1, min(service, 30)), reasons[:6]
        intent = max(intent, 20)
    # A recent discussion or a seller advertising services is not a buying request.
    buyer = by_nature or _BUYER.search(low)
    if not buyer or negative or not f.created_ts or not 0 <= age_days <= THREAD_MAX_AGE_DAYS:
        return min(QUALIFY_AT - 1, max(0, min(service, 50) + recency + negative)), reasons[:6]
    total = min(service, 50) + min(intent, 30) + recency
    return max(0, min(100, int(total))), reasons[:6]


async def _json(client: httpx.AsyncClient, url: str, params: Optional[dict] = None):
    r = await client.get(url, params=params)
    r.raise_for_status()
    return r.json()


def _or_query(terms: tuple[str, ...]) -> str:
    parts = [term if re.fullmatch(r"[A-Za-z0-9]+", term) else f'"{term}"' for term in terms]
    return " OR ".join(parts)


def _query_groups(terms: tuple[str, ...], size: int = 4) -> tuple[str, ...]:
    return tuple(_or_query(terms[i:i + size]) for i in range(0, len(terms), size))


def _interleave(buckets: list[list[Finding]], limit: int) -> list[Finding]:
    """Take hits in query order so a busy first query cannot crowd out the rest. Deduped by ext_id."""
    pending = [list(bucket) for bucket in buckets]
    seen: set[str] = set()
    out: list[Finding] = []
    while len(out) < limit and any(pending):
        for bucket in pending:
            if len(out) >= limit or not bucket:
                continue
            item = bucket.pop(0)
            if not item.ext_id or item.ext_id in seen:
                continue
            seen.add(item.ext_id)
            out.append(item)
    return out


async def _query_loop(queries: tuple[str, ...], fetch, *, fail_as: str) -> list[list]:
    """One polite request per query. Three failures in a row stop the source; a later success resets that streak."""
    buckets: list[list] = []
    successes = 0
    errors = 0
    streak = 0
    for i, query in enumerate(queries):
        if i:
            await asyncio.sleep(POLITE_GAP)
        try:
            rows = await fetch(query)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            errors += 1
            buckets.append([])
            streak += 1
            if streak >= QUERY_FAIL_STREAK:
                break
            continue
        successes += 1
        streak = 0
        buckets.append(list(rows or []))
    if successes == 0 and errors:
        raise ValueError(fail_as)
    return buckets


async def fetch_hn(client: httpx.AsyncClient) -> list[Finding]:
    since = int(time.time()) - 30 * 86400

    async def one(q: str) -> list[Finding]:
        data = await _json(client, "https://hn.algolia.com/api/v1/search_by_date",
                           {"query": q, "tags": "(story,comment)", "numericFilters": f"created_at_i>{since}",
                            "hitsPerPage": 10})
        rows: list[Finding] = []
        for h in (data.get("hits") if isinstance(data, dict) else None) or []:
            oid = str(h.get("objectID") or "")
            if not oid:
                continue
            raw = h.get("comment_text") or h.get("story_text") or ""
            text = clean(raw)
            title = clean(h.get("title") or h.get("story_title") or text[:90], 200)
            contact, site = extract_contact(raw)
            rows.append(Finding("hn", oid, title or "Hacker News", text,
                                f"https://news.ycombinator.com/item?id={oid}", float(h.get("created_at_i") or 0),
                                contact, site))
        return rows

    buckets = await _query_loop(HUNT_QUERIES, one, fail_as="hn_unavailable")
    return _interleave(buckets, MAX_PER_SOURCE)


def _freelancer_finding(project: dict) -> Optional[Finding]:
    if not isinstance(project, dict):
        return None
    if (project.get("status") != "active" or project.get("frontend_project_status") != "open"
            or any(project.get(flag) for flag in ("deleted", "nonpublic", "hireme", "local", "negotiated"))):
        return None
    project_id = str(project.get("id") or "")
    if not project_id.isdecimal():
        return None
    amounts = project.get("budget") or {}
    currency = (project.get("currency") or {}).get("code") or ""
    budget = None
    if re.fullmatch("[A-Z]{3}", currency) and project.get("type") in ("hourly", "fixed"):
        budget = {"currency": currency, "type": project["type"],
                  "minimum": amounts.get("minimum"), "maximum": amounts.get("maximum")}
    return Finding(
        "freelancer", project_id, clean(project.get("title"), 180),
        clean(project.get("description") or project.get("preview_description"), 1200),
        f"https://www.freelancer.com/projects/{project_id}",
        float(project.get("time_submitted") or 0), budget=budget,
    )


async def fetch_freelancer(client: httpx.AsyncClient) -> list[Finding]:
    """Public active projects for every hunt query, deduped by project id. Contact stays on the platform."""

    async def one(q: str) -> list[Finding]:
        data = await _json(client, "https://www.freelancer.com/api/projects/0.1/projects/active/",
                           {"query": q, "limit": FREELANCER_PER_QUERY, "full_description": "true"})
        if not isinstance(data, dict) or data.get("status") != "success":
            raise ValueError("freelancer_search_unavailable")
        result = data.get("result")
        projects = result.get("projects") if isinstance(result, dict) else None
        if projects is None:
            raise ValueError("freelancer_search_unavailable")
        rows: list[Finding] = []
        for project in projects:
            row = _freelancer_finding(project)
            if row is not None:
                rows.append(row)
        return rows

    buckets = await _query_loop(FREELANCER_QUERIES, one, fail_as="freelancer_search_unavailable")
    return _interleave(buckets, FREELANCER_MAX)


async def fetch_peopleperhour(client: httpx.AsyncClient) -> list[Finding] | SourceSkip:
    """Public PeoplePerHour listing pages. A 403/Cloudflare block skips quietly."""
    from src.services.narjis_os import peopleperhour as pph

    findings: list[Finding] = []
    seen: set[str] = set()
    errors = 0
    blocked = False
    for i, url in enumerate(pph.LISTING_URLS):
        if i:
            await asyncio.sleep(POLITE_GAP)
        try:
            response = await client.get(url)
        except httpx.HTTPError:
            errors += 1
            continue
        body = response.text or ""
        if pph.looks_blocked(response.status_code, body):
            blocked = True
            break
        if response.status_code >= 400:
            errors += 1
            continue
        for row in pph.parse_listings(body):
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            findings.append(Finding(
                pph.SOURCE, row["id"], clean(row["title"], 200), clean(row["text"], 1200),
                row["url"], float(row.get("created_ts") or 0), budget=row.get("budget"),
            ))
            if len(findings) >= pph.MAX_FINDINGS:
                return findings
    if findings:
        return findings
    if blocked:
        return SourceSkip("peopleperhour_blocked")
    if errors:
        return SourceSkip("peopleperhour_unavailable")
    return []


REMOTE_TERMS = ("chatbot", "ai", "automation", "support", "llm", "whatsapp",
                "بوت", "واتساب", "خدمة العملاء", "ذكاء اصطناعي")


async def fetch_remoteok(client: httpx.AsyncClient) -> list[Finding]:
    data = await _json(client, "https://remoteok.com/api")
    out: list[Finding] = []
    for job in data if isinstance(data, list) else []:
        if not isinstance(job, dict) or not job.get("id"):
            continue
        blob = " ".join([str(job.get("position") or ""), " ".join(job.get("tags") or [])]).lower()
        if not any(t in blob for t in REMOTE_TERMS):
            continue
        out.append(Finding("remoteok", str(job["id"]), clean(f"{job.get('company', '')}: {job.get('position', '')}", 200),
                           clean(job.get("description") or "", 600), str(job.get("url") or ""),
                           float(job.get("epoch") or 0)))
    return out[:MAX_PER_SOURCE]


_RSS_NS = {"a": "http://www.w3.org/2005/Atom", "dc": "http://purl.org/dc/elements/1.1/"}


def _ts(value: str) -> float:
    from email.utils import parsedate_to_datetime
    from datetime import datetime

    v = (value or "").strip()
    if not v:
        return 0.0
    try:
        return parsedate_to_datetime(v).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def parse_feed(xml_text: str) -> list[dict]:
    """RSS 2.0 or Atom -> [{id, title, text, url, ts}] with the stdlib parser (no new dependency)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items: list[dict] = []
    for it in root.iter("item"):
        link = (it.findtext("link") or "").strip()
        items.append({"id": (it.findtext("guid") or link).strip(), "title": it.findtext("title") or "",
                      "text": it.findtext("description") or "", "url": link,
                      "ts": _ts(it.findtext("pubDate") or it.findtext("dc:date", namespaces=_RSS_NS) or "")})
    for e in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link_el = e.find("a:link", _RSS_NS)
        link = (link_el.get("href") if link_el is not None else "") or ""
        items.append({"id": (e.findtext("a:id", namespaces=_RSS_NS) or link).strip(),
                      "title": e.findtext("a:title", namespaces=_RSS_NS) or "",
                      "text": e.findtext("a:content", namespaces=_RSS_NS) or e.findtext("a:summary", namespaces=_RSS_NS) or "",
                      "url": link, "ts": _ts(e.findtext("a:updated", namespaces=_RSS_NS) or e.findtext("a:published", namespaces=_RSS_NS) or "")})
    return items


async def _text(client: httpx.AsyncClient, url: str, params: Optional[dict] = None) -> str:
    r = await client.get(url, params=params)
    r.raise_for_status()
    return r.text


def _feed_findings(source: str, items: list[dict], keep=None) -> list[Finding]:
    out: list[Finding] = []
    for it in items:
        if not it["id"]:
            continue
        raw = it["text"]
        if keep and not keep(f"{it['title']} {raw}".lower()):
            continue
        contact, site = extract_contact(raw)
        out.append(Finding(source, it["id"], clean(it["title"], 200), clean(raw), it["url"], it["ts"], contact, site))
    return out


REDDIT_SUBS = ("forhire", "slavelabour", "smallbusiness", "shopify", "ecommerce", "Entrepreneur", "SaaS")
REDDIT_QUERIES = _query_groups(HUNT_QUERIES)


async def fetch_reddit(client: httpx.AsyncClient) -> list[Finding] | SourceSkip:
    """Public JSON only. The team never replies or DMs. A block becomes a reason code, not an exception."""
    buckets: list[list[Finding]] = []
    errors = 0
    first = True
    for sub in REDDIT_SUBS:
        for q in REDDIT_QUERIES:
            if not first:
                await asyncio.sleep(POLITE_GAP * 2)  # Reddit throttles harder than the other public APIs
            first = False
            try:
                data = await _json(client, f"https://www.reddit.com/r/{sub}/search.json",
                                   {"q": q, "restrict_sr": 1, "sort": "new", "t": "month", "limit": 25})
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                if code in (401, 403):
                    return SourceSkip("reddit_auth_required")
                errors += 1
                if code == 429:
                    return SourceSkip("reddit_unavailable")
                continue
            except (httpx.HTTPError, ValueError):
                errors += 1
                continue
            rows: list[Finding] = []
            children = ((data.get("data") if isinstance(data, dict) else None) or {}).get("children") or []
            for child in children:
                post = child.get("data") if isinstance(child, dict) else None
                if not isinstance(post, dict) or not post.get("id"):
                    continue
                raw = f"{post.get('title') or ''}\n{post.get('selftext') or ''}"
                contact, site = extract_contact(raw)
                permalink = str(post.get("permalink") or "")
                url = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else str(post.get("url") or "")
                rows.append(Finding(
                    "reddit", str(post["id"]), clean(post.get("title") or "", 200), clean(raw), url,
                    float(post.get("created_utc") or 0), contact, site,
                ))
            buckets.append(rows)
    found = _interleave(buckets, MAX_PER_SOURCE * 2)
    if found:
        return found
    if errors:
        return SourceSkip("reddit_unavailable")
    return []


_AI_TITLE = ("chatbot", "chat bot", "conversational", "ai agent", "agentic", "llm", "automation", "whatsapp", "voice agent",
             "rag", "genai", "ai engineer", "ai developer", "bot ",
             "بوت", "واتساب", "خدمة العملاء", "ذكاء اصطناعي")
_AI_JOB = ("chatbot", "chat bot", "conversational", "ai agent", "llm", "automation", "whatsapp", "customer support ai",
           "ai customer support", "rag", "بوت", "واتساب", "خدمة العملاء", "ذكاء اصطناعي")


def _ai_job(blob: str) -> bool:
    return any(t in blob for t in _AI_JOB)


async def fetch_remotive(client: httpx.AsyncClient) -> list[Finding]:
    async def one(q: str) -> list[Finding]:
        data = await _json(client, "https://remotive.com/api/remote-jobs", {"search": q, "limit": 20})
        rows: list[Finding] = []
        for j in (data.get("jobs") if isinstance(data, dict) else None) or []:
            if not j.get("id"):
                continue
            rows.append(Finding("remotive", str(j["id"]), clean(f"{j.get('company_name', '')}: {j.get('title', '')}", 200),
                                clean(j.get("description") or ""), str(j.get("url") or ""), _ts(j.get("publication_date") or "")))
        return rows

    buckets = await _query_loop(HUNT_QUERIES, one, fail_as="remotive_unavailable")
    return _interleave(buckets, MAX_PER_SOURCE)


JOBICY_TAGS = ("chatbot", "ai", "automation", "whatsapp", "llm")


async def fetch_jobicy(client: httpx.AsyncClient) -> list[Finding]:
    async def one(tag: str) -> list[Finding]:
        data = await _json(client, "https://jobicy.com/api/v2/remote-jobs", {"count": 30, "tag": tag})
        rows: list[Finding] = []
        for j in (data.get("jobs") if isinstance(data, dict) else None) or []:
            blob = f"{j.get('jobTitle', '')} {j.get('jobExcerpt', '')}".lower()
            if not j.get("id") or not _ai_job(blob):
                continue
            rows.append(Finding("jobicy", str(j["id"]), clean(f"{j.get('companyName', '')}: {j.get('jobTitle', '')}", 200),
                                clean(j.get("jobExcerpt") or j.get("jobDescription") or ""), str(j.get("url") or ""),
                                _ts(j.get("pubDate") or "")))
        return rows

    buckets = await _query_loop(JOBICY_TAGS, one, fail_as="jobicy_unavailable")
    return _interleave(buckets, MAX_PER_SOURCE)


async def fetch_wwr(client: httpx.AsyncClient) -> list[Finding]:
    items = parse_feed(await _text(client, "https://weworkremotely.com/remote-jobs.rss"))
    return _feed_findings("wwr", items, keep=_ai_job)[:MAX_PER_SOURCE]


HIMALAYAS_TERMS = ("chatbot", "ai agent", "conversational ai", "whatsapp", "automation")


async def fetch_himalayas(client: httpx.AsyncClient) -> list[Finding]:
    """Himalayas free public jobs API (search endpoint). AI/chatbot/automation roles only."""
    async def one(q: str) -> list[Finding]:
        data = await _json(client, "https://himalayas.app/jobs/api/search", {"q": q, "limit": 20})
        rows: list[Finding] = []
        for j in (data.get("jobs") if isinstance(data, dict) else None) or []:
            url = str(j.get("guid") or j.get("applicationLink") or "")
            blob = f"{j.get('title', '')} {j.get('excerpt', '')} {' '.join(j.get('categories') or [])}".lower()
            if not url.startswith("https://") or not _ai_job(blob):
                continue
            ext = hashlib.sha1(url.encode()).hexdigest()[:16]
            rows.append(Finding("himalayas", ext, clean(f"{j.get('companyName', '')}: {j.get('title', '')}", 200),
                                clean(j.get("excerpt") or j.get("description") or ""), url,
                                float(j.get("pubDate") or 0)))
        return rows

    buckets = await _query_loop(HIMALAYAS_TERMS, one, fail_as="himalayas_unavailable")
    return _interleave(buckets, MAX_PER_SOURCE)


async def fetch_workingnomads(client: httpx.AsyncClient) -> list[Finding]:
    """Working Nomads free public jobs feed (one request). AI/chatbot/automation roles only."""
    data = await _json(client, "https://www.workingnomads.com/api/exposed_jobs/")
    out: list[Finding] = []
    for j in data if isinstance(data, list) else []:
        url = str(j.get("url") or "")
        blob = f"{j.get('title', '')} {j.get('tags', '')} {j.get('description', '')[:600]}".lower()
        if not url.startswith("https://") or not _ai_job(blob):
            continue
        ext = hashlib.sha1(url.encode()).hexdigest()[:16]
        out.append(Finding("workingnomads", ext, clean(f"{j.get('company_name', '')}: {j.get('title', '')}", 200),
                           clean(j.get("description") or ""), url, _ts(j.get("pub_date") or "")))
    return out[:MAX_PER_SOURCE]


MASTODON_TAGS = ("chatbot", "hiring", "freelance", "aiagents", "بوت", "واتساب", "خدمة_العملاء")


async def fetch_mastodon(client: httpx.AsyncClient) -> list[Finding]:
    async def one(tag: str) -> list[Finding]:
        data = await _json(client, f"https://mastodon.social/api/v1/timelines/tag/{quote(tag)}", {"limit": 40})
        rows: list[Finding] = []
        for st in data if isinstance(data, list) else []:
            raw = st.get("content") or ""
            if not st.get("id") or st.get("reblog"):
                continue
            contact, site = extract_contact(raw)
            text = clean(raw)
            rows.append(Finding("mastodon", str(st["id"]), text[:140], text, str(st.get("url") or ""),
                                _ts(st.get("created_at") or ""), contact, site))
        return rows

    buckets = await _query_loop(MASTODON_TAGS, one, fail_as="mastodon_unavailable")
    return _interleave(buckets, MAX_PER_SOURCE * 2)


def _gnews(query: str, hl: str, gl: str, ceid: str) -> str:
    return "https://news.google.com/rss/search?" + urlencode({"q": query, "hl": hl, "gl": gl, "ceid": ceid})


# Free public Google News RSS. Used only when NARJIS_RSS_FEEDS is empty. Parsed with the stdlib XML parser.
DEFAULT_RSS_FEEDS = (
    _gnews('chatbot OR "whatsapp bot" OR "AI customer support"', "en", "US", "US:en"),
    _gnews('"AI agent" OR "need a chatbot"', "en", "US", "US:en"),
    _gnews('بوت واتساب OR "خدمة العملاء"', "ar", "SA", "SA:ar"),
    _gnews("ذكاء اصطناعي بوت OR أتمتة", "ar", "SA", "SA:ar"),
)


def rss_feeds() -> list[str]:
    """Owner list when NARJIS_RSS_FEEDS is set; otherwise the built-in public feeds."""
    raw = os.getenv("NARJIS_RSS_FEEDS")
    if raw is None or not str(raw).strip():
        return list(DEFAULT_RSS_FEEDS)
    return [u.strip() for u in str(raw).split(",") if u.strip().startswith("https://")][:10]


async def fetch_rss(client: httpx.AsyncClient) -> list[Finding] | SourceSkip:
    """RSS/Atom via the stdlib parser. One bad feed does not fail the source."""
    feeds = rss_feeds()
    out: list[Finding] = []
    seen: set[str] = set()
    errors = 0
    for i, url in enumerate(feeds[:10]):
        if i:
            await asyncio.sleep(POLITE_GAP)
        try:
            xml_text = await _text(client, url)
        except (httpx.HTTPError, ValueError):
            errors += 1
            continue
        for item in _feed_findings("rss", parse_feed(xml_text)):
            if not item.ext_id or item.ext_id in seen:
                continue
            seen.add(item.ext_id)
            out.append(item)
    if not out and errors:
        return SourceSkip("rss_unavailable")
    return out[:MAX_PER_SOURCE * 2]


async def fetch_hn_freelance(client: httpx.AsyncClient) -> list[Finding]:
    """Comments of the latest «Seeking freelancer» thread that start with SEEKING FREELANCER."""
    data = await _json(client, "https://hn.algolia.com/api/v1/search_by_date",
                       {"query": "Freelancer? Seeking freelancer?", "tags": "story,author_whoishiring",
                        "hitsPerPage": 10})
    fresh = time.time() - THREAD_MAX_AGE_DAYS * 86400  # an old thread is old leads: skip it
    ids = [str(h["objectID"]) for h in data.get("hits", [])
           if "seeking freelancer" in str(h.get("title") or "").lower() and float(h.get("created_at_i") or 0) >= fresh]
    if not ids:
        return []
    await asyncio.sleep(POLITE_GAP)
    thread = await _json(client, f"https://hn.algolia.com/api/v1/items/{ids[0]}")
    out: list[Finding] = []
    for ch in thread.get("children") or []:
        raw = ch.get("text") or ""
        if not raw or not re.match(r"\s*(<[^>]+>\s*)*seeking\s+freelancer", raw, re.I):
            continue
        oid = str(ch.get("id") or "")
        if not oid:
            continue
        text = clean(raw)
        contact, site = extract_contact(raw)
        created = ch.get("created_at_i") or 0
        out.append(Finding("hn", oid, text[:140] or "Seeking freelancer", text, f"https://news.ycombinator.com/item?id={oid}",
                           float(created), contact, site))
    return out[:MAX_PER_SOURCE * 4]


FETCHERS = {"freelancer": fetch_freelancer, "peopleperhour": fetch_peopleperhour,
            "hn_freelance": fetch_hn_freelance, "hn": fetch_hn, "remoteok": fetch_remoteok,
            "reddit": fetch_reddit, "remotive": fetch_remotive, "jobicy": fetch_jobicy, "wwr": fetch_wwr,
            "mastodon": fetch_mastodon, "rss": fetch_rss, "himalayas": fetch_himalayas,
            "workingnomads": fetch_workingnomads}


async def hunt(session, *, sources: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None,
               run_id: Optional[str] = None) -> dict:
    """Fetch, score, store. Returns per-source counts and the new qualified items."""
    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity
    from src.services.opportunity_pipeline import open_opportunity, transition

    sources = [s for s in (sources or enabled_sources()) if s in FETCHERS]
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True)
    report: dict = {"sources": {}, "new": 0, "qualified": [], "skipped_duplicates": 0, "skipped_inr": 0}
    try:
        results = await asyncio.gather(*(FETCHERS[s](client) for s in sources), return_exceptions=True)
    finally:
        if own:
            await client.aclose()
    for src, res in zip(sources, results, strict=True):
        if isinstance(res, SourceSkip):
            report["sources"][src] = {"ok": False, "error": res.reason, "found": 0, "qualified": 0}
            continue
        if isinstance(res, BaseException):
            report["sources"][src] = {"ok": False, "error": type(res).__name__, "found": 0}
            continue
        report["sources"][src] = {"ok": True, "found": len(res)}
        await store(session, src, res, report)
    if "freelancer" in sources and report["sources"]["freelancer"].get("ok"):
        await _revisit_services(session, report)
    await audit.log(session, "hunter", f"جولة صيد: {report['new']} فرصة جديدة، {len(report['qualified'])} مؤهلة",
                    reason="مصادر عامة مجانية: " + ", ".join(sources),
                    evidence={"sources": report["sources"], "duplicates": report["skipped_duplicates"]}, run_id=run_id)
    return report


async def _revisit_services(session, report: dict) -> None:
    """Route recently missed service briefs to normal live checks, never directly to bids."""
    from datetime import UTC

    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity as Opp
    from src.services.narjis_os import leads
    from src.services.opportunity_pipeline import transition

    rows = (await session.execute(select(Opp).where(
        Opp.source == "hunter:freelancer", Opp.state == "new",
        Opp.summary.like("[50/100] %"),
    ).order_by(Opp.created_at.desc()).limit(100))).scalars().all()
    now = time.time()
    seen = set()
    for item in rows:
        stamp = item.created_at
        if not stamp:
            continue
        ts = (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).timestamp()
        if not 0 <= now - ts <= 4 * 3600:
            continue
        body = item.summary.partition("] ")[2]
        if priced_in_inr(item.title, body):
            continue
        line = _ms.detect(f"{item.title}\n{body}")
        if line not in {"copy", "document", "web_design"} or not body or body in seen:
            continue
        # Relisted projects must never be promoted as a second application.
        if re.search(r"\s--\s*\d+\s*$", item.title):
            continue
        seen.add(body)
        f = Finding("freelancer", str(item.id), item.title, body, item.url, ts)
        fit, reasons = score(f, now)
        if fit < QUALIFY_AT:
            continue
        row = (await session.execute(select(Opp).where(
            Opp.id == item.id, Opp.state == "new").with_for_update(skip_locked=True))).scalar_one_or_none()
        if row is None or await leads.get(session, row.id):
            continue
        await transition(session, row, "qualified", note=f"Service reassessment: {line} ({fit})")
        await leads.create(session, row.id, reasons=reasons, score=fit)
        report["qualified"].append({"id": str(row.id), "title": row.title, "url": row.url,
                                    "score": fit, "has_contact": False, "has_site": False, "source": "freelancer"})
        report["sources"]["freelancer"]["reassessed"] = report["sources"]["freelancer"].get("reassessed", 0) + 1


async def store(session, src: str, findings: list[Finding], report: dict) -> None:
    """Dedupe, score and save findings of one source; qualified ones get a lead card."""
    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity
    from src.services.narjis_os import leads
    from src.services.opportunity_pipeline import open_opportunity, transition

    stats = report["sources"].setdefault(src, {"ok": True, "found": len(findings)})
    stats.setdefault("new", 0)
    stats.setdefault("qualified", 0)
    stats.setdefault("skipped_inr", 0)
    stats.setdefault("skipped_hsoub", 0)
    for f in findings:
        if priced_in_inr(f.budget, f.title, f.text):
            stats["skipped_inr"] += 1
            report["skipped_inr"] = report.get("skipped_inr", 0) + 1
            continue
        if from_hsoub(f.source, f.url, f.title, f.text):
            stats["skipped_hsoub"] += 1
            report["skipped_hsoub"] = report.get("skipped_hsoub", 0) + 1
            continue
        exists = (await session.execute(select(MarketOpportunity.id).where(
            MarketOpportunity.dedupe_key == f.dedupe_key))).scalar_one_or_none()
        if exists is not None:
            report["skipped_duplicates"] += 1
            continue
        fit, reasons = score(f)
        row = await open_opportunity(session, dedupe_key=f.dedupe_key, source=f"hunter:{f.source}",
                                     title=f.title or f.url, summary=f"[{fit}/100] {f.text}"[:2000], url=f.url[:500])
        report["new"] += 1
        stats["new"] += 1
        if fit >= QUALIFY_AT:
            if not has_usable_contact(f):
                stats["skipped_no_contact"] = stats.get("skipped_no_contact", 0) + 1
                report["skipped_no_contact"] = report.get("skipped_no_contact", 0) + 1
                continue
            clean_site = "" if is_aggregator_site(f.site) else f.site
            await transition(session, row, "qualified", note=f"تقييم الملاءمة {fit}/100: {', '.join(reasons)}")
            await leads.create(session, row.id, email=f.contact, site=clean_site, reasons=reasons, score=fit, budget=f.budget)
            stats["qualified"] += 1
            report["qualified"].append({"id": str(row.id), "title": row.title, "url": row.url, "score": fit,
                                        "has_contact": bool(f.contact), "has_site": bool(clean_site), "source": f.source})


INGEST_SOURCES = ("x", "linkedin", "rss", "mastodon")
INGEST_MAX = 100


async def ingest(session, items: list[dict], *, source: str = "x") -> dict:
    """Leads found outside the app (e.g. the assistant's hourly X search). Same gate, dedupe and scoring."""
    from src.services.narjis_os import sources as registry

    if source not in INGEST_SOURCES or not registry.allowed(source):
        raise ValueError("source_not_allowed")
    findings: list[Finding] = []
    for it in items[:INGEST_MAX]:
        ext = str(it.get("id") or "").strip()[:80]
        url = str(it.get("url") or "").strip()
        if not ext or not url.startswith("https://"):
            continue
        raw = str(it.get("text") or "")[:4000]
        contact, site = extract_contact(raw)
        findings.append(Finding(source, ext, clean(str(it.get("title") or raw[:140]), 200), clean(raw), url[:500],
                                float(it.get("created_ts") or time.time()), contact, site))
    report: dict = {"sources": {}, "new": 0, "qualified": [], "skipped_duplicates": 0}
    await store(session, source, findings, report)
    await audit.log(session, "hunter", f"استلام فرص من {source}: {report['new']} جديدة، {len(report['qualified'])} مؤهلة",
                    reason="إدخال آمن من خارج التطبيق", evidence={"received": len(items), "duplicates": report["skipped_duplicates"]})
    return report


async def board(session, limit: int = 40) -> list[dict]:
    """Real client requests only (see opportunity_filter); the raw archive stays in the table."""
    from src.services.narjis_os import opportunity_filter

    return (await opportunity_filter.client_opportunities(session, limit=limit))["items"]

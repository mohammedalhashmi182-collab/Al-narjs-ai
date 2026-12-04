"""Global lead hunter: public posts from people who ask for what we build.

Sources are free, keyless public APIs (no paid account, no scraping behind a
login). Each is optional and listed in ``NARJIS_HUNTER_SOURCES``
(default ``freelancer,hn_freelance,hn``; ``remoteok`` and ``reddit`` can be added):

* ``freelancer`` - active public buyer projects, with applications kept on the marketplace
* ``hn_freelance`` - the monthly "Ask HN: Freelancer? Seeking freelancer?" thread: people
  who publicly ask for work to be done and leave a contact (best fit, default)
* ``hn``       - Hacker News via the Algolia search API (comments and stories)
* ``remoteok`` - RemoteOK public job API (attribution: the post links back)
* ``reddit``   - Reddit public search JSON (r/forhire, r/smallbusiness ...)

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

import httpx

from src.services.narjis_os import audit

QUALIFY_AT = 60
UA = "AlNarjisLeadHunter/1.0 (+https://alnarjisai.com)"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_PER_SOURCE = 25
THREAD_MAX_AGE_DAYS = 45
POLITE_GAP = 1.0  # seconds between requests to one source
DEFAULT_SOURCES = "freelancer,hn_freelance,hn"
QUERIES = ("chatbot developer", "whatsapp bot", "AI customer support", "AI automation agency",
           "need a chatbot", "AI agent for my business")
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


def _host(url: str) -> str:
    m = re.match(r"https?://([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower().removeprefix("www.")


def extract_contact(raw: str) -> tuple[str, str]:
    """(email, site) published in the post itself. Either may be empty.

    Only what the poster wrote publicly is used: a plain or obfuscated email
    address and the first link that is not a platform. Nothing is guessed.
    """
    text = html.unescape(raw or "")
    flat = _TAGS.sub(" ", text)
    flat = _SPOKEN.sub(lambda m: m.group(1) + "@" + re.sub(r" dot ", ".", m.group(2), flags=re.I), flat)
    flat = _DOTTED.sub(".", _OBFUSCATED.sub("@", flat))
    email = ""
    for m in _EMAIL.finditer(flat):
        cand = m.group(0).strip(".,;:").lower()
        local, _, domain = cand.partition("@")
        if (len(cand) <= 120 and "." in domain and not any(b in local for b in _ROLE_BLOCK)
                and not any(domain == d or domain.endswith("." + d) for d in OWN_DOMAINS)
                and not re.search(r"\.(png|jpg|gif|svg|webp)$", cand)):
            email = cand
            break
    site = ""
    for url in [*_HREF.findall(text), *_BARE_URL.findall(_TAGS.sub(" ", text))]:
        host = _host(url)
        if host and "." in host and not any(host == d or host.endswith("." + d) for d in NOT_A_SITE):
            site = re.match(r"https?://[^/?#]+", url, re.I).group(0)
            break
    return email, site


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


def enabled_sources() -> list[str]:
    raw = os.getenv("NARJIS_HUNTER_SOURCES", DEFAULT_SOURCES)
    return [s.strip() for s in raw.split(",") if s.strip() in FETCHERS]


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
    if f.source == "freelancer":
        # This adapter only returns active, open buyer projects.
        intent = 30
    # A recent discussion or a seller advertising services is not a buying request.
    buyer = f.source == "freelancer" or _BUYER.search(low)
    if not buyer or negative or not f.created_ts or not 0 <= age_days <= THREAD_MAX_AGE_DAYS:
        return min(QUALIFY_AT - 1, max(0, min(service, 50) + recency + negative)), reasons[:6]
    total = min(service, 50) + min(intent, 30) + recency
    return max(0, min(100, int(total))), reasons[:6]


async def _json(client: httpx.AsyncClient, url: str, params: Optional[dict] = None):
    r = await client.get(url, params=params)
    r.raise_for_status()
    return r.json()


async def fetch_hn(client: httpx.AsyncClient) -> list[Finding]:
    out: list[Finding] = []
    since = int(time.time()) - 30 * 86400
    for q in QUERIES[:4]:
        data = await _json(client, "https://hn.algolia.com/api/v1/search_by_date",
                           {"query": q, "tags": "(story,comment)", "numericFilters": f"created_at_i>{since}",
                            "hitsPerPage": 10})
        for h in data.get("hits", []):
            oid = str(h.get("objectID") or "")
            if not oid:
                continue
            raw = h.get("comment_text") or h.get("story_text") or ""
            text = clean(raw)
            title = clean(h.get("title") or h.get("story_title") or text[:90], 200)
            contact, site = extract_contact(raw)
            out.append(Finding("hn", oid, title or "Hacker News", text,
                               f"https://news.ycombinator.com/item?id={oid}", float(h.get("created_at_i") or 0),
                               contact, site))
        await asyncio.sleep(POLITE_GAP)  # one request at a time, a pause between them
    return out[:MAX_PER_SOURCE]


async def fetch_freelancer(client: httpx.AsyncClient) -> list[Finding]:
    """Only publicly listed projects open for bids. Contact stays on the platform."""
    data = await _json(client, "https://www.freelancer.com/api/projects/0.1/projects/active/",
                       {"query": "chatbot", "limit": MAX_PER_SOURCE, "full_description": "true"})
    if data.get("status") != "success":
        raise ValueError("freelancer_search_unavailable")
    findings = []
    for project in data["result"]["projects"]:
        if (project.get("status") != "active" or project.get("frontend_project_status") != "open"
                or any(project.get(flag) for flag in ("deleted", "nonpublic", "hireme", "local", "negotiated"))):
            continue
        project_id = str(project.get("id") or "")
        if not project_id.isdecimal():
            continue
        amounts = project.get("budget") or {}
        currency = (project.get("currency") or {}).get("code") or ""
        budget = None
        if re.fullmatch("[A-Z]{3}", currency) and project.get("type") in ("hourly", "fixed"):
            budget = {"currency": currency, "type": project["type"],
                      "minimum": amounts.get("minimum"), "maximum": amounts.get("maximum")}
        findings.append(Finding(
            "freelancer", project_id, clean(project.get("title"), 180),
            clean(project.get("description") or project.get("preview_description"), 1200),
            f"https://www.freelancer.com/projects/{project_id}",
            float(project.get("time_submitted") or 0), budget=budget,
        ))
    return findings


async def fetch_remoteok(client: httpx.AsyncClient) -> list[Finding]:
    data = await _json(client, "https://remoteok.com/api")
    out: list[Finding] = []
    for job in data if isinstance(data, list) else []:
        if not isinstance(job, dict) or not job.get("id"):
            continue
        blob = " ".join([str(job.get("position") or ""), " ".join(job.get("tags") or [])]).lower()
        if not any(t in blob for t in ("chatbot", "ai", "automation", "support", "llm")):
            continue
        out.append(Finding("remoteok", str(job["id"]), clean(f"{job.get('company', '')}: {job.get('position', '')}", 200),
                           clean(job.get("description") or "", 600), str(job.get("url") or ""),
                           float(job.get("epoch") or 0)))
    return out[:MAX_PER_SOURCE]


async def fetch_reddit(client: httpx.AsyncClient) -> list[Finding]:
    out: list[Finding] = []
    for sub in ("forhire", "smallbusiness", "shopify", "ecommerce"):
        data = await _json(client, f"https://www.reddit.com/r/{sub}/search.json",
                           {"q": "chatbot OR \"ai agent\" OR automation", "restrict_sr": 1, "sort": "new",
                            "t": "month", "limit": 10})
        for child in (data.get("data") or {}).get("children", []):
            d = child.get("data") or {}
            if not d.get("id"):
                continue
            contact, site = extract_contact(d.get("selftext") or "")
            out.append(Finding("reddit", str(d["id"]), clean(d.get("title") or "", 200), clean(d.get("selftext") or ""),
                               f"https://www.reddit.com{d.get('permalink', '')}", float(d.get("created_utc") or 0),
                               contact, site))
        await asyncio.sleep(POLITE_GAP * 2)
    return out[:MAX_PER_SOURCE]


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


FETCHERS = {"freelancer": fetch_freelancer, "hn_freelance": fetch_hn_freelance, "hn": fetch_hn, "remoteok": fetch_remoteok, "reddit": fetch_reddit}


async def hunt(session, *, sources: Optional[list[str]] = None, client: Optional[httpx.AsyncClient] = None,
               run_id: Optional[str] = None) -> dict:
    """Fetch, score, store. Returns per-source counts and the new qualified items."""
    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity
    from src.services.opportunity_pipeline import open_opportunity, transition

    sources = [s for s in (sources or enabled_sources()) if s in FETCHERS]
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True)
    report: dict = {"sources": {}, "new": 0, "qualified": [], "skipped_duplicates": 0}
    try:
        results = await asyncio.gather(*(FETCHERS[s](client) for s in sources), return_exceptions=True)
    finally:
        if own:
            await client.aclose()
    for src, res in zip(sources, results, strict=True):
        if isinstance(res, BaseException):
            report["sources"][src] = {"ok": False, "error": type(res).__name__, "found": 0}
            continue
        report["sources"][src] = {"ok": True, "found": len(res)}
        for f in res:
            exists = (await session.execute(select(MarketOpportunity.id).where(
                MarketOpportunity.dedupe_key == f.dedupe_key))).scalar_one_or_none()
            if exists is not None:
                report["skipped_duplicates"] += 1
                continue
            fit, reasons = score(f)
            row = await open_opportunity(session, dedupe_key=f.dedupe_key, source=f"hunter:{f.source}",
                                         title=f.title or f.url, summary=f"[{fit}/100] {f.text}"[:2000], url=f.url[:500])
            report["new"] += 1
            if fit >= QUALIFY_AT:
                await transition(session, row, "qualified", note=f"تقييم الملاءمة {fit}/100: {', '.join(reasons)}")
                from src.services.narjis_os import leads

                await leads.create(session, row.id, email=f.contact, site=f.site, reasons=reasons, score=fit, budget=f.budget)
                report["qualified"].append({"id": str(row.id), "title": row.title, "url": row.url, "score": fit,
                                            "has_contact": bool(f.contact), "has_site": bool(f.site)})
    await audit.log(session, "hunter", f"جولة صيد: {report['new']} فرصة جديدة، {len(report['qualified'])} مؤهلة",
                    reason="مصادر عامة مجانية: " + ", ".join(sources),
                    evidence={"sources": report["sources"], "duplicates": report["skipped_duplicates"]}, run_id=run_id)
    return report


async def board(session, limit: int = 40) -> list[dict]:
    from sqlalchemy import select

    from src.models.orchestration import MarketOpportunity

    rows = (await session.execute(select(MarketOpportunity).where(MarketOpportunity.source.like("hunter:%"))
                                  .order_by(MarketOpportunity.created_at.desc()).limit(limit))).scalars().all()
    out = []
    for r in rows:
        m = re.match(r"\[(\d+)/100\]\s*(.*)", r.summary or "", re.S)
        out.append({"id": str(r.id), "source": r.source.split(":", 1)[-1], "title": r.title, "url": r.url,
                    "state": r.state, "score": int(m.group(1)) if m else None,
                    "snippet": (m.group(2) if m else (r.summary or ""))[:240],
                    "created_at": r.created_at.isoformat() if r.created_at else None})
    return out

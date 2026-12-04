"""Global lead hunter: public posts from people who ask for what we build.

Sources are free, keyless public APIs (no paid account, no scraping behind a
login). Each is optional and listed in ``NARJIS_HUNTER_SOURCES``
(default ``hn,remoteok``; ``reddit`` can be added):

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
DEFAULT_SOURCES = "hn,remoteok"
QUERIES = ("chatbot developer", "whatsapp bot", "AI customer support", "AI automation agency",
           "need a chatbot", "AI agent for my business")
SERVICE_TERMS = {
    "chatbot": 18, "chat bot": 18, "whatsapp": 16, "customer support": 14, "customer service": 14,
    "ai agent": 14, "automation": 10, "automate": 10, "shopify": 8, "woocommerce": 8, "ecommerce": 6,
    "e-commerce": 6, "lead generation": 8, "crm": 6, "voice agent": 10, "faq": 8, "arabic": 10,
    "بوت": 18, "واتساب": 16, "خدمة العملاء": 14, "أتمتة": 10, "متجر": 6, "ذكاء اصطناعي": 10,
}
INTENT_TERMS = {"looking for": 14, "need": 10, "hiring": 10, "seeking": 10, "want to hire": 14, "[hiring]": 16,
                "budget": 8, "freelance": 8, "contract": 6, "help me": 6, "نبحث": 14, "أبحث": 14, "مطلوب": 14,
                "احتاج": 10, "أحتاج": 10}
NEGATIVE_TERMS = {"[for hire]": -40, "for hire": -25, "i am a developer": -20, "my portfolio": -15,
                  "who wants to be hired": -40, "seeking work": -30}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s\-().]{7,}\d")
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class Finding:
    source: str
    ext_id: str
    title: str
    text: str
    url: str
    created_ts: float = 0.0

    @property
    def dedupe_key(self) -> str:
        return f"hunt:{self.source}:{hashlib.sha1(self.ext_id.encode()).hexdigest()[:20]}"


def enabled_sources() -> list[str]:
    raw = os.getenv("NARJIS_HUNTER_SOURCES", DEFAULT_SOURCES)
    return [s.strip() for s in raw.split(",") if s.strip() in ("hn", "remoteok", "reddit")]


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
    total = min(service, 50) + min(intent, 30) + recency + negative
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
            text = clean(h.get("comment_text") or h.get("story_text") or "")
            title = clean(h.get("title") or h.get("story_title") or text[:90], 200)
            out.append(Finding("hn", oid, title or "Hacker News", text,
                               f"https://news.ycombinator.com/item?id={oid}", float(h.get("created_at_i") or 0)))
    return out[:MAX_PER_SOURCE]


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
            out.append(Finding("reddit", str(d["id"]), clean(d.get("title") or "", 200), clean(d.get("selftext") or ""),
                               f"https://www.reddit.com{d.get('permalink', '')}", float(d.get("created_utc") or 0)))
    return out[:MAX_PER_SOURCE]


FETCHERS = {"hn": fetch_hn, "remoteok": fetch_remoteok, "reddit": fetch_reddit}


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
                report["qualified"].append({"id": str(row.id), "title": row.title, "url": row.url, "score": fit})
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

"""What the owner sees as an opportunity: a real, current client request, once, never in rupees.

The hunter keeps every public finding it reads (news, job boards, unqualified posts) so it does
not read them twice. That archive is not a list of clients. This module decides which rows are
shown in the owner panel and counts what was left out, by reason. Nothing is deleted.
"""
from __future__ import annotations

import copy
import os
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable, Optional

FRESH_DAYS = 14          # an older public request is almost always closed
OPEN_STATES = ("qualified", "contacted")
# Sources that publish articles or vacancies, never a client brief.
NEWS_SOURCES = frozenset({"rss"})
JOB_SOURCES = frozenset({"remoteok", "remotive", "jobicy", "wwr", "himalayas", "workingnomads"})
CLIENT_MARKETPLACES = frozenset({"freelancer", "peopleperhour"})

REASONS_AR = {
    "job": "إعلانات وظايف",
    "news": "أخبار ومقالات ونقاشات",
    "inr": "مسعّرة بالروبية الهندية",
    "currency_unknown": "عملتها غير مذكورة",
    "duplicate": "مكررة",
    "own_site": "سجلات داخلية",
    "unfit": "خارج خدماتنا أو ملاءمتها ضعيفة",
    "old": "أقدم من 14 يوم",
    "below_minimum": "ميزانيتها أقل من تسعير الطلبات الخارجية",
    "hsoub": "منصات حسوب (خمسات ومستقل)",
}

_JOB_TITLE = re.compile(
    r"\bwho(?:'s| is| wants to be)\s+hir|\b(?:full|part)[\s-]?time\b|\b(?:senior|junior|staff|principal)\s+\w+(?:\s+\w+)?\s+(?:engineer|developer|manager|designer|analyst)\b"
    r"|\bvirtual\s+assistants?\b|\bcustomer\s+(?:service|support)\s+(?:va|agents?|reps?|representatives?|specialists?|executives?)\b"
    r"|\bsales\s+(?:development\s+)?(?:executives?|reps?|representatives?|agents?|closers?)\b|\btele(?:callers?|marketers?|sales)\b"
    r"|\bcommission[\s-]?(?:based|only)\b|\bbusiness\s+development\s+(?:partner|executive|manager)s?\b|\binternship\b|\bjob\s+(?:opening|vacancy)\b"
    r"|\bva\s+needed\b|\bconcierge\b|\bdata\s+entry\s+(?:operators?|clerks?|typists?)\b"
    r"|وظيفة شاغرة|وظائف شاغرة|دوام كامل|دوام جزئي|براتب", re.I)
_JOB_POST = re.compile(
    r"\bhiring\s*[:\-–|]|\bapplicants?\s+(?:welcome|wanted)\b|\bwe\s+are\s+hiring\b|\bjob\s+(?:description|type|responsibilities)\b"
    r"|\b(?:employment|job)\s+(?:type|position)\b|\bcommission[\s-]?(?:based|only)\b|\ba\s+comisi[oó]n\b|\bsalary\b"
    r"|\b(?:business\s+operations|executive|personal|administrative|virtual)\s+assistant\b|\bwork\s+from\s+home\s+job\b"
    r"|مطلوب\s+موظف|راتب\s+شهري", re.I)
_NEWS_TITLE = re.compile(r"^\s*(?:show|tell|launch)\s+hn\b|^\s*ask\s+hn\b|\b(?:announces?|introduces?|unveils?|launches|raises \$)\b", re.I)
# Hacker News thread names ("Ask HN", "Show HN"): a comment's stored title is its thread's name,
# so the thread name says nothing about whether the comment is a client request. Judge by the text.
_HN_THREAD = re.compile(r"^\s*(?:ask|show|tell|launch)\s+hn\b", re.I)
_TRAILING_COPY = re.compile(r"\s*(?:--|—|–|-|#)\s*\d+\s*$")


def normal_title(title: str) -> str:
    """Same request reposted: ignore case, punctuation and the platform's «-- 2» suffix."""
    base = _TRAILING_COPY.sub("", str(title or "").casefold())
    return re.sub(r"[\W_]+", " ", base).strip()


def normal_url(url: str) -> str:
    base = re.split(r"[?#]", str(url or "").strip().casefold(), maxsplit=1)[0]
    return re.sub(r"^https?://(?:www\.)?", "", base).rstrip("/")


def reject_reason(*, source: str, title: str, text: str = "", url: str = "", budget: Optional[dict] = None,
                  require_currency: bool = True) -> Optional[str]:
    """None for a real client request, otherwise the reason key it is left out."""
    from src.services.narjis_os import hunter

    src = str(source or "").split(":", 1)[-1]
    if "alnarjisai.com" in normal_url(url):
        return "own_site"
    if hunter.priced_in_inr(budget, title, text):
        return "inr"
    if hunter.from_hsoub(src, url, title, text):
        return "hsoub"
    if src in NEWS_SOURCES:
        return "news"
    if src in JOB_SOURCES or _JOB_TITLE.search(title or "") or _JOB_POST.search((title or "") + " " + (text or "")):
        return "job"
    if src in CLIENT_MARKETPLACES:
        # Freelancer always posts a currency. A saved row without it cannot be proven rupee-free.
        # PeoplePerHour may omit the amount: no posted budget is not judged on price or currency.
        if require_currency and src == "freelancer" and not (budget or {}).get("currency"):
            return "currency_unknown"
        if require_currency and src == "peopleperhour" and budget and not budget.get("currency"):
            return "currency_unknown"
    elif src == "hn" and _HN_THREAD.search(title or ""):
        if not hunter._BUYER.search(text or ""):
            return "news"
    elif _NEWS_TITLE.search(title or "") or not hunter._BUYER.search(f"{title} {text}"):
        return "news"
    # «تسعير الطلبات الخارجية» (23 Dec 2026): a posted budget below the service's minimum is left out.
    from src.services.narjis_os import pricing_minimums

    if pricing_minimums.evaluate(title=title or "", text=text or "", budget=budget)["verdict"] == "below_minimum":
        return "below_minimum"
    return None


class Deduper:
    def __init__(self) -> None:
        self._seen: set[str] = set()

    def repeated(self, title: str, url: str) -> bool:
        keys = {k for k in ("t:" + normal_title(title), "u:" + normal_url(url)) if len(k) > 2}
        hit = bool(keys & self._seen)
        self._seen |= keys
        return hit


BATCH = 200


def _iso(value):
    """Same text the ORM object gave: a naive value (SQLite) is UTC, as the column is timezone-aware."""
    if not value:
        return None
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value).isoformat()


def clean_items(items: Iterable[dict], *, source: str = "freelancer") -> tuple[list[dict], dict[str, int]]:
    """Filter already-built dicts (title, url, budget, snippet). Order is kept."""
    seen, kept, out = Deduper(), [], {}
    for it in items:
        why = reject_reason(source=it.get("source") or source, title=it.get("title") or "",
                            text=it.get("snippet") or "", url=it.get("url") or "", budget=it.get("budget"),
                            require_currency=False)
        if why is None and seen.repeated(it.get("title") or "", it.get("url") or ""):
            why = "duplicate"
        if why:
            out[why] = out.get(why, 0) + 1
        else:
            kept.append(it)
    return kept, out


async def _budgets(session, ids: list) -> dict[str, Any]:
    from sqlalchemy import select

    from src.models import Decision
    from src.services.narjis_os import leads

    found: dict[str, Any] = {}
    for i in range(0, len(ids), 400):
        chunk = [f"lead:{x}" for x in ids[i:i + 400]]
        for key, ev in (await session.execute(select(Decision.decision, Decision.evidence).where(
                Decision.actor == leads.ACTOR, Decision.decision.in_(chunk)))).all():
            found[key[5:]] = (ev or {}).get("budget")
    return found


# Neon network-transfer guard (30 Dec 2026): the owner overview reads every fresh hunted row
# (title + summary) on each load. The result only changes when the hunter adds rows (every 20
# minutes), so reuse it for a few minutes instead of pulling the same rows from the database again.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_MAX = 16


def _cache_ttl() -> float:
    try:
        return max(0.0, float(os.getenv("NARJIS_OPP_CACHE_SECONDS", "600")))
    except ValueError:
        return 600.0


def clear_cache() -> None:
    _CACHE.clear()


async def client_opportunities(session, *, limit: int = 40, now: Optional[datetime] = None) -> dict:
    """{"items": [...], "counts": {...}} for the owner panel. Counts cover the whole archive."""
    ttl = _cache_ttl()
    key = None
    if now is None and ttl > 0:
        bind = session.get_bind() if hasattr(session, "get_bind") else None
        key = (limit, str(getattr(bind, "url", "")))
        hit = _CACHE.get(key)
        if hit is not None and time.monotonic() - hit[0] < ttl:
            return copy.deepcopy(hit[1])
    result = await _client_opportunities(session, limit=limit, now=now)
    if key is not None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = (time.monotonic(), copy.deepcopy(result))
    return result


async def _client_opportunities(session, *, limit: int = 40, now: Optional[datetime] = None) -> dict:
    from sqlalchemy import func, select

    from src.models.orchestration import MarketOpportunity as Opp

    since = (now or datetime.now(UTC)) - timedelta(days=FRESH_DAYS)
    hunted = Opp.source.like("hunter:%")
    out: dict[str, int] = {}
    total = 0

    def drop(why: str, n: int = 1) -> None:
        out[why] = out.get(why, 0) + int(n)

    # Jobs, news and unqualified rows are counted in the database, never loaded.
    for source, state, n in (await session.execute(
            select(Opp.source, Opp.state, func.count()).where(hunted).group_by(Opp.source, Opp.state))).all():
        total += int(n)
        src = source.split(":", 1)[-1]
        if src in NEWS_SOURCES:
            drop("news", n)
        elif src in JOB_SOURCES:
            drop("job", n)
        elif state not in OPEN_STATES:
            drop("unfit", n)
    closed = [f"hunter:{s}" for s in NEWS_SOURCES | JOB_SOURCES]
    base = (hunted, Opp.source.not_in(closed), Opp.state.in_(OPEN_STATES))
    drop("old", (await session.execute(select(func.count()).select_from(Opp).where(*base, Opp.created_at < since))).scalar() or 0)
    # Only the columns used below, read in small batches instead of every row of the fortnight as ORM
    # objects at once. Same rows, same order, same budgets, so the result is unchanged.
    ids = (await session.execute(select(Opp.id).where(*base, Opp.created_at >= since))).scalars().all()
    budgets = await _budgets(session, ids)
    del ids
    stmt = (select(Opp.id, Opp.source, Opp.title, Opp.summary, Opp.url, Opp.state, Opp.created_at)
            .where(*base, Opp.created_at >= since).order_by(Opp.created_at.desc())
            .execution_options(yield_per=BATCH))
    seen, items = Deduper(), []
    result = await session.stream(stmt)
    try:
        async for r in result:
            m = re.match(r"\[(\d+)/100\]\s*(.*)", r.summary or "", re.S)
            text = m.group(2) if m else (r.summary or "")
            budget = budgets.get(str(r.id))
            why = reject_reason(source=r.source, title=r.title, text=text, url=r.url or "", budget=budget)
            if why is None and seen.repeated(r.title, r.url or ""):
                why = "duplicate"
            if why:
                drop(why)
                continue
            items.append({"id": str(r.id), "source": r.source.split(":", 1)[-1], "title": r.title, "url": r.url,
                          "state": r.state, "score": int(m.group(1)) if m else None, "snippet": text[:240],
                          "budget": budget, "created_at": _iso(r.created_at)})
    finally:
        await result.close()
    excluded = {k: v for k, v in out.items() if v}
    return {"items": items[:limit], "counts": {
        "valid": len(items), "shown": min(len(items), limit), "scanned": total, "excluded_total": sum(excluded.values()),
        "excluded": [{"key": k, "label_ar": REASONS_AR[k], "count": v}
                     for k, v in sorted(excluded.items(), key=lambda x: -x[1])],
        "window_days": FRESH_DAYS}}

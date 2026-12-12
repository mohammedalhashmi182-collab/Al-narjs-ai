"""A personalized demo bot for each outreach lead (owner requirement, asked 4 Dec 2026).

Every outreach message to a business gets a link to a demo bot on alnarjisai.com (/demo/bot/<slug>).
Owner rule 2026-12-12: a demo tailored to the client's sector; when the sector is unknown or the
business has no site/facts, the standard demo is built instead of holding the send.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

import httpx

log = logging.getLogger(__name__)

SITE = "https://alnarjisai.com"
_DEMO_RE = re.compile(r"https://alnarjisai\.com/demo/bot/([a-z0-9][a-z0-9-]{1,80})", re.I)
GENERIC_SLUGS = {"alnarjis"}
LINE_AR = "جرّبوا مساعدكم الخاص، مبني من معلومات نشاطكم: {url}"


def demo_slug_in(text: str) -> Optional[str]:
    """Slug of the personalized demo linked in the text, or None (our own generic demo does not count)."""
    for m in _DEMO_RE.finditer(text or ""):
        if m.group(1).lower() not in GENERIC_SLUGS:
            return m.group(1)
    return None


def lead_site(lead: Any) -> str:
    raw = getattr(lead, "raw_data", None) or {}
    if not isinstance(raw, dict):
        return ""
    from src.services.crm_autopilot import clean_site

    for key in ("website", "site", "url"):
        site = clean_site(str(raw.get(key) or ""))
        if site:
            return site
    enr = raw.get("enrichment")
    if isinstance(enr, dict):
        return clean_site(str(enr.get("site") or ""))
    return ""


async def lead_facts(lead: Any) -> str:
    """Public facts already stored on the lead (its listing / post), used when it has no website of its own."""
    raw = getattr(lead, "raw_data", None) or {}
    if not isinstance(raw, dict):
        return ""
    parts = []
    for key in ("description", "summary", "about", "notes", "post_text", "text"):
        v = raw.get(key)
        if isinstance(v, str) and len(v.strip()) >= 40:
            parts.append(v.strip()[:1500])
    return "\n".join(parts)[:2500]


async def demo_alive(slug: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(f"{SITE}/demo/bot/{slug}")
        return r.status_code == 200
    except httpx.HTTPError:
        return False


_SECTOR_AR = {
    "restaurant_food": "المطاعم والوجبات", "services": "الخدمات", "retail": "التجزئة",
    "professional_services": "الخدمات المهنية", "healthcare": "الرعاية الصحية",
    "ecommerce": "التجارة الإلكترونية", "real_estate": "العقارات",
}


def _sector_facts(name: str, segment: str) -> str:
    """Demo source text when a lead has no site/facts: sector-tailored when the
    sector is known, the standard demo otherwise (owner rule 2026-12-12)."""
    who = name or "المنشأة"
    sector_ar = _SECTOR_AR.get(segment)
    if sector_ar:
        return (
            f"{who} منشأة تعمل في قطاع {sector_ar}. موظف النرجس AI يرد على عملائها على الواتساب فورًا، "
            f"يجيب عن الأسئلة الشائعة في قطاع {sector_ar}، يرتّب الطلبات والمواعيد، ويتابع العملاء "
            "المهتمين حتى إتمام الطلب أو الحجز، على مدار الساعة."
        )
    return (
        f"{who} منشأة تستقبل عملاءها على الواتساب. موظف النرجس AI يرد عليهم فورًا، يجيب عن الأسئلة "
        "الشائعة، يرتّب الطلبات والمواعيد، ويتابع العملاء المهتمين حتى إتمام الطلب أو الحجز، "
        "على مدار الساعة."
    )


async def ensure_demo(session_factory: Any, lead: Any, *, crawl=None, alive=None) -> Optional[str]:
    """Return the working demo URL for this lead, building it once from the lead's own site. None if impossible."""
    from src.services.narjis_os import bot_factory, crawler
    from src.services.outreach_quality import clean_company_name

    crawl = crawl or crawler.crawl
    alive = alive or demo_alive
    raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
    saved = raw.get("demo") if isinstance(raw.get("demo"), dict) else {}
    if saved.get("slug") and await alive(saved["slug"]):
        return f"{SITE}/demo/bot/{saved['slug']}"
    site = lead_site(lead)
    facts = lead_facts(lead)
    name = clean_company_name(getattr(lead, "company_name", "") or "")["name"] or (getattr(lead, "company_name", "") or "")
    segment = (getattr(lead, "segment", "") or "unknown").strip().lower()
    if not site and not facts:
        # Sector demo when the sector is known, standard demo otherwise
        # (owner rule 2026-12-12): never hold the send for a missing site.
        facts = _sector_facts(name, segment)
    try:
        pages = []
        if site:
            try:
                pages = await crawl(site, max_pages=4)
            except Exception:  # noqa: BLE001 - fall back to the listing facts
                pages = []
        if not pages:
            from src.services.narjis_os.crawler import Page

            pages = [Page(url=site or "listing", title=name or "listing",
                          text=facts or _sector_facts(name, segment))]
        if hasattr(session_factory, "execute"):  # an open session: build inside a savepoint, the caller commits
            async with session_factory.begin_nested():
                built = await bot_factory.build(session_factory, company_name=name or site, source_url=site, pages=pages)
        else:
            async with session_factory() as s:
                built = await bot_factory.build(s, company_name=name or site, source_url=site, pages=pages)
                await s.commit()
    except Exception as exc:  # noqa: BLE001 - a demo failure only holds this lead
        log.warning("lead demo build failed: %s", type(exc).__name__)
        return None
    if not await alive(built["slug"]):
        return None
    raw["demo"] = {"slug": built["slug"], "site": site[:200],
                   "kind": "site" if site else ("sector" if segment not in ("", "unknown") else "standard"),
                   "segment": segment}
    lead.raw_data = raw
    return f"{SITE}{built['path']}"


def with_demo_line(text: str, url: str) -> str:
    """Put the demo line before the signature (a line starting with a dash)."""
    lines = (text or "").rstrip().split("\n")
    idx = len(lines)
    for i in range(len(lines) - 1, -1, -1):
        if re.match(r"^[—\-–]\s", lines[i].strip()):
            idx = i
            break
    lines[idx:idx] = ["", LINE_AR.format(url=url)]
    return "\n".join(lines)


class _CardLead:
    """Adapter so a lead card (Decision.evidence) can use ensure_demo."""

    def __init__(self, card):
        self.card = card
        ev = card.evidence or {}
        self.company_name = ev.get("company") or ev.get("title") or ""
        self.raw_data = {"site": ev.get("site") or "", "demo": ev.get("demo") if isinstance(ev.get("demo"), dict) else {}}


async def ensure_card_demo(session, card, *, crawl=None, alive=None) -> Optional[str]:
    lead = _CardLead(card)
    url = await ensure_demo(session, lead, crawl=crawl, alive=alive)
    demo = (lead.raw_data or {}).get("demo")
    if url and isinstance(demo, dict) and demo.get("slug"):
        from src.services.narjis_os import leads

        leads.update(card, demo={"slug": demo["slug"], "site": demo.get("site", "")})
    return url

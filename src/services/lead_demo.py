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

from src.services import client_brand, client_fit

log = logging.getLogger(__name__)

SITE = "https://alnarjisai.com"
_DEMO_RE = re.compile(r"https://alnarjisai\.com/demo/bot/([a-z0-9][a-z0-9-]{1,80})", re.I)
GENERIC_SLUGS = {"alnarjis"}
LINE_AR = "جرّبوا نموذج المساعد المقترح لنشاطكم: {url}"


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
    "government": "الخدمات الحكومية", "training": "التدريب", "marketing": "التسويق", "automation": "الأتمتة",
    "restaurant_food": "المطاعم والوجبات", "services": "الخدمات", "retail": "التجزئة",
    "professional_services": "الخدمات المهنية", "healthcare": "الرعاية الصحية",
    "ecommerce": "التجارة الإلكترونية", "real_estate": "العقارات",
}


def _sector_facts(name: str, segment: str) -> str:
    fit = client_fit.FITS[client_fit.sector(segment)]
    return f"نموذج توضيحي لنشاط {name or 'المنشأة'}. {fit.topic}. {fit.challenge} {fit.pitch()}"


def _shared_demo(segment: str) -> tuple[str, str]:
    """(slug, kind) of the shared demo for a lead with no site of its own.

    Sector segments use ``sector-<segment>`` (underscores slugified to
    hyphens so the slug stays valid); anything else uses the standard demo.
    """
    if segment == "retail" or (segment in client_fit.FITS and segment != "unknown"):
        return f"sector-{segment.replace('_', '-')}", "sector"
    return "standard-demo", "standard"


async def _build_shared(session: Any, slug: str, segment: str, kind: str) -> str:
    """Reuse the shared sector/standard demo, building it once if absent.

    Race-safe: the build runs in a nested savepoint, so if a concurrent
    builder wins the unique demo email, this transaction rolls back only to
    the savepoint and then reuses the winner's demo.
    """
    from src.services.narjis_os import bot_factory
    from src.services.narjis_os.crawler import Page

    if await bot_factory.get_demo(session, slug) is not None:
        return slug
    facts = _sector_facts("المنشأة", segment if kind == "sector" else "unknown")
    pages = [Page(url="listing", title="المنشأة", text=facts)]
    try:
        async with session.begin_nested():
            built = await bot_factory.build(
                session, company_name="المنشأة", source_url="", pages=pages, slug=slug,
            )
        return built["slug"]
    except Exception:
        if await bot_factory.get_demo(session, slug) is not None:
            return slug
        raise


async def ensure_demo(session_factory: Any, lead: Any, *, crawl=None, alive=None) -> Optional[str]:
    """Return the working demo URL for this lead, or None if impossible.

    Leads with a site get a per-lead demo built from that site. Leads with
    no site share one demo per sector (``sector-<segment>``), or the
    ``standard-demo`` when the sector is unknown, built from generic facts
    under the generic name «المنشأة» — never a per-lead demo, so a large
    no-site batch cannot exhaust the demo cap.

    Session contract:

    * ``session_factory`` is a factory (owned session): the demo is built
      and **committed before** the live ``alive()`` check, so the check can
      actually see it. ``lead.raw_data["demo"]`` is recorded either way.
    * ``session_factory`` is an open session: the demo is built inside a
      savepoint and the live check is **skipped** — the demo is not visible
      to the live site until the caller commits, so checking would always
      fail. The caller must commit before sending a message that links to
      the returned URL (the outreach executor's idempotency-claim commit
      does exactly that).
    """
    from src.services.narjis_os import bot_factory, crawler
    from src.services.outreach_quality import clean_company_name

    crawl = crawl or crawler.crawl
    alive = alive or demo_alive
    owned = not hasattr(session_factory, "execute")
    raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
    saved = raw.get("demo") if isinstance(raw.get("demo"), dict) else {}
    site = lead_site(lead)
    segment = (getattr(lead, "segment", "") or "unknown").strip().lower()
    if segment != "retail":
        segment = client_fit.lead_sector(lead)
    if saved.get("slug") and saved.get("site", site) == site and (site or saved.get("segment", segment) == segment):
        if owned:
            if await alive(saved["slug"]):
                return f"{SITE}/demo/bot/{saved['slug']}"
        elif await bot_factory.get_demo(session_factory, saved["slug"]) is not None:
            # Already built (possibly earlier in this transaction); the
            # caller commits, so no live check here.
            return f"{SITE}/demo/bot/{saved['slug']}"
    name = clean_company_name(getattr(lead, "company_name", "") or "")["name"] or (getattr(lead, "company_name", "") or "")
    shared = not site
    if shared:
        slug, kind = _shared_demo(segment)
    else:
        slug, kind = None, "site"
    try:
        if shared:
            if owned:
                async with session_factory() as s:
                    slug = await _build_shared(s, slug, segment, kind)
                    await s.commit()
            else:
                slug = await _build_shared(session_factory, slug, segment, kind)
        else:
            facts = await lead_facts(lead)
            brand = await client_brand.discover(site, raw.get("brand"))
            if brand:
                raw["brand"] = brand
            try:
                pages = await crawl(site, max_pages=4)
            except Exception:  # noqa: BLE001 - fall back to the listing facts
                pages = []
            if segment in {"services", "unknown"}:
                segment = client_fit.sector(segment, brand.get("name"), *(p.title for p in pages[:2]),
                                            pages[0].text if pages else "")
            name = str(brand.get("name") or name or site)[:80]
            presentation = client_brand.demo_presentation(brand, name, segment)
            if not pages:
                from src.services.narjis_os.crawler import Page

                pages = [Page(url=site, title=name or "listing",
                              text=facts or _sector_facts(name, segment))]
            if owned:
                async with session_factory() as s:
                    built = await bot_factory.build(s, company_name=name, source_url=site, pages=pages, presentation=presentation)
                    await s.commit()
            else:
                async with session_factory.begin_nested():
                    built = await bot_factory.build(session_factory, company_name=name, source_url=site, pages=pages, presentation=presentation)
            slug = built["slug"]
    except Exception as exc:  # noqa: BLE001 - a demo failure only holds this lead
        log.warning("lead demo build failed: %s", type(exc).__name__)
        return None
    demo = {"slug": slug, "site": site[:200], "kind": kind, "segment": segment}
    if shared:
        demo["shared"] = True
    raw["demo"] = demo
    lead.raw_data = raw
    if owned and not await alive(slug):
        return None
    return f"{SITE}/demo/bot/{slug}"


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
        self.segment = ev.get("sector") or "unknown"
        self.raw_data = {"site": ev.get("site") or "", "demo": ev.get("demo") if isinstance(ev.get("demo"), dict) else {}}


async def ensure_card_demo(session, card, *, crawl=None, alive=None) -> Optional[str]:
    lead = _CardLead(card)
    url = await ensure_demo(session, lead, crawl=crawl, alive=alive)
    demo = (lead.raw_data or {}).get("demo")
    if url and isinstance(demo, dict) and demo.get("slug"):
        from src.services.narjis_os import leads

        leads.update(card, demo={"slug": demo["slug"], "site": demo.get("site", "")})
    return url


async def build_growth_demo(session, name, activity, site="", color=None):
    """Build a private, project-specific demo even without a public website."""
    from src.services import client_brand, client_fit
    from src.services.narjis_os import bot_factory, crawler
    import asyncio
    import httpx

    segment = client_fit.sector(activity, name)
    brand, pages = {}, []
    if site:
        try:
            async with asyncio.timeout(4):
                brand, pages = await asyncio.gather(client_brand.discover(site), crawler.crawl(site, max_pages=2))
        except (TimeoutError, ValueError, OSError, httpx.HTTPError):
            pass
    if color:
        brand["color"] = color
    presentation = client_brand.demo_presentation(brand, name, segment)
    presentation["growth"] = True
    facts = crawler.Page(url=site, title=name, text=f"{activity}. {_sector_facts(name, segment)}")
    built = await bot_factory.build(session, company_name=name, source_url=site, pages=[facts, *pages],
                                    presentation=presentation)
    return built["path"], segment

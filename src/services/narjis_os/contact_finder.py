"""Find published business contacts for stored leads that have none (owner task, 29 Dec 2026).

For each prospect or qualified opportunity without a published email, look for the business's own
website through web search (Firecrawl, the key already configured on the server), confirm the site
really belongs to that business (its distinctive name on the site, or the lead's own phone number
on the site), then read the email or plain contact form the site publishes itself
(``contacts.discover``: robots.txt respected, nothing guessed).

Only published business contacts are stored. Free personal mailboxes (gmail, hotmail, ...) are not
used, no address is guessed, and nothing is sent from here: the existing 20-minute outreach loop
sends one message per lead, under the shared daily cap.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import UTC, datetime
from typing import Any, Optional
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from sqlalchemy import select

log = logging.getLogger(__name__)

FIRECRAWL_SEARCH = "https://api.firecrawl.dev/v2/search"
CREDIT_RESERVE = 150          # never spend the account's last credits
SEARCH_COST = 2
FINDER_VERSION = 1

PERSONAL_MAIL = {"gmail.com", "hotmail.com", "yahoo.com", "outlook.com", "live.com", "icloud.com", "hotmail.sa",
                 "msn.com", "me.com", "aol.com", "protonmail.com", "proton.me", "yandex.com", "googlemail.com",
                 "windowslive.com", "mail.com", "gmx.com", "yahoo.co.uk", "hotmail.co.uk", "outlook.sa"}

# Hosts that are never the business's own site.
_NOT_OWN = re.compile(
    r"(facebook|instagram|twitter|x\.com|linkedin|youtube|tiktok|snapchat|whatsapp|wa\.me|t\.me|telegram|"
    r"google|wikipedia|wikimedia|manhom\.com|directoryksa|bayt\.com|hungerstation|jahez|waze|yango|foursquare|"
    r"tripadvisor|odoo\.com|jisr\.net|d2020\.net|muqawil|gov\.sa|maroof|haraj|mostaql|khamsat|"
    r"yellowpages|opensooq|amazon|noon\.com|aliexpress|pinterest|reddit|medium\.com|glassdoor|indeed|"
    r"crunchbase|zoominfo|dnb\.com|bloomberg|argaam|aleqt|aawsat|linktr\.ee|blogspot|wordpress\.com|"
    r"freelancer\.com|peopleperhour|upwork|saudiexchange|reverso|yelp|talabat|toyou|mrsool|careem|uber|"
    r"booking\.com|agoda|expedia|almosafer|wego|eyeofriyadh|visitsaudi|saudiayp|kompass|hotfrog|cylex|"
    r"opencorporates|mubasher|tadawul|threads\.net|apple\.com|wtr\.sa|industry\.com\.sa|kick\.com)",
    re.I)

_LEGAL = {"شركة", "مؤسسة", "مصنع", "مجموعة", "فرع", "مكتب", "محلات", "محل", "مطعم", "مطاعم", "مقهى", "كافيه",
          "للتجارة", "التجارية", "تجارية", "المحدودة", "محدودة", "لتقديم", "الوجبات", "خدمات", "للخدمات",
          "الخدمات", "للمقاولات", "المقاولات", "القابضة", "لصاحبها", "بن", "ابن", "و", "في", "من", "الصناعية",
          "للاستثمار", "للاستثمار", "الاستثمار", "العقارية", "الدولية", "الوطنية", "السعودية", "المتحدة",
          "العالمية", "الحديثة", "المتطورة", "المتميزة", "للتشغيل", "للصناعة", "الصناعة", "مشغل", "بوفيه",
          "تموينات", "سوبر", "ماركت", "صيدلية", "عيادة", "مركز", "معهد", "the", "co", "company", "ltd", "llc",
          "est", "for", "and", "trading", "contracting"}


def _norm(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"[\u064B-\u065F\u0640]", "", t)
    t = re.sub("[إأآٱ]", "ا", t).replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    return t


_LEGAL_N = {_norm(x) for x in _LEGAL}


def distinctive_tokens(name: str) -> list[str]:
    """Informative words of a business name (legal and generic words removed)."""
    raw = re.sub(r"\s+", " ", name or "").strip()
    words = [w.strip("،,.-–—()|/") for w in raw.split(" ")]
    if len(raw) >= 24 and len(words) > 2:
        words = words[:-1]  # the sheet cuts names at about 25 characters
    out = []
    for w in words:
        n = _norm(w)
        if len(n) < 3 or n in _LEGAL_N:
            continue
        if n.startswith("لل") and n[2:] in _LEGAL_N:
            continue
        if n.startswith("ال") and n[2:] in _LEGAL_N:
            continue
        out.append(n)
    return out


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def own_site_candidates(results: list[dict], tokens: list[str]) -> list[str]:
    """Home pages of results that could be the business's own site, best first."""
    seen, out = set(), []
    for r in results or []:
        url = r.get("url") or ""
        host = _host(url)
        if not host or "." not in host or _NOT_OWN.search(host) or host in seen:
            continue
        if re.search(r"\.(pdf|docx?|xlsx?)$", urlsplit(url).path, re.I):
            continue
        seen.add(host)
        blob = _norm(f"{r.get('title') or ''} {r.get('description') or ''} {host}")
        hits = sum(1 for t in tokens if t in blob or t in host)
        out.append((-hits, len(out), f"{urlsplit(url).scheme or 'https'}://{urlsplit(url).hostname}"))
    return [u for _, _, u in sorted(out)]


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def phone_on_page(phone: str, page: str) -> bool:
    d = _digits(phone)
    if len(d) < 9:
        return False
    tail = d[-9:]
    compact = re.sub(r"[\s\-().]", "", page or "")
    return tail in _digits(compact)


def name_on_page(tokens: list[str], page: str) -> bool:
    if not tokens:
        return False
    blob = _norm(re.sub(r"<[^>]+>", " ", page or ""))
    hits = [t for t in tokens if t in blob]
    if len(tokens) == 1:
        return len(tokens[0]) >= 4 and bool(hits)
    return len(hits) == len(tokens) or (len(hits) >= 2 and len(hits) * 3 >= len(tokens) * 2)


def business_email_ok(email: str) -> bool:
    e = (email or "").strip().lower()
    if not re.match(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$", e):
        return False
    dom = e.split("@", 1)[1]
    if not dom.rsplit(".", 1)[-1].isalpha() or len(dom.rsplit(".", 1)[-1]) < 2:
        return False  # script tokens such as intl-segmenter@11.7.10 are not addresses
    if dom in PERSONAL_MAIL or dom.endswith("alnarjisai.com"):
        return False
    if re.search(r"noreply|no-reply|example|sentry|wixpress|domain\.com", e):
        return False
    return True


_SAUDI = re.compile(r"السعوديه|السعودية|الرياض|جده|جدة|الدمام|الخبر|مكه|مكه المكرمه|المدينه المنوره|ksa|saudi|riyadh|jeddah|dammam|khobar|\+966|00966|\b9665", re.I)
_FOREIGN = re.compile(r"bangkok|thailand|dubai|abu dhabi|kuwait|qatar|bahrain|oman|egypt|cairo|london|united kingdom|usa\b|new york|india\b|pakistan", re.I)


def saudi_signal(site: str, page: str) -> bool:
    """The site is Saudi: a .sa domain, or the page names a Saudi place or a +966 number, and is not
    clearly a business in another country."""
    host = _host(site)
    text = re.sub(r"<[^>]+>", " ", page or "")
    if host.endswith(".sa"):
        return True
    if _SAUDI.search(_norm(text)) or _SAUDI.search(text):
        return True
    return False


def firecrawl_key() -> str:
    return (os.getenv("FIRECRAWL_API_KEY") or "").strip()


async def credits_left(client: httpx.AsyncClient) -> Optional[int]:
    try:
        r = await client.get("https://api.firecrawl.dev/v2/team/credit-usage",
                             headers={"Authorization": f"Bearer {firecrawl_key()}"}, timeout=20)
        if r.status_code != 200:
            return None
        return int(((r.json() or {}).get("data") or {}).get("remainingCredits"))
    except Exception:  # noqa: BLE001
        return None


async def search(client: httpx.AsyncClient, query: str, limit: int = 6) -> list[dict]:
    try:
        r = await client.post(FIRECRAWL_SEARCH, json={"query": query, "limit": limit, "sources": ["web"],
                                                     "location": "Saudi Arabia"},
                              headers={"Authorization": f"Bearer {firecrawl_key()}"}, timeout=60)
        if r.status_code != 200:
            log.warning("contact finder search status %s", r.status_code)
            return []
        data = (r.json() or {}).get("data")
        web = data.get("web") if isinstance(data, dict) else data
        return [x for x in (web or []) if isinstance(x, dict)]
    except Exception as exc:  # noqa: BLE001
        log.warning("contact finder search failed: %s", type(exc).__name__)
        return []


async def _page_text(client: httpx.AsyncClient, url: str) -> str:
    from src.services import client_brand

    try:
        start = client_brand.normalize_url(url)
        _final, body, ctype = await client_brand._get(client, start, client_brand.MAX_HTML)
    except Exception:  # noqa: BLE001
        return ""
    if "html" not in (ctype or "").lower():
        return ""
    return body.decode("utf-8", "replace")


async def find_for(name: str, phone: str, *, client: httpx.AsyncClient, site_client: httpx.AsyncClient,
                   discover=None, results: Optional[list[dict]] = None) -> dict[str, Any]:
    """{"email", "form", "site", "verified_by", "candidates"} for one business. Nothing guessed."""
    from src.services.narjis_os import contacts

    discover = discover or contacts.discover
    tokens = distinctive_tokens(name)
    out: dict[str, Any] = {"email": "", "form": None, "site": "", "verified_by": "", "candidates": 0}
    if not tokens:
        out["verified_by"] = "no_distinctive_name"
        return out
    if results is None:
        results = await search(client, name)
    cands = own_site_candidates(results, tokens)[:3]
    out["candidates"] = len(cands)
    for site in cands:
        page = await _page_text(site_client, site)
        if not page:
            continue
        verified = "phone" if phone and phone_on_page(phone, page) else ("name" if name_on_page(tokens, page) else "")
        if verified == "name" and not saudi_signal(site, page):
            # A name alone is not enough: the same brand name exists abroad (live 29 Dec: "PRALINE CAFE"
            # matched a Bangkok restaurant). Without the lead's phone on the page, the site must show it is Saudi.
            verified = ""
        if not verified:
            continue
        try:
            found = await discover(site)
        except Exception:  # noqa: BLE001
            found = {}
        email = (found.get("email") or "").strip().lower()
        out.update(site=site[:200], verified_by=verified)
        if email and business_email_ok(email):
            out["email"] = email
        elif email:
            out["rejected_email"] = "personal_or_invalid"
        if found.get("form"):
            out["form"] = found["form"]
        return out  # first verified site decides; weaker candidates are not tried
    return out


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def _checked(info: Any) -> bool:
    return isinstance(info, dict) and int(info.get("finder_version") or 0) >= FINDER_VERSION


async def run_batch(session_factory, *, limit: Optional[int] = None, budget_s: float = 150.0,
                    client: Optional[httpx.AsyncClient] = None, site_client: Optional[httpx.AsyncClient] = None,
                    discover=None, searcher=None) -> dict[str, Any]:
    """One discovery pass over prospects and qualified opportunity cards without a contact."""
    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.services import crm_autopilot as crm
    from src.services.narjis_os import leads

    out: dict[str, Any] = {"finder_checked": 0, "finder_email": 0, "finder_form": 0, "finder_site_verified": 0,
                           "finder_prospects_checked": 0, "finder_opps_checked": 0, "finder_stop": ""}
    if not firecrawl_key() and searcher is None:
        out["finder_stop"] = "no_search_key"
        return out
    limit = _env_int("NARJIS_FINDER_PER_CYCLE", 12) if limit is None else limit
    if limit <= 0:
        out["finder_stop"] = "off"
        return out
    started = time.monotonic()
    own = client is None
    client = client or httpx.AsyncClient()
    own_site = site_client is None
    site_client = site_client or httpx.AsyncClient(timeout=15, follow_redirects=False)
    try:
        if searcher is None:
            left = await credits_left(client)
            out["finder_credits_left"] = left
            if left is not None and left < CREDIT_RESERVE + SEARCH_COST:
                out["finder_stop"] = "credit_reserve"
                return out
        do_search = searcher or search
        await recheck_found(session_factory, site_client, out)

        async with session_factory() as s:
            rows = (await s.scalars(crm._new_prospects().where(
                (AcquisitionLead.email.is_(None)) | (AcquisitionLead.email == "")))).all()
            todo = []
            prio = {}
            for lead in rows:
                raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
                if _checked(raw.get("contact_finder")):
                    continue
                todo.append(lead.id)
                prio[lead.id] = lead.priority_score or 0
            out["finder_prospects_pending"] = len(todo)
            todo.sort(key=lambda i: -prio.get(i, 0))
        for lead_id in todo[:limit]:
            if time.monotonic() - started > budget_s:
                out["finder_stop"] = "time"
                break
            async with session_factory() as s:
                lead = await s.get(AcquisitionLead, lead_id)
                if lead is None or (lead.email or "").strip():
                    continue
                name = (lead.company_name or "").strip()
                phone = lead.phone or lead.phone_raw or ""
                try:
                    results = await do_search(client, name)
                    res = await find_for(name, phone, client=client, site_client=site_client, discover=discover,
                                         results=results)
                except Exception as exc:  # noqa: BLE001 - one bad lead never stops the batch
                    log.warning("contact finder lead failed: %s", type(exc).__name__)
                    continue
                raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
                raw["contact_finder"] = {"finder_version": FINDER_VERSION, "at": datetime.now(UTC).isoformat(),
                                         "site": res["site"], "verified_by": res["verified_by"],
                                         "email_found": bool(res["email"]), "form_found": bool(res["form"]),
                                         "candidates": res["candidates"]}
                if res["form"]:
                    en = dict(raw.get("enrichment") or {})
                    en.update(has_form=True, form=res["form"], site=res["site"])
                    raw["enrichment"] = en
                lead.raw_data = raw
                if res["email"]:
                    lead.email = res["email"][:255]
                await s.commit()
                out["finder_checked"] += 1
                out["finder_prospects_checked"] += 1
                out["finder_email"] += int(bool(res["email"]))
                out["finder_form"] += int(bool(res["form"]) and not res["email"])
                out["finder_site_verified"] += int(bool(res["site"]))

        if out["finder_stop"] != "time":
            async with session_factory() as s:
                cards = (await s.execute(select(Decision).where(Decision.actor == leads.ACTOR))).scalars().all()
                opp_todo = []
                for c in cards:
                    ev = c.evidence or {}
                    if ev.get("email") or (isinstance(ev.get("form"), dict) and ev.get("form")):
                        continue
                    if ev.get("outreach") in ("sent", "form_sent", "sent_manual", "bid_placed"):
                        continue
                    if _checked(ev.get("contact_finder")):
                        continue
                    opp_todo.append(c.id)
                out["finder_opps_pending"] = len(opp_todo)
            room = max(0, limit - out["finder_prospects_checked"])
            for card_id in opp_todo[:room]:
                if time.monotonic() - started > budget_s:
                    out["finder_stop"] = "time"
                    break
                try:
                    await _check_card(session_factory, card_id, site_client, discover, out)
                except Exception as exc:  # noqa: BLE001
                    log.warning("contact finder card failed: %s", type(exc).__name__)
    finally:
        if own:
            await client.aclose()
        if own_site:
            await site_client.aclose()
    return out


_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_PLATFORM = re.compile(r"freelancer|peopleperhour|ycombinator|mastodon|reddit|remoteok|jobicy|remotive|"
                       r"weworkremotely|himalayas|workingnomads|google|linkedin|facebook|instagram|x\.com|twitter",
                       re.I)


async def _check_card(session_factory, card_id, site_client, discover, out) -> None:
    from src.models import Decision
    from src.models.orchestration import MarketOpportunity
    from src.services.narjis_os import contacts, hunter, leads, outreach
    from src.services.narjis_os.opportunity_filter import reject_reason

    async with session_factory() as s:
        card = await s.get(Decision, card_id)
        if card is None:
            return
        ev = dict(card.evidence or {})
        opp = None
        try:
            opp = await s.get(MarketOpportunity, UUID(ev.get("opp") or ""))
        except ValueError:
            opp = None
        info: dict[str, Any] = {"finder_version": FINDER_VERSION, "at": datetime.now(UTC).isoformat()}
        found_email, found_form, site = "", None, ""
        if opp is None:
            info["result"] = "opp_missing"
        else:
            text = f"{opp.title or ''}\n{opp.summary or ''}"
            src = opp.source or ""
            budget = ev.get("budget") if isinstance(ev.get("budget"), dict) else None
            why = reject_reason(source=src, title=opp.title or "", text=opp.summary or "", url=opp.url or "",
                                budget=budget)
            excluded = ""
            if hunter.from_hsoub(src.split(":")[-1], opp.url or "", opp.title or "", opp.summary or ""):
                excluded = "hsoub"
            elif hunter.priced_in_inr(budget, opp.title or "", opp.summary or ""):
                excluded = "inr"
            elif "alnarjisai.com" in (opp.url or ""):
                excluded = "own_site"
            elif why:
                excluded = f"filter:{why}"[:60]
            emails = [e.lower() for e in hunter.all_emails(text) if business_email_ok(e)]
            sites = [ev.get("site") or ""] + [u for u in _URL.findall(text) if not _PLATFORM.search(u)]
            sites = [x for x in sites if x and "alnarjisai.com" not in x]
            if excluded:
                info["result"] = excluded
            else:
                if emails:
                    found_email = emails[0]
                    info["result"] = "email_in_post"
                for st in sites[:2]:
                    if found_email:
                        break
                    try:
                        f = await (discover or contacts.discover)(st)
                    except Exception:  # noqa: BLE001
                        f = {}
                    site = st
                    e = (f.get("email") or "").lower()
                    if e and business_email_ok(e):
                        found_email = e
                        info["result"] = "email_on_site"
                        break
                    if f.get("form") and not found_form:
                        found_form = f["form"]
                        info["result"] = "form_on_site"
                if not found_email and not found_form:
                    marketplace = src.startswith(("hunter:freelancer", "hunter:peopleperhour"))
                    info["result"] = ("marketplace_no_published_contact" if marketplace else
                                      "no_site_in_post" if not sites else "site_without_contact")
        info.update(site=site[:200], email_found=bool(found_email), form_found=bool(found_form))
        changes: dict[str, Any] = {"contact_finder": info}
        if found_email or found_form:
            lang = outreach.language_of(opp.title or "", opp.summary or "") if opp is not None else "en"
            msg = ev.get("message") if isinstance(ev.get("message"), dict) and \
                ev["message"].get("channel") != "freelancer" else None
            if not msg:
                msg = outreach.compose(lang=lang, post_url=(opp.url or "") if opp is not None else "",
                                       reasons=ev.get("reasons") or [], site=site)
            changes["message"] = msg
            if found_email:
                changes.update(email=found_email[:120], channel="email", contact_source="site")
            else:
                changes.update(form=found_form, channel="form", contact_source="site")
            if ev.get("outreach") in (None, "", "none", "no_channel", "held"):
                changes.update(outreach="ready", hold=None)
        leads.update(card, **changes)
        await s.commit()
        out["finder_checked"] += 1
        out["finder_opps_checked"] += 1
        out["finder_email"] += int(bool(found_email))
        out["finder_form"] += int(bool(found_form) and not found_email)


async def recheck_found(session_factory, site_client, out) -> None:
    """Undo finder results that fail the stricter checks, if nothing was delivered to them."""
    from src.models.crm import AcquisitionLead
    from src.services import crm_autopilot as crm

    async with session_factory() as s:
        rows = (await s.scalars(select(AcquisitionLead).where(AcquisitionLead.email.is_not(None),
                                                             AcquisitionLead.email != ""))).all()
        for lead in rows:
            raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
            cf = raw.get("contact_finder")
            if not isinstance(cf, dict) or not cf.get("email_found") or int(cf.get("rechecked") or 0) >= 2:
                continue
            if lead.last_contacted_at is not None or (lead.outreach_status or "") in ("CONTACTED", "SENT"):
                continue
            email = (lead.email or "").strip().lower()
            bad = ""
            if not business_email_ok(email):
                bad = "not_a_business_address"
            elif cf.get("verified_by") == "name" and cf.get("site"):
                page = await _page_text(site_client, cf["site"])
                phone = lead.phone or lead.phone_raw or ""
                if not (phone and phone_on_page(phone, page)) and not saudi_signal(cf["site"], page):
                    bad = "site_not_confirmed_saudi"
            cf = dict(cf)
            cf["rechecked"] = 2
            if bad:
                cf["rejected"] = bad
                cf["email_found"] = False
                lead.email = None
                out["finder_rejected"] = out.get("finder_rejected", 0) + 1
            raw = dict(raw)
            raw["contact_finder"] = cf
            lead.raw_data = raw
        await s.commit()


async def status(session) -> dict[str, Any]:
    """Counts only: progress of discovery and what the outreach loop did with it."""
    from collections import Counter

    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.services.narjis_os import leads

    p = Counter()
    for lead in (await session.execute(select(AcquisitionLead))).scalars():
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        cf = raw.get("contact_finder")
        if not _checked(cf):
            p["prospects_not_checked"] += 1
            continue
        p["prospects_checked"] += 1
        p[f"verified={cf.get('verified_by') or '-'}"] += 1
        if cf.get("email_found"):
            p["prospect_email_found"] += 1
            p[f"prospect_email_outreach={lead.outreach_status}"] += 1
        elif cf.get("form_found"):
            p["prospect_form_only"] += 1
    c = Counter()
    for card in (await session.execute(select(Decision).where(Decision.actor == leads.ACTOR))).scalars():
        ev = card.evidence or {}
        cf = ev.get("contact_finder")
        if not _checked(cf):
            continue
        c["cards_checked"] += 1
        c[f"result={cf.get('result')}"] += 1
        if cf.get("email_found") or cf.get("form_found"):
            c[f"found_outreach={ev.get('outreach')}|{ev.get('hold')}"] += 1
    sent_today = await leads.sent_today(session)
    return {"prospects": dict(p.most_common(40)), "opportunity_cards": dict(c.most_common(60)),
            "sent_today_all_channels": sent_today}

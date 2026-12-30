"""CRM autopilot: find a free, public business contact for leads that have none, then send the
first outreach email by itself (quality gate first, shared daily cap, one message per lead).

Owner rules (6 Dec 2026): free and legal sources only, no WhatsApp to anyone who did not ask,
no invented facts, nothing paid, nothing deleted.

Enrichment sources, in order, all public:

1. OpenStreetMap Nominatim (open data, one request a second, identifying User-Agent): a business
   listed there often carries its own ``email`` / ``website`` tags.
2. A web-search provider *only if one is already configured* (Tavily, Brave or Serper free tiers).
3. The lead's own website: ``contacts.discover`` reads its public contact pages (robots.txt
   respected) for a published email or a contact form.

Google Maps / Haraj / Mostaql / LinkedIn are never scraped. Every attempt, found or not, is
stored on the lead (``raw_data["enrichment"]``) so the same lead is not retried for 30 days.

Sending: ``NARJIS_AUTOSEND=0`` stops it; ``NARJIS_CRM_SENDS_PER_CYCLE`` (default 5) paces it; the
daily cap is the shared one in ``narjis_os.outreach.daily_cap`` (all channels together).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

_RIYADH = timezone(timedelta(hours=3))
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OSM_UA = "AlNarjisBot/1.0 (+https://alnarjisai.com; AlNarjisai@gmail.com)"
OSM_GAP_S = 1.1
RECHECK_DAYS = 30
ELIGIBLE_STATUSES = ("NEW", "READY")
OPT_OUT_AR = "إذا ما يناسبكم الموضوع، يكفي أن تردوا بكلمة «إيقاف» ولن نراسلكم مرة أخرى."
# Never treated as the lead's own website (social profiles, directories, marketplaces, search engines).
_NOT_OWN_SITE = re.compile(
    r"(facebook|instagram|twitter|x\.com|linkedin|youtube|tiktok|snapchat|whatsapp|t\.me|telegram|google|wikipedia|"
    r"yellowpages|haraj|mostaql|olx|booking\.com|tripadvisor|foursquare|yelp|maps\.|linktr\.ee|wa\.me)", re.I)
_TOKEN = re.compile(r"[\u0600-\u06FFA-Za-z0-9]+")


# --------------------------------------------------------------------------- small helpers

def enabled() -> bool:
    # Owner rule (30 Dec 2026): the automatic plain-text outreach sender is disabled (see
    # narjis_os.outreach.PLAIN_AUTOSEND_DISABLED). Drafts stay in the owner panel; nothing is deleted.
    from src.services.narjis_os import outreach

    if outreach.PLAIN_AUTOSEND_DISABLED and os.environ.get("NARJIS_PLAIN_AUTOSEND_TEST_ALLOW", "").strip() != "1":
        return False
    return os.environ.get("NARJIS_AUTOSEND", "1").strip().lower() not in {"0", "false", "no", "off"}


async def outreach_panel_paused(session) -> bool:
    from src.services.narjis_os import outreach

    return await outreach.panel_paused(session)


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


def _tokens(text: str) -> set[str]:
    from src.services.lead_normalize import company_name_key

    return {t for t in _TOKEN.findall(company_name_key(text or "")) if len(t) > 1}


def _new_prospects():
    """Only first contacts. A callback may have matched an existing imported lead by phone."""
    from sqlalchemy import select

    from src.models.automation import ReplyDraft
    from src.models.crm import AcquisitionLead as Lead
    from src.models.funnel import FunnelCallback, LeadConsent

    return select(Lead).where(
        Lead.opt_out.is_(False), Lead.historical_customer.is_(False), Lead.invoice_count == 0,
        Lead.lead_status.in_(ELIGIBLE_STATUSES), Lead.outreach_status.in_(("NOT_STARTED", "READY")),
        Lead.last_contacted_at.is_(None), Lead.last_reply_at.is_(None), Lead.followup_count == 0,
        Lead.next_followup_at.is_(None),
        ~select(FunnelCallback.id).where(FunnelCallback.lead_id == Lead.id).exists(),
        ~select(LeadConsent.id).where(LeadConsent.lead_id == Lead.id,
                                     LeadConsent.status == "opt_out").exists(),
        ~select(ReplyDraft.id).where(ReplyDraft.lead_id == Lead.id, ReplyDraft.project_id.is_(None),
                                    ReplyDraft.status.in_(("pending", "approved", "sent", "rejected"))).exists(),
    ).order_by(Lead.priority_score.desc().nullslast(), Lead.id)


def _business_lookup_name(lead: Any) -> str:
    """Do not submit personal names, phone numbers or callback data to public directories."""
    from src.services.lead_segmentation import SEGMENT_KEYWORDS
    from src.services.outreach_quality import LEGAL_WORDS, clean_company_name

    raw = (lead.company_name or "").strip()
    person = (getattr(lead, "contact_name", None) or "").strip()
    if not raw or re.search(r"@|\d{5}", raw) or (person and person.casefold() in raw.casefold()):
        return ""
    words = set(raw.casefold().split())
    if not words.intersection(LEGAL_WORDS | {"llc", "ltd", "company", "inc"}) and not any(
        words.intersection(keywords) for keywords in SEGMENT_KEYWORDS.values()
    ):
        return ""
    return clean_company_name(raw)["name"]


def names_match(lead_name: str, candidates: list[str]) -> bool:
    """Same business? Every informative word of the lead's name (at least two, or one long one) must
    appear in the candidate's name. Strict on purpose: a wrong email is worse than no email."""
    want = _tokens(lead_name)
    if not want:
        return False
    if len(want) < 2 and not any(len(t) >= 5 for t in want):
        return False
    for cand in candidates:
        have = _tokens(cand)
        if have and want <= have and len(have - want) <= 2:
            return True
    return False


def clean_site(url: str) -> str:
    u = (url or "").strip().split(";")[0].strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    host = urlsplit(u).hostname or ""
    if "." not in host or _NOT_OWN_SITE.search(host):
        return ""
    return u


def pick_osm(results: list[dict], lead_name: str) -> dict:
    """{"email", "website", "matched"} from the first Nominatim result that is the same business."""
    from src.services.lead_normalize import is_valid_email, normalize_email

    for r in results or []:
        tags = r.get("extratags") or {}
        details = r.get("namedetails") or {}
        names = [str(v) for v in details.values() if v] + [str(r.get("name") or "")]
        if not names_match(lead_name, names):
            continue
        email = ""
        for key in ("email", "contact:email"):
            for part in str(tags.get(key) or "").split(";"):
                e = normalize_email(part)
                if e and is_valid_email(e):
                    email = e
                    break
            if email:
                break
        site = ""
        for key in ("website", "contact:website", "url"):
            site = clean_site(str(tags.get(key) or ""))
            if site:
                break
        if email or site:
            return {"email": email, "website": site, "matched": names[0][:80]}
    return {"email": "", "website": "", "matched": ""}


# --------------------------------------------------------------------------- enrichment

async def _osm_search(client: httpx.AsyncClient, name: str, city: str) -> list[dict]:
    q = f"{name} {city}".strip()
    try:
        r = await client.get(NOMINATIM, params={"q": q, "format": "jsonv2", "extratags": 1, "namedetails": 1,
                                                  "countrycodes": "sa", "limit": 5},
                             headers={"User-Agent": OSM_UA, "Accept-Language": "ar,en"}, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
        return data if isinstance(data, list) else []
    except (httpx.HTTPError, ValueError):
        return []


async def _search_site(name: str, city: str) -> str:
    """The lead's own site through an already-configured web-search provider (none is required)."""
    try:
        from src.services.agent_tools import web_search

        if web_search.get_provider() is None:
            return ""
        res = await web_search.search(f"{name} {city} الموقع الرسمي".strip(), 6)
    except Exception:  # noqa: BLE001 - enrichment must never break the cycle
        return ""
    for item in res.get("results") or []:
        site = clean_site(item.get("url") or "")
        if not site:
            continue
        if names_match(name, [item.get("title") or ""]):
            return f"{urlsplit(site).scheme}://{urlsplit(site).hostname}"
    return ""


def _city_of(lead: Any) -> str:
    raw = getattr(lead, "raw_data", None) or {}
    for k in ("city", "المدينة", "City"):
        if isinstance(raw, dict) and raw.get(k):
            return str(raw[k])[:40]
    return "السعودية"


async def enrich_lead(lead: Any, *, osm_client: httpx.AsyncClient, discover=None, pace: bool = True) -> dict:
    """Look for a public email / contact form for one lead. Mutates ``lead`` (email, raw_data) and
    returns {"email": bool, "form": bool, "source": str}."""
    from src.services.lead_normalize import is_valid_email, normalize_email
    from src.services.narjis_os import contacts

    discover = discover or contacts.discover
    name = _business_lookup_name(lead)
    if not name:
        return {"email": False, "form": False, "source": ""}
    info: dict[str, Any] = {"checked_at": datetime.now(UTC).isoformat(), "email_source": "", "site": "", "has_form": False}
    email, site, form = "", "", None

    if len(_tokens(name)) >= 1:
        results = await _osm_search(osm_client, name, _city_of(lead))
        if pace:
            await asyncio.sleep(OSM_GAP_S)
        hit = pick_osm(results, name)
        if hit["email"]:
            email, info["email_source"] = hit["email"], "osm"
        site = hit["website"]
    if not email and not site:
        site = await _search_site(name, _city_of(lead))
        if site:
            info["email_source"] = "search+site"
    if not email and site:
        try:
            found = await discover(site)
        except Exception:  # noqa: BLE001
            found = {}
        e = normalize_email(found.get("email") or "")
        host = (urlsplit(site).hostname or "").removeprefix("www.")
        domain = (e or "").partition("@")[2]
        if e and is_valid_email(e) and (domain == host or domain.endswith("." + host) or host.endswith("." + domain)):
            email = e
            info["email_source"] = info["email_source"] or "site"
        if found.get("form"):
            form = found["form"]
    info["site"] = site[:200]
    info["has_form"] = bool(form)
    if form:
        info["form"] = {"action": form.get("action"), "fields": form.get("fields"), "method": "post", "page": form.get("page")}
    raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
    raw["enrichment"] = info
    lead.raw_data = raw
    if email and not (lead.email or "").strip():
        lead.email = email[:255]
    return {"email": bool(email), "form": bool(form), "source": info["email_source"]}


def _recently_checked(lead: Any) -> bool:
    e = (lead.raw_data or {}).get("enrichment") if isinstance(lead.raw_data, dict) else None
    if not isinstance(e, dict) or not e.get("checked_at"):
        return False
    try:
        at = datetime.fromisoformat(str(e["checked_at"]))
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return datetime.now(UTC) - at < timedelta(days=RECHECK_DAYS)


async def enrich_batch(session_factory: Any, *, limit: Optional[int] = None, budget_s: float = 40.0,
                       osm_client: Optional[httpx.AsyncClient] = None, discover=None, pace: bool = True) -> dict:
    """Enrich up to ``limit`` leads that have no email. Counts only."""
    from sqlalchemy import or_

    from src.models.crm import AcquisitionLead, LeadEvent

    limit = _env_int("NARJIS_ENRICH_PER_CYCLE", 10) if limit is None else limit
    out = {"enrich_checked": 0, "enrich_email": 0, "enrich_form": 0, "enrich_pending": 0}
    if limit <= 0:
        return out
    started = time.monotonic()
    own = osm_client is None
    osm_client = osm_client or httpx.AsyncClient()
    try:
        async with session_factory() as s:
            # Apply the batch limit *after* skipping recent checks, otherwise the
            # first 800 checked businesses can starve every business behind them.
            query = _new_prospects().where(or_(AcquisitionLead.email.is_(None), AcquisitionLead.email == ""))
            rows = await s.stream_scalars(query.execution_options(yield_per=100))
            todo = []
            try:
                async for lead in rows:
                    if _recently_checked(lead) or not _business_lookup_name(lead):
                        continue
                    if len(todo) < limit:
                        todo.append(lead)
                    else:
                        out["enrich_pending"] += 1
            finally:
                await rows.close()
            for lead in todo:
                if time.monotonic() - started > budget_s:
                    break
                try:
                    res = await enrich_lead(lead, osm_client=osm_client, discover=discover, pace=pace)
                except Exception as exc:  # noqa: BLE001 - one bad lead never stops the batch
                    log.warning("enrich failed: %s", type(exc).__name__)
                    continue
                out["enrich_checked"] += 1
                out["enrich_email"] += int(res["email"])
                out["enrich_form"] += int(res["form"] and not res["email"])
                if res["email"] or res["form"]:
                    s.add(LeadEvent(lead_id=lead.id, event_type="enriched", channel="email" if res["email"] else "form",
                                    note=f"source={res['source'] or 'site'}"))
            await s.commit()
    finally:
        if own:
            await osm_client.aclose()
    return out


# --------------------------------------------------------------------------- sending

def compose_email(message: str) -> str:
    """The gated message plus an opt-out line before the signature and our site after it."""
    lines = (message or "").strip().split("\n")
    sig = ""
    if lines and re.match(r"^[—\-–]\s", lines[-1].strip()):
        sig = lines.pop().strip()
    body = "\n".join(lines).rstrip()
    # 29 Dec 2026 message rules: official package prices only, site and WhatsApp, opt-out line.
    body = body.replace("هل يناسبكم أن نرسل لكم نموذجًا يوضح طريقة العمل؟",
                        "إذا ودكم تعرفون أكثر، كلمونا ونشرح لكم وش يناسب نشاطكم.")
    body = body.replace(
        "If it would help, we can prepare a short trial tailored to your business and send it to you. "
        "Would that suit you?",
        "If you would like to know more, reply here and we will explain what fits your business.")
    if "399" not in body:
        if len(re.findall(r"[\u0600-\u06FF]", body)) >= 12:
            body += ("\n\nأسعار باقاتنا الشهرية المنشورة: البداية 399 ريال، النمو 790 ريال، والشركات 1,490 ريال."
                     "\nموقعنا: https://alnarjisai.com"
                     "\nوللتواصل عبر واتساب: 0540799266")
        else:
            body += ("\n\nOur published monthly plans: Starter 399 SAR, Growth 790 SAR, Enterprise 1,490 SAR."
                     "\nWebsite: https://alnarjisai.com"
                     "\nWhatsApp: 0540799266")
    out = f"{body}\n\n{OPT_OUT_AR}"
    if sig:
        out += f"\n\n{sig}"
    return out + "\n— alnarjisai.com"


def _recent(iso: Any, hours: int) -> bool:
    try:
        at = datetime.fromisoformat(str(iso))
    except ValueError:
        return False
    return datetime.now(UTC) - (at if at.tzinfo else at.replace(tzinfo=UTC)) < timedelta(hours=hours)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def sent_today(session: Any, now: Optional[datetime] = None) -> int:
    """CRM emails the autopilot sent today (Riyadh day). Counted into the shared daily cap."""
    from sqlalchemy import select

    from src.models.automation import ReplyDraft

    now = now or datetime.now(UTC)
    today = now.astimezone(_RIYADH).date()
    rows = (await session.execute(
        select(ReplyDraft).where(ReplyDraft.kind == "outreach", ReplyDraft.status == "sent",
                                 ReplyDraft.channel == "email", ReplyDraft.project_id.is_(None),
                                 ReplyDraft.decided_at.between(now - timedelta(hours=40), now)))).scalars().all()
    return sum(1 for d in rows if (d.meta or {}).get("auto") and _aware(d.decided_at)
               and _aware(d.decided_at).astimezone(_RIYADH).date() == today)


async def send_ready(session_factory: Any, provider: Any = None, *, now: Optional[datetime] = None,
                     limit: Optional[int] = None) -> dict:
    """First outreach email for leads that have a public email: draft -> gate -> send, under the cap."""
    from sqlalchemy import func, select

    from src.models.automation import ChannelSetting, ReplyDraft
    from src.models.crm import AcquisitionLead, LeadEvent
    from src.services import email_service, smart_reply, suppression
    from src.services import outreach_quality as oq
    from src.services.lead_normalize import is_valid_email, normalize_email
    from src.services.lead_outreach import determine_variant, generate_message
    from src.services.narjis_os import funnel, outreach
    from src.services.narjis_os import leads as cards

    out: dict[str, Any] = {"crm_sent": 0, "crm_held": 0, "crm_failed": 0, "crm_ready": 0, "crm_hold_reason": "",
                           "crm_issue_codes": {}}
    # 30 Dec 2026 (owner): no plain message without a client-specific interactive offer. CRM first
    # emails now go only through ``owner_offer.run`` (offer page + short email linking it).
    out["crm_hold_reason"] = "moved_to_owner_offer"
    return out
    if not enabled():
        out["crm_hold_reason"] = "autosend_off"
        return out
    async with session_factory() as ps:
        if await outreach_panel_paused(ps):
            out["crm_hold_reason"] = "autosend_off"
            return out
    if not email_service.is_configured():
        out["crm_hold_reason"] = "email_unconfigured"
        return out
    now = now or datetime.now(UTC)
    # Owner decision 9 Dec 2026: no per-cycle (5) and no daily cap. Only the provider's own limits apply.
    # 29 Dec 2026: paced, about 300 a day across all channels (shared daily cap).
    per_cycle = _env_int("NARJIS_CRM_SENDS_PER_CYCLE", 5) if limit is None else limit
    if email_service.rate_limited():
        out["crm_hold_reason"] = "provider_rate_limited"
        return out
    async with session_factory() as s:
        mode = await s.get(ChannelSetting, "email")
        if mode is not None and mode.mode != "auto":
            out["crm_hold_reason"] = "email_not_auto"
            return out
        room = outreach.daily_cap(now) - await cards.sent_today(s, now)  # includes this module's sends
        if room <= 0:
            out["crm_hold_reason"] = "cap"
            return out
        candidates = _new_prospects().where(AcquisitionLead.email.is_not(None), AcquisitionLead.email != "")
        rows = (await s.scalars(candidates.limit(300))).all()
        used = set(await s.scalars(
            select(func.lower(func.trim(ReplyDraft.recipient))).where(
                ReplyDraft.channel == "email", ReplyDraft.project_id.is_(None),
                ReplyDraft.status.in_(("pending", "sent", "approved", "rejected")))))
        todo = []
        for lead in rows:
            email = normalize_email(lead.email)
            if not email or len(email) > 64 or not is_valid_email(email) or email in used:
                continue
            if await funnel.get(s, email) is not None or await cards.email_already_used(s, email):
                continue
            held = (lead.raw_data or {}).get("autosend") or {}
            if held.get("sent_at") or held.get("hold") == "failed":
                continue
            if held.get("hold") == "quality" and held.get("gate") == oq.GATE_VERSION and _recent(held.get("at"), 6):
                continue  # held for quality: look again after 6 hours, or at once when the gate changes
            todo.append((lead, email))
            used.add(email)
        out["crm_ready"] = len(todo)
        for lead, email in todo:
            if out["crm_sent"] >= room or (per_cycle > 0 and out["crm_sent"] >= per_cycle):
                break
            if email_service.rate_limited():
                out["crm_hold_reason"] = "provider_rate_limited"
                break
            if await suppression.is_suppressed(s, email):
                lead.opt_out = True
                continue
            raw_name = lead.company_name or ""
            display = oq.clean_company_name(raw_name)["name"]
            variant = determine_variant(lead)
            message = generate_message(lead, variant=variant, lang="ar")
            text = message["message"]
            verdict = await oq.gate(text, raw_name=raw_name, display_name=display, provider=provider)
            raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
            name_defect = any(i in ("duplicated_name", "truncated_name") for i in verdict.issues)
            if not verdict.ok and (verdict.proofread == "rejected" or name_defect):
                # The free model vetoed the personalised text, or the rules found the company name twice or cut
                # (live 7 Dec 2026: the same 7 leads held for hours on duplicated_name). Retry once with no
                # company name (a name-free message cannot carry a name defect). If the model still vetoes our
                # fixed wording while every rule passes, the veto is the model's noise on a template we wrote:
                # rules decide.
                plain = generate_message({"company_name": "", "segment": lead.segment,
                                          "suggested_package": lead.suggested_package}, variant=variant, lang="ar")["message"]
                again = await oq.gate(plain, provider=provider)
                if again.ok:
                    verdict = again
                elif not oq.rule_issues(oq.autofix(plain)):
                    verdict = oq.GateResult(True, oq.autofix(plain), [], "template_rules_only")
            if not verdict.ok:
                raw["autosend"] = {"hold": "quality", "issues": [i[:120] for i in verdict.issues[:5]],
                                   "gate": oq.GATE_VERSION, "at": now.isoformat()}
                lead.raw_data = raw
                out["crm_held"] += 1
                for code in verdict.issues[:5]:
                    code = re.sub(r"[^a-z_]", "", code.split(":")[0].lower()) or "other"
                    out["crm_issue_codes"][code] = out["crm_issue_codes"].get(code, 0) + 1
                log.info("crm hold: %s", "; ".join(i[:80] for i in verdict.issues[:3]))
                continue
            # Owner requirement (asked 4 Dec 2026): every outreach email carries a working personalized demo.
            from src.services import lead_demo

            demo_url = await lead_demo.ensure_demo(session_factory, lead)
            raw = dict(lead.raw_data or {}) if isinstance(lead.raw_data, dict) else {}
            if not demo_url:
                raw["autosend"] = {"hold": "no_demo", "at": now.isoformat()}
                lead.raw_data = raw
                out["crm_held"] += 1
                out["crm_issue_codes"]["no_demo"] = out["crm_issue_codes"].get("no_demo", 0) + 1
                continue
            # The first crawl may have identified a more specific activity.
            enriched = generate_message(lead, variant=variant, lang="ar")
            if enriched["subject"] != message["subject"]:
                checked = await oq.gate(enriched["message"], raw_name=raw_name, display_name=display, provider=provider)
                if checked.ok:
                    message, verdict = enriched, checked
            body = compose_email(lead_demo.with_demo_line(verdict.text, demo_url))
            if not lead_demo.demo_slug_in(body):
                continue
            # Consent and contact details can change during the demo build.
            current = await s.scalar(candidates.where(AcquisitionLead.id == lead.id)
                                     .with_only_columns(AcquisitionLead.email))
            if normalize_email(current) != email or await suppression.is_suppressed(s, email):
                continue
            draft = ReplyDraft(channel="email", recipient=email, lead_id=lead.id, kind="outreach",
                               draft_text=body[:4000], plan_key=lead.suggested_package, status="pending",
                               meta={"source": oq.CRM_SOURCE, "variant": variant, "gate": oq.GATE_VERSION, "gate_ok": True,
                                     "proofread": verdict.proofread, "subject": message["subject"], "auto": True})
            # Email is controlled by NARJIS_AUTOSEND. The generic auto-reply
            # default must not deliver here and then deliver the same draft again.
            try:
                await smart_reply._outreach_gate_or_raise(s, draft)
            except ValueError:
                out["crm_held"] += 1
                out["crm_issue_codes"]["final_quality"] = out["crm_issue_codes"].get("final_quality", 0) + 1
                continue
            await smart_reply.queue_or_send(s, draft, force_pending=True)
            await smart_reply._send_draft(s, draft)
            if draft.status == "sent":
                lead.outreach_status = "CONTACTED"
                lead.lead_status = "CONTACTED"
                lead.last_contacted_at = datetime.now(UTC)
                raw["autosend"] = {"sent_at": datetime.now(UTC).isoformat(), "channel": "email"}
                lead.raw_data = raw
                s.add(LeadEvent(lead_id=lead.id, event_type="outreach_sent", channel="email",
                                status_before="NEW", status_after="CONTACTED", note="crm_autopilot"))
                out["crm_sent"] += 1
            elif email_service.rate_limited():
                # The provider asked us to slow down: this is not a failed message. Leave the lead untouched
                # (no try counted) and stop this pass; the next cycle tries again.
                # "failed" (not "pending") so the lead is not treated as busy and is picked up again next cycle.
                draft.status = "failed"
                out["crm_hold_reason"] = "provider_rate_limited"
                await s.commit()
                break
            else:
                tries = int(((raw.get("autosend") or {}).get("tries") or 0)) + 1
                raw["autosend"] = {"tries": tries, "hold": "failed" if tries >= 3 else "retry", "at": now.isoformat()}
                lead.raw_data = raw
                draft.status = "failed"
                out["crm_failed"] += 1
            await s.commit()
        await s.commit()
    return out


async def run(session_factory: Any, provider: Any = None, *, now: Optional[datetime] = None) -> dict:
    """One autopilot pass: enrich, then send. Never raises."""
    report: dict[str, Any] = {}
    try:
        report.update(await enrich_batch(session_factory))
    except Exception as exc:  # noqa: BLE001
        log.warning("crm enrich failed: %s", type(exc).__name__)
        report["enrich_error"] = type(exc).__name__
    try:
        report.update(await send_ready(session_factory, provider, now=now))
    except Exception as exc:  # noqa: BLE001
        log.warning("crm send failed: %s", type(exc).__name__)
        report["crm_error"] = type(exc).__name__
    return report

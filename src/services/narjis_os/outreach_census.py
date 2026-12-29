"""Read-only census: how many stored opportunities and prospects have a usable published
contact (business email or public contact form), after the owner's exclusions.

Nothing is sent or changed here. Output is counts only; no address is returned.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from sqlalchemy import select

BOUNCED = {
    "info@prokr.co", "sales@baity-sa.com", "cs@taqdeer.taqeem.gov.sa", "muhammed@kendall.com.sa",
    "naif@saudigates.net", "sales@abreezstore.com", "info@axirabeauty.com", "info@baytfareed.com",
    "info@theviews.com", "wecare@cleanhomesa.com", "info@dsmc.com.sa", "saudi@sa.novelloclinics.com",
    "info@nokhba-spa.com", "marketing@okclinics.com", "info@artistaclinics-sa.com", "info@parisonesa.com",
    "info@aestheticlinicriyadh.com", "hr@nexardigital.com", "info@mahdaljamal.com", "info@jawaharat-cafes.com",
    "info@eshq.coffee", "info@moonandme.sa", "contact@webnexustech.com", "bussiness@wellwaysa.com",
    "info@qumralabb.com", "jamalkwowosa@gmail.com",
}
_TEST = re.compile(r"(^|[.+_-])test|example\.(com|org|net)$|@example\.|@alnarjisai\.com$|noreply|no-reply", re.I)
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
SENT = ("sent", "form_sent", "sent_manual", "bid_placed", "freelancer_bid")


def _clean(email: str) -> str:
    return (email or "").strip().strip(".").lower()


async def census(session) -> dict[str, Any]:
    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.models.orchestration import MarketOpportunity, SuppressionEntry
    from src.services.narjis_os import hunter, leads
    from src.services.narjis_os.opportunity_filter import reject_reason

    suppressed = {fp for (fp,) in (await session.execute(
        select(SuppressionEntry.fingerprint).where(SuppressionEntry.kind == "email"))).all()}
    from src.services import suppression

    def is_suppressed(e: str) -> bool:
        return suppression.fingerprint(suppression.normalize_email(e) or e) in suppressed

    # ---- opportunities (lead cards hold the poster's own published contact)
    cards = (await session.execute(select(Decision.evidence).where(Decision.actor == leads.ACTOR))).all()
    opp_ids = []
    evs = []
    for (ev,) in cards:
        ev = ev or {}
        evs.append(ev)
        if ev.get("opp"):
            opp_ids.append(ev["opp"])
    from uuid import UUID
    opps = {}
    ids = []
    for o in opp_ids:
        try:
            ids.append(UUID(o))
        except ValueError:
            pass
    for i in range(0, len(ids), 500):
        for row in (await session.execute(select(
                MarketOpportunity.id, MarketOpportunity.source, MarketOpportunity.title, MarketOpportunity.summary,
                MarketOpportunity.url, MarketOpportunity.state).where(MarketOpportunity.id.in_(ids[i:i + 500])))).all():
            opps[str(row.id)] = row

    opp_total = (await session.execute(select(MarketOpportunity.id))).all()
    out_o = Counter()
    out_o["cards"] = len(evs)
    seen_emails: set[str] = set()
    seen_hosts: set[str] = set()
    contacted_emails: set[str] = set()
    for ev in evs:
        if ev.get("outreach") in SENT and ev.get("email"):
            contacted_emails.add(_clean(ev["email"]))
    candidates = []
    by_source = Counter()
    for ev in evs:
        row = opps.get(ev.get("opp") or "")
        email = _clean(ev.get("email"))
        form = ev.get("form") if isinstance(ev.get("form"), dict) else None
        if ev.get("outreach") in SENT or (row is not None and row.state == "contacted"):
            out_o["already_contacted"] += 1
            continue
        if not email and not form:
            out_o["no_published_contact"] += 1
            continue
        src = (row.source if row is not None else "") or ""
        url = (row.url if row is not None else "") or ""
        title = (row.title if row is not None else "") or ""
        text = (row.summary if row is not None else "") or ""
        if hunter.from_hsoub(src.split(":")[-1], url, title, text):
            out_o["hsoub"] += 1
            continue
        budget = ev.get("budget") if isinstance(ev.get("budget"), dict) else None
        if hunter.priced_in_inr(budget, title, text):
            out_o["inr"] += 1
            continue
        if email:
            if not _EMAIL.match(email) or _TEST.search(email):
                out_o["invalid_or_test"] += 1
                continue
            if email in BOUNCED:
                out_o["bounced"] += 1
                continue
            if is_suppressed(email):
                out_o["suppressed_or_optout"] += 1
                continue
            if email in contacted_emails or email in seen_emails:
                out_o["duplicate_or_already_emailed"] += 1
                continue
            seen_emails.add(email)
            channel = "email"
        else:
            host = leads._host_of((form or {}).get("action") or ev.get("site") or "")
            if not host or host in seen_hosts:
                out_o["duplicate_or_already_emailed"] += 1
                continue
            seen_hosts.add(host)
            channel = "form"
        why = reject_reason(source=src, title=title, text=text, url=url, budget=budget) if row is not None else None
        by_source[f"{src}|{channel}|filter={why}|outreach={ev.get('outreach')}|state={row.state if row is not None else '-'}"] += 1
        candidates.append(channel)
    out_o["contactable_email"] = candidates.count("email")
    out_o["contactable_form"] = candidates.count("form")

    # cards outreach state distribution
    states = Counter(f"{ev.get('outreach')}|{ev.get('hold')}" for ev in evs)
    with_email = sum(1 for ev in evs if ev.get("email"))
    email_cards = Counter(
        f"{ev.get('outreach')}|{ev.get('hold')}|suppressed={is_suppressed(_clean(ev.get('email')))}|bounced={_clean(ev.get('email')) in BOUNCED}"
        for ev in evs if ev.get("email"))
    site_cards = Counter(
        f"{ev.get('outreach')}|{ev.get('hold')}|src={((opps.get(ev.get('opp') or '') or None) and opps[ev['opp']].source)}"
        for ev in evs if ev.get("site") and not ev.get("email"))
    with_form = sum(1 for ev in evs if isinstance(ev.get("form"), dict) and ev.get("form"))

    # ---- prospects
    rows = (await session.execute(select(
        AcquisitionLead.email, AcquisitionLead.phone, AcquisitionLead.outreach_status, AcquisitionLead.lead_status,
        AcquisitionLead.opt_out, AcquisitionLead.source, AcquisitionLead.raw_data))).all()
    out_p = Counter()
    out_p["prospects"] = len(rows)
    p_cands = []
    p_detail = Counter()
    for r in rows:
        email = _clean(r.email)
        raw = r.raw_data or {}
        form = ((raw.get("enrichment") or {}) if isinstance(raw, dict) else {}).get("has_form")
        if not email and not form:
            out_p["no_email_or_form"] += 1
            if r.phone:
                out_p["phone_only"] += 1
            continue
        if r.opt_out or r.lead_status == "DO_NOT_CONTACT":
            out_p["opt_out"] += 1
            continue
        if (r.outreach_status or "") in ("CONTACTED", "SENT") or r.lead_status in ("CONTACTED", "FOLLOW_UP", "REPLIED"):
            out_p["already_contacted"] += 1
            continue
        if email:
            if not _EMAIL.match(email) or _TEST.search(email):
                out_p["invalid_or_test"] += 1
                continue
            if email in BOUNCED:
                out_p["bounced"] += 1
                continue
            if is_suppressed(email) or email in contacted_emails or email in seen_emails:
                out_p["duplicate_or_suppressed"] += 1
                continue
            seen_emails.add(email)
            p_cands.append("email")
        else:
            p_cands.append("form")
        p_detail[f"{r.source}|{r.outreach_status}|{r.lead_status}"] += 1
    out_p["contactable_email"] = p_cands.count("email")
    out_p["contactable_form"] = p_cands.count("form")
    enriched = Counter()
    for r in rows:
        raw = r.raw_data or {}
        en = raw.get("enrichment") if isinstance(raw, dict) else None
        enriched["checked" if en else "not_checked"] += 1
        if isinstance(en, dict) and en.get("has_form"):
            enriched["has_form"] += 1

    return {
        "opportunities_total": len(opp_total),
        "opportunity_cards": dict(out_o),
        "cards_with_email": with_email,
        "cards_with_form": with_form,
        "cards_with_site_no_email": sum(site_cards.values()),
        "email_card_states": dict(email_cards),
        "site_card_states": dict(site_cards.most_common(30)),
        "card_states": dict(states.most_common(40)),
        "opportunity_candidates": dict(by_source.most_common(60)),
        "prospects": dict(out_p),
        "prospect_candidates": dict(p_detail),
        "prospect_enrichment": dict(enriched),
        "suppressed_emails": len(suppressed),
    }

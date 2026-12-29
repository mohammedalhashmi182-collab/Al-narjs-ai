"""Find published business contacts for stored leads that have none (owner task, 29 Dec 2026).

Read-only diagnostics live here too. Nothing is guessed: only an address or a contact form that a
business publishes itself (its own site, its contact page, its OpenStreetMap listing) is used.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select

_URL = re.compile(r"https?://[^\s<>\"'\)\]]+", re.I)
_DOMAIN = re.compile(r"\b(?:www\.)?[a-z0-9-]+\.(?:com|net|org|sa|ae|co|io|app|store|shop)(?:\.[a-z]{2})?\b", re.I)


async def diagnose(session) -> dict[str, Any]:
    from src.models import Decision
    from src.models.crm import AcquisitionLead
    from src.models.orchestration import MarketOpportunity
    from src.services import crm_autopilot as crm
    from src.services.narjis_os import hunter, leads
    from src.services.narjis_os.outreach_census import SENT

    cards = (await session.execute(select(Decision.id, Decision.evidence).where(Decision.actor == leads.ACTOR))).all()
    ids = []
    from uuid import UUID
    for _, ev in cards:
        try:
            ids.append(UUID((ev or {}).get("opp") or ""))
        except ValueError:
            pass
    opps = {}
    for i in range(0, len(ids), 500):
        for row in (await session.execute(select(MarketOpportunity).where(MarketOpportunity.id.in_(ids[i:i + 500])))).scalars():
            opps[str(row.id)] = row
    c = Counter()
    samples: dict[str, list] = {}
    for _, ev in cards:
        ev = ev or {}
        if ev.get("outreach") in SENT or ev.get("email") or (isinstance(ev.get("form"), dict) and ev.get("form")):
            continue
        row = opps.get(ev.get("opp") or "")
        if row is None:
            c["opp_missing"] += 1
            continue
        text = f"{row.title or ''}\n{row.summary or ''}"
        src = row.source or ""
        emails = hunter.all_emails(text)
        urls = [u for u in _URL.findall(text) if not re.search(r"freelancer|hn|ycombinator|mastodon|peopleperhour|reddit", u, re.I)]
        doms = _DOMAIN.findall(text)
        gulf = bool(re.search(r"saudi|riyadh|jeddah|ksa|السعود|الرياض|جدة|uae|dubai|emirates|kuwait|qatar|bahrain|oman|الخليج", text, re.I))
        key = f"{src}|outreach={ev.get('outreach')}|state={row.state}"
        c[key] += 1
        c["total"] += 1
        if emails:
            c[f"text_has_email|{src}"] += 1
        if urls or doms:
            c[f"text_has_site|{src}"] += 1
        if gulf:
            c[f"gulf|{src}"] += 1
        if ev.get("site"):
            c[f"card_site|{src}"] += 1
        s = samples.setdefault(src, [])
        if len(s) < 4:
            s.append({"title": (row.title or "")[:90], "url": row.url, "summary": (row.summary or "")[:300],
                      "outreach": ev.get("outreach"), "hold": ev.get("hold"), "site": ev.get("site")})

    p = Counter()
    psamples = []
    rows = (await session.execute(select(AcquisitionLead))).scalars().all()
    for lead in rows:
        if (lead.email or "").strip():
            continue
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        en = raw.get("enrichment") if isinstance(raw.get("enrichment"), dict) else None
        name = crm._business_lookup_name(lead)
        p["no_email"] += 1
        p["lookup_name_ok" if name else "lookup_name_rejected"] += 1
        if en:
            p["checked"] += 1
            if en.get("site"):
                p["checked_site_found"] += 1
            if en.get("has_form"):
                p["checked_form"] += 1
            p[f"src={en.get('email_source') or '-'}"] += 1
        if lead.historical_customer:
            p["historical"] += 1
        keys = sorted(k for k in raw.keys())
        p["rawkeys=" + ",".join(keys)[:80]] += 1
        if len(psamples) < 25 and name:
            psamples.append({"name": lead.company_name, "lookup": name, "en": {k: en.get(k) for k in ("site", "email_source", "has_form")} if en else None,
                             "sheet": lead.source_sheet, "segment": lead.segment})
        cols = Counter()
    colvals: dict[str, list] = {}
    for lead in rows:
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        rws = raw.get("rows")
        if isinstance(rws, list):
            for rw in rws[:3]:
                if isinstance(rw, dict):
                    for k, v in rw.items():
                        if v not in (None, ""):
                            cols[k] += 1
                            lst = colvals.setdefault(k, [])
                            sv = str(v)[:60]
                            if len(lst) < 3 and sv not in lst:
                                lst.append(sv)
        elif isinstance(rws, dict):
            for k, v in rws.items():
                cols[k] += 1
    sheets = Counter()
    for lead in rows:
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        sh = raw.get("sheets")
        sheets[json.dumps(sh, ensure_ascii=False)[:120]] += 1
    return {"prospect_row_columns": dict(cols.most_common(60)), "prospect_row_values": colvals,
            "prospect_sheets": dict(sheets.most_common(10)),
            "opportunity_cards_without_contact": dict(c.most_common(80)), "opp_samples": samples,
            "prospects_without_email": dict(p.most_common(40)), "prospect_samples": psamples}

"""First-touch attribution, company discovery and consent-gated demo cards."""

import asyncio
import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import func, select

from src.models import ClientProject, Decision
from src.models.orchestration import MarketOpportunity
from src.services import client_brand, lead_demo, suppression
from src.services.lead_ingest import normalize_email

from . import bot_factory, contacts, leads, outreach, sequence

SITE = "https://alnarjisai.com"
CHANNELS = ("x", "facebook", "instagram", "tiktok", "youtube")
ACTOR = "narjis_growth"


def key(value):
    return uuid5(NAMESPACE_URL, SITE + "/growth/" + value)


def event(kind, data, identity=None):
    return Decision(
        id=key(identity) if identity else None,
        actor=ACTOR,
        status=kind,
        decision="growth:" + kind,
        evidence=data,
    )


def website(value):
    if not value:
        return ""
    parts = urlsplit(client_brand.normalize_url(value))
    host = parts.hostname
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", host) or host.endswith(
        (".local", ".internal")
    ):
        raise ValueError("host")
    host = host.removeprefix("www.")
    if re.search(r"karma[.-]?ai", host) or len(host) > 253:
        raise ValueError("host")
    path = ""
    if host in {"salla.sa", "zid.sa"}:
        store = parts.path.strip("/").split("/")[0]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", store):
            raise ValueError("missing store")
        path = "/" + store
    return "https://" + host + path


async def capture(
    session, name, activity, site, source, email="", color=None, inbound=False, idea=None
):
    if re.search(r"karma[\s_.-]*ai|مجان[اً]|مجانية|خصم", name + " " + activity, re.I):
        raise ValueError("invalid project")
    site = website(site)
    email = normalize_email(email) or ""
    fallback = name if source in {"remoteok", "smartrecruiters"} else name + " " + activity
    identity = site or email or " ".join(fallback.casefold().split())
    digest = hashlib.sha256(identity.encode()).hexdigest()
    opp = await session.get(MarketOpportunity, key("company/" + digest))
    if not inbound and opp:
        return
    if not inbound:
        # Reserve at least half the shared demo capacity for inbound and existing workflows.
        active = await session.scalar(
            select(func.count())
            .select_from(ClientProject)
            .where(
                ClientProject.status == "demo",
                ClientProject.email.like(f"{bot_factory.EMAIL_PREFIX}%{bot_factory.EMAIL_DOMAIN}"),
            )
        )
        if active >= bot_factory.MAX_DEMOS // 2:
            raise ValueError("demo_reserve")
    if not inbound and site and not email:
        try:
            async with asyncio.timeout(5):
                info = await contacts.discover(site)
                email = normalize_email(info["email"]) or ""
        except (httpx.HTTPError, TimeoutError, ValueError):
            pass
    if email:
        if (
            len(email) > 120
            or await suppression.is_suppressed(session, email)
            or await leads.email_already_used(session, email)
        ):
            return
        email_key = "contact/" + email.casefold()
        if await session.get(Decision, key(email_key)):
            return
        session.add(event("contact", {}, email_key))
    if not opp:
        opp = MarketOpportunity(
            id=key("company/" + digest),
            dedupe_key="growth:" + digest,
            title=name,
            summary=activity,
            source="growth:" + source,
            url=site,
        )
        session.add(opp)
        await session.flush()
        card = await leads.create(session, opp.id, email=email, site=site, reasons=[activity])
    else:
        card = await leads.get(session, opp.id)
    path, segment = await lead_demo.build_growth_demo(session, name, activity, site, color)
    if inbound:
        session.add(event("demo", {"source": source, "idea": idea}))
        if not card.evidence.get("interested"):
            session.add(event("lead", {"source": source, "idea": idea}))
        leads.update(card, interested=True, inbound_demo=path)
    if not card.evidence.get("growth"):
        leads.update(
            card,
            growth=True,
            origin=source,
            company=name,
            sector=segment,
            state="done",
            result="ready",
            growth_demo=path,
            outreach="held",
            cadence=[0, 3, 7],
            hold="consent" if email else "no_email",
        )
    return path


async def authorize(session, card):
    ev = card.evidence
    if not ev.get("growth") or ev.get("hold") != "consent" or not ev.get("email"):
        return False
    if await suppression.is_suppressed(session, ev["email"]):
        return False
    msg = sequence.compose(
        variant="formal", step=1, company=ev["company"], sector=ev["sector"], email=ev["email"]
    )
    msg["body"] = lead_demo.with_demo_line(msg["body"], SITE + ev["growth_demo"])
    msg["body"] = msg["body"].replace(
        "هل يناسبكم أن نعدّ نموذجًا من محتوى موقعكم؟", "أعددنا لكم نموذجًا تفاعليًا لتوضيح الفكرة."
    )
    if not outreach.check(msg)["passed"]:
        return False
    leads.update(
        card, consent_at=datetime.now(UTC).isoformat(), outreach="ready", hold=None, message=msg
    )
    return True


CITIES = [
    (24.71, 46.68),
    (21.54, 39.17),
    (26.42, 50.09),
    (24.47, 39.61),
    (21.39, 39.86),
    (26.28, 50.21),
]


def listings(rows):
    for row in rows:
        t = row.get("tags", {})
        name = t.get("name:ar") or t.get("name")
        site = t.get("contact:website") or t.get("website", "")
        email = t.get("contact:email") or t.get("email", "")
        activity = {
            "clinic": "عيادة",
            "doctors": "عيادة",
            "restaurant": "مطعم",
            "estate_agent": "مكتب عقاري",
        }.get(t.get("amenity") or t.get("office"))
        if not activity and re.search(r"(salla\.sa/|\.zid\.store|zid\.sa/)", site):
            activity = "متجر إلكتروني"
        if name and activity and (site or normalize_email(email)):
            yield name[:80], activity, site, "osm", email


def vacancies(rows, source="remoteok"):
    for job in rows:
        role = str(job.get("position", ""))
        if (
            re.search("saudi|riyadh|jeddah|السعودية", str(job.get("location")), re.I)
            and re.search(
                "customer (service|support)|digital marketing|marketing,? digital|خدمة العملاء|التسويق الرقمي",
                role,
                re.I,
            )
            and job.get("company")
        ):
            yield job["company"][:80], role[:100], job.get("company_url") or "", source, ""


# Public employer boards. Never read applicant profiles or private recruiter data.
BOARDS = {"AccorHotel": "https://group.accor.com", "DeliveryHero": "https://www.deliveryhero.com"}


async def board_jobs(client, board):
    response = await client.get(
        f"https://api.smartrecruiters.com/v1/companies/{board}/postings", params={"country": "sa"}
    )
    rows = response.raise_for_status().json()["content"]
    return vacancies(
        (
            {
                "position": item.get("name"),
                "company": item.get("company", {}).get("name"),
                "company_url": BOARDS[board],
                "location": "Saudi Arabia",
            }
            for item in rows
            if item.get("location", {}).get("country") == "sa"
        ),
        "smartrecruiters",
    )


async def discover(factory, hour):
    lat, lon = CITIES[(hour // 2) % len(CITIES)]
    area = f"(around:12000,{lat},{lon})"
    filters = [
        '["amenity"~"^(clinic|doctors)$"]',
        '["amenity"="restaurant"]',
        '["office"="estate_agent"]',
        '["website"~"salla.sa|zid.store|zid.sa"]',
    ]
    query = f"[out:json][timeout:15];nwr{filters[(hour // 12) % 4]}{area};out tags 150;"
    async with httpx.AsyncClient(
        timeout=22, headers={"User-Agent": "NarjisOS/1.0 (+https://alnarjisai.com)"}
    ) as client:
        if hour % 4 == 3:
            rows = await board_jobs(client, tuple(BOARDS)[(hour // 4) % len(BOARDS)])
        elif hour % 2:
            response = await client.get("https://remoteok.com/api")
            rows = vacancies(response.raise_for_status().json())
        else:
            try:
                response = await client.get(
                    "https://overpass-api.de/api/interpreter", params={"data": query}
                )
                response.raise_for_status()
                rows = listings(response.json()["elements"])
            except (httpx.HTTPError, ValueError, KeyError):
                # No immediate retry against a saturated Overpass instance.
                rows = await board_jobs(client, tuple(BOARDS)[(hour // 2) % len(BOARDS)])
        count = 0
        for row in rows:
            try:
                async with factory() as session:
                    if await capture(session, *row):
                        await session.commit()
                        count += 1
            except ValueError as exc:
                if str(exc) == "demo_reserve":
                    break
                continue
            except httpx.HTTPError:
                continue
            if count >= 3:
                break
        return count

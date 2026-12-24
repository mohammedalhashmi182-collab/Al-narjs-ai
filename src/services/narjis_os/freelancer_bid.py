"""Freelancer bids placed by the team itself, through the official API.

Owner rule (5 Dec 2026): any free, legal channel; never pay, never touch money.
A bid is placed only when ALL of these hold, checked live against the public project:

* the project is open and public, and not Preferred-Freelancers-only (``upgrades.pf_only``),
  invite-only (``hireme``), local, NDA / IP-contract / non-compete / qualified-only, or hourly
  (the catalogue has no hourly rate);
* it is inside what we actually sell (see ``out_of_scope``);
* the approved price, converted at the project's exchange rate, fits the posted budget.
  Never raise a quote to the project minimum or discount it to meet the maximum;
* the text passes the critic;
* the day's bid allowance (``NARJIS_MAX_BIDS_PER_DAY``, default 3, also counted in the outreach
  cap) is not used up. Only the best-fit projects are bid on.

Without ``FREELANCER_API_TOKEN`` the bids wait in the ``freelancer_bid`` queue, flagged on
``/owner/os``. A bid-limit or auth error stops bidding for that cycle: nothing is ever bought.
"""
from __future__ import annotations

import asyncio
import math
import os
import re
from datetime import UTC, datetime
from typing import Any, Optional

import httpx

from src.services.narjis_os import audit, leads

API = "https://www.freelancer.com/api"
SAR_PER_USD = 3.75  # the riyal's official peg; the only conversion used
PERIOD_DAYS = 14
MILESTONE_PERCENTAGE = 50
MIN_FIT = 40
PROJECT_CHECK_MAX_DAYS = 3
QUEUE_STATES = ("freelancer_bid", "bid_draft")
RESTRICTED_UPGRADES = ("pf_only", "nonpublic", "NDA", "ip_contract", "non_compete", "qualified")
RESTRICTED_FLAGS = ("nonpublic", "hireme", "local", "negotiated")

SCOPE_OUT = (
    ("voice_calls", r"\b(ai\s+calling|voice\s+(agent|bot|ai)|cold\s+call|dialer|telephony|sip\s+trunk|ivr|call\s+center|text.to.speech)\b|مكالمات صوتية"),
    ("mobile_app", r"\b(android|ios|flutter|react\s+native|mobile\s+app|app\s+store)\b"),
    ("build_site", r"\b(build|develop|create|design)\b.{0,30}\b(website|web\s*site|web\s*app|landing\s+page|e-?commerce\s+(site|store)|shopify\s+store|wordpress)\b"),
    ("custom_workflow_tool", r"\b(n8n|zapier|make\.com|json\s+workflow|workflow\s+json|airtable\s+automation)\b"),
    ("source_code_delivery", r"\b(self.?hosted|source\s+code|on\s+our\s+server|on.premise|github\s+repo)\b"),
    ("scraping_or_data", r"\b(scraper|web\s+scraping|data\s+entry|lead\s+list|email\s+list)\b"),
    # A person to hire, not a bot to build (live 5 Dec: a human support-agent role got a bid).
    ("human_role", r"\b(representative|full.?time|part.?time|per\s+hour|shifts?|night\s+shift|native\s+speaker|"
                   r"(customer\s+(support|service)|support|sales|chat)\s+(agent|rep|specialist|executive|staff)s?\b(?!.{0,20}\b(bot|ai)\b)|"
                   r"(human|real\s+person|live\s+agent)|virtual\s+assistant\s+(needed|wanted|to\s+help)|cold\s+email(ing)?)\b"),
    # Custom software products (matching engines, SaaS, CRMs, dashboards) are not our packaged bot.
    ("custom_software", r"\b(saas|crm\s+(development|system)|dashboard|matching\s+(software|engine|system|algorithm)|"
                        r"property\s+matching|marketplace\s+platform|erp|desktop\s+app|software\s+development|mvp)\b"),
)
# In scope only when the post asks for a BOT/AI that does the work, not for a person.
SCOPE_IN = re.compile(r"chat\s*bot|chat\s+automation|whats\s*app\s+(bot|automation|ai|api)|support\s+bot|reply\s+bot|"
                      r"ai\s+(assistant|agent|receptionist|customer\s+(support|service))|(faq|booking|appointment|lead\s+capture)\s+bot|"
                      r"auto.?repl(y|ies)|بوت|شات\s*بوت|رد\s+آلي|chatbot", re.I)


def token() -> str:
    """The @alnarjisai account's access token (Render env). FREELANCER_API_TOKEN, or the older FREELANCER_OAUTH_TOKEN."""
    return (os.environ.get("FREELANCER_API_TOKEN") or os.environ.get("FREELANCER_OAUTH_TOKEN") or "").strip()


def enabled() -> bool:
    return os.environ.get("NARJIS_AUTOBID", "1") != "0"


def max_per_day() -> int:
    try:
        return max(0, int(os.environ.get("NARJIS_MAX_BIDS_PER_DAY", "3")))
    except ValueError:
        return 3


def _reason_code(hold: str) -> str:
    """Short stable code for logs. Free-text API details never become a code."""
    raw = (hold or "unknown").strip().lower()
    if raw.startswith("bid_fit"):
        return "bid_fit"
    if raw.startswith("bid_error"):
        kind = raw.split(":", 1)[1] if ":" in raw else ""
        if re.fullmatch(r"[a-z0-9_]{1,24}", kind):
            return "bid_error:" + kind
        return "bid_error"
    if re.fullmatch(r"[a-z0-9_]{1,32}", raw):
        return raw
    return "other"


def _count_reason(res: dict, hold: str) -> None:
    reasons = res.setdefault("reasons", {})
    code = _reason_code(hold)
    reasons[code] = int(reasons.get(code) or 0) + 1


def project_id_of(url: str) -> Optional[int]:
    m = re.search(r"freelancer\.com/projects/(\d+)", url or "")
    return int(m.group(1)) if m else None


_BOT_ASK = re.compile(r"\b(ai|bot|chatbot|automated|automation)\s+(customer\s+)?(support|service|sales|chat)?\s*(agent|assistant|rep)", re.I)


def out_of_scope(text: str, relax=frozenset()) -> Optional[str]:
    for tag, pattern in SCOPE_OUT:
        if tag in relax:
            continue
        probe = _BOT_ASK.sub(" ", text or "") if tag == "human_role" else (text or "")
        if re.search(pattern, probe, re.I):
            return tag
    return None


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def price_in(project: dict) -> tuple[int, str, float]:
    """(our price in the project's currency, currency code, USD per unit). Rounded up: never under the real price."""
    from src.services import catalog

    sar = int(catalog.PACKAGES["bidaya"]["amount"]) // 100 + int(catalog.PACKAGES["bidaya"].get("setup_fee") or 0) // 100
    cur = project.get("currency") or {}
    rate = float(cur.get("exchange_rate") or 1.0) or 1.0
    usd = sar / SAR_PER_USD
    return math.ceil(usd / rate - 1e-9), str(cur.get("code") or "USD"), rate


def assess(project: dict) -> dict[str, Any]:
    """Fit and eligibility of a live project. ``ok`` only when every check passes."""
    reasons: list[str] = []
    from src.services.narjis_os.hunter import priced_in_inr

    if priced_in_inr(project.get("currency") or {}, project.get("title"),
                    project.get("description") or project.get("preview_description")):
        reasons.append("currency_inr")
    ups = project.get("upgrades") or {}
    if (project.get("status") != "active" or project.get("frontend_project_status") not in (None, "open")
            or project.get("deleted")):
        reasons.append("closed")
    for flag in RESTRICTED_FLAGS:
        if project.get(flag):
            reasons.append(f"restricted:{flag}")
    for up in RESTRICTED_UPGRADES:
        if ups.get(up):
            reasons.append("preferred_only" if up == "pf_only" else f"restricted:{up}")
    hourly = project.get("type") == "hourly"
    if hourly:
        # Approved 23 Dec 2026: hourly work is bid at 75 SAR/hour ($20/hour) or the posted rate if higher.
        hb = project.get("budget") or {}
        if _num(hb.get("maximum")) is None and _num(hb.get("minimum")) is None:
            reasons.append("hourly_no_rate")
    text = f"{project.get('title') or ''}\n{project.get('description') or project.get('preview_description') or ''}"
    from src.services.narjis_os import marketplace_services as ms

    if ms.excludes_ai(text):
        reasons.append("client_excludes_ai")
    chatbot = bool(SCOPE_IN.search(text))
    line = None if chatbot else ms.detect(text)
    tag = out_of_scope(text, relax=ms.LINES[line]["relax"] if line else frozenset())
    if tag:
        reasons.append(f"out_of_scope:{tag}")
    amount, code, rate = price_in(project)
    extras: list[str] = []
    if line:
        quoted = ms.quote(line, text)
        if quoted["sar"] is None:
            reasons.append(f"needs_price:{line}")
        else:
            amount = math.ceil(quoted["sar"] / SAR_PER_USD / rate - 1e-9)
            extras = quoted.get("extras") or []
    budget = project.get("budget") or {}
    bmax, bmin = budget.get("maximum"), budget.get("minimum")
    if line in ("copy", "document", "web_design") and not hourly:
        if re.search(r"\s--\s*\d+\s*$", str(project.get("title") or "")):
            reasons.append("possible_repost")
        if (project.get("type") != "fixed" or project.get("frontend_project_status") != "open"
                or bmin is None or bmax is None or not (project.get("currency") or {}).get("exchange_rate")):
            reasons.append("incomplete_fixed_terms")
        if re.search(r"\b(?:casino|betting|academic|thesis|gambling|adult|no companies|ongoing|per word|per article)\b", text, re.I):
            reasons.append("outside_pack")
        if line == "copy" and (project.get("language") != "en" or re.search(
                r"\b(?:translation|translate|native|medical|legal|financial|multiple|weekly|daily|articles|blogs|per month)\b", text, re.I)):
            reasons.append("outside_copy_pack")
    from src.services.narjis_os import pricing_minimums as pm

    if hourly and "hourly_no_rate" not in reasons:
        # Hourly price test: the posted hourly rate (ceiling) must be at least 75 SAR/hour.
        top = _num(bmax) or _num(bmin)
        top_sar = pm.to_sar(top, code, rate) if top is not None else None
        floor_rate = math.ceil(pm.minimum_sar("hourly") / SAR_PER_USD / rate - 1e-9)
        amount = max(floor_rate, math.ceil(top - 1e-9)) if top is not None else floor_rate
        if top_sar is not None and top_sar < pm.minimum_sar("hourly") - 1e-6:
            reasons.append("below_minimum:hourly")
    # Service-by-service price test against «تسعير الطلبات الخارجية» (23 Dec 2026). Our quote is never
    # below the approved minimum, so a posted budget under our quote is also under the minimum.
    if not hourly and not any(r.startswith("needs_price:") for r in reasons) and bmax is not None and float(bmax) < amount:
        reasons.append("under_price")
        svc = line or ("chatbot" if chatbot else None)
        top_sar = pm.to_sar(bmax, code, rate)
        if svc in pm.MINIMUMS and top_sar is not None and top_sar < pm.minimum_sar(svc) - 1e-6:
            reasons.append(f"below_minimum:{svc}")
    # A missing service price must still go to the owner. The fallback
    # chatbot amount is not a quote for that project.
    if bmin is not None and not reasons:
        try:
            minimum = float(bmin)
        except (TypeError, ValueError):
            reasons.append("invalid_project_minimum")
        else:
            if not math.isfinite(minimum):
                reasons.append("invalid_project_minimum")
            elif amount < minimum:
                reasons.append("below_project_minimum")
    in_scope = chatbot or bool(line)
    bids = int(((project.get("bid_stats") or {}).get("bid_count")) or 0)
    fit = 0
    fit += 45 if in_scope else 0
    fit += 25 if bmax is not None and float(bmax) >= amount * 1.25 else (10 if bmax is not None and float(bmax) >= amount else 0)
    fit += 20 if bids <= 30 else (10 if bids <= 80 else 0)
    fit += 10 if (project.get("language") or "en") in ("en", "ar", "es") else 0
    # Fast-cash focus (owner, 9 Dec 2026): small, urgent, fixed-price jobs in our lines, posted in the last few hours.
    fast_cash: list[str] = []
    posted = float(project.get("time_submitted") or 0)
    age_h = (datetime.now(UTC).timestamp() - posted) / 3600 if posted else 999
    if project.get("type") == "fixed" and in_scope:
        if age_h <= 6:
            fit += 25
            fast_cash.append("fresh")
        elif age_h <= 24:
            fit += 10
            fast_cash.append("today")
        if re.search(r"\b(urgent|asap|immediately|today|right now|quick(ly)?|rush)\b|عاجل|سريع|فورا|اليوم", text, re.I):
            fit += 15
            fast_cash.append("urgent")
        if bids <= 10:
            fit += 10
            fast_cash.append("few_bids")
    if not in_scope:
        reasons.append("weak_fit")
    elif fit < MIN_FIT:
        reasons.append("weak_fit")
    return {"ok": not reasons, "reasons": reasons, "fit": fit, "fast_cash": fast_cash, "amount": amount, "currency": code, "rate": rate,
            "period": ms.LINES[line]["period"] if line else PERIOD_DAYS, "service": line or "chatbot", "bids": bids, "budget_min": bmin, "budget_max": bmax,
            "type": project.get("type"), "hourly": hourly, "lang": project.get("language") or "en", "extras": extras,
            "base_sar": (ms.quote(line, text) if line else {}).get("base_sar")}


_HOURLY_WORDING = (
    ("عطائي للشهر الأول", "عطائي بالساعة"), ("وهو بسعر الباقة المنشور أو فوقه،", "وهو بحدنا الأدنى المعتمد للعمل بالساعة أو فوقه."),
    ("Mi oferta para el primer mes es", "Mi tarifa por hora es"),
    ("My bid for the first month is", "My hourly rate is"),
)


def compose(project: dict, fit: dict) -> dict:
    """The bid text with our real price. No links or contact details (the marketplace forbids them)."""
    msg = _compose(project, fit)
    if fit.get("hourly"):
        # Hourly projects are priced per hour (approved minimum 75 SAR/hour), never as a monthly plan.
        body = msg["body"]
        for a, b in _HOURLY_WORDING:
            body = body.replace(a, b)
        msg = {**msg, "body": body}
    return msg


def _compose(project: dict, fit: dict) -> dict:
    from src.services import catalog

    pkg = catalog.PACKAGES["bidaya"]
    sar = int(pkg["amount"]) // 100
    convs = int(pkg["limits"]["conversations"])
    usd = sar / SAR_PER_USD
    title = re.sub(r"\s+", " ", str(project.get("title") or "your project")).strip()[:120]
    text = f"{title} {project.get('description') or ''}"
    wa = bool(re.search(r"whats\s*app|واتساب", text, re.I))
    ig = bool(re.search(r"instagram|انستغرام|إنستغرام", text, re.I))
    amount, code = fit["amount"], fit["currency"]
    lang = fit["lang"] if fit["lang"] in ("en", "ar", "es") else "en"
    if fit.get("service") not in (None, "chatbot"):
        from src.services.narjis_os import marketplace_services as ms

        lines = ms.compose(fit["service"], title, amount, code, "ar" if lang == "ar" else "en",
                           extras=fit.get("extras") or [])
        if fit["service"] == "copy":
            if "beginner" in text.lower():
                lines[2] = f"For “{title}”, I would open with an everyday example, explain the concept in plain English, then give the reader a small exercise. What should a beginner be able to do after reading?"
            else:
                lines[2] = f"For “{title}”, I would start with the reader's main question, support each claim with your references and end with one clear next step. Who is the reader, and what should they do next?"
        body = "\n".join(lines)
        return {"subject": title, "body": body, "lang": lang, "channel": "freelancer", "personal": False, "service": fit["service"]}
    if lang == "ar":
        lines = ["السلام عليكم،", "",
                 f"قرأت طلبكم «{title}». أنا محمد من النرجس للذكاء الاصطناعي في الرياض، وأقدّم فقط ما نقدّمه فعلاً بأسعار منشورة.", "",
                 f"أقترح باقة البداية: {sar:,} ريالاً شهرياً بدون رسوم إعداد، حتى {convs:,} محادثة شهرياً ودعم بالبريد. "
                 f"عطائي للشهر الأول {amount:,} {code}، وهو بسعر الباقة المنشور أو فوقه،", "",
                 "ما أسلّمه:", "• بوت ردود على موقعكم يُبنى من أسئلتكم وأجوبتكم المعتمدة"]
        if wa:
            lines.append("• ردود واتساب من نفس المعرفة")
        lines += ["• التقاط العميل المحتمل وتحويل المحادثة لشخص عند الحاجة", "• شرح قصير لإضافة الأسئلة وقراءة المحادثات", ""]
        if ig:
            lines.append("رسائل إنستغرام «قريباً» عندنا، فهي غير مشمولة الآن.")
        lines += ["إذا يناسبكم، أرسلوا الأسئلة الشائعة والقناة اللي نبدأ بها."]
    elif lang == "es":
        lines = ["Hola,", "",
                 f"Leí su proyecto «{title}». Soy Mohammed de Al Narjis AI, en Riad, y solo ofrezco lo que realmente publicamos, con precios publicados.", "",
                 f"Propongo el plan Starter: {sar:,} SAR al mes, sin cuota de instalación, hasta {convs:,} conversaciones al mes y soporte por correo. "
                 f"Mi oferta para el primer mes es {amount:,} {code}, igual o superior al precio publicado.", "",
                 "Qué entrego:", "• Un bot de respuestas en su web, creado con sus preguntas frecuentes aprobadas"]
        if wa:
            lines.append("• Respuestas por WhatsApp con el mismo conocimiento")
        lines += ["• Captura de clientes potenciales y traspaso a una persona cuando haga falta",
                  "• Una guía breve para añadir preguntas y leer las conversaciones", ""]
        if ig:
            lines.append("Los mensajes directos de Instagram figuran como «próximamente», por lo que no están incluidos ahora.")
        lines += ["Si le interesa, envíeme sus preguntas frecuentes y el canal con el que empezar."]
    else:
        lines = ["Hello,", "",
                 f"I read your project, “{title}”. I am Mohammed from Al Narjis AI in Riyadh, and I bid only on what we actually publish, at our published prices.", "",
                 f"I suggest our Starter plan: {sar:,} SAR a month (about {usd:,.2f} USD at the official 3.75 rate), no setup fee, up to {convs:,} conversations a month and email support. "
                 f"My bid for the first month is {amount:,} {code}, at or above the published price.", "",
                 "What I deliver:", "• A reply bot on your website, written from the FAQs and answers you approve"]
        if wa:
            lines.append("• WhatsApp replies using the same knowledge")
        lines += ["• Lead capture, and a handoff to a person when one is needed",
                  "• A short guide to adding FAQs and reading the conversations", ""]
        if ig:
            lines.append("Instagram direct messages are listed as coming soon on our side, so they are not part of this bid.")
        lines += ["If this fits, send me your FAQs and the channel you want to start with."]
    return {"subject": title, "body": "\n".join(lines), "lang": lang, "channel": "freelancer", "personal": False}


# ------------------------------------------------------------------ API
def _headers(tok: str) -> dict:
    return {"freelancer-oauth-v1": tok, "Content-Type": "application/json"}


async def fetch_project_status(client: httpx.AsyncClient, pid: int, tok: str = "") -> tuple[Optional[dict], str]:
    """(project, "") on success, else (None, code): http status like "404" / "429", or "network" / "bad_json".

    One short retry on 429 and 5xx: the shared Render IP is often throttled by Freelancer.
    """
    code = "network"
    for attempt in range(2):
        try:
            # With our own token the call is counted against our account, not the shared Render IP (which is often throttled).
            r = await client.get(f"{API}/projects/0.1/projects/{pid}/",
                                 params={"full_description": "true", "upgrade_details": "true", "compact": "false"},
                                 headers={"freelancer-oauth-v1": tok} if tok else None, timeout=15)
        except httpx.HTTPError:
            code = "network"
        else:
            if r.status_code == 200:
                try:
                    project = (r.json() or {}).get("result")
                except ValueError:
                    return None, "bad_json"
                return (project, "") if project else (None, "empty")
            code = str(r.status_code)
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        if attempt == 0:
            await asyncio.sleep(2.0)
    return None, code


async def fetch_project(client: httpx.AsyncClient, pid: int, tok: str = "") -> Optional[dict]:
    return (await fetch_project_status(client, pid, tok))[0]


async def self_id(client: httpx.AsyncClient, tok: str) -> tuple[Optional[int], str]:
    try:
        r = await client.get(f"{API}/users/0.1/self/", headers=_headers(tok), timeout=15)
    except httpx.HTTPError:
        return None, "network"
    if r.status_code in (401, 403):
        return None, "auth"
    try:
        return int(r.json()["result"]["id"]), ""
    except (KeyError, TypeError, ValueError):
        return None, "bad_response"


async def place_bid(client: httpx.AsyncClient, tok: str, *, bidder_id: int, project_id: int, amount: int, period: int,
                    description: str) -> dict:
    """POST /projects/0.1/bids/. Returns {"ok", "bid_id"} or {"ok": False, "error": kind, "detail"}."""
    body = {"project_id": project_id, "bidder_id": bidder_id, "amount": amount, "period": period,
            "milestone_percentage": MILESTONE_PERCENTAGE, "description": description}
    try:
        r = await client.post(f"{API}/projects/0.1/bids/", json=body, headers=_headers(tok), timeout=20)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": "network", "detail": type(exc).__name__}
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code < 300 and (data or {}).get("status") == "success":
        return {"ok": True, "bid_id": ((data.get("result") or {}).get("id"))}
    msg = str((data or {}).get("message") or "")[:200]
    code = str((data or {}).get("error_code") or "")
    low = (msg + " " + code).lower()
    if re.search(r"preferred", low):
        kind = "preferred_only"
    elif r.status_code in (401, 403) and not re.search(r"bid|limit|project", low):
        kind = "auth"
    elif re.search(r"limit|no bids|out of bids|insufficient|membership|upgrade|purchase", low) or r.status_code == 429:
        kind = "limit"
    elif re.search(r"already|duplicate", low):
        kind = "already"
    else:
        kind = "rejected"
    return {"ok": False, "error": kind, "detail": f"{r.status_code} {code} {msg}".strip()}


# ------------------------------------------------------------------ queue
async def _ask_price(session, line: str) -> None:
    from src.services.narjis_os import marketplace_services as ms
    from src.services.narjis_os import money_gate

    title = f"سعر خدمة Freelancer: {ms.LINES[line]['name_ar']}"
    if any(q.get("title") == title for q in await money_gate.queue(session, include_decided=False)):
        return
    await money_gate.request(session, kind="custom_price", title=title,
                             detail=(f"فيه مشاريع على Freelancer تناسب «{ms.LINES[line]['name_ar']}». حدّد سعر البداية بالريال في "
                                     f"{ms.LINES[line]['env']} على Render، والفريق يقدّم عليها تلقائياً بعدها. لا نخترع سعراً."))


async def placed_today(session, now: Optional[datetime] = None) -> int:
    return sum(1 for c in await leads.all_cards(session, 500)
               if (c.evidence or {}).get("outreach") == "bid_placed" and leads.is_today((c.evidence or {}).get("sent_at"), now))


async def process_queue(session, opps: dict, *, now: Optional[datetime] = None, client: Optional[httpx.AsyncClient] = None,
                        tok: Optional[str] = None, provider: Any = None) -> dict[str, Any]:
    """Re-check every queued Freelancer lead against the live project, then bid on the best fits.

    ``opps`` maps opportunity id (str) to the MarketOpportunity row. Returns counts.
    """
    from src.services import suppression  # noqa: F401  (kept for parity with email channel)
    from src.services.narjis_os import outreach
    from src.services.opportunity_pipeline import allowed_targets, transition

    tok = token() if tok is None else tok
    res = {"placed": 0, "queued": 0, "skipped": 0, "error": "", "waiting_for_token": False, "reasons": {}}
    from src.services.narjis_os import marketplace_services as ms
    await ms.close_answered_price_asks(session)
    cards = [c for c in reversed(await leads.all_cards(session, 300)) if (c.evidence or {}).get("outreach") in QUEUE_STATES]
    if not cards:
        return res
    own = client is None
    client = client or httpx.AsyncClient(headers={"User-Agent": "AlNarjisBot/1.0"})
    try:
        candidates: list[tuple[int, Any, Any, int, dict, dict]] = []
        for card in cards:
            ev = card.evidence or {}
            opp = opps.get(ev.get("opp"))
            pid = project_id_of(opp.url if opp else "")
            if opp is None or pid is None:
                continue
            project, why = await fetch_project_status(client, pid, tok or "")
            if project is None:
                # 404/410: the project was deleted. A check that keeps failing for 3 days is dead too.
                # Either way leave the queue instead of failing every cycle forever.
                made = getattr(card, "created_at", None)
                if made is not None and made.tzinfo is None:
                    made = made.replace(tzinfo=UTC)
                age_days = (datetime.now(UTC) - made).days if made is not None else 0
                if why in ("404", "410") or age_days >= PROJECT_CHECK_MAX_DAYS:
                    leads.update(card, outreach="skipped", hold="project_gone" if why in ("404", "410") else "project_check_expired")
                    _count_reason(res, "project_gone" if why in ("404", "410") else "project_check_expired")
                    res["skipped"] += 1
                    continue
                code = "project_check_" + (why if re.fullmatch(r"[a-z0-9_]{1,12}", why) else "failed")
                leads.update(card, hold=code)
                _count_reason(res, code)
                res["queued"] += 1
                continue
            fit = assess(project)
            msg = compose(project, fit)
            priced = [r for r in fit["reasons"] if r.startswith("needs_price:")]
            if priced and len(priced) == len(fit["reasons"]):
                # Fits a marketplace line whose price the owner has not set yet: wait, ask him once (money).
                leads.update(card, hold=priced[0], message=msg, bid={k: fit.get(k) for k in ("fit", "service", "budget_min", "budget_max")})
                await _ask_price(session, priced[0].split(":", 1)[1])
                _count_reason(res, priced[0])
                res["queued"] += 1
                continue
            if not fit["ok"]:
                hold = "bid_fit:" + ",".join(fit["reasons"])
                leads.update(card, outreach="skipped", hold=hold, bid={k: fit[k] for k in
                             ("fit", "amount", "currency", "period", "reasons", "budget_min", "budget_max")})
                await audit.log(session, "ceo", f"تخطّي عرض Freelancer (لا يناسب): {opp.title[:80]}",
                                reason="، ".join(fit["reasons"]), status="skipped")
                _count_reason(res, hold)
                res["skipped"] += 1
                continue
            verdict = outreach.check(msg)
            if not verdict["passed"]:
                leads.update(card, outreach="skipped", hold="message_failed_quality")
                _count_reason(res, "message_failed_quality")
                res["skipped"] += 1
                continue
            # Same Arabic/English language gate as outreach (rules, then the free-model proofread for Arabic bids).
            from src.services import outreach_quality as oq

            lang_gate = await oq.gate(msg["body"], provider=provider, lang=msg.get("lang") or "auto", profile="bid")
            if not lang_gate.ok:
                leads.update(card, outreach="skipped", hold="message_failed_language")
                _count_reason(res, "message_failed_language")
                res["skipped"] += 1
                continue
            msg["body"] = lang_gate.text
            leads.update(card, outreach="freelancer_bid", message=msg, message_quality=verdict["score"], hold=None,
                         bid={k: fit[k] for k in ("fit", "amount", "currency", "period", "reasons", "budget_min", "budget_max")})
            candidates.append((fit["fit"], card, opp, pid, fit, msg))
        candidates.sort(key=lambda t: -t[0])
        quota = max(0, min(max_per_day() - await placed_today(session, now),
                           outreach.daily_cap(now) - await leads.sent_today(session, now)))
        bidder: Optional[int] = None
        for _fit_score, card, opp, pid, fit, msg in candidates:
            if not enabled():
                leads.update(card, hold="disabled")
                _count_reason(res, "disabled")
                res["queued"] += 1
                continue
            if not tok:
                leads.update(card, hold="needs_token")
                _count_reason(res, "needs_token")
                res["queued"] += 1
                res["waiting_for_token"] = True
                continue
            if res["error"] or quota <= 0:
                hold = "bid_limit" if res["error"] == "limit" else "cap"
                leads.update(card, hold=hold)
                _count_reason(res, hold)
                res["queued"] += 1
                continue
            if bidder is None:
                bidder, err = await self_id(client, tok)
                if bidder is None:
                    res["error"] = err
                    hold = "token_invalid" if err == "auth" else "bid_error:" + err
                    leads.update(card, hold=hold)
                    _count_reason(res, hold)
                    res["queued"] += 1
                    continue
            r = await place_bid(client, tok, bidder_id=bidder, project_id=pid, amount=fit["amount"], period=fit["period"],
                                description=msg["body"])
            if r["ok"]:
                quota -= 1
                res["placed"] += 1
                leads.update(card, outreach="bid_placed", sent_at=(now or datetime.now(UTC)).isoformat(), hold=None,
                             bid={**(card.evidence or {}).get("bid", {}), "id": r.get("bid_id"), "project_id": pid})
                if "contacted" in allowed_targets(opp.state):
                    await transition(session, opp, "contacted", note="قدّم الفريق عرضاً عبر واجهة Freelancer الرسمية")
                await audit.log(session, "ceo", f"قُدّم عرض على Freelancer: {opp.title[:80]}",
                                reason=f"{fit['amount']:,} {fit['currency']} · {fit['period']} يوماً · ملاءمة {fit['fit']}",
                                evidence={"opp": str(opp.id), "project": pid, "bid": r.get("bid_id")}, status="sent")
            elif r["error"] in ("already", "preferred_only"):
                hold = "already_bid" if r["error"] == "already" else "bid_fit:preferred_only"
                leads.update(card, outreach="skipped", hold=hold)
                _count_reason(res, hold)
                res["skipped"] += 1
            elif r["error"] in ("auth", "limit", "network"):
                res["error"] = r["error"]
                hold = {"auth": "token_invalid", "limit": "bid_limit"}.get(r["error"], "bid_error:network")
                leads.update(card, hold=hold, bid_error=r["detail"])
                _count_reason(res, hold)
                res["queued"] += 1
                await audit.log(session, "ceo", "توقّف التقديم على Freelancer", reason=r["error"] + " " + r["detail"], status="failed")
            else:
                n = int((card.evidence or {}).get("attempts") or 0) + 1
                leads.update(card, attempts=n, bid_error=r["detail"], hold="bid_rejected")
                if n >= 2:
                    leads.update(card, outreach="skipped", hold="bid_rejected_2x")
                    _count_reason(res, "bid_rejected_2x")
                    res["skipped"] += 1
                else:
                    _count_reason(res, "bid_rejected")
                    res["queued"] += 1
                await audit.log(session, "ceo", f"رفضت Freelancer العرض: {opp.title[:80]}", reason=r["detail"], status="failed")
    finally:
        if own:
            await client.aclose()
    return res

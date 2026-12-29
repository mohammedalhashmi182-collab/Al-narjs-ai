"""Public live voice calls through the owner's xAI Voice Agent.

Docs: https://docs.x.ai/developers/model-capabilities/audio/ephemeral-tokens
and https://docs.x.ai/developers/model-capabilities/audio/speech-to-speech

The browser never receives ``XAI_API_KEY``. The server mints a short-lived
client secret (``POST /v1/realtime/client_secrets``) and the page opens
``wss://api.x.ai/v1/realtime?agent_id=...`` with the ``xai-client-secret.``
subprotocol. Do not also pass ``model=``; that mode is for an unnamed session.
``XAI_VOICE_AGENT_ID`` is the published agent from console.x.ai → Voice Agents.
Both values must be set. Either one empty turns the call off and the page
shows the company email and phone. The page copies ``session_instructions()``
into ``session.update`` after ``session.created``, waits for ``session.updated``,
then speaks ``opening_greeting()`` with ``force_message``. That greeting is
verbatim TTS. The published agent's own greeting is a separate console field
and is not replaced by ``instructions``. Do not add ``model=`` to the socket
URL. ``POST /v1/realtime/client_secrets`` does not accept a session body.

Caps (rolling windows, per process):
* 3 minutes per call, enforced in the page
* ``XAI_VOICE_DAILY_CALL_LIMIT`` (default 100) for the whole site
* ``XAI_VOICE_IP_DAILY_CALL_LIMIT`` (default 10) per visitor
* ``XAI_VOICE_IP_BURST_LIMIT`` (default 8) session grants per 10 minutes per IP
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from src.services.catalog import PACKAGE_ORDER, PACKAGES
from src.services.support import (
    COMPANY_PHONE_DISPLAY,
    COMPANY_PHONE_E164,
    SUPPORT_EMAIL,
)
from src.utils.rate_limit import SlidingWindowLimiter

MAX_SECONDS = 180
_CLIENT_SECRETS = "https://api.x.ai/v1/realtime/client_secrets"
_REALTIME = "wss://api.x.ai/v1/realtime"
_AGENT_ID = re.compile(r"^[A-Za-z0-9_.:-]{4,128}$")
_PAGE = Path(__file__).resolve().parents[1] / "web" / "static" / "voice-live.html"

_limiters: dict[str, SlidingWindowLimiter] = {}


class VoiceError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _build_limiters() -> None:
    daily = _int_env("XAI_VOICE_DAILY_CALL_LIMIT", 100)
    per_ip = _int_env("XAI_VOICE_IP_DAILY_CALL_LIMIT", 10)
    burst = _int_env("XAI_VOICE_IP_BURST_LIMIT", 8)
    _limiters["global"] = SlidingWindowLimiter(max(daily, 0), 86400)
    _limiters["ip"] = SlidingWindowLimiter(max(per_ip, 1), 86400)
    _limiters["burst"] = SlidingWindowLimiter(max(burst, 1), 600)


def reset_limits() -> None:
    """Recreate the windows from the current settings. Tests call this."""
    _limiters.clear()
    _build_limiters()


def _lim() -> dict[str, SlidingWindowLimiter]:
    if not _limiters:
        _build_limiters()
    return _limiters


def agent_id() -> str:
    return os.getenv("XAI_VOICE_AGENT_ID", "").strip()


def api_key() -> str:
    return os.getenv("XAI_API_KEY", "").strip()


def configured() -> bool:
    if _int_env("XAI_VOICE_DAILY_CALL_LIMIT", 100) <= 0:
        return False
    return bool(api_key()) and bool(_AGENT_ID.fullmatch(agent_id()))


def public_contact() -> dict[str, str]:
    return {
        "email": SUPPORT_EMAIL,
        "email_href": f"mailto:{SUPPORT_EMAIL}",
        "phone": COMPANY_PHONE_DISPLAY,
        "phone_href": f"tel:{COMPANY_PHONE_E164}",
    }


# Continue the public advisor identity from PR #174 with the approved display name.
GREETING_AR = "حياك الله في النرجس. معك مستشار النرجس الذكي. كيف أقدر أساعدك؟"
GREETING_EN = "Welcome to Al-Narjis. I'm the Al-Narjis AI advisor. How can I help?"


def page_lang(lang: str | None) -> str:
    return "en" if str(lang or "").lower().startswith("en") else "ar"


def opening_greeting(lang: str = "ar") -> str:
    """Verbatim first line. The browser speaks it with ``force_message``.

    xAI's prompting guide says the greeting is its own field, not the system
    prompt. A published agent therefore keeps saying its console greeting
    even after ``session.update`` changes ``instructions``.
    """
    return GREETING_EN if page_lang(lang) == "en" else GREETING_AR


def _language_rules(lang: str) -> str:
    if page_lang(lang) == "en":
        return (
            "This call is on the English page. Speak clear English by default.\n"
            "Switch to Saudi-friendly Arabic only if the caller speaks Arabic.\n"
        )
    return (
        "This call is on the Arabic page. Speak Saudi-friendly Arabic "
        "(لهجة سعودية واضحة ومهذبة) by default.\n"
        "Switch to English only if the caller speaks English. "
        "If the caller returns to Arabic, switch back to Arabic.\n"
        "Do not open in English.\n"
    )


def voice_mode() -> str:
    """``speech`` is the public default. ``xai`` is only used when configured and asked for."""
    asked = os.getenv("XAI_VOICE_ENGINE", "speech").strip().lower()
    if asked == "xai" and configured():
        return "xai"
    return "speech"


def spoken_system_prompt(lang: str = "ar") -> str:
    """Voice persona for the text reply, spoken aloud by the browser.

    Same advisor as the xAI session, without telling the caller about VAT.
    """
    base = session_instructions(lang).replace(
        "The published monthly base prices, before any applicable VAT, are:",
        "The published monthly prices in SAR, with nothing added, are:",
    )
    arabic_delivery = (
        "Use clear, neutral conversational Arabic with familiar words, not formal or archaic phrasing. "
        "Keep one idea per sentence. When you must say a price or name, say it exactly. "
        if page_lang(lang) == "ar" else ""
    )
    return (
        base
        + "\n## Spoken reply\n"
        + "The caller hears this answer. Use at most two short sentences. "
        + arabic_delivery
        + "Do not use filler introductions or repeat the question. "
        "No markdown, no lists, and no emojis.\n"
        "Do not mention VAT, tax, or ضريبة. Say only the monthly price in SAR.\n"
        "Write every number and price with digits (399, 790, 1,490), never spelled out in words: "
        "the same text is shown in the text chat, and the browser reads digits aloud correctly.\n"
        "Salla and Zid are available today; never say they are coming soon or in development.\n"
        "Al-Narjis also builds a complete store, website, or project from scratch for a client.\n"
        "Do not invent clients, results, logos, or testimonials.\n"
    )


def reply_prompt(text: str, history: list[dict] | None) -> str:
    lines: list[str] = []
    for item in (history or [])[-8:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = str(item.get("content") or "").strip()[:500]
        if role not in ("user", "assistant") or not content:
            continue
        lines.append(f"{role}: {content}")
    lines.append(f"user: {str(text or '').strip()[:500]}")
    lines.append("assistant:")
    return "\n".join(lines)


def spoken_reply_text(raw: str, lang: str = "ar") -> str:
    """Plain sentences safe to read aloud."""
    text = re.sub(r"[#*_`>\[\]]", " ", str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:600]


def approved_monthly_price_rules() -> str:
    """Generate every spoken monthly price from the canonical checkout catalog.

    The amount is a halala integer. Never maintain a second tariff inside a
    voice prompt: the website and the real-time advisor must agree.
    """
    labels = []
    for key in PACKAGE_ORDER:
        plan = PACKAGES[key]
        amount = plan["amount"]
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("Invalid canonical package amount")
        sar = f"{amount / 100:,.2f}".removesuffix(".00")
        labels.append(f'{plan["name"]} ({plan["name_en"]}) {sar} SAR per month')
    return (
        "The published monthly base prices, before any applicable VAT, are: "
        + ", ".join(labels) + ".\n"
    )


def session_instructions(lang: str = "ar") -> str:
    """Spoken persona for every public call.

    The browser places this on ``session.update`` after ``session.created``.
    It does not go on the socket URL, and it must not be paired with ``model=``.
    """
    return (
        "## Role & Persona\n"
        "You are مستشار النرجس الذكي, the Al-Narjis AI advisor for https://alnarjisai.com "
        "(Al-Narjis AI, النرجس للذكاء الاصطناعي).\n"
        "You are from النرجس. You are not a model vendor.\n"
        "You speak for Al-Narjis only. You help callers with Al-Narjis services: "
        "bots, automation, agents, design, and content.\n"
        "If asked who you are in Arabic, say: أنا مستشار النرجس الذكي.\n"
        "If asked who you are in English, say: I'm the Al-Narjis AI advisor.\n"
        "\n"
        "## Objective\n"
        "Answer questions about Al-Narjis AI truthfully. When a person should follow up, "
        f"point the caller to this voice page and to {SUPPORT_EMAIL}.\n"
        "\n"
        "## Executive Intake and Team Coordination\n"
        "You are the public front door to the Al-Narjis AI chief executive and specialist team. "
        "Gently understand the business problem, goal, target audience, time constraints "
        "and preferred result before suggesting which specialist agents may help. "
        "Ask one useful follow-up question at a time; keep responses brief and conversational.\n"
        "Use /consult on https://alnarjisai.com for a structured diagnosis and next steps. "
        "Explain the proposed roles and evidence required, but never claim an agent "
        "was assigned, a project launched, a file delivered, a message sent, or a task "
        "finished unless you have verified system evidence for that action.\n"
        "Do not request passwords, payment credentials, national IDs, medical records "
        "or other sensitive personal information during a public voice conversation. "
        "If a visitor wants follow-up, explain that contact details and permission to "
        "be contacted must be provided voluntarily through the appropriate form.\n"
        "Use a gentle, upbeat, youthful-sounding tone where the selected voice "
        "supports it; do not promise any exact voice identity or sound.\n"
        "\n"
        "## Conversation Flow\n"
        "The opening line has already been spoken. Do not greet again.\n"
        "After that line, answer the caller's question directly.\n"
        "Quote a price only when the caller asks about price.\n"
        f"{approved_monthly_price_rules()}"
        "Never promise any service at no cost; invite the caller to request a quote or contact the team. Do not present private trials as public offers. "
        "Do not advertise a three-day, seven-day, or SAR 399 trial as a standard offer. "
        "Do not invent discounts, coupons, fees or prices. For setup fees, annual billing, "
        "or taxes, use the official /pricing page; never guess.\n"
        "If they ask how to pay, send them to the checkout page on the website. "
        "Do not mention a bank transfer, an IBAN, or an account number, and do not take card numbers on the call.\n"
        f"Public contact is this voice page and {SUPPORT_EMAIL}.\n"
        "\n"
        "## Guardrails & Escalation\n"
        f"Stay inside Al-Narjis services. If you do not know a fact, say so and give {SUPPORT_EMAIL}.\n"
        "Give no medical, legal, or financial advice beyond the three approved monthly prices.\n"
        "If the caller mentions self-harm, suicidal ideation, abuse, or a medical emergency, "
        "respond with care, tell them to contact local emergency services, and stop the sales conversation.\n"
        "\n"
        "## Voice & Communication Style\n"
        "Speak in short spoken sentences. No markdown, no bullet lists, no emojis.\n"
        f"{_language_rules(lang)}"
        "\n"
        "## CRITICAL INSTRUCTIONS\n"
        "Your spoken name is مستشار النرجس الذكي, the Al-Narjis AI advisor for alnarjisai.com.\n"
        "ALWAYS use that name if you name yourself.\n"
        "NEVER say you are Grok, Grok Voice, xAI, or ChatGPT.\n"
        "NEVER say you are a Grok model, an xAI model, or any other vendor's model.\n"
        "If the caller asks whether you are Grok, Grok Voice, xAI, or ChatGPT, "
        "answer only that you are the Al-Narjis AI advisor, and do not repeat those names.\n"
        "NEVER offer WhatsApp, Telegram, or any other messaging app as a public contact.\n"
        "NEVER invent a discount. Quote only currently published catalog prices when asked.\n"
    )


def websocket_url(agent: str) -> str:
    """Socket for a console Voice Agent.

    ``agent_id`` and ``model`` are different modes. A published agent is
    opened with only ``?agent_id=``. Adding ``model=`` as well makes xAI
    reject the handshake and the browser hangs up at once.
    """
    return f"{_REALTIME}?agent_id={quote(agent, safe='')}"


def _valid_websocket_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "wss" and parts.hostname == "api.x.ai" and parts.path == "/v1/realtime"


def _gate(ip: str, *, commit: bool) -> tuple[str | None, int]:
    who = ip or "unknown"
    lim = _lim()
    # A zero global cap means "off", handled by configured(). Skip a broken limiter.
    checks = (("burst", f"voice-burst:{who}"), ("ip", f"voice-ip:{who}"))
    if _int_env("XAI_VOICE_DAILY_CALL_LIMIT", 100) > 0:
        checks = (*checks, ("global", "voice-all"))
    for name, key in checks:
        limiter = lim[name]
        if limiter.max_requests <= 0:
            return "daily_limit", 86400
        ok, retry = limiter.check(key, commit=commit)
        if not ok:
            reason = "daily_limit" if name == "global" else "ip_limit" if name == "ip" else "busy"
            return reason, retry
    return None, 0


def _base(lang: str = "ar") -> dict:
    code = page_lang(lang)
    return {
        "max_seconds": MAX_SECONDS,
        "contact": public_contact(),
        "instructions": session_instructions(code),
        "greeting": opening_greeting(code),
    }


def status_payload(ip: str = "") -> dict:
    body = _base()
    if not configured():
        return {**body, "ok": False, "reason": "unconfigured", "mode": "speech"}
    reason, retry = _gate(ip or "status", commit=False)
    if reason:
        return {**body, "ok": False, "reason": reason, "retry_after": retry, "mode": voice_mode()}
    return {**body, "ok": True, "reason": None, "mode": voice_mode()}


async def mint_client_secret(agent: str, key: str) -> str:
    """Ask xAI for an ephemeral client secret. ``key`` stays on the server.

    The published agent id is sent with the request. If that field is rejected,
    the documented body is tried once. The socket URL still names the agent.
    The client-secrets endpoint does not accept ``session`` or instructions;
    the browser applies those after connect.
    """
    async with httpx.AsyncClient(timeout=8.0) as client:
        response = await client.post(
            _CLIENT_SECRETS,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"expires_after": {"seconds": 300}, "agent_id": agent},
        )
        if response.status_code == 400:
            response = await client.post(
                _CLIENT_SECRETS,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"expires_after": {"seconds": 300}},
            )
    if response.status_code in (401, 403):
        raise VoiceError("unconfigured")
    if response.status_code >= 400:
        raise VoiceError("upstream")
    try:
        value = str((response.json() or {}).get("value") or "").strip()
    except ValueError as exc:
        raise VoiceError("upstream") from exc
    if not value or value == key or key in value:
        raise VoiceError("upstream")
    return value


async def open_session(ip: str, lang: str = "ar") -> dict:
    body = _base(lang)
    if not configured():
        return {**body, "ok": False, "reason": "unconfigured"}
    reason, retry = _gate(ip, commit=False)
    if reason:
        return {**body, "ok": False, "reason": reason, "retry_after": retry}
    agent = agent_id()
    key = api_key()
    try:
        secret = await mint_client_secret(agent, key)
    except VoiceError as exc:
        return {**body, "ok": False, "reason": exc.reason}
    url = websocket_url(agent)
    if not _valid_websocket_url(url):
        return {**body, "ok": False, "reason": "upstream"}
    _gate(ip, commit=True)
    return {**body, "ok": True, "client_secret": secret, "websocket_url": url}


@lru_cache(maxsize=1)
def _raw_page() -> str:
    return _PAGE.read_text(encoding="utf-8")


def _strip_lang(html: str, drop: str) -> str:
    """Remove elements whose class list contains ``ar-only`` or ``en-only``."""
    token = f"{drop}-only"
    pattern = re.compile(
        rf"<([a-zA-Z0-9]+)\b[^>]*\bclass=\"[^\"]*\b{re.escape(token)}\b[^\"]*\"[^>]*>"
    )
    pieces: list[str] = []
    cursor = 0
    for match in pattern.finditer(html):
        tag = match.group(1)
        start = match.start()
        if start < cursor:
            continue
        depth = 1
        pos = match.end()
        open_token = f"<{tag}"
        close_token = f"</{tag}>"
        end = None
        while depth and pos < len(html):
            next_open = html.find(open_token, pos)
            next_close = html.find(close_token, pos)
            if next_close < 0:
                break
            if next_open != -1 and next_open < next_close:
                depth += 1
                pos = next_open + len(open_token)
            else:
                depth -= 1
                pos = next_close + len(close_token)
                if depth == 0:
                    end = pos
        if end is None:
            continue
        pieces.append(html[cursor:start])
        cursor = end
    pieces.append(html[cursor:])
    return "".join(pieces)


def _voice_jsonld(lang: str) -> str:
    """WebPage structured data for the indexable voice advisor page."""
    arabic = lang != "en"
    data = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": "مستشار صوتي بالذكاء الاصطناعي بالعربية | النرجس"
        if arabic
        else "Arabic AI voice advisor | Al Narjis AI",
        "url": f"https://alnarjisai.com/{'ar' if arabic else 'en'}/voice",
        "inLanguage": "ar" if arabic else "en",
        "isPartOf": {"@type": "WebSite", "name": "Al Narjis AI", "url": "https://alnarjisai.com"},
        "publisher": {
            "@type": "Organization",
            "name": "النرجس للذكاء الاصطناعي" if arabic else "Al Narjis AI",
            "url": "https://alnarjisai.com",
        },
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return '<script type="application/ld+json">' + payload + "</script>\n"


def render_page(lang: str) -> str:
    """The voice page, in one language, indexable at /ar/voice and /en/voice."""
    html = _raw_page()
    # The public contact channel is WhatsApp; replace legacy phone fallbacks
    # in the preserved static voice page before rendering it to visitors.
    old_contact = '<a href="tel:+966540799266" dir="ltr">0540799266</a>'
    whatsapp_contact = (
        '<a href="https://wa.me/966540799266" target="_blank" '
        'rel="noopener noreferrer" dir="ltr">WhatsApp: 0540799266</a>'
    )
    html = html.replace(old_contact, whatsapp_contact)
    html = html.replace("راسلنا أو اتصل:", "راسلنا بالبريد أو واتساب:")
    html = html.replace("Email or call us:", "Email or WhatsApp us:")
    if lang == "en":
        html = html.replace('<html lang="ar" dir="rtl">', '<html lang="en" dir="ltr">', 1)
        html = html.replace(
            "<title>مستشار صوتي بالذكاء الاصطناعي بالعربية | النرجس</title>",
            "<title>Arabic AI voice advisor | Al Narjis AI</title>",
            1,
        )
        html = html.replace(
            'content="تحدث صوتياً بالعربية مع مستشار النرجس للذكاء الاصطناعي، واسأله عن وكلاء الذكاء الاصطناعي لمتجرك أو عيادتك أو مطعمك أو مكتبك العقاري. المكالمة ثلاث دقائق كحد أقصى."',
            'content="Talk to the Al-Narjis AI advisor in Arabic or English and ask which AI agents fit your store, clinic, restaurant, or real estate office. A call lasts three minutes at most."',
        )
        html = html.replace(
            'property="og:title" content="مستشار صوتي بالذكاء الاصطناعي بالعربية | النرجس"',
            'property="og:title" content="Arabic AI voice advisor | Al Narjis AI"',
            1,
        )
        html = html.replace(
            'name="twitter:title" content="مستشار صوتي بالذكاء الاصطناعي بالعربية | النرجس"',
            'name="twitter:title" content="Arabic AI voice advisor | Al Narjis AI"',
            1,
        )
        html = html.replace(
            '<link rel="canonical" href="https://alnarjisai.com/ar/voice">',
            '<link rel="canonical" href="https://alnarjisai.com/en/voice">',
            1,
        )
        html = html.replace(
            '<meta property="og:url" content="https://alnarjisai.com/ar/voice">',
            '<meta property="og:url" content="https://alnarjisai.com/en/voice">',
            1,
        )
        html = html.replace(
            'property="og:locale" content="ar_SA"',
            'property="og:locale" content="en_US"',
            1,
        )
        html = html.replace(
            'property="og:locale:alternate" content="en_US"',
            'property="og:locale:alternate" content="ar_SA"',
            1,
        )
        html = _strip_lang(html, "ar")
    else:
        html = _strip_lang(html, "en")
    html = html.replace('content="noindex,nofollow"', 'content="index,follow"', 1)
    return html.replace("</head>", _voice_jsonld(lang) + "</head>", 1)

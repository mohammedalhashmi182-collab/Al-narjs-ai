"""Demo page analytics in PostHog: which prospect's demo was opened, how often, and what was clicked.

Events go from the server (the site's CSP keeps the browser talking to alnarjisai.com only) and are keyed by
the demo slug alone: no name, email, phone, IP address or user agent of the visitor or the prospect is sent.
The project is on PostHog US (https://us.posthog.com; events go to its ingestion host). Nothing happens
without POSTHOG_API_KEY, link-preview bots are not counted, and a failure is logged by type only.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import UTC, datetime

import httpx

log = logging.getLogger(__name__)

HOST = "https://us.posthog.com"
CAPTURE_URL = "https://us.i.posthog.com/i/v0/e/"  # ingestion host of the US cloud
OPENED = "demo_opened"
CLICKED = "demo_click"
TARGETS = frozenset({
    "tab:live", "tab:logs", "tab:how", "chip", "ask",
    "cta:voice", "cta:pricing", "cta:email", "home", "plans", "calc",
})
WINDOW_S = 600
MAX_EVENTS = 120  # per visitor IP and demo, per window
_PREVIEW = re.compile(
    r"bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|telegram|slack|discord|skype|headless"
    r"|python-|httpx|curl|wget|okhttp|go-http",
    re.I,
)
_hits: dict[tuple[str, str], list[float]] = {}


def api_key() -> str:
    return (os.environ.get("POSTHOG_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


def is_preview(user_agent: str | None) -> bool:
    """Link previews (WhatsApp, Telegram, Slack...) and scripts open the link without a person."""
    return not user_agent or bool(_PREVIEW.search(user_agent))


def allow(ip: str, slug: str, *, now: float | None = None) -> bool:
    """A cap on click events, so a public page cannot run up the analytics bill."""
    now = time.monotonic() if now is None else now
    recent = [t for t in _hits.get((ip, slug), []) if now - t < WINDOW_S]
    if len(recent) >= MAX_EVENTS:
        _hits[(ip, slug)] = recent
        return False
    recent.append(now)
    _hits[(ip, slug)] = recent
    return True


def reset() -> None:
    _hits.clear()


def event_body(key: str, slug: str, event: str, *, page: str | None = None, target: str | None = None) -> dict:
    properties: dict = {"slug": slug, "$geoip_disable": True, "$process_person_profile": False}
    if page:
        properties["page"] = page
    if target:
        properties["target"] = target
    return {"api_key": key, "event": event, "distinct_id": f"demo:{slug}", "properties": properties,
            "timestamp": datetime.now(UTC).isoformat()}


async def capture(slug: str, event: str, *, page: str | None = None, target: str | None = None,
                  http: httpx.AsyncClient | None = None) -> bool:
    """Send one event; True when PostHog accepted it. Never raises."""
    key = api_key()
    if not key:
        return False
    client = http or httpx.AsyncClient(timeout=5.0)
    try:
        response = await client.post(CAPTURE_URL, json=event_body(key, slug, event, page=page, target=target))
        if response.status_code >= 300:
            log.warning("posthog capture refused: HTTP %s", response.status_code)
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - analytics never breaks the page
        log.warning("posthog capture failed: %s", type(exc).__name__)
        return False
    finally:
        if http is None:
            await client.aclose()

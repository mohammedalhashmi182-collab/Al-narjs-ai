"""Composio (https://composio.dev) for the owner's Gmail and Google Calendar: the demo email and a meeting.

Reads COMPOSIO_API_KEY, and COMPOSIO_USER_ID when set (the Composio user whose Gmail and Google Calendar are
connected in the Composio dashboard; "default" otherwise). Without the key every call returns
{"ok": False, "error": "not_configured"} and nothing is sent.

Nothing here sends on its own and nothing calls it automatically. send_demo_email and book_demo_meeting only
accept a draft the owner approved through smart_reply.approve, which stamps meta["owner_approved_at"]; the
automatic outreach path never sets that stamp. The key is never logged; failures are logged by type or HTTP
status only.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any

import httpx

log = logging.getLogger(__name__)

BASE_URL = "https://backend.composio.dev/api/v3"
GMAIL_SEND = "GMAIL_SEND_EMAIL"
CALENDAR_CREATE = "GOOGLECALENDAR_CREATE_EVENT"
TOOLKITS = ("gmail", "googlecalendar")
APPROVAL_STAMP = "owner_approved_at"
TIMEZONE = "Asia/Riyadh"


class NotApproved(PermissionError):
    """The draft did not come through the owner's approval."""


def api_key() -> str:
    return (os.environ.get("COMPOSIO_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


def user_id() -> str:
    return (os.environ.get("COMPOSIO_USER_ID") or "").strip() or "default"


def owner_approved(draft: Any) -> bool:
    """An email draft the owner approved that has not been sent yet."""
    meta = getattr(draft, "meta", None)
    return (isinstance(meta, dict) and bool(meta.get(APPROVAL_STAMP))
            and getattr(draft, "status", "") == "pending" and getattr(draft, "channel", "") == "email"
            and bool(getattr(draft, "recipient", "")))


async def _request(method: str, path: str, *, http: httpx.AsyncClient | None = None, **kwargs: Any) -> dict:
    key = api_key()
    if not key:
        return {"ok": False, "error": "not_configured"}
    client = http or httpx.AsyncClient(timeout=30.0)
    try:
        response = await client.request(method, f"{BASE_URL}{path}", headers={"x-api-key": key}, **kwargs)
        if response.status_code >= 300:
            log.warning("composio %s refused: HTTP %s", path.split("?")[0], response.status_code)
            return {"ok": False, "error": f"http_{response.status_code}"}
        data = response.json()
    except Exception as exc:  # noqa: BLE001 - the caller decides; the type is enough to debug
        log.warning("composio %s failed: %s", path.split("?")[0], type(exc).__name__)
        return {"ok": False, "error": "unreachable"}
    return {"ok": True, "data": data if isinstance(data, dict) else {}}


async def execute(tool: str, arguments: dict, *, http: httpx.AsyncClient | None = None) -> dict:
    """Run one Composio tool for the connected owner account."""
    result = await _request("POST", f"/tools/execute/{tool}", http=http,
                            json={"user_id": user_id(), "arguments": arguments})
    if not result["ok"]:
        return result
    data = result["data"]
    if data.get("successful") is False or data.get("successfull") is False:
        log.warning("composio %s did not succeed", tool)
        return {"ok": False, "error": "tool_failed"}
    return {"ok": True, "data": data.get("data") if isinstance(data.get("data"), dict) else {}}


async def connected_toolkits(*, http: httpx.AsyncClient | None = None) -> set[str]:
    """Which of Gmail / Google Calendar the owner has connected (empty without a key or on failure)."""
    result = await _request("GET", "/connected_accounts", http=http,
                            params={"user_ids": user_id(), "statuses": "ACTIVE"})
    items = result.get("data", {}).get("items") if result["ok"] else None
    found = set()
    for item in items if isinstance(items, list) else []:
        toolkit = item.get("toolkit") if isinstance(item, dict) else None
        slug = toolkit.get("slug") if isinstance(toolkit, dict) else None
        if slug in TOOLKITS:
            found.add(slug)
    return found


async def send_demo_email(draft: Any, *, http: httpx.AsyncClient | None = None) -> dict:
    """Send an owner-approved email draft (with its demo link) from the owner's Gmail."""
    if not owner_approved(draft):
        raise NotApproved("This email needs the owner's approval first.")
    meta = draft.meta
    body = (getattr(draft, "final_text", None) or getattr(draft, "draft_text", "") or "").strip()
    return await execute(GMAIL_SEND, {"recipient_email": draft.recipient, "subject": str(meta.get("subject") or ""),
                                      "body": body}, http=http)


async def book_demo_meeting(draft: Any, *, start: datetime, title: str, minutes: int = 30,
                            http: httpx.AsyncClient | None = None) -> dict:
    """Put a meeting with the draft's recipient on the owner's Google Calendar, after the owner's approval."""
    if not owner_approved(draft):
        raise NotApproved("This meeting needs the owner's approval first.")
    if start.tzinfo is None:
        raise ValueError("start must carry a timezone")
    if not 15 <= minutes <= 180:
        raise ValueError("minutes must be between 15 and 180")
    return await execute(CALENDAR_CREATE, {
        "summary": title.strip()[:200], "start_datetime": start.isoformat(), "timezone": TIMEZONE,
        "event_duration_hour": minutes // 60, "event_duration_minutes": minutes % 60,
        "attendees": [draft.recipient],
    }, http=http)

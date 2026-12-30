"""Public Telegram Bot API webhook endpoints.

Telegram calls these. Trust comes from the ``secret_token`` supplied to
``setWebhook`` — Telegram echoes it back in the ``X-Telegram-Bot-Api-Secret-Token``
header on every call. Both endpoints are deliberately public:

- POST : constant-time header comparison before any payload is parsed.
- GET  : a secret-free health/configuration probe for the War Room.

No secret value is ever echoed in responses or logs, and no raw inbound
payload is persisted (only a payload hash for audits).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func as sa_func
from sqlalchemy import select as sa_select

from src.config.settings import settings
from src.models import AcquisitionLead, InboundMessage, OutboundMessage
from src.services.telegram_sender import inbound_summary
from src.services import telegram_sender
from src.services.telegram_webhook import (
    SIGNATURE_HEADER,
    process_inbound_update,
    secret_source,
    verify_secret,
    webhook_disabled_reason,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["telegram-webhook"])

WELCOME_TEXT = (
    "شكراً لتواصلك مع شركة النارجس. استلمنا رسالتك وسيتواصل معك فريقنا في أقرب وقت."
)

# Process-local (scraped, no secrets) diagnostics for rejected calls.
_rx: dict = {"rejected_total": 0, "last_reject": None}


def _record_reject(reason: str, body_len: int) -> None:
    _rx["rejected_total"] += 1
    _rx["last_reject"] = {
        "at": datetime.now(UTC).isoformat(),
        "reason": reason,
        "body_len": body_len,
    }


DEEP_LINK_WELCOME = (
    "أهلاً {name} 👋\n"
    "سجّلنا طلبك معنا: {request}\n"
    "فريق النرجس يراجعه الآن، وستصلك التفاصيل على بريدك الإلكتروني خلال وقت قصير.\n"
    "اكتب هنا تفاصيل طلبك وسنرد عليك مباشرة."
)


async def _first_contact_text(session, payload: dict, chat_id: Any) -> str:
    """Personalize the welcome when the chat arrived through a website deep link."""
    message = payload.get("message") or payload.get("edited_message") or {}
    provider_id = f"tg:{chat_id}:{message.get('message_id')}"[:255]
    rec = (
        await session.execute(
            sa_select(InboundMessage).where(InboundMessage.provider_message_id == provider_id)
        )
    ).scalar_one_or_none()
    lead = None
    if rec is not None and rec.lead_id:
        lead = (
            await session.execute(sa_select(AcquisitionLead).where(AcquisitionLead.id == rec.lead_id))
        ).scalar_one_or_none()
    if lead is None:
        return WELCOME_TEXT
    request_text = (lead.notes or lead.suggested_package or "").strip()
    if not request_text:
        return WELCOME_TEXT
    return DEEP_LINK_WELCOME.format(name=lead.company_name, request=request_text[:120])


async def _side_effects(session, payload: dict, summary: dict, request_state=None) -> None:
    """First-contact welcome to the sender + owner push for every new message.

    Failures are logged and swallowed: the inbound record is already committed
    and the webhook must still answer 200 so Telegram does not retry.
    """
    if not summary.get("messages_processed"):
        return
    message = payload.get("message") or payload.get("edited_message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if chat_id is None:
        return

    # Every customer-facing reply now goes through the owner-gated smart-reply
    # queue (mode off / review / auto; default review). The first contact keeps
    # the personalised deep-link welcome as the draft text.
    try:
        from src.services import smart_reply

        override = None
        if not await smart_reply.has_contacted(session, "telegram", str(chat_id)):
            first = await _first_contact_text(session, payload, chat_id)
            if first != WELCOME_TEXT:
                override = first
        rec = (
            await session.execute(
                sa_select(InboundMessage).where(
                    InboundMessage.provider_message_id == f"tg:{chat_id}:{message.get('message_id')}"[:255]
                )
            )
        ).scalar_one_or_none()
        await smart_reply.handle_inbound(
            session,
            channel="telegram",
            recipient=chat_id,
            text=str(message.get("text") or message.get("caption") or ""),
            lead_id=rec.lead_id if rec is not None else None,
            provider=getattr(request_state, "model_provider", None),
            override_text=override,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        log.exception("telegram smart reply failed")

    if str(chat_id) == str(settings.telegram_owner_chat_id or ""):
        return
    text = str(message.get("text") or message.get("caption") or "")[:200]
    try:
        await telegram_sender.send_owner_alert(
            f"رسالة Telegram جديدة (chat {chat_id}): {text or '[non-text]'}"
        )
    except Exception:
        log.exception("telegram owner alert failed")


@router.post("/telegram")
async def telegram_webhook(request: Request):
    """Receive inbound Telegram updates.

    Verifies the secret header before touching any payload. A valid payload is
    processed transactionally inside one session and always answers quickly with
    a 200 so Telegram does not retry a well-formed delivery.
    """
    raw = await request.body()

    if webhook_disabled_reason():
        log.warning("Telegram webhook disabled: %s", webhook_disabled_reason())
        return JSONResponse({"status": "disabled"}, status_code=200)

    header = request.headers.get(SIGNATURE_HEADER)
    if not verify_secret(header):
        _record_reject("missing_header" if not header else "secret_mismatch", len(raw))
        return JSONResponse({"status": "invalid_secret"}, status_code=403)

    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return JSONResponse({"status": "bad_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"status": "bad_payload"}, status_code=400)

    session_factory = request.app.state.session_factory
    # The owner talking to the bot in private talks to «القرين الرقمي» (moved from the PC).
    try:
        from src.services import twin_desktop

        owner_result = await twin_desktop.handle_telegram_owner(
            session_factory, payload, getattr(request.app.state, "model_provider", None))
        if owner_result is not None:
            return JSONResponse({"status": "ok", "owner": True, "sent": owner_result.get("sent")})
    except Exception:
        log.exception("owner twin telegram handling failed")

    async with session_factory() as session:
        try:
            summary = await process_inbound_update(session, payload)
            await session.commit()
        except Exception:
            await session.rollback()
            log.exception("Telegram webhook processing failed")
            return JSONResponse({"status": "error"}, status_code=200)

    async with session_factory() as session:
        try:
            await _side_effects(session, payload, summary, request.app.state)
        except Exception:
            await session.rollback()
            log.exception("telegram side effects failed")

    return JSONResponse({"status": "ok", "summary": summary})


@router.get("/telegram/health")
async def telegram_webhook_health(request: Request):
    """Secret-free health/configuration probe used by the War Room."""
    result: dict = {
        "configured": webhook_disabled_reason() is None,
        "disabled_reason": webhook_disabled_reason(),
        "secret_source": secret_source(),
        "sender_enabled": telegram_sender.is_enabled(),
    }
    try:
        since = datetime.now(UTC) - timedelta(hours=24)
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            total = (
                await session.execute(sa_select(sa_func.count()).select_from(InboundMessage))
            ).scalar_one()
            recent = (
                await session.execute(
                    sa_select(sa_func.count())
                    .select_from(InboundMessage)
                    .where(InboundMessage.created_at >= since)
                )
            ).scalar_one()
            last = (
                await session.execute(
                    sa_select(InboundMessage)
                    .order_by(InboundMessage.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            telegram_stats = await inbound_summary(session)
        result["inbound"] = {
            "total": total,
            "recent_24h": recent,
            "last_received_at": last.created_at.isoformat() if last and last.created_at else None,
            "last_processing_status": last.processing_status if last else None,
        }
        result["telegram"] = telegram_stats
    except Exception:
        log.exception("Telegram webhook health stats unavailable")
        result["inbound"] = {"error": "unavailable"}
    result["webhook_rx"] = {
        "rejected_total": _rx["rejected_total"],
        "last_reject": _rx["last_reject"],
    }
    return result

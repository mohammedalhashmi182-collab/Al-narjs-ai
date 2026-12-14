"""Owner-only channel status. Configuration alone cannot confirm provider access."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import Decision, InboundMessage
from src.services import email_service, whatsapp_sender
from src.services.narjis_os import funnel, sequence


async def contact_status(session: AsyncSession, *, now: datetime | None = None) -> dict:
    """Read counts and timestamps only, keeping message content and contacts in the database."""
    now = now or datetime.now(UTC)
    state = func.coalesce(Decision.evidence["status"].as_string(), "active")
    holds = (
        select(func.count()).select_from(Decision)
        .where(
            Decision.actor == funnel.ACTOR,
            Decision.evidence["hold"].as_string() == "reply_check_unavailable",
            state.not_in(sequence.STOP_STATES),
        )
        .scalar_subquery()
    )
    received = func.coalesce(InboundMessage.occurred_at, InboundMessage.created_at)
    query = select(
        holds,
        func.count().filter(received >= now - timedelta(days=7)),
        func.max(received),
    ).where(
        InboundMessage.project_id.is_(None),
        InboundMessage.provider_message_id.like("wamid.%"),
        received <= now,
    )
    waiting, recent, last = (await session.execute(query)).one()
    if last is not None and last.tzinfo is None:  # SQLite returns UTC timestamps without a zone.
        last = last.replace(tzinfo=UTC)
    whatsapp = whatsapp_sender.send_status()
    return {
        "gmail_reply_configured": email_service._gmail_api_ready(),
        "gmail_holds": waiting,
        "email_send_configured": email_service.is_configured(),
        "whatsapp_send_configured": whatsapp["enabled"],
        "whatsapp_webhook_configured": whatsapp["webhook_configured"],
        "whatsapp_inbound_7d": recent,
        "whatsapp_last_inbound": last.astimezone(UTC).isoformat() if last else None,
    }

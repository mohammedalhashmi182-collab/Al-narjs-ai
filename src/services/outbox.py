"""Unified owner outbox: every message the team (agents, automations, follow-ups,
billing reminders) wants to send to a person waits here as a ``ReplyDraft`` with
status ``pending``. Nothing leaves until the owner approves it in the owner studio.

* ``queue_message``   - the one entry point for agents and automations. Never sends.
* ``channel_status``  - which channels can actually deliver, and exactly what is
                        missing for the rest (env var names only, never values).
* ``ensure_sendable`` - called on approve; a channel that is not connected keeps the
                        draft pending with a clear Arabic reason instead of failing
                        silently.
"""

from __future__ import annotations

import os
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import get_settings
from src.models.automation import ReplyDraft

# Channels a draft can be queued on (X has no direct messages here: posts only).
OUTBOX_CHANNELS = ("whatsapp", "email", "telegram", "messenger", "instagram")

CHANNEL_LABELS = {
    "whatsapp": "واتساب",
    "email": "البريد الإلكتروني",
    "telegram": "تيليجرام",
    "messenger": "ماسنجر فيسبوك",
    "instagram": "رسائل إنستقرام",
    "x": "إكس (تويتر)",
}

KIND_LABELS = {
    "reply": "رد على عميل",
    "outreach": "تواصل جديد",
    "followup": "متابعة",
    "payment_link": "رابط دفع",
    "billing": "تذكير فاتورة",
    "agent": "من الفريق",
    "human": "يدوي",
}


def _as_uuid(value: Any) -> UUID | None:
    if not value:
        return None
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except ValueError:
        return None


class ChannelNotConnected(ValueError):
    """Raised when the owner approves a draft on a channel without credentials."""


def _env(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def _status_whatsapp(s) -> dict:
    missing = [n for n, v in (("WHATSAPP_TOKEN", s.whatsapp_token),
                              ("WHATSAPP_PHONE_ID", s.whatsapp_phone_number_id)) if not v]
    return {
        "connected": not missing,
        "missing": missing,
        "manual_fallback": True,
        "note": ("يرسل من رقم واتساب الأعمال بعد اعتمادك. لو العميل ما راسلنا خلال آخر ٢٤ ساعة يحتاج قالب "
                 "معتمد من ميتا، وإلا يطلع لك رابط واتساب ترسله بنفسك."),
        "needs": ("مفتاح واتساب كلاود من ميتا (WHATSAPP_TOKEN) ومعرّف الرقم (WHATSAPP_PHONE_ID)."
                  if missing else ""),
    }


def _status_email(s) -> dict:
    has_user = bool(s.smtp_username)
    has_secret = bool(s.smtp_password or s.brevo_api_key)
    missing = ([] if has_user else ["SMTP_USERNAME"]) + ([] if has_secret else ["SMTP_PASSWORD أو BREVO_API_KEY"])
    return {
        "connected": not missing,
        "missing": missing,
        "manual_fallback": False,
        "note": "يرسل من بريد الشركة بعد اعتمادك.",
        "needs": ("بريد الإرسال (SMTP_USERNAME) مع كلمة مرور تطبيق جيميل (SMTP_PASSWORD) "
                  "أو مفتاح Brevo (BREVO_API_KEY)." if missing else ""),
    }


def _status_telegram(s) -> dict:
    missing = [] if s.telegram_token else ["TELEGRAM_TOKEN"]
    return {
        "connected": not missing,
        "missing": missing,
        "manual_fallback": False,
        "note": "يوصل فقط للي بدأوا محادثة مع بوت النرجس في تيليجرام.",
        "needs": "مفتاح بوت تيليجرام (TELEGRAM_TOKEN)." if missing else "",
    }


def _status_messenger(s) -> dict:
    missing = [n for n, v in (("META_PAGE_ACCESS_TOKEN", s.meta_page_access_token),
                              ("META_APP_SECRET", s.meta_app_secret),
                              ("MESSENGER_VERIFY_TOKEN", s.messenger_verify_token)) if not v]
    return {
        "connected": bool(s.meta_page_access_token),
        "missing": missing,
        "manual_fallback": False,
        "note": "يرد على اللي راسلوا صفحة فيسبوك خلال آخر ٢٤ ساعة.",
        "needs": ("مفتاح صفحة فيسبوك (META_PAGE_ACCESS_TOKEN) وسر التطبيق (META_APP_SECRET) "
                  "ورمز التحقق (MESSENGER_VERIFY_TOKEN)." if missing else ""),
    }


def _status_instagram(s) -> dict:
    connected = bool(s.meta_page_access_token) and _env("INSTAGRAM_MESSAGING_ENABLED")
    missing = ([] if s.meta_page_access_token else ["META_PAGE_ACCESS_TOKEN"]) + \
        ([] if _env("INSTAGRAM_MESSAGING_ENABLED") else ["INSTAGRAM_MESSAGING_ENABLED"])
    return {
        "connected": connected,
        "missing": missing,
        "manual_fallback": False,
        "note": "يرد على اللي راسلوا حساب إنستقرام خلال آخر ٢٤ ساعة.",
        "needs": ("ربط حساب إنستقرام بصفحة فيسبوك، ومفتاح الصفحة بصلاحية رسائل إنستقرام "
                  "(META_PAGE_ACCESS_TOKEN)، ثم INSTAGRAM_MESSAGING_ENABLED=1." if missing else ""),
    }


def _status_x(s) -> dict:
    keys = ("X_CONSUMER_KEY", "X_CONSUMER_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")
    missing = [k for k in keys if not _env(k)]
    return {
        "connected": False,
        "missing": missing,
        "manual_fallback": False,
        "posts_only": True,
        "note": "الرسائل الخاصة في إكس غير متاحة هنا. النشر العام فقط.",
        "needs": ("مفاتيح إكس الأربعة للنشر العام (X_CONSUMER_KEY و X_CONSUMER_SECRET و "
                  "X_ACCESS_TOKEN و X_ACCESS_TOKEN_SECRET)." if missing else "الرسائل الخاصة تحتاج باقة إكس مدفوعة."),
    }


_STATUS = {
    "whatsapp": _status_whatsapp, "email": _status_email, "telegram": _status_telegram,
    "messenger": _status_messenger, "instagram": _status_instagram, "x": _status_x,
}


def channel_status() -> list[dict]:
    """Secret-free status of every outbound channel, in display order."""
    s = get_settings()
    out = []
    for ch in (*OUTBOX_CHANNELS, "x"):
        st = _STATUS[ch](s)
        st["connected"] = is_connected(ch) if ch != "x" else False
        out.append({"channel": ch, "label": CHANNEL_LABELS[ch],
                    "state": "مربوط" if st["connected"] else "غير مربوط", **st})
    return out


def is_connected(channel: str) -> bool:
    """Ask the sender modules themselves, so status and delivery never disagree."""
    if channel == "email":
        from src.services import email_service

        return bool(email_service.is_configured())
    if channel == "telegram":
        from src.services import telegram_sender

        return bool(telegram_sender.is_enabled())
    if channel == "messenger":
        from src.services import messenger

        return bool(messenger.is_enabled())
    fn = _STATUS.get(channel)
    return bool(fn and fn(get_settings())["connected"])


def ensure_sendable(channel: str) -> None:
    """WhatsApp always has a manual send-link fallback; other channels need credentials."""
    if channel == "whatsapp":
        return
    if channel not in OUTBOX_CHANNELS:
        raise ChannelNotConnected(f"القناة {CHANNEL_LABELS.get(channel, channel)} لا تدعم الإرسال من اللوحة")
    if not is_connected(channel):
        st = _STATUS[channel](get_settings())
        raise ChannelNotConnected(f"{CHANNEL_LABELS[channel]} غير مربوط. المطلوب: {st['needs']}")


async def queue_message(
    session: AsyncSession,
    *,
    channel: str,
    recipient: Any,
    text: str,
    kind: str = "agent",
    source: str | None = None,
    lead_id: Any = None,
    subject: str | None = None,
    meta: dict | None = None,
) -> ReplyDraft:
    """Put one message in the owner's outbox as ``pending``. Never sends anything."""
    channel = (channel or "").strip().lower()
    if channel not in OUTBOX_CHANNELS:
        raise ValueError(f"unknown channel: {channel}")
    recipient = str(recipient or "").strip()
    text = (text or "").strip()
    if not recipient:
        raise ValueError("recipient required")
    if not text:
        raise ValueError("empty text")
    from src.services.suppression import is_suppressed

    if await is_suppressed(session, recipient):
        raise PermissionError("recipient suppressed")
    lead_id = _as_uuid(lead_id)
    if lead_id is not None:
        from src.models import AcquisitionLead

        lead = await session.get(AcquisitionLead, lead_id)
        if lead is None:
            lead_id = None
        elif getattr(lead, "opt_out", False) or (lead.lead_status or "") == "DO_NOT_CONTACT":
            raise PermissionError("lead opted out")
    info = {**(meta or {}), "source": (source or kind)[:60], "channel_connected": is_connected(channel)}
    if subject:
        info["subject"] = subject[:200]
    draft = ReplyDraft(channel=channel, recipient=recipient[:64], lead_id=lead_id, kind=kind[:20],
                       draft_text=text[:4000], status="pending", meta=info)
    session.add(draft)
    try:
        from src.services import draft_qa

        await draft_qa.score_and_tag(session, draft)
    except Exception:  # noqa: BLE001 - QA never blocks queueing
        pass
    await session.flush()
    return draft


# --------------------------------------------------------------------------- the team of seven

TEAM_ORDER = ("director", "sales", "projects", "execution", "support", "billing", "quality")
_LLM_KEYS = ("gemini_api_key", "openai_api_key", "groq_api_key", "openrouter_api_key",
             "anthropic_api_key", "moonshot_api_key", "xai_api_key")


def _model_ready() -> bool:
    s = get_settings()
    return any(getattr(s, k, None) for k in _LLM_KEYS)


def team_status() -> list[dict]:
    """The seven owner-dashboard members: all on, all in autonomous mode.

    A member has no send button of its own: automatic channels and the outreach cycle send
    after the quality check; anything queued by hand or held by a check stays in this outbox. ``ready`` reflects whether an AI model key is configured."""
    from src.services.team_specialists import DEPS, authoring

    roles = authoring()
    ready = _model_ready()
    out = []
    for key in TEAM_ORDER:
        r = roles.get(key) or {}
        out.append({
            "key": key, "code": DEPS.get(key), "name": r.get("ar") or key, "name_en": r.get("en") or key,
            "enabled": True, "mode": "autonomous", "mode_label": "شغّال · تنفيذ تلقائي بعد الفحص والجودة",
            "can_send_directly": False, "ready": ready,
            "state": "شغّال" if ready else "متوقف: لا يوجد مفتاح نموذج ذكاء",
        })
    return out

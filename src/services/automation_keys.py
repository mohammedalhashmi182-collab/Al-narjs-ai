"""Which channel keys exist. Yes/no only: values are never read into the result."""

from __future__ import annotations

import os

# group -> (Arabic label, [(ENV_NAME, required_for_group_ready)])
GROUPS: dict[str, tuple[str, list[tuple[str, bool]]]] = {
    "ai_models": ("نماذج الذكاء الاصطناعي", [
        ("GEMINI_API_KEY", True), ("MOONSHOT_API_KEY", False), ("XAI_API_KEY", False),
        ("OPENAI_API_KEY", False), ("GROQ_API_KEY", False), ("ANTHROPIC_API_KEY", False),
    ]),
    "email": ("البريد الإلكتروني", [
        ("SMTP_USERNAME", True), ("SMTP_PASSWORD", False), ("BREVO_API_KEY", False), ("SMTP_FROM", False),
    ]),
    "telegram": ("تيليجرام (تنبيهاتك والتقرير اليومي)", [
        ("TELEGRAM_TOKEN", True), ("TELEGRAM_OWNER_CHAT_ID", True), ("TELEGRAM_WEBHOOK_SECRET", False),
    ]),
    "whatsapp": ("واتساب", [("WHATSAPP_TOKEN", True), ("WHATSAPP_PHONE_ID", True)]),
    "meta": ("ماسنجر وإنستقرام", [
        ("META_PAGE_ACCESS_TOKEN", True), ("META_APP_SECRET", True), ("MESSENGER_VERIFY_TOKEN", True),
        ("INSTAGRAM_MESSAGING_ENABLED", False),
    ]),
    "x": ("إكس (نشر)", [
        ("X_CONSUMER_KEY", True), ("X_CONSUMER_SECRET", True), ("X_ACCESS_TOKEN", True), ("X_ACCESS_TOKEN_SECRET", True),
    ]),
    "linkedin": ("لينكدإن (نشر)", [("LINKEDIN_ACCESS_TOKEN", True), ("LINKEDIN_ORG_ID", True)]),
    "payments": ("الدفع", [
        ("MOYASAR_API_SECRET", False), ("MOYASAR_PUBLISHABLE_KEY", False), ("MOYASAR_WEBHOOK_SECRET", False),
        ("PAYPAL_CLIENT_ID", False), ("PAYPAL_CLIENT_SECRET", False),
    ]),
    "platform": ("المنصة", [("OWNER_PASSWORD", True), ("SECRET_KEY", True), ("CRON_SECRET", False)]),
}
# Groups where any one of the listed keys alone is enough to deliver.
ANY_OF: dict[str, tuple[str, ...]] = {
    "email": ("SMTP_PASSWORD", "BREVO_API_KEY"),
    "payments": ("MOYASAR_API_SECRET", "PAYPAL_CLIENT_SECRET"),
}


def _has(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def key_status() -> dict:
    """``{group: {label, ready, keys: {ENV_NAME: bool}}}``. Never returns a value."""
    out: dict[str, dict] = {}
    for gid, (label, items) in GROUPS.items():
        keys = {name: _has(name) for name, _ in items}
        required = [name for name, req in items if req]
        ready = all(keys[n] for n in required) if required else any(keys.values())
        if gid in ANY_OF:
            ready = (all(keys[n] for n in required) if required else True) and any(keys[n] for n in ANY_OF[gid])
        out[gid] = {"label": label, "ready": bool(ready), "keys": keys}
    return {
        "groups": out,
        "ready_count": sum(1 for g in out.values() if g["ready"]),
        "group_count": len(out),
        "note": "نعم/لا فقط. القيم ما تنعرض أبداً.",
    }

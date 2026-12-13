"""Reply classification. The stored evidence is the provider Message-ID, not the body."""

from __future__ import annotations

import re

from src.services.intent_classify import is_opt_out

_NOT_NOW = (
    "not now",
    "later",
    "not interested now",
    "ليس الآن",
    "ليس الان",
    "لاحقاً",
    "لاحقا",
    "بعدين",
    "في وقت لاحق",
)
_INTERESTED = (
    "interested",
    "send the proposal",
    "send proposal",
    "مهتم",
    "أرسل العرض",
    "ارسل العرض",
    "أبغى العرض",
    "ابغى العرض",
    "أبغى الباقة",
    "ابغى الباقة",
    "نرغب بالمتابعة",
)


def _norm(text: str) -> str:
    value = (text or "").strip().lower()
    value = value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    value = value.replace("ة", "ه").replace("ى", "ي")
    value = re.sub(r"[^\w\s]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def classify_reply(text: str) -> str:
    """Return interested, not_now, opt_out, or unknown. Opt-out wins."""
    folded = _norm(text)
    if not folded:
        return "unknown"
    if is_opt_out(text):
        return "opt_out"
    if any(_norm(phrase) in folded for phrase in _NOT_NOW):
        return "not_now"
    if any(_norm(phrase) in folded for phrase in _INTERESTED):
        return "interested"
    return "unknown"

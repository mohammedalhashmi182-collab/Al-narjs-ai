"""Reply classification. The stored evidence is the provider Message-ID, not the body."""

from __future__ import annotations

import re

_OPT_OUT = (
    "unsubscribe",
    "opt out",
    "opt-out",
    "stop emailing",
    "do not contact",
    "لا تراسل",
    "لا تراسلون",
    "اوقفوا",
    "أوقفوا",
    "الغاء الاشتراك",
    "إلغاء الاشتراك",
    "الغاء الرسائل",
    "إلغاء الرسائل",
    "لا أرغب",
    "لا ارغب",
    "لا تراسلني",
    "ايقاف الرسائل",
    "وقف الرسائل",
)
# Bare opt-out words (normalized forms): as a standalone token they always mean
# opt-out. "الغاء" only counts as the whole message ("إلغاء الطلب" is not one).
_OPT_OUT_TOKENS = {"ايقاف", "وقف", "stop", "unsubscribe"}
_OPT_OUT_EXACT = _OPT_OUT_TOKENS | {"الغاء"}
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
    if folded in _OPT_OUT_EXACT or any(tok in _OPT_OUT_TOKENS for tok in folded.split()):
        return "opt_out"
    if any(_norm(phrase) in folded for phrase in _OPT_OUT):
        return "opt_out"
    if any(_norm(phrase) in folded for phrase in _NOT_NOW):
        return "not_now"
    if any(_norm(phrase) in folded for phrase in _INTERESTED):
        return "interested"
    return "unknown"

"""Owner-approved 3-day trial offer (2026-12-13) and opt-out confirmation.

Deterministic, before any LLM: a «تجربة» / trial request issues one tracked
code per contact (stored on the lead, reused while unexpired, 3-day expiry);
an opt-out marks the lead DO_NOT_CONTACT and gets exactly one confirmation
with no sales reply. Brand is always «النرجس للذكاء الاصطناعي» / alnarjisai.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from src.services.intent_classify import is_opt_out, is_trial_request

TRIAL_DAYS = 3
APPROVED_OFFER = "trial_3day"  # flag critic/voice use to allow this wording only
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_PHONE_RE = re.compile(r"(?:\+?966|0)?5\d{8}")


def extract_phone(text: str) -> Optional[str]:
    """First Saudi mobile in free text, normalised to 9665XXXXXXXX."""
    digits = re.sub(r"[^\d+]", "", (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    m = _PHONE_RE.search(digits)
    if not m:
        return None
    raw = m.group(0).lstrip("+")
    if raw.startswith("0"):
        raw = "966" + raw[1:]
    elif not raw.startswith("966"):
        raw = "966" + raw
    return raw


def _trial_record(lead: Any) -> dict:
    raw = lead.raw_data if isinstance(getattr(lead, "raw_data", None), dict) else {}
    rec = raw.get("trial_offer")
    return dict(rec) if isinstance(rec, dict) else {}


def issue_trial_code(lead: Any, *, channel: str, contact: str,
                     name: Optional[str] = None, phone: Optional[str] = None,
                     now: Optional[datetime] = None) -> dict:
    """Issue (or reuse the unexpired) tracked code and record it on the lead."""
    now = now or datetime.now(UTC)
    rec = _trial_record(lead)
    expires = rec.get("expires_at") or ""
    try:
        alive = bool(rec.get("code")) and datetime.fromisoformat(expires) > now
    except ValueError:
        alive = False
    if not alive:
        rec = {
            "code": "NRJ-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6)),
            "offer": APPROVED_OFFER,
            "channel": channel,
            "contact": str(contact)[:64],
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=TRIAL_DAYS)).isoformat(),
            "redeemed_at": None,
        }
    if name and not getattr(lead, "contact_name", None):
        lead.contact_name = name[:512]
    if phone and not getattr(lead, "phone", None):
        lead.phone = phone[:32]
    raw = dict(lead.raw_data) if isinstance(getattr(lead, "raw_data", None), dict) else {}
    raw["trial_offer"] = rec
    lead.raw_data = raw
    if getattr(lead, "lead_status", None) in (None, "NEW", "READY", "CONTACTED", "REPLIED"):
        lead.lead_status = "DEMO"
    lead.intent = "DEMO"
    lead.buying_signal = True
    lead.last_reply_at = now
    return rec


def trial_reply(rec: dict, *, lang: str = "ar", ask_name: bool = False) -> str:
    expiry = str(rec.get("expires_at") or "")[:10]
    if lang == "en":
        text = (f"Welcome to alnarjisai. Your 3-day free trial code is {rec['code']}, "
                f"valid until {expiry}. Reply with this code here and our team will activate it for you.")
        return text + (" Please also send your name so we can register the trial to you." if ask_name else "")
    text = (f"أهلًا بك في النرجس للذكاء الاصطناعي. كود تجربتك المجانية لمدة 3 أيام هو {rec['code']}، "
            f"وصالح حتى {expiry}. أرسل الكود هنا ويفعّله لك فريقنا.")
    return text + (" وأرسل اسمك أيضًا عشان نسجّل التجربة باسمك." if ask_name else "")


def ask_contact_reply(*, lang: str = "ar") -> str:
    if lang == "en":
        return ("Welcome to alnarjisai. Send your name and WhatsApp number and we will issue "
                "your tracked 3-day free trial code right away.")
    return ("أهلًا بك في النرجس للذكاء الاصطناعي. أرسل اسمك ورقم واتسابك ونصدر لك فورًا "
            "كود تجربة مجانية لمدة 3 أيام خاصًا بك.")


def opt_out_reply(*, lang: str = "ar") -> str:
    if lang == "en":
        return "Done. You have been removed from alnarjisai messages and we will not contact you again."
    return "تم. أوقفنا رسائل النرجس للذكاء الاصطناعي إليك ولن نتواصل معك مجددًا."


def mark_opt_out(lead: Any, *, now: Optional[datetime] = None) -> None:
    lead.opt_out = True
    lead.buying_signal = False
    lead.lead_status = "DO_NOT_CONTACT"
    lead.intent = "OPT_OUT"
    lead.last_reply_at = now or datetime.now(UTC)


__all__ = ["TRIAL_DAYS", "APPROVED_OFFER", "extract_phone", "issue_trial_code",
           "trial_reply", "ask_contact_reply", "opt_out_reply", "mark_opt_out",
           "is_opt_out", "is_trial_request"]

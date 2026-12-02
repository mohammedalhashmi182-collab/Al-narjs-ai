"""Fingerprint contacts so the outbox can refuse them without storing the raw value."""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.orchestration import SuppressionEntry


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "966" + digits[1:]
    if len(digits) < 8:
        return None
    return digits


def normalize_email(raw: str) -> str | None:
    text = (raw or "").strip().lower()
    if "@" not in text or any(ch.isspace() for ch in text):
        return None
    local, _, domain = text.partition("@")
    if not local or "." not in domain:
        return None
    return text


def fingerprints_for(recipient: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    phone = normalize_phone(recipient)
    if phone:
        found.append(("phone", fingerprint(phone)))
    email = normalize_email(recipient)
    if email:
        found.append(("email", fingerprint(email)))
        found.append(("domain", fingerprint(email.split("@", 1)[1])))
    return found


async def is_suppressed(session: AsyncSession, recipient: str) -> bool:
    pairs = fingerprints_for(recipient)
    if not pairs:
        return False
    clauses = [
        and_(SuppressionEntry.kind == kind, SuppressionEntry.fingerprint == digest)
        for kind, digest in pairs
    ]
    row = await session.scalar(select(SuppressionEntry.id).where(or_(*clauses)).limit(1))
    return row is not None

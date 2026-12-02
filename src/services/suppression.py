"""Fingerprint contacts so the outbox can refuse them without storing the raw value."""

from __future__ import annotations

import csv
import hashlib
import io
import re

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.orchestration import SuppressionEntry


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# A full Saudi national number: mobile 5XXXXXXXX or landline 1XXXXXXXX.
_KSA_NATIONAL = re.compile(r"^[15]\d{8}$")


def normalize_phone(raw: str) -> str | None:
    """Digits only, Saudi numbers as 966XXXXXXXXX (the stored form; do not change it)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "966" + digits[1:]
    elif _KSA_NATIONAL.match(digits):
        # Excel drops the leading zero: 551234567 is 0551234567.
        digits = "966" + digits
    elif digits.startswith("9660") and len(digits) == 13:
        # "+966 0551234567": the trunk zero typed after the country code.
        digits = "966" + digits[4:]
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


def normalize_domain(raw: str) -> str | None:
    """Bare host: ``https://www.Example.com/x``, ``@example.com`` and
    ``info@example.com`` all become ``example.com`` (the stored form)."""
    text = (raw or "").strip().lower()
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].strip(".")
    if text.startswith("www."):
        text = text[4:]
    if not text or "." not in text or any(ch.isspace() for ch in text):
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
        domain = normalize_domain(email)
        if domain:
            found.append(("domain", fingerprint(domain)))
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


def parse_suppression_csv(text: str) -> list[tuple[str, str]]:
    """Return (kind, fingerprint) rows. Rejects a file that is not kind,value."""
    reader = csv.reader(io.StringIO(text or ""))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ValueError("empty") from exc
    if [cell.strip().lower() for cell in header] != ["kind", "value"]:
        raise ValueError("header")
    rows: list[tuple[str, str]] = []
    for cells in reader:
        if not cells or all(not cell.strip() for cell in cells):
            continue
        if len(cells) != 2:
            raise ValueError("columns")
        kind, raw = cells[0].strip().lower(), cells[1].strip()
        if kind == "phone":
            value = normalize_phone(raw)
        elif kind == "email":
            value = normalize_email(raw)
        elif kind == "domain":
            value = normalize_domain(raw)
        else:
            raise ValueError("kind")
        if not value:
            raise ValueError("value")
        rows.append((kind, fingerprint(value)))
    if not rows:
        raise ValueError("empty")
    return rows


async def store_fingerprints(session: AsyncSession, rows: list[tuple[str, str]]) -> tuple[int, int]:
    inserted = skipped = 0
    for kind, digest in rows:
        existing = await session.scalar(
            select(SuppressionEntry.id).where(
                SuppressionEntry.kind == kind,
                SuppressionEntry.fingerprint == digest,
            )
        )
        if existing is not None:
            skipped += 1
            continue
        session.add(SuppressionEntry(kind=kind, fingerprint=digest))
        inserted += 1
    await session.flush()
    return inserted, skipped

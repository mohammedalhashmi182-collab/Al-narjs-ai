"""Fingerprint contacts so the outbox can refuse them without storing the raw value."""

from __future__ import annotations

import csv
import hashlib
import io
import re

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.crm import AcquisitionLead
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


async def contact_block_reason(
    session: AsyncSession, lead: AcquisitionLead | None, recipient: str | None
) -> str | None:
    """Check the whole lead and the specific address or number being used."""
    if lead is not None and (lead.opt_out or lead.lead_status == "DO_NOT_CONTACT"):
        return "Lead has opted out"
    if recipient and await is_suppressed(session, recipient):
        return "Recipient suppressed"
    return None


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
            value = raw.strip().lower().lstrip("@")
            if "." not in value or " " in value:
                value = None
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

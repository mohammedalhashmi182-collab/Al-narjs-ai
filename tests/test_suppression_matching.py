"""A suppression row must block the contact whatever form the owner's file used.

Two gaps this guards: Excel drops the leading zero (551234567), and domains
are often written with www. or a full URL. Both were accepted on upload but
never matched the recipient, so a suppressed contact could still be queued.
"""
from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.services.suppression import (
    fingerprint,
    fingerprints_for,
    is_suppressed,
    normalize_domain,
    normalize_phone,
    parse_suppression_csv,
    store_fingerprints,
)

RECIPIENT_PHONE = "+966551234567"
RECIPIENT_EMAIL = "ahmed@example.com"


def _csv_fingerprint(kind: str, value: str) -> str:
    rows = parse_suppression_csv(f"kind,value\n{kind},{value}\n")
    assert len(rows) == 1 and rows[0][0] == kind
    return rows[0][1]


@pytest.mark.parametrize("variant", [
    "0551234567",
    "+966551234567",
    "00966551234567",
    "966 55 123 4567",
    "551234567",        # Excel dropped the leading zero
    "+966 0551234567",  # trunk zero after the country code
])
def test_every_phone_form_blocks_the_same_recipient(variant):
    recipient = dict(fingerprints_for(RECIPIENT_PHONE))["phone"]
    assert _csv_fingerprint("phone", variant) == recipient


@pytest.mark.parametrize("variant", [
    "example.com",
    "Example.COM",
    "www.example.com",
    "https://www.example.com/contact",
    "http://example.com:8080",
    "@example.com",
    "info@example.com",
])
def test_every_domain_form_blocks_an_email_at_that_domain(variant):
    recipient = dict(fingerprints_for(RECIPIENT_EMAIL))["domain"]
    assert _csv_fingerprint("domain", variant) == recipient


def test_stored_forms_are_unchanged_so_earlier_uploads_still_match():
    # Rows uploaded before this fix used these exact strings.
    assert normalize_phone("0551234567") == "966551234567"
    assert _csv_fingerprint("phone", "0551234567") == fingerprint("966551234567")
    assert _csv_fingerprint("domain", "example.com") == fingerprint("example.com")
    assert dict(fingerprints_for(RECIPIENT_EMAIL))["email"] == fingerprint(RECIPIENT_EMAIL)


@pytest.mark.parametrize("value,expected", [
    ("114567890", "966114567890"),        # Riyadh landline without the zero
    ("+971501234567", "971501234567"),    # foreign numbers keep their code
    ("751234567", "751234567"),           # not a Saudi national prefix: untouched
    ("1234", None),
    ("", None),
])
def test_phone_normalization_edges(value, expected):
    assert normalize_phone(value) == expected


@pytest.mark.parametrize("value", ["localhost", "", "   ", "exa mple.com", "https://"])
def test_unusable_domains_are_rejected(value):
    assert normalize_domain(value) is None


def test_an_unusable_domain_row_rejects_the_whole_file():
    with pytest.raises(ValueError):
        parse_suppression_csv("kind,value\ndomain,localhost\n")


@pytest.fixture
async def session():
    from src import models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


async def test_uploaded_short_number_and_www_domain_block_real_recipients(session):
    rows = parse_suppression_csv("kind,value\nphone,551234567\ndomain,www.blocked.sa\n")
    assert await store_fingerprints(session, rows) == (2, 0)
    await session.commit()

    assert await is_suppressed(session, "+966551234567") is True
    assert await is_suppressed(session, "0551234567") is True
    assert await is_suppressed(session, "sales@blocked.sa") is True
    assert await is_suppressed(session, "+966559999999") is False
    assert await is_suppressed(session, "sales@open.sa") is False

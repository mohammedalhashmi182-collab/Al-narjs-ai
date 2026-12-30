"""Desktop «القرين الرقمي» data, moved into the cloud owner system.

One row per record of the desktop SQLite file (digital_twin.db) plus the
desktop memory files. Kept apart from acquisition_leads on purpose: the
desktop leads are history the owner can browse, and importing them must never
put them into the automatic outreach passes.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.db.session import Base


class TwinDesktopRecord(Base):
    __tablename__ = "twin_desktop_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(300))
    email: Mapped[str | None] = mapped_column(String(255))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("kind", "source_id", name="uq_twin_desktop_kind_source"),
        Index("ix_twin_desktop_kind_status", "kind", "status"),
    )


class TwinDesktopDoc(Base):
    __tablename__ = "twin_desktop_docs"

    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

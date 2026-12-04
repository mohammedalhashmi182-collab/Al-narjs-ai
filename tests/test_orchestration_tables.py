"""Additive orchestration tables: create only, store no raw contact on the suppression list."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models.orchestration import MarketOpportunity, PipelineEvent, SuppressionEntry

ROOT = Path(__file__).resolve().parents[1]


def test_migration_only_creates_the_three_new_tables():
    text = (ROOT / "alembic/versions/0021_orchestration_tables.py").read_text(encoding="utf-8")
    assert "op.alter_column" not in text
    assert "op.drop_column" not in text
    assert "op.add_column" not in text
    for name in ("market_opportunities", "pipeline_events", "suppression_entries"):
        assert f'"{name}"' in text


async def _session():
    from src import models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


@pytest.mark.asyncio
async def test_rows_insert_and_duplicates_are_rejected():
    engine, maker = await _session()
    try:
        async with maker() as session:
            opp = MarketOpportunity(dedupe_key="src:1", source="manual", title="فرصة")
            session.add(opp)
            await session.flush()
            session.add(PipelineEvent(opportunity_id=opp.id, from_state=None, to_state="new"))
            session.add(SuppressionEntry(kind="email", fingerprint="a" * 64))
            await session.commit()
        async with maker() as session:
            session.add(MarketOpportunity(dedupe_key="src:1", source="manual", title="مكرر"))
            with pytest.raises(IntegrityError):
                await session.commit()
        async with maker() as session:
            session.add(SuppressionEntry(kind="email", fingerprint="a" * 64))
            with pytest.raises(IntegrityError):
                await session.commit()
    finally:
        await engine.dispose()

"""Every legal opportunity move is stored; illegal moves change nothing."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models.orchestration import PipelineEvent
from src.services.opportunity_pipeline import IllegalTransition, open_opportunity, transition


async def _maker():
    from src import models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


@pytest.mark.asyncio
async def test_legal_path_writes_one_event_per_move():
    engine, maker = await _maker()
    try:
        async with maker() as session:
            opp = await open_opportunity(session, dedupe_key="k", source="manual", title="فرصة")
            await transition(session, opp, "qualified")
            await transition(session, opp, "contacted")
            await session.commit()
            events = (await session.scalars(select(PipelineEvent))).all()
            assert {(e.from_state, e.to_state) for e in events} == {
                (None, "new"), ("new", "qualified"), ("qualified", "contacted"),
            }
            assert events[1].from_state == "new"
            assert opp.state == "contacted"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_illegal_move_is_rejected_and_not_recorded():
    engine, maker = await _maker()
    try:
        async with maker() as session:
            opp = await open_opportunity(session, dedupe_key="k", source="manual", title="فرصة")
            with pytest.raises(IllegalTransition):
                await transition(session, opp, "won")
            await session.commit()
            events = (await session.scalars(select(PipelineEvent))).all()
            assert [e.to_state for e in events] == ["new"]
            assert opp.state == "new"
    finally:
        await engine.dispose()

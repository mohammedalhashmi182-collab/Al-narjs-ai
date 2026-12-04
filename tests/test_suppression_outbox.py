"""A suppressed contact never becomes a pending draft."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models.automation import ReplyDraft
from src.models.orchestration import SuppressionEntry
from src.services.outbox import queue_message
from src.services.suppression import fingerprint, normalize_email


async def _maker():
    from src import models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


@pytest.mark.asyncio
async def test_suppressed_recipient_never_enters_the_queue():
    engine, maker = await _maker()
    address = "blocked@example.com"
    try:
        async with maker() as session:
            session.add(SuppressionEntry(
                kind="email",
                fingerprint=fingerprint(normalize_email(address) or ""),
            ))
            await session.commit()
            with pytest.raises(PermissionError):
                await queue_message(
                    session, channel="email", recipient=address, text="عرض للمتابعة"
                )
            await session.commit()
            count = await session.scalar(select(func.count()).select_from(ReplyDraft))
            assert count == 0
    finally:
        await engine.dispose()

"""GB-104: plain automatic outreach stays disabled; owner opportunity listing is cached."""
from __future__ import annotations

import pytest


def test_plain_autosend_disabled_in_production(monkeypatch):
    from src.services import crm_autopilot
    from src.services.narjis_os import outreach

    monkeypatch.delenv("NARJIS_PLAIN_AUTOSEND_TEST_ALLOW", raising=False)
    monkeypatch.setenv("NARJIS_AUTOSEND", "1")
    assert outreach.PLAIN_AUTOSEND_DISABLED is True
    assert outreach.enabled() is False
    assert crm_autopilot.enabled() is False


@pytest.mark.asyncio
async def test_opportunity_listing_cached(monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from src.db.session import Base
    from src.services.narjis_os import opportunity_filter as of

    monkeypatch.setenv("NARJIS_OPP_CACHE_SECONDS", "600")
    of.clear_cache()
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    calls = {"n": 0}
    real = of._client_opportunities

    async def counting(session, **kw):
        calls["n"] += 1
        return await real(session, **kw)

    monkeypatch.setattr(of, "_client_opportunities", counting)
    async with maker() as s:
        a = await of.client_opportunities(s)
        b = await of.client_opportunities(s)
    assert calls["n"] == 1
    assert a == b
    b["items"].append("x")
    async with maker() as s:
        c = await of.client_opportunities(s)
    assert "x" not in c["items"]
    of.clear_cache()
    await engine.dispose()

"""The suppression CSV is owner-only and never echoes the uploaded values."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base

CSV = "kind,value\nemail,hidden@example.com\n"


@pytest.fixture
async def client():
    from src import models  # noqa: F401
    from src.main import app

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await engine.dispose()


async def test_upload_without_a_session_is_rejected(client):
    r = await client.post(
        "/api/owner/pipeline/suppression",
        files={"file": ("list.csv", CSV, "text/csv")},
    )
    assert r.status_code == 401


async def test_owner_upload_stores_a_count_and_hides_the_value(client):
    token = make_session_token()
    r = await client.post(
        "/api/owner/pipeline/suppression",
        files={"file": ("list.csv", CSV, "text/csv")},
        cookies={"narjis_owner": token},
    )
    assert r.status_code == 200
    assert r.json() == {"inserted": 1, "skipped": 0}
    assert "hidden@example.com" not in r.text


async def test_bad_csv_is_rejected(client):
    token = make_session_token()
    r = await client.post(
        "/api/owner/pipeline/suppression",
        files={"file": ("list.csv", "name,phone\n", "text/csv")},
        cookies={"narjis_owner": token},
    )
    assert r.status_code == 400

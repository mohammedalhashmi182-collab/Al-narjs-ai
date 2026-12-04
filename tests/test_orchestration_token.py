"""The tool token can read and insert. It cannot approve, send, or upload the ban list."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.config.settings import settings
from src.db.session import Base

TOKEN = "tool-token-for-tests-only"


@pytest.fixture
async def client(monkeypatch):
    from src import models  # noqa: F401
    from src.main import app

    monkeypatch.setattr(settings, "orchestration_api_token", TOKEN)
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await engine.dispose()


def _auth():
    return {"Authorization": f"Bearer {TOKEN}"}


async def test_token_can_insert_and_read_but_not_approve_or_upload(client):
    created = await client.post(
        "/api/owner/pipeline/opportunities",
        json={"dedupe_key": "src:1", "source": "manual", "title": "فرصة"},
        headers=_auth(),
    )
    assert created.status_code == 201
    assert created.json()["state"] == "new"
    assert TOKEN not in created.text

    listed = await client.get("/api/owner/pipeline/opportunities", headers=_auth())
    assert listed.status_code == 200
    assert listed.json()["opportunities"][0]["title"] == "فرصة"

    daily = await client.get("/api/owner/pipeline/daily", headers=_auth())
    assert daily.status_code == 200

    upload = await client.post(
        "/api/owner/pipeline/suppression",
        files={"file": ("list.csv", "kind,value\nemail,a@b.co\n", "text/csv")},
        headers=_auth(),
    )
    assert upload.status_code == 401

    approve = await client.post(
        f"/api/owner/automation/drafts/{uuid4()}/approve",
        json={},
        headers=_auth(),
    )
    assert approve.status_code == 401


async def test_missing_token_cannot_insert(client):
    r = await client.post(
        "/api/owner/pipeline/opportunities",
        json={"dedupe_key": "src:2", "source": "manual", "title": "أخرى"},
    )
    assert r.status_code == 401

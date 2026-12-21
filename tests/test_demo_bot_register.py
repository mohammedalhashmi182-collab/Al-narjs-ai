"""POST /api/demo/bot — Al-Qareen registers a customer demo with CRON_SECRET."""
from __future__ import annotations

import json
import logging

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.session import Base
from src.models import ClientProject
from src.models.agent_tools import KnowledgeDoc

SECRET = "s3cret-for-tests"
TOKEN = "query-token-should-not-leak"
PAGE = (
    "مقهى الورد في الرياض يقدّم القهوة المختصة والحلويات يومياً من السابعة صباحاً "
    "حتى الحادية عشرة مساءً. التوصيل متاح داخل الرياض. UNIQUE-PAGE-SENTENCE-9f3a"
)
PAGE_EN = (
    "Rose Cafe in Riyadh serves specialty coffee and desserts every day "
    "from 7 am to 11 pm. Delivery is available inside Riyadh."
)


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def app(maker):
    from src.main import app as fastapi_app

    had = hasattr(fastapi_app.state, "session_factory")
    previous = getattr(fastapi_app.state, "session_factory", None)
    fastapi_app.state.session_factory = maker
    yield fastapi_app
    if had:
        fastapi_app.state.session_factory = previous
    else:
        del fastapi_app.state.session_factory


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", SECRET)
    return SECRET


@pytest.fixture(autouse=True)
def _reset_demo_limits():
    from src.services.narjis_os import demo_register

    demo_register.reset_limits()
    yield
    demo_register.reset_limits()


def _body(**overrides):
    data = {
        "company_name": "مقهى الورد",
        "source_url": "https://rose.example.sa/menu",
        "page_text": PAGE,
    }
    data.update(overrides)
    return data


def _auth(secret: str = SECRET) -> dict[str, str]:
    return {"x-cron-secret": secret}


async def _post(app, payload=None, *, headers=None, content=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        if content is not None:
            return await client.post("/api/demo/bot", content=content, headers=headers or {})
        return await client.post("/api/demo/bot", json=payload, headers=headers or {})


async def _count(maker) -> int:
    async with maker() as session:
        return (await session.execute(select(func.count()).select_from(ClientProject))).scalar() or 0


async def _notes(maker) -> list[dict]:
    async with maker() as session:
        rows = (await session.execute(select(ClientProject.subscription_note))).scalars().all()
    return [json.loads(note) for note in rows]


async def test_closed_when_cron_secret_is_unset(app, maker, monkeypatch):
    monkeypatch.delenv("CRON_SECRET", raising=False)
    response = await _post(app, _body(), headers=_auth("anything"))
    assert response.status_code == 503
    assert response.json()["detail"] == "cron_disabled"
    assert await _count(maker) == 0


async def test_rejects_missing_or_wrong_secret(app, maker, secret):
    missing = await _post(app, _body())
    wrong = await _post(app, _body(), headers=_auth("nope"))
    bearer = await _post(app, _body(), headers={"authorization": "Bearer nope"})
    assert missing.status_code == wrong.status_code == bearer.status_code == 401
    assert await _count(maker) == 0


async def test_register_returns_live_demo_and_repeats_the_slug(app, maker, secret):
    created = await _post(app, _body(), headers={"X-Cron-Secret": SECRET})
    assert created.status_code == 200
    body = created.json()
    assert set(body) == {"slug", "url"}
    assert body["url"] == f"https://alnarjisai.com/demo/bot/{body['slug']}"
    assert "onrender.com" not in body["url"]
    repeated = await _post(app, _body(), headers={"authorization": f"Bearer {SECRET}"})
    assert repeated.status_code == 200
    assert repeated.json() == body
    assert await _count(maker) == 1
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        page = await client.get(f"/demo/bot/{body['slug']}")
    assert page.status_code == 200
    assert "مقهى الورد" in page.text
    assert "noindex" in page.headers["x-robots-tag"]


async def test_url_and_company_variants_share_one_slug(app, maker, secret):
    first = await _post(
        app,
        _body(company_name="Rose Cafe", source_url="https://www.Rose.example.sa/menu/?utm=1", page_text=PAGE_EN),
        headers=_auth(),
    )
    assert first.status_code == 200
    second = await _post(
        app,
        _body(
            company_name="  rose   cafe ",
            source_url=f"http://rose.example.sa/menu?token={TOKEN}",
            page_text=PAGE_EN,
        ),
        headers=_auth(),
    )
    assert second.status_code == 200
    assert second.json()["slug"] == first.json()["slug"]
    assert TOKEN not in second.text
    assert await _count(maker) == 1
    note = (await _notes(maker))[0]
    assert note["source_url"] == "https://rose.example.sa/menu"
    assert note["company"] == "Rose Cafe"
    assert TOKEN not in json.dumps(note)


async def test_other_company_or_host_gets_its_own_demo(app, maker, secret):
    rose = await _post(app, _body(company_name="Rose Cafe", page_text=PAGE_EN), headers=_auth())
    other_host = await _post(
        app,
        _body(company_name="Rose Cafe", source_url="https://other.example.sa", page_text=PAGE_EN),
        headers=_auth(),
    )
    other_name = await _post(
        app,
        _body(company_name="Other Cafe", page_text=PAGE_EN),
        headers=_auth(),
    )
    slugs = {rose.json()["slug"], other_host.json()["slug"], other_name.json()["slug"]}
    assert rose.status_code == other_host.status_code == other_name.status_code == 200
    assert len(slugs) == 3
    assert await _count(maker) == 3


async def test_rejects_bad_input_without_creating_a_demo(app, maker, secret):
    cases = [
        _body(page_text="short"),
        _body(page_text="x" * 12001),
        _body(company_name="ا"),
        _body(source_url="http://127.0.0.1/admin"),
        _body(source_url="http://169.254.169.254/latest"),
        _body(source_url="http://localhost/menu"),
        _body(source_url="https://user:pass@rose.example.sa/menu"),
        _body(source_url="javascript:alert(1)"),
        _body(source_url="file:///etc/passwd"),
        _body(brand_color="orange"),
        _body(logo_url="http://10.0.0.8/logo.png"),
        _body(logo_url="javascript:alert(1)"),
        {"source_url": "https://rose.example.sa", "page_text": PAGE},
    ]
    for case in cases:
        response = await _post(app, case, headers=_auth())
        assert response.status_code == 422, case
        assert len(response.text) < 400
        assert SECRET not in response.text
        assert "UNIQUE-PAGE-SENTENCE-9f3a" not in response.text
    huge = b'{"company_name":"Ab","source_url":"https://a.example","page_text":"' + (b"a" * 70_000) + b'"}'
    oversized = await _post(
        app,
        content=huge,
        headers={**_auth(), "content-type": "application/json"},
    )
    empty = await _post(app, content=b"", headers={**_auth(), "content-type": "application/json"})
    assert oversized.status_code == 413
    assert empty.status_code == 422
    assert await _count(maker) == 0


async def test_rate_limit_allows_the_same_demo_and_stops_a_flood(app, secret, monkeypatch):
    from src.services.narjis_os import demo_register

    monkeypatch.setattr(demo_register.ip_limiter, "max_requests", 2)
    assert (await _post(app, _body(), headers=_auth())).status_code == 200
    assert (await _post(app, _body(), headers=_auth())).status_code == 200
    blocked = await _post(app, _body(), headers=_auth())
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"]

    demo_register.reset_limits()
    monkeypatch.setattr(demo_register.ip_limiter, "max_requests", 120)
    monkeypatch.setattr(demo_register.build_limiter, "max_requests", 1)
    first = await _post(
        app,
        _body(company_name="Alpha Cafe", source_url="https://alpha.example.sa", page_text=PAGE_EN),
        headers=_auth(),
    )
    again = await _post(
        app,
        _body(company_name="Alpha Cafe", source_url="https://alpha.example.sa", page_text=PAGE_EN),
        headers=_auth(),
    )
    second = await _post(
        app,
        _body(company_name="Beta Cafe", source_url="https://beta.example.sa", page_text=PAGE_EN),
        headers=_auth(),
    )
    assert first.status_code == 200
    assert again.status_code == 200
    assert again.json()["slug"] == first.json()["slug"]
    assert second.status_code == 429


async def test_storage_cap_returns_429(app, maker, secret, monkeypatch):
    from src.services.narjis_os import bot_factory

    monkeypatch.setattr(bot_factory, "MAX_DEMOS", 0)
    response = await _post(app, _body(), headers=_auth())
    assert response.status_code == 429
    assert response.json()["detail"] == "demo_limit"
    assert await _count(maker) == 0


async def test_optional_brand_is_rendered_without_private_url_parameters(app, maker, secret):
    response = await _post(
        app,
        _body(
            language="en",
            brand_color="#1A2B3C",
            logo_url=f"https://cdn.example.sa/mark.png?token={TOKEN}",
            page_text=PAGE_EN,
            company_name="Rose Cafe",
        ),
        headers=_auth(),
    )
    assert response.status_code == 200
    note = (await _notes(maker))[0]
    assert note["lang"] == "en"
    assert note["brand_color"] == "#1A2B3C"
    assert note["logo_url"] == "https://cdn.example.sa/mark.png"
    assert TOKEN not in json.dumps(note)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        page = await client.get(f"/demo/bot/{response.json()['slug']}")
    assert page.status_code == 200
    assert 'lang="en"' in page.text
    assert "--accent:#1A2B3C" in page.text
    assert 'src="https://cdn.example.sa/mark.png"' in page.text
    assert TOKEN not in page.text


async def test_secret_page_and_token_are_not_logged(app, maker, secret, caplog):
    caplog.set_level(logging.DEBUG)
    response = await _post(
        app,
        _body(source_url=f"https://rose.example.sa/menu?token={TOKEN}"),
        headers=_auth(),
    )
    assert response.status_code == 200
    # SQL drivers may echo bound parameters at DEBUG. The app log must not.
    app_log = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("src."))
    assert SECRET not in app_log
    assert TOKEN not in app_log
    assert "UNIQUE-PAGE-SENTENCE-9f3a" not in app_log
    async with maker() as session:
        docs = (await session.execute(select(KnowledgeDoc.content))).scalars().all()
        notes = (await session.execute(select(ClientProject.subscription_note))).scalars().all()
    assert docs and all(TOKEN not in doc for doc in docs)
    assert all(TOKEN not in (note or "") for note in notes)
    assert any("UNIQUE-PAGE-SENTENCE-9f3a" in doc for doc in docs)

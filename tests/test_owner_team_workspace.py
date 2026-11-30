from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.services.owner_team_workspace import evaluate, last_closed_week, workspace


@pytest.fixture
async def browser(monkeypatch):
    from src.main import app
    db = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with db.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(app.state, "session_factory", async_sessionmaker(db, expire_on_commit=False), raising=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client
    await db.dispose()


API = "/api/owner/team-workspace"


def test_library_and_projection():
    board = workspace("en")
    assert len(board["roles"]) == 8 and len(board["metrics"]) == 24
    assert [s["owner"] for s in board["snapshots"]] == ["IC2","IC2","IC4","IC4","IC4","PM-IC4","PM-IC4"]
    for case in board["cases"]:
        assert evaluate(case["id"], "original")["verdict"] == "FAIL"
        assert evaluate(case["id"], "revised")["verdict"] == "PASS"


async def test_private_surfaces_and_both_locales(browser):
    assert (await browser.get(API)).status_code == 401
    assert "twPrompt" not in (await browser.get("/en/owner/command")).text
    browser.cookies.set("narjis_owner", make_session_token())
    for lang, direction in [("ar","rtl"),("en","ltr")]:
        resp = await browser.get(f"/{lang}/owner/command")
        assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
        assert f'dir="{direction}"' in resp.text and 'id="twPrompt"' in resp.text


async def test_rehearsal_decision_retries_and_guards(browser):
    browser.cookies.set("narjis_owner", make_session_token())
    body = {"request_id":str(uuid4()),"case_code":"C02","variant":"original"}
    first = (await browser.post(API+"/rehearsals", json=body)).json()
    again = (await browser.post(API+"/rehearsals", json=body)).json()
    assert again == first and first["report"]["release_allowed"] is False
    assert (await browser.post(API+"/rehearsals", json={**body,"variant":"revised"})).status_code == 409
    assert (await browser.get(API)).json()["held"][0]["id"] == first["id"]
    path = API+"/rehearsals/"+first["id"]+"/decision"
    decision = {"digest":first["report"]["digest"],"action":"refer_qa"}
    assert (await browser.post(path,json={**decision,"digest":"bad"})).status_code == 409
    assert (await browser.post(path,json=decision)).json()["decision"] == "refer_qa"
    assert (await browser.post(path,json=decision)).status_code == 200
    assert (await browser.post(path,json={**decision,"action":"keep_held"})).status_code == 409
    assert (await browser.get(API)).json()["held"] == []


async def test_weekly_input_and_missing_sources(browser):
    browser.cookies.set("narjis_owner", make_session_token())
    assert (await browser.get(API)).json()["actuals"] == {}
    counts = {"OPS_HOLD":{"n":0,"d":1,"environment":"production"}}
    body = {"week":last_closed_week().isoformat(),"revision":2,"actuals":counts}
    assert (await browser.post(API+"/weekly",json=body,headers={"sec-fetch-site":"cross-site"})).status_code == 403
    assert (await browser.post(API+"/weekly",json=body)).status_code == 200
    assert (await browser.post(API+"/weekly",json={**body,"revision":1,"actuals":{}})).status_code == 200
    assert (await browser.get(API)).json()["actuals"] == counts
    assert (await browser.post(API+"/weekly",json={**body,"actuals":{}})).status_code == 409
    assert (await browser.post(API+"/weekly",json={**body,"actuals":{"OPS_HOLD":{"n":1,"d":0,"environment":"sandbox"}}})).status_code == 422


from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.core.owner_auth import make_session_token
from src.db.session import Base
from src.models import AuditLog
from src.services.lean_pod import EVENT, RESULT, TASK
from src.services.my_team_offers import goal_snapshot, latest_goal, plan_day
from src.services.my_team_runner import ROLES, enqueue, environment, run_one
from src.services.pipeline_report import RIYADH as ZONE

API = "/api/owner/team-workspace"


@pytest.fixture
async def site(monkeypatch, tmp_path):
    from src.main import app
    db = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/team.sqlite")
    async with db.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(db, expire_on_commit=False)
    monkeypatch.setattr(app.state, "session_factory", maker, raising=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        yield maker, client
    await db.dispose()


async def drain(maker):
    for _ in range(40):
        if not await run_one(maker):
            return
    pytest.fail("handoff loop")


async def test_linked_order_survives_replay_and_preserves_opportunity_state(site):
    from src.models.orchestration import MarketOpportunity, PipelineEvent
    from src.services.opportunity_pipeline import open_opportunity, transition

    maker, client = site
    client.cookies.set("narjis_owner", make_session_token())
    async with maker() as session, session.begin():
        deal = await open_opportunity(session, dedupe_key="test:fleet", source="fixture", title="Fleet intake")
        await transition(session, deal, "qualified")
        new = await open_opportunity(session, dedupe_key="test:new", source="fixture", title="New inquiry")
    choices = (await client.get("/api/owner/pipeline/opportunities?for_team_order=true")).json()["opportunities"]
    assert [row["id"] for row in choices] == [str(deal.id)]
    order = {"request_id":str(uuid4()), "client":"Wash Out", "brief":"أسطول تجريبي", "output":"demo",
             "opportunity_id":str(deal.id)}
    assert (await client.post(API+"/orders", json={**order, "opportunity_id":str(new.id)})).status_code == 409
    assert (await client.post(API+"/orders", json={**order, "opportunity_id":str(uuid4())})).status_code == 404
    accepted = (await client.post(API+"/orders", json=order)).json()
    receipt_url = API+"/orders/"+accepted["case_id"]
    first = (await client.get(receipt_url)).json()
    assert [(step["role"], step["status"]) for step in first["steps"]] == [("M4", "queued")]
    await drain(maker)
    old = (await client.get(receipt_url)).json()
    assert [s["role"] for s in old["steps"]] == ["M4","DEPLOY-IC4","IC6"]
    assert all(s["evidence"] for s in old["steps"])
    assert [s["role"] for s in old["steps"] if s["preview_id"]] == ["IC6"]
    from base64 import b64decode
    from pathlib import Path
    from re import search

    preview = (await client.get(API+"/offers/"+old["steps"][-1]["preview_id"])).text
    embedded = search(r'src="data:image/svg\+xml;base64,([^"]+)"', preview)
    assert embedded and b64decode(embedded.group(1)) == (
        Path(__file__).resolve().parents[1] / "src/web/static/logo.svg"
    ).read_bytes()
    assert old["opportunity"]["state"] == "qualified"
    assert [item["id"] for item in (await client.get(API+"/desk")).json()["recent_orders"]] == [accepted["case_id"]]
    async with maker() as session, session.begin():
        row = await session.get(MarketOpportunity, deal.id)
        events = (await session.scalars(select(PipelineEvent.to_state).where(PipelineEvent.opportunity_id == deal.id))).all()
        assert sorted(events) == ["new","qualified"]
        await transition(session, row, "lost")
    assert (await client.post(API+"/orders", json=order)).json() == accepted
    assert (await client.post(API+"/orders", json={**order, "request_id":str(uuid4())})).status_code == 409
    assert (await client.post(API+"/orders", json={**order, "brief":"طلب مختلف"})).status_code == 409
    assert (await client.get(receipt_url)).json()["opportunity"]["state"] == "lost"
    client.cookies.clear()
    assert (await client.get(receipt_url)).status_code == 401


async def test_owner_preview_cannot_start_with_production_settings(monkeypatch):
    from src.config.settings import settings
    from src.main import app, lifespan

    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "owner_team_preview", True)
    with pytest.raises(RuntimeError, match="OWNER_TEAM_PREVIEW"):
        async with lifespan(app):
            pytest.fail("Production entered isolated preview mode")


async def test_background_order_outbox_and_sender(site):
    maker, client = site
    order = {"request_id":str(uuid4()),"output":"agent","client":"أكتال","brief":"تأهيل طلب معاينة عقارية"}
    assert (await client.post(API+"/orders",json=order)).status_code == 401
    client.cookies.set("narjis_owner", make_session_token())
    first = await client.post(API+"/orders",json=order)
    assert (await client.post(API+"/orders",json=order)).json() == first.json()
    assert first.status_code == 200
    assert (await client.post(API+"/orders",json={**order,"brief":"changed request"})).status_code == 409
    await drain(maker)
    tasks = (await client.get(API+"/tasks")).json()["tasks"]
    assert {t["role"] for t in tasks} == {"M4","DEPLOY-IC4","IC6"} <= ROLES
    assert {t["case_id"] for t in tasks} == {first.json()["case_id"]}
    assert all(t["result"]["automatic"] for t in tasks)
    item, = (await client.get(API+"/desk")).json()["outbox"]
    path = API+"/offers/"+item["id"]
    assert "تأهيل طلب معاينة عقارية" in (await client.get(path)).text
    assert (await client.get(path+"?download=true")).headers["content-disposition"].startswith("attachment")
    for _ in range(2):
        assert (await client.post(API+"/outbox/"+item["id"]+"/sent",json={})).status_code == 200
    assert not (await client.get(API+"/desk")).json()["outbox"]
    client.cookies.clear()
    assert (await client.get(path)).status_code == 401


async def test_growth_daily_dedup_and_verified_counts(site):
    maker, client = site
    client.cookies.set("narjis_owner", make_session_token())
    now = datetime.now(timezone.utc)
    data = {"request_id":str(uuid4()),"audience":"متاجر سلة","target":2,"metric":"paid",
            "deadline":(now.astimezone(ZONE).date()+timedelta(days=3)).isoformat()}
    assert (await client.post(API+"/goal",json=data)).status_code == 200
    async with maker() as session, session.begin():
        await plan_day(session, now); await plan_day(session, now+timedelta(days=1))
    await drain(maker)
    desk = (await client.get(API+"/desk")).json()
    assert len(desk["outbox"]) == 2 and desk["goal"]["actual"] == 0
    async with maker() as session, session.begin():
        row = await latest_goal(session)
        observed = datetime.fromisoformat(row.changes["started_at"])+timedelta(seconds=1)
        for case, env in [("a",environment()), ("a",environment()),("b",environment()),("c","production")]:
            session.add(AuditLog(action=EVENT, changes={"event":"payment.verified", "role":"BILL-IC3",
                        "environment":env,"case_id":case,"evidence_ref":"test:verified","occurred_at":observed.isoformat()}))
        await session.flush()
        snap=await goal_snapshot(session,row,observed+timedelta(seconds=1))
        assert snap["actual"]==2 and snap["state"]=="achieved"
        await plan_day(session,now+timedelta(days=2))
        tasks = (await session.scalars(select(AuditLog).where(AuditLog.action==TASK))).all()
        assert len(tasks)==5


async def test_sales_flow_payment_gate_support_escalation(site):
    maker, client = site
    async with maker() as session, session.begin():
        await enqueue(session,role="M4",brief="عرض لمتجر مستلزمات",origin="owner",reference="01")
        await enqueue(session,role="SUCCESS-IC3",brief="أنا غير راض عن المتابعة",origin="support",reference="02")
        await enqueue(session,role="DEPLOY-IC4",brief="طلب تنفيذ دون مرجع سداد",origin="owner",reference="03")
    await drain(maker)
    client.cookies.set("narjis_owner", make_session_token())
    tasks=(await client.get(API+"/tasks")).json()["tasks"]
    by_role={t["role"]:t["result"] for t in tasks}
    assert by_role["BILL-IC3"]["status"]=="waiting"
    assert by_role["DEPLOY-IC4"]["status"]=="blocked"
    assert by_role["SUCCESS-IC3"]["artifact"]["reason"]=="dissatisfaction"
    assert len((await client.get(API+"/desk")).json()["exceptions"])==2
    assert {"M4","IC2","IC4","IC6","PM-IC4","BILL-IC3"} <= set(by_role)


async def test_marketing_pause_and_resume_after_deadline(site):
    maker, client = site
    client.cookies.set("narjis_owner",make_session_token())
    now=datetime.now(timezone.utc)
    target={"request_id":str(uuid4()),"audience":"متاجر سلة","target":1,"metric":"qualified",
            "deadline":now.astimezone(ZONE).date().isoformat()}
    goal_id=(await client.post(API+"/goal",json=target)).json()["id"]
    control={"goal_id":goal_id,"active":False,"version":1}
    assert (await client.post(API+"/goal/control",json=control)).status_code==200
    async with maker() as session, session.begin():
        await plan_day(session,now+timedelta(days=1))
        assert len((await session.scalars(select(AuditLog).where(AuditLog.action==TASK))).all())==1
    assert (await client.post(API+"/goal/control",json={**control,"active":True})).status_code==409
    assert (await client.post(API+"/goal/control",json={**control,"active":True,"version":2})).status_code==200
    async with maker() as session, session.begin():
        await plan_day(session,now+timedelta(days=1))
        assert len((await session.scalars(select(AuditLog).where(AuditLog.action==TASK))).all())==2


async def test_tenant_support_uses_only_current_project_evidence(site):
    from src.models import ClientProject
    from src.models.agent_tools import KnowledgeDoc
    from src.services.my_team_roles import handle
    maker, _ = site
    async with maker() as session, session.begin():
        a=ClientProject(client_name="A",phone="fixture-a",package="bidaya")
        b=ClientProject(client_name="B",phone="fixture-b",package="bidaya")
        session.add_all([a,b]);await session.flush()
        question="ساعات عمل المكتب"
        session.add_all([KnowledgeDoc(project_id=a.id,title=question,content="ساعات عمل المكتب من الثامنة صباحا"),
                         KnowledgeDoc(project_id=b.id,title=question,content="ساعات عمل المكتب بعد منتصف الليل")])
        await session.flush()
        status, _, result, _ = await handle(session,{"role":"SUCCESS-IC3","brief":question,"project_ref":str(a.id)})
        assert status=="completed" and "الثامنة" in result["draft"] and "منتصف الليل" not in result["draft"]
        assert result["owner_ready"] and result["source_ref"]


async def test_sqlite_preserves_uuid_that_looks_like_scientific_notation(site):
    from uuid import UUID
    maker, _ = site
    identity=UUID("12345678-1234-4234-8234-12345678e999")
    async with maker() as session:
        session.add(AuditLog(id=identity, action="fixture"))
        await session.commit()
        session.expunge_all()
        assert (await session.get(AuditLog,identity)).id == identity


async def test_goal_reads_company_ledger_without_counting_replies_or_drafts(site):
    from src.models import AcquisitionLead, Decision, LeadEvent, Payment
    from src.services.my_team_offers import company_outcomes

    maker, _ = site
    now = datetime.now(timezone.utc)
    async with maker() as session, session.begin():
        lead = AcquisitionLead(company_name="Internal fixture")
        session.add(lead)
        await session.flush()
        payment = Payment(amount=50000, currency="SAR", lead_id=lead.id, status="paid")
        session.add(payment)
        await session.flush()
        session.add(Decision(decision="fixture", reason=f"payment_ref:{payment.id}",
                             evidence={"payment_id": str(payment.id)}, actual="paid", status="resolved"))
        for note in ("stage=intake", "stage=ready", "stage=ready"):
            session.add(LeadEvent(lead_id=lead.id, event_type="engagement", channel="website", note=note))
        await session.flush()
        start, end = now - timedelta(minutes=1), now + timedelta(minutes=1)
        assert await company_outcomes(session, "qualified", start, end) == {str(lead.id)}
        assert await company_outcomes(session, "paid", start, end) == {str(lead.id)}
        payment.is_renewal = True
        await session.flush()
        assert not await company_outcomes(session, "paid", start, end)


async def test_readiness_review_is_private_versioned_and_environment_scoped(site, monkeypatch):
    maker, client = site
    path = API + "/readiness"
    review = {"state": "blocked", "evidence": "QA-123", "version": 1}
    assert (await client.get(path)).status_code == 401
    assert (await client.post(path + "/support", json=review)).status_code == 401
    client.cookies.set("narjis_owner", make_session_token())
    assert (await client.get(path)).json()["reviews"] == {}
    assert (await client.post(path + "/unknown", json=review)).status_code == 404
    assert (await client.post(path + "/support", json={**review, "evidence": ""})).status_code == 422
    for _ in range(2):
        assert (await client.post(path + "/support", json=review)).status_code == 200
    assert (await client.post(path + "/support", json={**review, "state": "passed"})).status_code == 409
    assert (await client.post(path + "/support", json={**review, "version": 3})).status_code == 409
    evidence = (await client.get(path)).json()["reviews"]["support"]
    assert evidence["state"] == "blocked" and evidence["evidence"] == "QA-123" and evidence["recorded_at"]
    assert (await client.post(path + "/support", json={**review, "version": 2, "state": "retest"})).status_code == 200
    assert (await client.get(path)).json()["reviews"]["support"]["state"] == "retest"
    from src.services import my_team_runner
    monkeypatch.setattr(my_team_runner, "environment", lambda: "production")
    assert (await client.get(path)).json() == {"environment": "production", "reviews": {}}
    async with maker() as session:
        from src.services.owner_readiness import ACTION
        rows = (await session.scalars(select(AuditLog).where(AuditLog.action == ACTION))).all()
        assert len(rows) == 2
        assert not await session.scalar(select(AuditLog).where(AuditLog.action == TASK))


async def test_owner_studio_and_team_route_share_the_command_centre(site):
    _, client = site
    client.cookies.set("narjis_owner", make_session_token())
    for route in ("/", "/agents"):
        response = await client.get(route)
        assert response.status_code == 200
        assert response.text.count('id="my-team-desk"') == 1
        assert response.text.count('data-operator="') == 11
        assert response.text.count('data-check="') == 8
        assert 'id="mtReview"' in response.text
        assert 'id="mtOrder"' in response.text

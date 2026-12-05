"""Private rehearsals and founder decisions, recorded in the existing audit ledger."""
from datetime import date
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.core.owner_auth import require_owner
from src.models import AuditLog
from src.models.orchestration import MarketOpportunity
from src.services.lean_pod import TASK, RESULT, EVENT
from src.services.opportunity_pipeline import TEAM_ORDER_STATES

router = APIRouter(prefix="/api/owner/team-workspace", dependencies=[Depends(require_owner)])
def private(data):
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def same_origin(request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site write")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")


def event_key(kind, value):
    return uuid5(NAMESPACE_URL, f"alnarjis/owner/team-workspace/{kind}/{value}")


async def append_once(session, key, action, resource, payload):
    row = await session.get(AuditLog, key)
    if row is None:
        row = AuditLog(id=key, action=action, resource_type="owner_team_workspace",
                       resource_id=resource, changes=payload)
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except IntegrityError:
            await session.rollback()
            row = await session.get(AuditLog, key)
            if row is None:
                raise
    if row.action != action or row.resource_id != resource or row.changes != payload:
        raise HTTPException(409, "Conflicting decision or request ID")
    return row


@router.get("/tasks")
async def list_tasks(request: Request, role: str | None = None):
    query = select(AuditLog).where(AuditLog.action == TASK)
    if role is not None:
        query = query.where(AuditLog.changes["role"].as_string() == role)
    async with request.app.state.session_factory() as session:
        tasks = (await session.scalars(query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(100))).all()
        results = (await session.scalars(select(AuditLog).where(AuditLog.action == RESULT,
            AuditLog.resource_id.in_([t.id for t in tasks])))).all() if tasks else []
        by_task = {}
        for row in results:
            if row.changes["status"] == "completed" or row.resource_id not in by_task:
                by_task[row.resource_id] = row.changes
        return private({"tasks": [{"id": str(t.id), **t.changes, "result": by_task.get(t.id)} for t in tasks]})


@router.get("/telemetry")
async def operator_telemetry(request: Request, environment: Literal["production", "sandbox"]):
    from src.services.lean_pod_telemetry import weekly_report
    async with request.app.state.session_factory() as session:
        rows = await session.scalars(select(AuditLog.changes).where(
            AuditLog.action == EVENT,
            AuditLog.changes["environment"].as_string() == environment,
        ))
        return private(weekly_report(rows, environment=environment))


class TeamOrder(BaseModel):
    request_id: UUID
    output: Literal["work", "demo", "agent"]
    client: str = Field(default="", max_length=100)
    brief: str = Field(min_length=3, max_length=1200)
    opportunity_id: UUID | None = None


@router.post("/orders")
async def submit_order(request: Request, body: TeamOrder):
    from src.core.pii_mask import mask
    same_origin(request)
    brief = mask(body.brief.strip())[0]
    client = mask(body.client.strip())[0]
    if len(brief) < 3 or (body.output != "work" and not client):
        raise HTTPException(422, "Brief and display name required for a preview")
    from src.services.my_team_offers import infer_preview
    output = infer_preview(brief) if body.output == "work" else body.output
    identity = event_key("order", body.request_id)
    data = {"role":"M4", "mode":"automatic", "origin":"owner", "case_id":str(identity),
            "brief":brief, "source":{"output":output, "client":client or ("العميل" if output != "work" else "")}}
    async with request.app.state.session_factory() as session:
        if body.opportunity_id is not None:
            data["source"]["opportunity_id"] = str(body.opportunity_id)
            # A replay keeps its original receipt even if sales closed the opportunity later.
            if await session.get(AuditLog, identity) is None:
                opportunity = await session.get(MarketOpportunity, body.opportunity_id, with_for_update=True)
                if opportunity is None:
                    raise HTTPException(404, "Opportunity not found")
                if opportunity.state not in TEAM_ORDER_STATES:
                    raise HTTPException(409, "Choose an open, qualified opportunity")
        await append_once(session, identity, TASK, identity, data)
    return private({"case_id":str(identity)})


@router.get("/orders/{case_id}")
async def order_receipt(request: Request, case_id: UUID):
    from src.services.my_team_offers import SENT

    async with request.app.state.session_factory() as session:
        root = await session.get(AuditLog, case_id)
        if not root or root.action != TASK or root.changes.get("origin") != "owner":
            raise HTTPException(404, "Owner order not found")
        tasks = (await session.scalars(select(AuditLog).where(
            AuditLog.action == TASK, AuditLog.changes["case_id"].as_string() == str(case_id),
            AuditLog.changes["mode"].as_string() == "automatic",
        ))).all()
        tasks = sorted(tasks, key=lambda task: len(task.changes.get("trail", [])))
        results = (await session.scalars(select(AuditLog).where(
            AuditLog.action == RESULT, AuditLog.resource_id.in_([task.id for task in tasks]),
            AuditLog.changes["automatic"].as_boolean().is_(True),
        ))).all()
        outcomes = {result.resource_id: result for result in results}
        sent = set(await session.scalars(select(AuditLog.resource_id).where(
            AuditLog.action == SENT, AuditLog.resource_id.in_([result.id for result in results]),
        )))
        steps = []
        for task in tasks:
            result = outcomes.get(task.id)
            outcome = result.changes if result else {}
            artifact = outcome.get("artifact", {})
            steps.append({
                "role": task.changes["role"], "status": outcome.get("status", "queued"),
                "note": outcome.get("lesson"), "evidence": outcome.get("evidence_ref"),
                "preview_id": str(result.id) if artifact.get("owner_ready") and artifact.get("kind") == "presales" else None,
                "owner_reported_sent": bool(result and result.id in sent),
            })
        source = root.changes["source"]
        opportunity = None
        if source.get("opportunity_id"):
            row = await session.get(MarketOpportunity, UUID(source["opportunity_id"]))
            if row:
                opportunity = {"title": row.title, "id": str(row.id), "state": row.state}
        return private({"case_id": str(case_id), "brief": root.changes["brief"],
                        "opportunity": opportunity, "steps": steps})


class TeamGoal(BaseModel):
    request_id: UUID
    audience: str = Field(min_length=2, max_length=160)
    metric: Literal["paid", "qualified"]
    target: int = Field(gt=0, le=100000)
    deadline: date


@router.post("/goal")
async def set_goal(request: Request, body: TeamGoal):
    from datetime import datetime, timezone
    from src.core.pii_mask import mask
    from src.services.my_team_offers import GOAL, plan_day
    from src.services.pipeline_report import RIYADH as ZONE
    same_origin(request)
    now = datetime.now(timezone.utc)
    if body.deadline < now.astimezone(ZONE).date() or not body.audience.strip():
        raise HTTPException(422, "Future deadline and audience required")
    identity = event_key("marketing_goal", body.request_id)
    async with request.app.state.session_factory() as session:
        old = await session.get(AuditLog, identity)
        started = old.changes["started_at"] if old else now.isoformat()
        data = {"started_at":started, "metric":body.metric, "target":body.target,
                "deadline":body.deadline.isoformat(), "audience":mask(body.audience.strip())[0]}
        await append_once(session, identity, GOAL, identity, data)
        await plan_day(session, now)
        await session.commit()
    return private({"id":str(identity)})


class MarketingControl(BaseModel):
    goal_id: UUID
    version: int = Field(ge=1)
    active: bool


@router.post("/goal/control")
async def control_marketing(request: Request, body: MarketingControl):
    from datetime import datetime, timezone
    from src.services.my_team_offers import MODE, goal_snapshot, latest_goal
    same_origin(request)
    async with request.app.state.session_factory() as session:
        goal = await latest_goal(session)
        if not goal or goal.id != body.goal_id:
            raise HTTPException(409,"Target changed")
        current = await goal_snapshot(session,goal,datetime.now(timezone.utc))
        if body.version == current["control_version"] and body.active == current["marketing_active"]:
            return private({"active":body.active})
        if body.version != current["control_version"] + 1:
            raise HTTPException(409,"Control changed")
        await append_once(session,event_key("marketing_control",f"{goal.id}/{body.version}"),
                          MODE,goal.id,{"active":body.active,"version":body.version})
    return private({"active":body.active})


@router.get("/desk")
async def team_desk(request: Request):
    from datetime import datetime, timezone
    from src.services.my_team_offers import SENT, goal_snapshot, latest_goal
    async with request.app.state.session_factory() as session:
        goal = await latest_goal(session)
        sends = select(AuditLog.resource_id).where(AuditLog.action == SENT)
        reviewed = AuditLog.changes["artifact"]["owner_ready"].as_boolean()
        pending = (await session.scalars(select(AuditLog).where(AuditLog.action == RESULT,
            reviewed.is_(True), AuditLog.id.not_in(sends)).order_by(AuditLog.created_at.desc(), AuditLog.id).limit(100))).all()
        exceptions = (await session.scalars(select(AuditLog).where(AuditLog.action == RESULT,
            AuditLog.changes["automatic"].as_boolean().is_(True), AuditLog.changes["status"].as_string() == "blocked")
            .order_by(AuditLog.created_at.desc(), AuditLog.id).limit(25))).all()
        from src.models import AcquisitionLead
        from src.services.funnel_callback import outreach_blocked
        outbox = []
        for item in pending:
            artifact = dict(item.changes["artifact"])
            permitted = []
            for candidate in artifact.get("prospects", []):
                lead = await session.get(AcquisitionLead,UUID(candidate["lead_ref"]))
                if lead and not lead.opt_out and lead.lead_status != "DO_NOT_CONTACT" and not await outreach_blocked(session,lead,purpose="marketing"):
                    permitted.append(candidate)
            if artifact.get("prospects"):
                artifact["prospects"] = permitted
                if not permitted:
                    artifact["channel"] = "منشور عضوي"
            outbox.append({"id":str(item.id),"artifact":artifact})
        from src.services.my_team_runner import environment
        recent = (await session.scalars(select(AuditLog).where(
            AuditLog.action == TASK, AuditLog.changes["origin"].as_string() == "owner",
            AuditLog.changes["mode"].as_string() == "automatic",
        ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(25))).all()
        return private({"environment":environment(), "goal":await goal_snapshot(session,goal,datetime.now(timezone.utc)) if goal else None,
            "recent_orders":[{"id": str(row.id), "brief": row.changes["brief"]} for row in recent],
            "outbox":outbox,
            "exceptions":[{"task_id":str(row.resource_id),"reason":row.changes["lesson"]} for row in exceptions]})


async def owner_output(session, identity):
    row = await session.get(AuditLog, identity)
    if not row or row.action != RESULT or not row.changes.get("artifact", {}).get("owner_ready"):
        raise HTTPException(404, "Unknown reviewed output")
    return row.changes["artifact"]


@router.get("/offers/{output_id}")
async def preview_offer(request: Request, output_id: UUID, download: bool = False):
    from fastapi.responses import HTMLResponse
    from src.main import templates
    from src.services.owner_team_center import preview_logo_url
    async with request.app.state.session_factory() as session:
        offer = await owner_output(session, output_id)
    if offer.get("kind") != "presales":
        raise HTTPException(404, "Unknown offer")
    headers = {"Cache-Control":"private, no-store", "X-Robots-Tag":"noindex, nofollow",
               "Referrer-Policy":"no-referrer", "Content-Security-Policy":
               "default-src 'none'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="alnarjis-{offer["output"]}.html"'
    template = "team_offer.html"
    name = offer["client"].lower()
    topic = offer["title"] + offer["brief"]
    if offer["output"] == "demo" and ("wash out" in name or "washout" in name) and "أسطول" in topic:
        template = "my_team_previews/washout-fleet-demo.html"
    elif any(label in name for label in ("أكتال", "اكتال", "aktal")) and "عقار" in topic:
        template = "my_team_previews/aktal-property-demo.html"
    return HTMLResponse(templates.get_template(template).render(offer=offer, logo_url=preview_logo_url()), headers=headers)


@router.post("/outbox/{output_id}/sent")
async def mark_owner_sent(request: Request, output_id: UUID):
    from src.services.my_team_offers import SENT
    same_origin(request)
    async with request.app.state.session_factory() as session:
        await owner_output(session, output_id)
        await append_once(session, event_key("owner_sent", output_id), SENT, output_id, {"sender":"owner"})
    return private({"owner_reported_sent":True})


class ReadinessReview(BaseModel):
    version: int = Field(ge=1, le=1000000)
    state: Literal["passed", "blocked", "retest"]
    evidence: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


@router.get("/readiness")
async def readiness(request: Request):
    from src.services.my_team_runner import environment
    from src.services.owner_readiness import latest_reviews

    env = environment()
    async with request.app.state.session_factory() as session:
        return private({"environment": env, "reviews": await latest_reviews(session, env)})


@router.post("/readiness/{gate}")
async def review_readiness(gate: str, body: ReadinessReview, request: Request):
    from src.services.my_team_runner import environment
    from src.services.owner_readiness import ACTION, GATES, gate_id, latest_reviews

    same_origin(request)
    if gate not in GATES:
        raise HTTPException(404, "Unknown readiness check")
    env = environment()
    resource = gate_id(env, gate)
    revision = event_key("readiness", f"{resource}/{body.version}")
    data = {**body.model_dump(), "gate": gate, "environment": env}
    async with request.app.state.session_factory() as session:
        latest = (await latest_reviews(session, env, gate)).get(gate)
        current = latest["version"] if latest else 0
        if body.version not in (current, current + 1):
            raise HTTPException(409, "Readiness review changed")
        await append_once(session, revision, ACTION, resource, data)
    return private({"version": body.version})

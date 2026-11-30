"""Private rehearsals and founder decisions, recorded in the existing audit ledger."""
from datetime import date
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.core.owner_auth import require_owner
from src.models import AuditLog
from src.services.owner_team_workspace import evaluate, last_closed_week, read

router = APIRouter(prefix="/api/owner/team-workspace", dependencies=[Depends(require_owner)])
RUN = "team_workspace.rehearsal"
DECISION = "team_workspace.sandbox_decision"
METRICS = "team_workspace.weekly_snapshot"


def private(data):
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def same_origin(request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site write")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")


def event_key(kind, value):
    return uuid5(NAMESPACE_URL, f"alnarjis/owner/team-workspace/{kind}/{value}")


def receipt(row, decision=None):
    return {"id": str(row.id), "report": row.changes,
            "decision": decision.changes["action"] if decision else None,
            "created_at": row.created_at.isoformat()}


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


class NewRehearsal(BaseModel):
    request_id: UUID
    case_code: str = Field(max_length=4)
    variant: Literal["original", "revised"]


class Decision(BaseModel):
    action: Literal["keep_held", "refer_qa"]
    digest: str = Field(max_length=64)


class Measure(BaseModel):
    n: StrictInt = Field(ge=0)
    d: StrictInt = Field(ge=0)
    environment: Literal["sandbox", "production"]


class Snapshot(BaseModel):
    week: date
    revision: int = Field(ge=1)
    actuals: dict[str, Measure] = Field(max_length=24)


@router.get("")
async def snapshot(request: Request):
    week = last_closed_week()
    resource = event_key("week", week.isoformat())
    async with request.app.state.session_factory() as session:
        recent = (await session.scalars(select(AuditLog).where(AuditLog.action == RUN)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(20))).all()
        # Outstanding decisions remain visible even after the recent-history window.
        linked = select(AuditLog.resource_id).where(AuditLog.action == DECISION, AuditLog.resource_id.is_not(None))
        held = (await session.scalars(select(AuditLog).where(
            AuditLog.action == RUN, AuditLog.changes["verdict"].as_string() == "FAIL",
            AuditLog.id.not_in(linked)).order_by(AuditLog.created_at, AuditLog.id).limit(100))).all()
        ids = [r.id for r in recent]
        reviews = (await session.scalars(select(AuditLog).where(AuditLog.action == DECISION,
            AuditLog.resource_id.in_(ids)))).all() if ids else []
        decisions = {d.resource_id: d for d in reviews}
        metric = await session.scalar(select(AuditLog).where(AuditLog.action == METRICS,
            AuditLog.resource_id == resource).order_by(AuditLog.changes["revision"].as_integer().desc()).limit(1))
        return private({"week": week.isoformat(), "actuals": metric.changes["actuals"] if metric else {},
                        "revision": metric.changes["revision"] if metric else None,
                        "history": [receipt(r, decisions.get(r.id)) for r in recent],
                        "held": [receipt(r) for r in held]})


@router.post("/weekly")
async def publish_week(request: Request, body: Snapshot):
    same_origin(request)
    if body.week != last_closed_week():
        raise HTTPException(422, "Expected last complete Riyadh week")
    registry = {m["metric_id"]: m["environment"] for m in read("metrics.json")}
    if any(registry.get(k) != v.environment or v.n > v.d for k, v in body.actuals.items()):
        raise HTTPException(422, "Invalid count, metric or environment")
    week = body.week.isoformat()
    payload = body.model_dump(mode="json")
    async with request.app.state.session_factory() as session:
        await append_once(session, event_key("weekly", f"{week}/{body.revision}"), METRICS,
                          event_key("week", week), payload)
    return private({"week": week, "revision": body.revision})


@router.post("/rehearsals")
async def rehearse(request: Request, body: NewRehearsal):
    same_origin(request)
    try:
        report = evaluate(body.case_code, body.variant)
    except ValueError:
        raise HTTPException(422, "Unknown case")
    key = event_key("rehearsal", body.request_id)
    async with request.app.state.session_factory() as session:
        row = await append_once(session, key, RUN, key, report)
        decision = await session.get(AuditLog, event_key("decision", key))
        return private(receipt(row, decision))


@router.post("/rehearsals/{run_id}/decision")
async def decide(run_id: UUID, body: Decision, request: Request):
    same_origin(request)
    async with request.app.state.session_factory() as session:
        row = await session.get(AuditLog, run_id)
        if row is None or row.action != RUN:
            raise HTTPException(404, "Unknown rehearsal")
        if row.changes["digest"] != body.digest or row.changes["verdict"] != "FAIL":
            raise HTTPException(409, "Decision does not match a held report")
        key = event_key("decision", run_id)
        decision = await append_once(session, key, DECISION, run_id, body.model_dump())
        return private(receipt(row, decision))


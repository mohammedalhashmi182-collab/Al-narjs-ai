"""Money-only owner gate (the owner's rule: «ما يرجعولي غير بأمور الفلوس»).

The team works on its own for research, analysis, demos, drafts and reviews.
It stops for the owner ONLY when an action touches money:

* ``invoice``            - issuing an invoice or a payment link
* ``discount``           - any price below the published catalog price
* ``custom_price``       - a price that is not a published catalog plan
* ``paid_tool``          - subscribing to / paying for any tool or service
* ``financial_contract`` - signing or accepting a contract with money terms

A request is a ``Task`` row (``source="narjis_os"``, status
``awaiting_owner``). The company task runner only picks ``queued`` tasks, so
nothing here is ever executed automatically. Approving records the owner's
decision; it does not charge, invoice or send anything by itself.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional
from uuid import UUID, uuid4

from sqlalchemy import select

from src.services.narjis_os import audit

MONEY_KINDS: dict[str, str] = {
    "invoice": "إصدار فاتورة أو رابط دفع",
    "discount": "خصم على السعر المعلن",
    "custom_price": "سعر خارج الباقات المعلنة",
    "paid_tool": "اشتراك أو دفع لأداة",
    "financial_contract": "عقد فيه التزام مالي",
}
SOURCE = "narjis_os"
KEY_PREFIX = "narjis-os:money:"
PENDING = "awaiting_owner"
APPROVED = "owner_approved"
REJECTED = "owner_rejected"


class GateError(ValueError):
    pass


def needs_owner(kind: str) -> bool:
    return kind in MONEY_KINDS


def review_offer(offer: dict) -> list[dict]:
    """Money questions raised by one proposal offer (empty = no owner needed)."""
    asks: list[dict] = []
    discount = float(offer.get("discount_percent") or 0)
    if discount > 0:
        asks.append({"kind": "discount", "detail": f"خصم {discount:g}% على الباقة {offer.get('plan_name', '')}"})
    if offer.get("custom_price"):
        asks.append({"kind": "custom_price", "detail": "السعر المطلوب غير موجود في الباقات المعلنة"})
    if offer.get("invoice_requested"):
        asks.append({"kind": "invoice", "detail": "طلب إصدار فاتورة للعميل"})
    return asks


async def request(session, *, kind: str, title: str, detail: str = "", amount_halalas: Optional[int] = None,
                  run_id: Optional[str] = None, client: str = "", role: str = "ceo") -> dict:
    from src.models.company import Task

    if not needs_owner(kind):
        raise GateError("not a money decision")
    task = Task(
        key=f"{KEY_PREFIX}{uuid4().hex}", title=title[:500], description=detail[:2000] or None, source=SOURCE,
        status=PENDING, priority=90, created_at=datetime.now(UTC), owner_agent="narjis-os-ceo", department="finance",
        evidence={**audit.scrub({"kind": kind, "kind_ar": MONEY_KINDS[kind], "amount_halalas": amount_halalas,
                                 "client": client}), "run_id": run_id},
    )
    session.add(task)
    await session.flush()
    await audit.log(session, role, f"طلب اعتماد مالي من المالك: {MONEY_KINDS[kind]}",
                    reason=detail or title, evidence={"task": task.key, "kind": kind}, status="escalated",
                    run_id=run_id)
    return _view(task)


def _view(task) -> dict:
    ev = task.evidence or {}
    return {"id": str(task.id), "title": task.title, "detail": task.description, "status": task.status,
            "kind": ev.get("kind"), "kind_ar": ev.get("kind_ar"), "amount_halalas": ev.get("amount_halalas"),
            "client": ev.get("client"), "run_id": ev.get("run_id"),
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "decided_note": (task.result or {}).get("note")}


async def queue(session, *, include_decided: bool = False, limit: int = 50) -> list[dict]:
    from src.models.company import Task

    q = select(Task).where(Task.source == SOURCE, Task.key.like(f"{KEY_PREFIX}%"))
    if not include_decided:
        q = q.where(Task.status == PENDING)
    rows = (await session.execute(q.order_by(Task.created_at.desc()).limit(limit))).scalars().all()
    return [_view(t) for t in rows]


async def decide(session, task_id: str, *, approve: bool, note: str = "") -> dict:
    from src.models.company import Task

    try:
        tid = UUID(str(task_id))
    except ValueError as exc:
        raise GateError("bad id") from exc
    task = (await session.execute(select(Task).where(Task.id == tid, Task.source == SOURCE))).scalar_one_or_none()
    if task is None:
        raise GateError("not found")
    if task.status != PENDING:
        raise GateError("already decided")
    task.status = APPROVED if approve else REJECTED
    task.result = {"note": audit.scrub(note, 500), "approved": approve}
    await audit.log(session, "owner", ("اعتمد المالك" if approve else "رفض المالك") + f": {task.title}",
                    reason=note, evidence={"task": task.key}, status="approved" if approve else "rejected",
                    run_id=(task.evidence or {}).get("run_id"))
    await session.flush()
    return _view(task)

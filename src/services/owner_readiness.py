"""Owner acceptance records. A signed-off check never grants execution rights."""
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import func, select

from src.models import AuditLog

ACTION = "my_team.readiness_review"
GATES = {
    "command": ("M4 / IC6", "استئناف الأمر بعد إغلاق اللوحة ومنع تكراره", "Order recovery and replay"),
    "preview": ("DEPLOY-IC4 / IC6", "تفاعل الديمو والوكيل وحماية المخرج", "Demo and agent interaction and access"),
    "billing": ("BILL-IC3 / FIN-IC4", "دفعة اختبار وفاتورة وتكليف واحد", "Provider sandbox payment and a single handoff"),
    "support": ("SUCCESS-IC3 / TS-IC4", "عزل وثائق العميل ووصول التصعيد", "Tenant isolation and escalation receipt"),
    "voice": ("TS-IC4", "مكالمة عربية من جولتين على جهاز فعلي", "Two-turn Arabic call on a physical device"),
    "growth": ("GROWTH-IC5", "مطابقة مصادر الأسبوع ومنع العد المكرر", "Weekly source coverage and deduplication"),
    "learning": ("IC6 / M4", "اختبار درس واعتماد نسخته والرجوع عنها", "Lesson review, versioning and rollback"),
    "hosting": ("PM-IC4 / DEPLOY-IC4", "قبول نسخة الاستضافة وإعادة تشغيل العامل", "Hosted acceptance and worker restart"),
}


def gate_id(environment, gate):
    return uuid5(NAMESPACE_URL, f"alnarjis/readiness/{environment}/{gate}")


async def latest_reviews(session, environment, gate=None):
    ids = [gate_id(environment, name) for name in ([gate] if gate else GATES)]
    ranked = select(
        AuditLog.changes, AuditLog.created_at,
        func.row_number().over(partition_by=AuditLog.resource_id,
                               order_by=AuditLog.changes["version"].as_integer().desc()).label("position"),
    ).where(AuditLog.action == ACTION, AuditLog.resource_id.in_(ids)).subquery()
    rows = await session.execute(select(ranked.c.changes, ranked.c.created_at).where(ranked.c.position == 1))
    return {data["gate"]: {**data, "recorded_at": stamp.isoformat()} for data, stamp in rows}

"""Read-only weekly reporting on the owner's trusted internal event ledger.

A close receipt attests that the role's events for that week were fully imported.
Its case_id is the Sunday date (YYYY-MM-DD) and its timestamp follows the week.
Payment verification and qualification come only from their owning services.
Each terminal execution has one stable event_id across redeliveries.
"""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from src.services.pipeline_report import RIYADH as ZONE


def last_closed_week(now=None):
    today = (now or datetime.now(ZONE)).astimezone(ZONE).date()
    return today - timedelta(days=(today.weekday() + 1) % 7 + 7)


SOURCE_ROLES = (
    "M4", "IC2", "IC4", "IC6", "TS-IC4", "FIN-IC4", "PM-IC4",
    "BILL-IC3", "DEPLOY-IC4", "SUCCESS-IC3",
)
CLOSURE_SOURCES = {"IC4", "BILL-IC3"}
OWNED_EVENTS = {"opportunity.qualified": "IC4", "payment.verified": "BILL-IC3"}
TERMINAL = {"execution.succeeded", "execution.failed"}
TRACKED = TERMINAL | set(OWNED_EVENTS) | {"source.week_closed"}


def _rate(numerator, denominator, complete):
    status = "incomplete" if not complete else "measured" if denominator else "empty"
    percent = round(100 * numerator / denominator, 2) if status == "measured" else None
    return {"numerator": numerator, "denominator": denominator, "percent": percent, "status": status}


def _display(metric):
    if metric["status"] == "incomplete":
        return "غير متاح حتى اكتمال السجلات"
    if metric["status"] == "empty":
        return "غير قابل للحساب (المقام صفر)"
    return f'{metric["percent"]:g}% ({metric["numerator"]}/{metric["denominator"]})'


def weekly_report(events, *, environment, as_of=None):
    """Return aggregates and five Arabic lines for the last closed Riyadh week.

    Counts under incomplete coverage describe observed events only. Percentages
    are withheld until the two contributing roles (closure) or ten (errors)
    attest completeness. Irreconcilable duplicate IDs invalidate their sources.
    """
    if environment not in {"production", "sandbox"}:
        raise ValueError("Expected an explicit production or sandbox environment")
    now = as_of if as_of is not None else datetime.now(ZONE)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must include a timezone")
    start = datetime.combine(last_closed_week(now), time.min, tzinfo=ZONE)
    end = start + timedelta(days=7)
    week = start.date().isoformat()

    # Deduplicate before aggregation so contradictions cannot count as success.
    retained = {}
    invalid_roles = set()
    conflicts = set()
    for row in events:
        if not isinstance(row, dict) or row.get("environment") != environment:
            continue
        role, kind = row.get("role"), row.get("event")
        if role not in SOURCE_ROLES or not isinstance(kind, str) or kind not in TRACKED:
            continue
        if kind in OWNED_EVENTS and OWNED_EVENTS[kind] != role:
            continue
        case = row.get("case_id")
        if kind == "source.week_closed" and case != week:
            continue
        try:
            when = datetime.fromisoformat(row["occurred_at"])
            if when.utcoffset() is None:
                raise ValueError("missing timezone")
        except (KeyError, TypeError, ValueError):
            invalid_roles.add(role)
            continue
        if kind == "source.week_closed":
            if not end <= when <= now:
                continue
        elif not start <= when < end:
            continue
        event_id, evidence = row.get("event_id"), row.get("evidence_ref")
        if not all(isinstance(s, str) and s.strip() for s in (case, event_id, evidence)):
            invalid_roles.add(role)
            continue
        record = (role, kind, case, when, evidence)
        previous = retained.setdefault(event_id, record)
        if previous != record:
            conflicts.add(event_id)
            invalid_roles.update((role, previous[0]))

    closed, qualified, paid = set(), {}, {}
    errors_by_role = Counter()
    executions = 0
    for event_id, (role, kind, case, when, _) in retained.items():
        if event_id in conflicts:
            continue
        if kind == "source.week_closed":
            closed.add(role)
        elif kind == "opportunity.qualified":
            qualified[case] = min(when, qualified.get(case, when))
        elif kind == "payment.verified":
            paid[case] = max(when, paid.get(case, when))
        elif kind in TERMINAL:
            executions += 1
            if kind == "execution.failed":
                errors_by_role[role] += 1

    complete = closed - invalid_roles
    missing = sorted(set(SOURCE_ROLES) - complete)
    converted = sum(case in paid and paid[case] >= first for case, first in qualified.items())
    closure = _rate(converted, len(qualified), CLOSURE_SOURCES <= complete)
    errors = _rate(sum(errors_by_role.values()), executions, not missing)

    if CLOSURE_SOURCES - complete:
        sales_action = "أكمل سجلات التأهيل والتحصيل قبل تفسير نسبة الإغلاق."
    elif closure["denominator"] == 0:
        sales_action = "راجع مدخل الفرص مع المبيعات، فلم تُسجَّل فرص مؤهلة خلال الأسبوع."
    elif converted < len(qualified):
        sales_action = f"راجع مع المبيعات {len(qualified) - converted} فرصة مؤهلة لم يظهر لها تحصيل موثق بنهاية الأسبوع."
    else:
        sales_action = "راجع عينة من تسليم الفرص المحصّلة للتأكد من وصولها إلى التنفيذ."

    if errors_by_role:
        highest = min(errors_by_role, key=lambda r: (-errors_by_role[r], r))
        quality_action = f"ابدأ بفحص إيصالات {highest}، فقد سُجّل له {errors_by_role[highest]} إخفاق."
    elif errors["status"] != "measured":
        quality_action = "تحقّق من وصول الإيصالات النهائية لكل تنفيذ قبل تقييم معدل الأخطاء."
    else:
        quality_action = "افحص عينة من إيصالات التنفيذ الناجح للتحقق من تسجيل النتيجة الفعلية."

    if invalid_roles:
        coverage_action = "صالح السجلات المتعارضة أو الناقصة لدى " + "، ".join(sorted(invalid_roles)) + "."
    elif missing:
        coverage_action = "استكمل إقفال الأسبوع لدى " + "، ".join(missing) + "."
    else:
        coverage_action = "احفظ إيصالات إقفال الأدوار العشرة مع نسخة التقرير للمراجعة."
    lines = [
        f"الإغلاق خلال أسبوع {week} ({environment}) — {_display(closure)}.",
        f"أخطاء التنفيذ — {_display(errors)}. تغطية السجلات {len(complete)}/10.",
        "1. " + sales_action, "2. " + quality_action, "3. " + coverage_action,
    ]
    return {
        "week_start": week, "week_end_exclusive": end.date().isoformat(),
        "environment": environment, "closure": closure, "errors": errors,
        "coverage": {"complete_roles": sorted(complete), "missing_roles": missing,
                     "invalid_roles": sorted(invalid_roles), "conflicting_event_ids": len(conflicts)},
        "lines": lines,
    }

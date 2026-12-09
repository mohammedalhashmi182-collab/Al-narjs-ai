from datetime import datetime

import pytest

from src.services.lean_pod_telemetry import SOURCE_ROLES, weekly_report


NOW = datetime.fromisoformat("2026-11-29T09:00:00+03:00")
WEEK = "2026-11-22"


def event(key, kind, role, case="A", at="2026-11-23T10:00:00+03:00", env="production"):
    return dict(event_id=key, event=kind, role=role, case_id=case, occurred_at=at,
                environment=env, evidence_ref="ledger/" + key)


def receipts(roles=SOURCE_ROLES):
    return [event("close-" + role, "source.week_closed", role, WEEK, "2026-11-28T21:00:00Z")
            for role in roles]


def report(events):
    return weekly_report(events, environment="production", as_of=NOW)


def test_verified_cohort_distinct_executions_and_exact_five_lines():
    events = receipts() + [
        event("qualified", "opportunity.qualified", "IC4"),
        event("qualified-again", "opportunity.qualified", "IC4"),
        event("b-qualified", "opportunity.qualified", "IC4", "B"),
        event("payment", "payment.verified", "BILL-IC3", at="2026-11-24T08:00:00Z"),
        event("payment-2", "payment.verified", "BILL-IC3", at="2026-11-25T08:00:00Z"),
        event("b-prepaid", "payment.verified", "BILL-IC3", "B", "2026-11-22T01:00:00Z"),
        event("orphan", "payment.verified", "BILL-IC3", "Z"),
        event("success", "execution.succeeded", "M4"), event("error", "execution.failed", "TS-IC4"),
        event("draft", "invoice.created", "FIN-IC4"),
    ]
    got = report(events + [events[-2]])
    assert got["closure"] == got["errors"] == dict(numerator=1, denominator=2, percent=50.0, status="measured")
    assert got["week_start"] == WEEK
    assert got["week_end_exclusive"] == "2026-11-29"
    assert len(got["lines"]) == 5
    assert [line[:2] for line in got["lines"][2:]] == ["1.", "2.", "3."]
    assert "TS-IC4" in got["lines"][3]


def test_no_coverage_empty_denominator_and_measured_zero_are_distinct():
    assert report([])["closure"]["status"] == "incomplete"
    assert report(receipts())["closure"] == dict(numerator=0, denominator=0, percent=None, status="empty")
    observed = [event("sale", "opportunity.qualified", "IC4"), event("done", "execution.succeeded", "IC6")]
    got = report(receipts() + observed)
    assert got["closure"]["percent"] == got["errors"]["percent"] == 0
    partial = report(receipts(["IC4", "BILL-IC3"]) + observed)
    assert partial["errors"]["status"] == "incomplete" and partial["closure"]["status"] == "measured"


def test_nonmembers_wrong_source_sandbox_or_outside_week_cannot_enter_report():
    rows = receipts() + [
        event("future", "execution.failed", "IC4", at="2026-11-28T21:00:00Z"),
        event("past", "execution.failed", "IC4", at="2026-11-21T20:59:59Z"),
        event("start", "execution.succeeded", "IC4", at="2026-11-21T21:00:00Z"),
        event("foreign", "execution.failed", "customer_agent"),
        event("analyst", "execution.failed", "GROWTH-IC5"),
        event("sim", "execution.failed", "IC4", env="sandbox"),
        event("invalid-sale", "payment.verified", "IC4"),
        event("sale", "opportunity.qualified", "IC4"),
    ]
    got = report(rows)
    assert got["errors"]["denominator"] == got["closure"]["denominator"] == 1
    assert got["errors"]["numerator"] == got["closure"]["numerator"] == 0


def test_conflicting_ids_and_missing_evidence_invalidate_only_affected_metrics():
    rows = receipts() + [event("x", "execution.succeeded", "IC2"), event("x", "execution.failed", "M4"),
                         {**event("z", "execution.failed", "IC6"), "evidence_ref": ""}]
    got = report(rows)
    assert got["errors"]["status"] == "incomplete"
    assert got["closure"]["status"] == "empty"
    assert got["coverage"]["conflicting_event_ids"] == 1
    assert got["coverage"]["invalid_roles"] == ["IC2", "IC6", "M4"]
    assert report(reversed(rows)) == got


def test_unclosed_sources_and_naive_inputs():
    row = event("s", "source.week_closed", "IC4", WEEK, "2026-11-28T20:59:59Z")
    assert not report([row])["coverage"]["complete_roles"]
    assert not report([{**row, "occurred_at": "2026-11-29T19:00:00Z"}])["coverage"]["complete_roles"]
    assert report([{**row, "occurred_at": "2026-11-29T00:00:00"}])["coverage"]["invalid_roles"] == ["IC4"]
    with pytest.raises(ValueError):
        weekly_report([], environment="test", as_of=NOW)
    with pytest.raises(ValueError):
        weekly_report([], environment="sandbox", as_of=datetime(2026, 11, 29))

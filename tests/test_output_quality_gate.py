import pytest
from src.services.output_quality_gate import CheckEvidence, passes_output_quality_gate

REQUIRED = frozenset({"claims", "privacy"})
CLAIMS_PASS = CheckEvidence("reviewer", True, "fixture:claims")


def test_passes_when_every_required_check_has_independent_passed_evidence() -> None:
    assert passes_output_quality_gate(
        creator_id="creator",
        required_checks=REQUIRED,
        evidence={
            "claims": CheckEvidence("reviewer-a", True, "fixture:claims"),
            "privacy": CheckEvidence("reviewer-b", True, "fixture:privacy"),
        },
    ) is True


def test_missing_required_check_cannot_be_replaced_by_unrelated_evidence() -> None:
    assert passes_output_quality_gate(
        creator_id="creator",
        required_checks=REQUIRED,
        evidence={
            "claims": CLAIMS_PASS,
            "design": CheckEvidence("reviewer", True, "fixture:design"),
        },
    ) is False


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param(None, id="missing-record"),
        pytest.param(CheckEvidence("reviewer", False, "fixture:privacy"), id="failed"),
        pytest.param(CheckEvidence("reviewer", "false", "fixture:privacy"), id="text-status"),
        pytest.param(CheckEvidence("reviewer", 1, "fixture:privacy"), id="numeric-status"),
        pytest.param(CheckEvidence("reviewer", True, None), id="missing-reference"),
        pytest.param(CheckEvidence("reviewer", True, " \t"), id="blank-reference"),
        pytest.param(CheckEvidence("creator", True, "fixture:privacy"), id="self-review"),
        pytest.param(CheckEvidence(" CREATOR ", True, "fixture:privacy"), id="self-review-alias"),
        pytest.param(CheckEvidence(" \t", True, "fixture:privacy"), id="blank-reviewer"),
        pytest.param(CheckEvidence(None, True, "fixture:privacy"), id="missing-reviewer"),
    ],
)
def test_rejects_invalid_evidence_even_when_another_required_check_passes(invalid) -> None:
    assert passes_output_quality_gate(
        creator_id="creator",
        required_checks=REQUIRED,
        evidence={
            "claims": CLAIMS_PASS,
            "privacy": invalid,
        },
    ) is False


@pytest.mark.parametrize(
    ("creator_id", "required_checks", "evidence"),
    [
        pytest.param(None, {"claims"}, {"claims": CLAIMS_PASS}, id="missing-creator"),
        pytest.param(" ", {"claims"}, {"claims": CLAIMS_PASS}, id="blank-creator"),
        pytest.param("creator", None, {}, id="missing-requirements"),
        pytest.param("creator", frozenset(), {}, id="empty-requirements"),
        pytest.param("creator", "claims", {}, id="text-requirements"),
        pytest.param("creator", {" "}, {" ": CLAIMS_PASS}, id="blank-check-id"),
        pytest.param("creator", REQUIRED, None, id="missing-evidence"),
        pytest.param("creator", REQUIRED, [], id="non-mapping-evidence"),
        pytest.param("creator", REQUIRED, {}, id="empty-evidence"),
    ],
)
def test_malformed_gate_input_fails_closed(creator_id, required_checks, evidence) -> None:
    assert passes_output_quality_gate(
        creator_id=creator_id,
        required_checks=required_checks,
        evidence=evidence,
    ) is False

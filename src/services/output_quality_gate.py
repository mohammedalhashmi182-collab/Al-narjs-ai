"""Pure decision for the output-quality pilot; no dispatch or owner approval."""

from collections.abc import Mapping, Set
from dataclasses import dataclass


@dataclass(frozen=True)
class CheckEvidence:
    reviewer_id: str
    passed: bool
    reference: str


def _identity(value: str) -> str:
    return value.strip().casefold() if isinstance(value, str) else ""


def passes_output_quality_gate(
    *,
    creator_id: str,
    required_checks: Set[str],
    evidence: Mapping[str, CheckEvidence],
) -> bool:
    """Check that each required check has a pass, reference and independent reviewer.

    The caller provides the applicable check set, trusted actor IDs and records
    for the same output version. This decision does not verify the references
    or authorize delivery.
    """
    creator = _identity(creator_id)
    if (
        not creator
        or not isinstance(required_checks, Set)
        or not required_checks
        or not isinstance(evidence, Mapping)
    ):
        return False

    for check in required_checks:
        if not isinstance(check, str) or not check.strip():
            return False
        record = evidence.get(check)
        if not isinstance(record, CheckEvidence) or record.passed is not True:
            return False
        if not isinstance(record.reference, str) or not record.reference.strip():
            return False
        reviewer = _identity(record.reviewer_id)
        if not reviewer or reviewer == creator:
            return False
    return True

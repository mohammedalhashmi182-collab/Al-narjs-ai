"""Internal handoff to the owner outbox; not a verification or delivery API."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from src.models.orchestration import MarketOpportunity
from src.services import draft_qa, outbox
from src.services.output_quality_gate import CheckEvidence, passes_output_quality_gate

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.automation import ReplyDraft

_REQUIRED_CHECKS = frozenset({"claims", "privacy"})
_INVALID_PAYLOAD = "invalid proposal payload"
_INVALID_REVIEW = "invalid proposal review records"
_FAILED_REVIEW = "proposal review checks did not pass"
_QA_UNAVAILABLE = "proposal QA unavailable"
_QA_ISSUES = "proposal QA found issues"
_UNKNOWN_OPPORTUNITY = "unknown proposal opportunity"
# Validate the exact address that the reviewer, suppression check, and outbox
# receive. The suppression normalizers alone do not validate a single address.
_MAILBOX_ATOM = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
_DOMAIN_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_MAILBOX = re.compile(
    rf"{_MAILBOX_ATOM}(?:\.{_MAILBOX_ATOM})*@{_DOMAIN_LABEL}(?:\.{_DOMAIN_LABEL})+"
)
# Keep the 8-digit minimum because shorter numbers have no suppression key.
_E164 = re.compile(r"\+[1-9][0-9]{7,14}")
_RECIPIENT_PATTERNS = {"email": _MAILBOX, "whatsapp": _E164}


class ProposalHandoffRejected(ValueError):
    """The proposal cannot enter the owner outbox through this handoff."""


def _exact_text(value: str, limit: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit and value == value.strip()


@dataclass(frozen=True, slots=True, repr=False)
class ProposalDraft:
    opportunity_id: UUID
    creator_id: str
    channel: str
    recipient: str
    text: str
    subject: str | None = None

    def review_digest(self) -> str:
        """Bind the opportunity and author to the exact payload that will be stored."""
        if (
            not isinstance(self.opportunity_id, UUID)
            or not isinstance(self.creator_id, str)
            or not self.creator_id.strip()
            or not _exact_text(self.recipient, 64)
            or not _exact_text(self.text, 4000)
            or (
                self.subject is not None
                and (self.channel != "email" or not _exact_text(self.subject, 200))
            )
        ):
            raise ProposalHandoffRejected(_INVALID_PAYLOAD)

        # Only channels covered by the outbox's phone/email suppression checks.
        pattern = _RECIPIENT_PATTERNS.get(self.channel) if isinstance(self.channel, str) else None
        if pattern is None or pattern.fullmatch(self.recipient) is None:
            raise ProposalHandoffRejected(_INVALID_PAYLOAD)

        payload = (
            "opportunity-proposal:v1",
            str(self.opportunity_id),
            self.creator_id,
            self.channel,
            self.recipient,
            self.subject,
            self.text,
        )
        try:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        except UnicodeEncodeError:
            raise ProposalHandoffRejected(_INVALID_PAYLOAD) from None
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class VerifiedProposalCheck:
    """An already-verified record from a trusted caller, never request attestation."""

    check: str
    draft_digest: str
    evidence: CheckEvidence


async def queue_reviewed_proposal(
    session: AsyncSession,
    proposal: ProposalDraft,
    records: tuple[VerifiedProposalCheck, ...],
) -> ReplyDraft:
    """Only verified server-side identities/records may reach this entry point.

    It does not authenticate actors or resolve evidence references. The current
    owner and tool routes do not supply those guarantees. The caller owns the
    transaction. The digest covers the queued version only: outbox edits are
    possible, and the metadata is not approval or a send-time guarantee.
    """
    digest = proposal.review_digest()
    evidence: dict[str, CheckEvidence] = {}
    if not isinstance(records, tuple):
        raise ProposalHandoffRejected(_INVALID_REVIEW)
    for record in records:
        if (
            not isinstance(record, VerifiedProposalCheck)
            or not isinstance(record.check, str)
            or record.check not in _REQUIRED_CHECKS
            or record.check in evidence
            or record.draft_digest != digest
        ):
            raise ProposalHandoffRejected(_INVALID_REVIEW)
        evidence[record.check] = record.evidence
    if not passes_output_quality_gate(
        creator_id=proposal.creator_id, required_checks=_REQUIRED_CHECKS, evidence=evidence
    ):
        raise ProposalHandoffRejected(_FAILED_REVIEW)

    # Require zero findings, not just a non-flagged score. Check each field
    # independently so a qualifier in one cannot suppress a finding in the other.
    try:
        fields = (proposal.text,) if proposal.subject is None else (proposal.text, proposal.subject)
        clean = all(
            result["flagged"] is False and result["issues"] == []
            for result in (draft_qa.score_draft(text) for text in fields)
        )
    except Exception:  # Any scorer error must fail closed for the pilot.
        raise ProposalHandoffRejected(_QA_UNAVAILABLE) from None
    if not clean:
        raise ProposalHandoffRejected(_QA_ISSUES)

    if await session.get(MarketOpportunity, proposal.opportunity_id) is None:
        raise ProposalHandoffRejected(_UNKNOWN_OPPORTUNITY)

    return await outbox.queue_message(
        session,
        channel=proposal.channel,
        recipient=proposal.recipient,
        text=proposal.text,
        kind="outreach",
        source="opportunity_proposal",
        subject=proposal.subject,
        meta={
            "opportunity_review": {
                "opportunity_id": str(proposal.opportunity_id),
                "draft_digest": digest,
            }
        },
    )

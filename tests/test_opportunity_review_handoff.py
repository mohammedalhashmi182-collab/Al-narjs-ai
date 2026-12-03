from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Never
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from src.db.session import Base
from src.models.automation import ReplyDraft
from src.models.orchestration import MarketOpportunity, PipelineEvent
from src.services import draft_qa, email_service, outbox, smart_reply, suppression
from src.services import opportunity_review_handoff as handoff
from src.services.output_quality_gate import CheckEvidence


@pytest.fixture
async def maker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.fixture
async def proposal(maker) -> handoff.ProposalDraft:
    async with maker() as session:
        row = MarketOpportunity(dedupe_key="test:one", source="fixture", title="Test opportunity")
        session.add(row)
        await session.commit()
        return handoff.ProposalDraft(
            opportunity_id=row.id,
            creator_id="staff:author",
            channel="email",
            recipient="recipient@example.invalid",
            subject="اقتراح تعاون",
            text="مرحباً، نقترح مناقشة احتياجات الدعم لديكم.",
        )


def _reviews(proposal) -> tuple[handoff.VerifiedProposalCheck, ...]:
    return tuple(
        handoff.VerifiedProposalCheck(
            check=check,
            draft_digest=proposal.review_digest(),
            evidence=CheckEvidence("staff:reviewer", True, f"fixture:{check}"),
        )
        for check in ("claims", "privacy")
    )


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({}, id="email"),
        pytest.param(
            {"channel": "whatsapp", "recipient": "+966550000000", "subject": None},
            id="whatsapp",
        ),
    ],
)
async def test_reviewed_proposal_creates_pending_row_without_sending_or_transitioning(
    maker, proposal, changes, monkeypatch
) -> None:
    proposal = replace(proposal, **changes)
    send = AsyncMock(side_effect=AssertionError("queueing must not dispatch"))
    monkeypatch.setattr(email_service, "send_email", send)
    monkeypatch.setattr(smart_reply, "deliver", send)
    monkeypatch.setattr(outbox, "is_connected", lambda _: False)
    async with maker() as session:
        queued = await handoff.queue_reviewed_proposal(session, proposal, _reviews(proposal))
        assert queued.id and queued.status == "pending" and queued.kind == "outreach"
        assert queued.final_text is None and queued.decided_at is None
        assert queued.send_result is None
        assert queued.draft_text == proposal.text and queued.recipient == proposal.recipient
        assert queued.channel == proposal.channel and queued.project_id is None
        assert queued.meta.get("subject") == proposal.subject
        assert queued.meta["source"] == "opportunity_proposal"
        assert queued.meta["opportunity_review"] == {
            "opportunity_id": str(proposal.opportunity_id),
            "draft_digest": proposal.review_digest(),
        }
        assert (await session.get(MarketOpportunity, proposal.opportunity_id)).state == "new"
        assert await session.scalar(select(PipelineEvent.id)) is None
    send.assert_not_called()
    # Outbox handoff leaves transaction ownership to its caller.
    async with maker() as session:
        assert await session.scalar(select(ReplyDraft.id)) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "Different draft"},
        {"subject": "Different subject"},
        {"recipient": "different@example.invalid"},
        {"opportunity_id": uuid4()},
        {"creator_id": "staff:other"},
    ],
)
async def test_review_cannot_be_reused_for_modified_proposal(
    proposal, changes, monkeypatch
) -> None:
    queue = AsyncMock()
    monkeypatch.setattr(outbox, "queue_message", queue)
    with pytest.raises(handoff.ProposalHandoffRejected, match="review"):
        await handoff.queue_reviewed_proposal(
            AsyncMock(spec=AsyncSession), replace(proposal, **changes), _reviews(proposal)
        )
    queue.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "mixed-version",
        "self",
        "failure",
        "raw",
        "raw-evidence",
        "unknown-check",
        "list",
    ],
)
async def test_each_fixed_check_needs_an_independent_pass_from_same_version(
    proposal, case, monkeypatch
) -> None:
    claims, privacy = _reviews(proposal)
    review_sets = {
        "missing": (claims,),
        "duplicate": (claims, claims),
        "mixed-version": (claims, replace(privacy, draft_digest="0" * 64)),
        "self": (
            claims,
            replace(privacy, evidence=replace(privacy.evidence, reviewer_id=" STAFF:AUTHOR ")),
        ),
        "failure": (claims, replace(privacy, evidence=replace(privacy.evidence, passed=False))),
        "raw": (claims, {"check": "privacy", "draft_digest": proposal.review_digest()}),
        "raw-evidence": (
            claims,
            replace(
                privacy,
                evidence={
                    "reviewer_id": "staff:reviewer",
                    "passed": True,
                    "reference": "fixture:privacy",
                },
            ),
        ),
        "unknown-check": (claims, privacy, replace(privacy, check="design")),
        "list": [claims, privacy],
    }
    queue = AsyncMock()
    monkeypatch.setattr(outbox, "queue_message", queue)
    with pytest.raises(handoff.ProposalHandoffRejected, match="review"):
        await handoff.queue_reviewed_proposal(
            AsyncMock(spec=AsyncSession), proposal, review_sets[case]
        )
    queue.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"text": " "},
        {"text": None},
        {"text": "x" * 4001},
        {"text": " text that would be stripped "},
        {"text": "\ud800 lone surrogate"},
        {"subject": "x" * 201},
        {"subject": ""},
        {"recipient": "x" * 64 + "@example.invalid"},
        {"recipient": " recipient@example.invalid"},
        {"recipient": "Recipient@example.invalid"},
        {"recipient": "recipient@example.invalid,second@example.invalid"},
        {"recipient": "recipient@example..invalid"},
        {"recipient": "recipient@-example.invalid"},
        {"recipient": "récipient@example.invalid"},
        {"recipient": "+966550000000"},
        {"creator_id": " "},
        {"opportunity_id": "not-a-uuid"},
        {"channel": " EMAIL "},
        {"channel": "telegram"},
        {"channel": "whatsapp"},  # An email subject cannot travel on WhatsApp.
        {"channel": "whatsapp", "subject": None},  # An email address is not a phone.
        {
            "channel": "whatsapp",
            "subject": None,
            "recipient": "\u0660\u0665\u0665" + "\u0660" * 7,
        },  # Arabic-Indic 0550000000
        {"channel": "whatsapp", "subject": None, "recipient": "966550000000 ext 12"},
        {"channel": "whatsapp", "subject": None, "recipient": "+966 55 000 0000"},
        {"channel": "whatsapp", "subject": None, "recipient": "0550000000"},
        {"channel": "whatsapp", "subject": None, "recipient": "+1234567"},
        {"channel": "whatsapp", "subject": None, "recipient": "+1234567890123456"},
    ],
)
async def test_rejects_invalid_or_lossy_outbox_payload(proposal, changes, monkeypatch) -> None:
    queue = AsyncMock()
    monkeypatch.setattr(outbox, "queue_message", queue)
    with pytest.raises(handoff.ProposalHandoffRejected, match="payload"):
        await handoff.queue_reviewed_proposal(
            AsyncMock(spec=AsyncSession), replace(proposal, **changes), _reviews(proposal)
        )
    queue.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "We guarantee results."},  # One finding scores 80, but still blocks.
        {"subject": "Includes a voice agent"},
    ],
)
async def test_deterministic_findings_prevent_pending_row(maker, proposal, changes) -> None:
    proposal = replace(proposal, **changes)
    async with maker() as session:
        with pytest.raises(handoff.ProposalHandoffRejected, match="QA"):
            await handoff.queue_reviewed_proposal(session, proposal, _reviews(proposal))
        assert await session.scalar(select(ReplyDraft.id)) is None


async def test_qa_unavailable_is_not_fail_open(maker, proposal, monkeypatch) -> None:
    def unavailable(*args) -> Never:
        raise RuntimeError

    monkeypatch.setattr(draft_qa, "score_draft", unavailable)
    async with maker() as session:
        with pytest.raises(handoff.ProposalHandoffRejected, match="QA"):
            await handoff.queue_reviewed_proposal(session, proposal, _reviews(proposal))
        assert await session.scalar(select(ReplyDraft.id)) is None


@pytest.mark.parametrize(
    ("changes", "suppressed"),
    [
        pytest.param({}, "other@example.invalid", id="email-domain"),
        pytest.param(
            {"channel": "whatsapp", "recipient": "+966550000000", "subject": None},
            "0550000000",
            id="whatsapp-local-form",
        ),
    ],
)
async def test_suppression_still_blocks_reviewed_proposal(
    maker, proposal, changes, suppressed
) -> None:
    proposal = replace(proposal, **changes)
    async with maker() as session:
        await suppression.store_fingerprints(session, suppression.fingerprints_for(suppressed))
        with pytest.raises(PermissionError, match="suppressed"):
            await handoff.queue_reviewed_proposal(session, proposal, _reviews(proposal))
        assert await session.scalar(select(ReplyDraft.id)) is None


async def test_missing_opportunity_cannot_queue_even_with_review(maker, proposal) -> None:
    proposal = replace(proposal, opportunity_id=uuid4())
    async with maker() as session:
        with pytest.raises(handoff.ProposalHandoffRejected, match="opportunity"):
            await handoff.queue_reviewed_proposal(session, proposal, _reviews(proposal))
        assert await session.scalar(select(ReplyDraft.id)) is None

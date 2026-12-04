"""Tests for SQLite repository abstraction, review queue workflow, and immutable audit log."""

from __future__ import annotations

import pytest

from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import AuditOutcome, ReviewResolutionRequest, ReviewStatus
from voiceguard.storage.sqlite_repo import (
    InvalidReviewTransitionError,
    ReviewNotFoundError,
    SQLiteAuditRepository,
)


def test_audit_persistence_idempotency_and_review_lifecycle(
    pipeline: AuditPipeline,
    repo: SQLiteAuditRepository,
) -> None:
    gray_call = {
        "call_id": "rev-call-001",
        "metadata": {"agent_id": "agent-z", "domain": "debt_collection", "local_hour_ist": 15, "recording_disclosed": True},
        "turns": [
            {"turn_index": 0, "speaker": "agent", "text": "AI assistant on a recorded call."},
            {"turn_index": 1, "speaker": "agent", "text": "Severe consequences will follow if you do not settle promptly."},
        ],
    }
    res1 = pipeline.audit(gray_call)
    assert res1.outcome in (AuditOutcome.NEEDS_REVIEW, AuditOutcome.VIOLATION)

    # Force a NEEDS_REVIEW via unavailable detector if gray_call scored VIOLATION, to deterministically test review queue
    if res1.outcome != AuditOutcome.NEEDS_REVIEW:
        degraded_pipe = AuditPipeline(repository=repo, contextual_detector=None, allow_unavailable_detectors=True)
        res1 = degraded_pipe.audit(
            {
                "call_id": "rev-call-001",
                "metadata": {"agent_id": "agent-z", "domain": "debt_collection", "local_hour_ist": 15, "recording_disclosed": True},
                "turns": [{"turn_index": 0, "speaker": "agent", "text": "AI assistant on a recorded line. Reminder for EMI."}],
            }
        )
        assert res1.outcome == AuditOutcome.NEEDS_REVIEW

    # Idempotent save check: still 1 record
    assert len(repo.list_audits()) == 1
    queue = repo.list_review_queue(status=ReviewStatus.PENDING)
    assert len(queue) == 1
    assert queue[0]["call_id"] == "rev-call-001"

    # Cannot resolve back to PENDING
    with pytest.raises(InvalidReviewTransitionError):
        repo.resolve_review(
            "rev-call-001",
            ReviewResolutionRequest(reviewer_id="qa-lead", decision=ReviewStatus.PENDING, notes="invalid"),
        )

    # Unknown call_id raises ReviewNotFoundError
    with pytest.raises(ReviewNotFoundError):
        repo.resolve_review(
            "nonexistent-call",
            ReviewResolutionRequest(reviewer_id="qa-lead", decision=ReviewStatus.MARKED_SAFE, notes="missing"),
        )

    # Valid resolution writes immutable history
    resolved = repo.resolve_review(
        "rev-call-001",
        ReviewResolutionRequest(
            reviewer_id="qa-lead-1",
            decision=ReviewStatus.CONFIRMED_VIOLATION,
            notes="Verified coercive tone on audio review.",
        ),
    )
    assert resolved["new_status"] == ReviewStatus.CONFIRMED_VIOLATION.value

    fetched = repo.get_audit("rev-call-001")
    assert fetched is not None
    assert fetched["review"]["status"] == ReviewStatus.CONFIRMED_VIOLATION.value
    assert len(fetched["review_history"]) == 1
    assert fetched["review_history"][0]["reviewer_id"] == "qa-lead-1"


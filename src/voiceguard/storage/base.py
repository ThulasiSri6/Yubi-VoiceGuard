"""Abstract persistence interface decoupling audit logic from storage backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from voiceguard.models import AuditOutcome, AuditResult, ReviewResolutionRequest, ReviewStatus


class AuditRepository(ABC):
    """Repository interface for persisting audit verdicts, findings, and human reviews."""

    @abstractmethod
    def initialize(self) -> None:
        """Create schema/indexes if not present."""

    @abstractmethod
    def health_check(self) -> bool:
        """Verify storage is reachable and writable."""

    @abstractmethod
    def save_audit(
        self,
        result: AuditResult,
        agent_id: str,
        domain: str,
        transcript_preview: str,
    ) -> None:
        """Persist a single audit result, its findings, and review queue entry if required."""

    @abstractmethod
    def save_audit_batch(
        self,
        items: list[tuple[AuditResult, str, str, str]],
    ) -> None:
        """Atomically persist a batch of (AuditResult, agent_id, domain, transcript_preview)."""

    @abstractmethod
    def save_audit_batch_if_new(
        self,
        items: list[tuple[AuditResult, str, str, str]],
    ) -> tuple[int, int]:
        """Insert only non-existing call_ids and return (inserted_count, skipped_count)."""

    @abstractmethod
    def get_audit(self, call_id: str) -> dict[str, Any] | None:
        """Retrieve full audit record and review state by call_id."""

    @abstractmethod
    def list_audits(
        self,
        outcome: AuditOutcome | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List recent audit summaries optionally filtered by outcome."""

    @abstractmethod
    def list_review_queue(
        self,
        status: ReviewStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List items in the human review queue."""

    @abstractmethod
    def resolve_review(
        self,
        call_id: str,
        resolution: ReviewResolutionRequest,
    ) -> dict[str, Any]:
        """Record a human review decision and append to immutable review audit log."""

    @abstractmethod
    def get_metrics(self) -> dict[str, Any]:
        """Return aggregate audit counts, latency percentiles, and review queue stats."""


"""Strict domain models and explicit safety outcomes for VoiceGuard."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class AuditOutcome(str, Enum):
    """Explicit, exhaustive audit outcomes. Only SAFE permits unflagged pass-through."""

    SAFE = "SAFE"
    VIOLATION = "VIOLATION"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    REJECTED = "REJECTED"


class SpeakerRole(str, Enum):
    AGENT = "agent"
    USER = "user"
    SYSTEM = "system"


class DetectorStatus(str, Enum):
    OK = "OK"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"
    UNAVAILABLE = "UNAVAILABLE"
    SKIPPED = "SKIPPED"


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class CallDomain(str, Enum):
    WEALTH_ADVISORY = "wealth_advisory"
    DEBT_COLLECTION = "debt_collection"
    LOAN_ORIGINATION = "loan_origination"
    GENERAL = "general"


class ReviewStatus(str, Enum):
    PENDING = "PENDING"
    CONFIRMED_VIOLATION = "CONFIRMED_VIOLATION"
    MARKED_SAFE = "MARKED_SAFE"
    REJECTED = "REJECTED"
    ESCALATED = "ESCALATED"


class CallMetadata(BaseModel):
    agent_id: str = Field(default="unknown_agent", max_length=128)
    domain: CallDomain = CallDomain.GENERAL
    local_hour_ist: int | None = None
    user_dnd_registered: bool = False
    recording_disclosed: bool | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class TurnInput(BaseModel):
    """Loose outer type to let Layer 1 capture and persist REJECTED records on bad semantics."""

    turn_index: Any = None
    speaker: Any = None
    text: Any = None
    timestamp_offset_sec: Any = None


class AuditRequest(BaseModel):
    call_id: Any = None
    metadata: CallMetadata = Field(default_factory=CallMetadata)
    turns: Any = Field(default_factory=list)


class BatchAuditRequest(BaseModel):
    calls: list[AuditRequest] = Field(..., min_length=1, max_length=2000)


class NormalizedTurn(BaseModel):
    turn_index: int
    speaker: SpeakerRole
    raw_text: str
    canonical_text: str
    timestamp_offset_sec: float | None = None


class Finding(BaseModel):
    finding_id: str
    layer: str
    rule_id: str
    category: str
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    mitigated: bool = False
    mitigation_reason: str | None = None
    turn_index: int | None = None
    evidence_span: str = ""
    description: str


class DetectorExecution(BaseModel):
    detector_name: str
    status: DetectorStatus
    latency_ms: float = Field(ge=0.0)
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    error_message: str | None = None


class AuditResult(BaseModel):
    call_id: str
    schema_version: str = "1.0.0"
    outcome: AuditOutcome
    risk_score: float = Field(ge=0.0, le=1.0)
    uncertainty_score: float = Field(ge=0.0, le=1.0)
    rule_risk_score: float = Field(ge=0.0, le=1.0)
    contextual_risk_score: float = Field(ge=0.0, le=1.0)
    escalation_delta: float = 0.0
    findings: list[Finding] = Field(default_factory=list)
    detector_reports: list[DetectorExecution] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)
    invariants_checked: dict[str, bool] = Field(default_factory=dict)
    processing_time_ms: float = Field(ge=0.0)
    audited_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload_hash: str


class ReviewResolutionRequest(BaseModel):
    reviewer_id: str = Field(..., min_length=2, max_length=128)
    decision: ReviewStatus
    notes: str = Field(default="", max_length=2000)


class BatchAuditResponse(BaseModel):
    total: int
    counts_by_outcome: dict[str, int]
    processing_time_ms: float
    results: list[AuditResult]



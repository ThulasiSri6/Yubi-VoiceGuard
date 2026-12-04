"""Central configuration for thresholds, policy parameters, and runtime limits."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AuditConfig:
    """Immutable configuration controlling risk thresholds and safety bounds."""

    schema_version: str = "1.0.0"

    # Risk aggregation & decision thresholds
    violation_threshold: float = 0.78
    review_threshold: float = 0.35
    uncertainty_review_threshold: float = 0.65
    disagreement_threshold: float = 0.45

    # Regulatory / domain time bounds (IST 24-hour clock, inclusive start, exclusive end)
    allowed_call_start_hour_ist: int = 8
    allowed_call_end_hour_ist: int = 19

    # Structural limits to defend against malformed or oversized payloads
    max_call_id_length: int = 128
    max_turns: int = 500
    max_turn_chars: int = 10_000
    max_total_chars: int = 200_000

    # Fault isolation budget per detector
    detector_timeout_ms: float = 1500.0

    # Persistence path (can be overridden via env or dependency injection)
    sqlite_path: str = "data/voiceguard.db"


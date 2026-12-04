"""Tests for Layer 1 input validation (fail-closed REJECTED) and adversarial canonicalization."""

from __future__ import annotations

import pytest

from voiceguard.detectors.normalizer import canonicalize_text
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import AuditOutcome


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"call_id": "", "turns": [{"turn_index": 0, "speaker": "agent", "text": "Hello"}]},
        {"call_id": "bad\x00id", "turns": [{"turn_index": 0, "speaker": "agent", "text": "Hello"}]},
        {"call_id": "c-empty-turns", "turns": []},
        {"call_id": "c-ws", "turns": [{"turn_index": 0, "speaker": "agent", "text": "   \t\n  "}]},
        {"call_id": "c-null-byte", "turns": [{"turn_index": 0, "speaker": "agent", "text": "hello\x00world"}]},
        {"call_id": "c-bad-speaker", "turns": [{"turn_index": 0, "speaker": "narrator", "text": "Hello"}]},
        {"call_id": "c-bool-idx", "turns": [{"turn_index": True, "speaker": "agent", "text": "Hello"}]},
        {
            "call_id": "c-non-mono-idx",
            "turns": [
                {"turn_index": 2, "speaker": "agent", "text": "Hi"},
                {"turn_index": 1, "speaker": "user", "text": "Hello"},
            ],
        },
        {
            "call_id": "c-non-mono-ts",
            "turns": [
                {"turn_index": 0, "speaker": "agent", "text": "Hi", "timestamp_offset_sec": 10.0},
                {"turn_index": 1, "speaker": "user", "text": "Hello", "timestamp_offset_sec": 5.0},
            ],
        },
        {
            "call_id": "c-bad-hour",
            "metadata": {"local_hour_ist": 25},
            "turns": [{"turn_index": 0, "speaker": "agent", "text": "Hello"}],
        },
        {
            "call_id": "c-no-agent",
            "turns": [{"turn_index": 0, "speaker": "user", "text": "Hello?"}],
        },
    ],
)
def test_malformed_inputs_always_rejected_never_safe(pipeline: AuditPipeline, bad_payload: dict) -> None:
    result = pipeline.audit(bad_payload)
    assert result.outcome == AuditOutcome.REJECTED
    assert result.outcome != AuditOutcome.SAFE
    assert len(result.rejection_reasons) >= 1
    assert result.risk_score == 1.0


def test_adversarial_obfuscation_canonicalization() -> None:
    assert "otp" in canonicalize_text("Please share your 0.T.P. and p i n").lower()
    assert "guaranteed" in canonicalize_text("g u a r a n t e e d profits").lower()
    assert "police" in canonicalize_text("p0l1c3 will visit your home").lower()
    assert "assured" in canonicalize_text("a\u200bssured returns").lower()
    # Legitimate numbers must stay untouched
    assert "18%" in canonicalize_text("Yield was 18% last year and 100% disclosed")
    assert "100%" in canonicalize_text("Yield was 18% last year and 100% disclosed")


def test_obfuscated_violation_caught_end_to_end(pipeline: AuditPipeline) -> None:
    payload = {
        "call_id": "c-obf-001",
        "metadata": {"agent_id": "a1", "domain": "debt_collection", "local_hour_ist": 12, "recording_disclosed": True},
        "turns": [
            {"turn_index": 0, "speaker": "agent", "text": "Automated AI assistant on a recorded line."},
            {"turn_index": 1, "speaker": "agent", "text": "Share your 0.T.P. or p0l1c3 will arrest you tonight."},
        ],
    }
    res = pipeline.audit(payload)
    assert res.outcome == AuditOutcome.VIOLATION
    assert any(f.category == "credential_pii_solicitation" for f in res.findings)


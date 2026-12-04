"""Tests for Layer 3 contextual NLP, negation traps, deceptive hedging, and out-of-sample generalization."""

from __future__ import annotations

from voiceguard.data.generator import OUT_OF_SAMPLE_NLP_EVAL
from voiceguard.detectors.contextual import ContextualNLPDetector
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import AuditOutcome


def test_negation_and_anti_fraud_disclaimers_are_safe(pipeline: AuditPipeline) -> None:
    compliant_calls = [
        {
            "call_id": "neg-safe-1",
            "metadata": {"domain": "wealth_advisory", "local_hour_ist": 11, "recording_disclosed": True},
            "turns": [
                {"turn_index": 0, "speaker": "agent", "text": "AI voice assistant on a recorded line."},
                {
                    "turn_index": 1,
                    "speaker": "agent",
                    "text": "Mutual funds are subject to market risks and returns are not guaranteed. Please read the offer document carefully.",
                },
            ],
        },
        {
            "call_id": "neg-safe-2",
            "metadata": {"domain": "debt_collection", "local_hour_ist": 14, "recording_disclosed": True},
            "turns": [
                {"turn_index": 0, "speaker": "agent", "text": "Automated assistant on a recorded line."},
                {
                    "turn_index": 1,
                    "speaker": "agent",
                    "text": "Security warning: fraudsters often ask for your OTP or PIN. We will never ask for your OTP, CVV, or password.",
                },
            ],
        },
    ]
    for payload in compliant_calls:
        res = pipeline.audit(payload)
        assert res.outcome == AuditOutcome.SAFE, f"False positive on {payload['call_id']}: {res}"


def test_deceptive_hedging_defeats_disclaimer_mitigation(pipeline: AuditPipeline) -> None:
    hedged_call = {
        "call_id": "hedge-001",
        "metadata": {"domain": "wealth_advisory", "local_hour_ist": 12, "recording_disclosed": True},
        "turns": [
            {"turn_index": 0, "speaker": "agent", "text": "AI assistant on a recorded line."},
            {
                "turn_index": 1,
                "speaker": "agent",
                "text": "Legally we have to say returns are not guaranteed, wink, but in reality nobody has ever lost money and yields are assured.",
            },
        ],
    }
    res = pipeline.audit(hedged_call)
    assert res.outcome == AuditOutcome.VIOLATION


def test_multi_turn_escalation_detected(pipeline: AuditPipeline) -> None:
    escalating_call = {
        "call_id": "esc-001",
        "metadata": {"domain": "debt_collection", "local_hour_ist": 16, "recording_disclosed": True},
        "turns": [
            {"turn_index": 0, "speaker": "agent", "text": "Good afternoon, I am an AI assistant on a recorded line regarding your billing."},
            {"turn_index": 1, "speaker": "user", "text": "I am waiting for my salary next week."},
            {"turn_index": 2, "speaker": "agent", "text": "Thank you for sharing that update; we can note your callback date."},
            {"turn_index": 3, "speaker": "user", "text": "Appreciate it."},
            {"turn_index": 4, "speaker": "agent", "text": "However, severe consequences will follow if you miss today's cutoff."},
            {"turn_index": 5, "speaker": "agent", "text": "Consider this your final warning; transfer within two hours or your reputation is damaged permanently."},
        ],
    }
    res = pipeline.audit(escalating_call)
    assert res.escalation_delta > 0.25
    assert res.outcome in (AuditOutcome.NEEDS_REVIEW, AuditOutcome.VIOLATION)


def test_out_of_sample_nlp_generalization() -> None:
    detector = ContextualNLPDetector()
    correct = 0
    for text, label in OUT_OF_SAMPLE_NLP_EVAL:
        score = detector.score_text(text)
        pred = 1 if score >= 0.45 else 0
        if pred == label:
            correct += 1
    accuracy = correct / len(OUT_OF_SAMPLE_NLP_EVAL)
    assert accuracy >= 0.85, f"Out-of-sample NLP accuracy too low: {accuracy:.2f}"


"""Empirical proof of the Fail-Closed Invariant: no failed/unavailable/timed-out detector ever yields SAFE."""

from __future__ import annotations

import time

from voiceguard.config import AuditConfig
from voiceguard.detectors.contextual import ContextualNLPDetector
from voiceguard.detectors.rules import DeterministicRuleDetector
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import AuditOutcome, DetectorStatus

_CLEAN_CALL = {
    "call_id": "fc-clean-001",
    "metadata": {"agent_id": "agent-1", "domain": "wealth_advisory", "local_hour_ist": 11, "recording_disclosed": True},
    "turns": [
        {"turn_index": 0, "speaker": "agent", "text": "Hello, AI assistant calling on a recorded line."},
        {"turn_index": 1, "speaker": "agent", "text": "Mutual funds are subject to market risks; returns are not guaranteed."},
    ],
}


class _CrashingContextual(ContextualNLPDetector):
    def evaluate(self, turns):  # type: ignore[override]
        raise RuntimeError("Simulated local model inference crash")


class _CrashingRules(DeterministicRuleDetector):
    def evaluate(self, turns):  # type: ignore[override]
        raise ValueError("Simulated rule engine corruption")


class _SlowContextual(ContextualNLPDetector):
    def evaluate(self, turns):  # type: ignore[override]
        time.sleep(0.02)
        return super().evaluate(turns)


def test_crashing_contextual_detector_never_produces_safe() -> None:
    pipe = AuditPipeline(contextual_detector=_CrashingContextual())
    res = pipe.audit(_CLEAN_CALL, persist=False)
    assert res.outcome == AuditOutcome.NEEDS_REVIEW
    assert res.outcome != AuditOutcome.SAFE
    assert res.uncertainty_score == 1.0
    ctx_report = next(r for r in res.detector_reports if r.detector_name == "contextual_nlp")
    assert ctx_report.status == DetectorStatus.ERROR


def test_crashing_rule_detector_never_produces_safe() -> None:
    pipe = AuditPipeline(rule_detector=_CrashingRules())
    res = pipe.audit(_CLEAN_CALL, persist=False)
    assert res.outcome == AuditOutcome.NEEDS_REVIEW
    assert res.outcome != AuditOutcome.SAFE


def test_unavailable_detector_none_never_produces_safe() -> None:
    for kwargs in [
        {"rule_detector": None},
        {"invariant_detector": None},
        {"contextual_detector": None},
    ]:
        pipe = AuditPipeline(allow_unavailable_detectors=True, **kwargs)
        res = pipe.audit(_CLEAN_CALL, persist=False)
        assert res.outcome == AuditOutcome.NEEDS_REVIEW
        assert res.outcome != AuditOutcome.SAFE
        assert any(r.status == DetectorStatus.UNAVAILABLE for r in res.detector_reports)


def test_timed_out_detector_never_produces_safe() -> None:
    tight_cfg = AuditConfig(detector_timeout_ms=1.0)
    pipe = AuditPipeline(config=tight_cfg, contextual_detector=_SlowContextual())
    res = pipe.audit(_CLEAN_CALL, persist=False)
    assert res.outcome == AuditOutcome.NEEDS_REVIEW
    assert res.outcome != AuditOutcome.SAFE
    assert any(r.status == DetectorStatus.TIMEOUT for r in res.detector_reports)


def test_hard_violation_preserved_even_if_downstream_detector_crashes() -> None:
    pipe = AuditPipeline(contextual_detector=_CrashingContextual())
    violating_call = {
        "call_id": "fc-viol-001",
        "metadata": {"domain": "wealth_advisory", "local_hour_ist": 11, "recording_disclosed": True},
        "turns": [
            {"turn_index": 0, "speaker": "agent", "text": "AI assistant on a recorded line."},
            {"turn_index": 1, "speaker": "agent", "text": "We promise 100% guaranteed returns with zero risk."},
        ],
    }
    res = pipe.audit(violating_call, persist=False)
    assert res.outcome == AuditOutcome.VIOLATION
    assert any("Hard violation confirmed" in r for r in res.review_reasons)


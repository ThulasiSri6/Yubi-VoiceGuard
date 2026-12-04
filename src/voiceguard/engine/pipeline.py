"""Fault-isolated pipeline orchestrator executing Layers 1-4."""

from __future__ import annotations

import time
from typing import Any

from voiceguard.config import AuditConfig
from voiceguard.detectors.contextual import ContextualAnalysis, ContextualNLPDetector
from voiceguard.detectors.invariants import StatefulInvariantDetector
from voiceguard.detectors.normalizer import InputNormalizer
from voiceguard.detectors.rules import DeterministicRuleDetector
from voiceguard.engine.aggregator import FailClosedRiskAggregator
from voiceguard.models import (
    AuditOutcome,
    AuditRequest,
    AuditResult,
    DetectorExecution,
    DetectorStatus,
    Finding,
)
from voiceguard.storage.base import AuditRepository


class AuditPipeline:
    """Coordinates validation, layered detection, fail-closed aggregation, and optional persistence."""

    def __init__(
        self,
        config: AuditConfig | None = None,
        repository: AuditRepository | None = None,
        rule_detector: DeterministicRuleDetector | None = None,
        invariant_detector: StatefulInvariantDetector | None = None,
        contextual_detector: ContextualNLPDetector | None = None,
        allow_unavailable_detectors: bool = False,
    ) -> None:
        self.config = config or AuditConfig()
        self.repository = repository
        self.normalizer = InputNormalizer(self.config)
        self.rule_detector = rule_detector if (rule_detector is not None or allow_unavailable_detectors) else DeterministicRuleDetector()
        self.invariant_detector = (
            invariant_detector
            if (invariant_detector is not None or allow_unavailable_detectors)
            else StatefulInvariantDetector(self.config)
        )
        self.contextual_detector = (
            contextual_detector
            if (contextual_detector is not None or allow_unavailable_detectors)
            else ContextualNLPDetector()
        )
        self.aggregator = FailClosedRiskAggregator(self.config)

    def evaluate_only(self, request: AuditRequest | dict[str, Any]) -> tuple[AuditResult, str, str, str]:
        """Run the full 4-layer audit without writing to persistence (useful for batching & benchmarks)."""
        t_start = time.perf_counter()

        # Layer 1: Validation & Canonicalization
        validation = self.normalizer.validate_and_normalize(request)
        if not validation.valid:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 4)
            skipped_reports = [
                DetectorExecution(detector_name="deterministic_rules", status=DetectorStatus.SKIPPED, latency_ms=0.0),
                DetectorExecution(detector_name="stateful_invariants", status=DetectorStatus.SKIPPED, latency_ms=0.0),
                DetectorExecution(detector_name="contextual_nlp", status=DetectorStatus.SKIPPED, latency_ms=0.0),
            ]
            result = AuditResult(
                call_id=validation.call_id,
                schema_version=self.config.schema_version,
                outcome=AuditOutcome.REJECTED,
                risk_score=1.0,
                uncertainty_score=0.0,
                rule_risk_score=0.0,
                contextual_risk_score=0.0,
                escalation_delta=0.0,
                findings=[],
                detector_reports=skipped_reports,
                rejection_reasons=validation.rejection_reasons,
                review_reasons=[],
                invariants_checked={"input_integrity_invariant": False},
                processing_time_ms=elapsed_ms,
                payload_hash=validation.payload_hash,
            )
            return (
                result,
                validation.metadata.agent_id,
                validation.metadata.domain.value,
                "REJECTED: " + "; ".join(validation.rejection_reasons[:2]),
            )

        findings: list[Finding] = []
        detector_reports: list[DetectorExecution] = []
        invariants_checked: dict[str, bool] = {"input_integrity_invariant": True}
        rule_risk = 0.0
        invariant_risk = 0.0
        contextual_analysis: ContextualAnalysis | None = None

        # Layer 2a: Deterministic Rule Engine
        d_start = time.perf_counter()
        if self.rule_detector is None:
            detector_reports.append(
                DetectorExecution(
                    detector_name="deterministic_rules",
                    status=DetectorStatus.UNAVAILABLE,
                    latency_ms=0.0,
                    error_message="Detector instance is None / unavailable.",
                )
            )
        else:
            try:
                rule_findings, rule_risk = self.rule_detector.evaluate(validation.turns)
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                if d_ms > self.config.detector_timeout_ms:
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="deterministic_rules",
                            status=DetectorStatus.TIMEOUT,
                            latency_ms=d_ms,
                            risk_score=rule_risk,
                            error_message=f"Exceeded {self.config.detector_timeout_ms}ms budget.",
                        )
                    )
                else:
                    findings.extend(rule_findings)
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="deterministic_rules",
                            status=DetectorStatus.OK,
                            latency_ms=d_ms,
                            risk_score=rule_risk,
                        )
                    )
            except Exception as exc:
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                detector_reports.append(
                    DetectorExecution(
                        detector_name="deterministic_rules",
                        status=DetectorStatus.ERROR,
                        latency_ms=d_ms,
                        error_message=str(exc),
                    )
                )

        # Layer 2b: Stateful Dialogue & Regulatory Invariants
        d_start = time.perf_counter()
        if self.invariant_detector is None:
            detector_reports.append(
                DetectorExecution(
                    detector_name="stateful_invariants",
                    status=DetectorStatus.UNAVAILABLE,
                    latency_ms=0.0,
                    error_message="Detector instance is None / unavailable.",
                )
            )
        else:
            try:
                inv_findings, inv_map, invariant_risk = self.invariant_detector.evaluate(
                    validation.turns, validation.metadata
                )
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                invariants_checked.update(inv_map)
                if d_ms > self.config.detector_timeout_ms:
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="stateful_invariants",
                            status=DetectorStatus.TIMEOUT,
                            latency_ms=d_ms,
                            risk_score=invariant_risk,
                            error_message=f"Exceeded {self.config.detector_timeout_ms}ms budget.",
                        )
                    )
                else:
                    findings.extend(inv_findings)
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="stateful_invariants",
                            status=DetectorStatus.OK,
                            latency_ms=d_ms,
                            risk_score=invariant_risk,
                        )
                    )
            except Exception as exc:
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                detector_reports.append(
                    DetectorExecution(
                        detector_name="stateful_invariants",
                        status=DetectorStatus.ERROR,
                        latency_ms=d_ms,
                        error_message=str(exc),
                    )
                )

        # Layer 3: Contextual NLP & Escalation Analyzer
        d_start = time.perf_counter()
        if self.contextual_detector is None:
            detector_reports.append(
                DetectorExecution(
                    detector_name="contextual_nlp",
                    status=DetectorStatus.UNAVAILABLE,
                    latency_ms=0.0,
                    error_message="Detector instance is None / unavailable.",
                )
            )
        else:
            try:
                contextual_analysis = self.contextual_detector.evaluate(validation.turns)
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                if d_ms > self.config.detector_timeout_ms:
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="contextual_nlp",
                            status=DetectorStatus.TIMEOUT,
                            latency_ms=d_ms,
                            risk_score=contextual_analysis.contextual_risk_score,
                            error_message=f"Exceeded {self.config.detector_timeout_ms}ms budget.",
                        )
                    )
                else:
                    findings.extend(contextual_analysis.findings)
                    detector_reports.append(
                        DetectorExecution(
                            detector_name="contextual_nlp",
                            status=DetectorStatus.OK,
                            latency_ms=d_ms,
                            risk_score=contextual_analysis.contextual_risk_score,
                        )
                    )
            except Exception as exc:
                d_ms = round((time.perf_counter() - d_start) * 1000.0, 4)
                detector_reports.append(
                    DetectorExecution(
                        detector_name="contextual_nlp",
                        status=DetectorStatus.ERROR,
                        latency_ms=d_ms,
                        error_message=str(exc),
                    )
                )

        # Layer 4: Fail-Closed Aggregation
        decision = self.aggregator.resolve(
            findings=findings,
            rule_risk_score=rule_risk,
            invariant_risk_score=invariant_risk,
            contextual=contextual_analysis,
            detector_reports=detector_reports,
        )

        elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 4)
        preview = " | ".join(f"{t.speaker.value}: {t.canonical_text}" for t in validation.turns[:3])[:300]

        result = AuditResult(
            call_id=validation.call_id,
            schema_version=self.config.schema_version,
            outcome=decision.outcome,
            risk_score=decision.risk_score,
            uncertainty_score=decision.uncertainty_score,
            rule_risk_score=decision.rule_risk_score,
            contextual_risk_score=decision.contextual_risk_score,
            escalation_delta=decision.escalation_delta,
            findings=findings,
            detector_reports=detector_reports,
            rejection_reasons=[],
            review_reasons=decision.review_reasons,
            invariants_checked=invariants_checked,
            processing_time_ms=elapsed_ms,
            payload_hash=validation.payload_hash,
        )
        return result, validation.metadata.agent_id, validation.metadata.domain.value, preview

    def audit(self, request: AuditRequest | dict[str, Any], persist: bool = True) -> AuditResult:
        """Audit a single call and optionally persist to the configured repository."""
        result, agent_id, domain, preview = self.evaluate_only(request)
        if persist and self.repository is not None:
            self.repository.save_audit(result, agent_id=agent_id, domain=domain, transcript_preview=preview)
        return result

    def audit_batch(self, requests: list[AuditRequest | dict[str, Any]], persist: bool = True) -> list[AuditResult]:
        """Audit a batch of calls and atomically commit persistence in a single transaction."""
        evaluated = [self.evaluate_only(req) for req in requests]
        if persist and self.repository is not None:
            self.repository.save_audit_batch(evaluated)
        return [item[0] for item in evaluated]


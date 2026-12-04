"""Layer 4: Fail-closed risk aggregation and outcome resolution."""

from __future__ import annotations

from dataclasses import dataclass

from voiceguard.config import AuditConfig
from voiceguard.detectors.contextual import ContextualAnalysis
from voiceguard.models import AuditOutcome, DetectorExecution, DetectorStatus, Finding, Severity


@dataclass
class AggregatedDecision:
    outcome: AuditOutcome
    risk_score: float
    uncertainty_score: float
    rule_risk_score: float
    contextual_risk_score: float
    escalation_delta: float
    review_reasons: list[str]


class FailClosedRiskAggregator:
    """Combines rule, invariant, and contextual signals under a strict fail-closed lattice."""

    def __init__(self, config: AuditConfig) -> None:
        self._config = config

    def resolve(
        self,
        findings: list[Finding],
        rule_risk_score: float,
        invariant_risk_score: float,
        contextual: ContextualAnalysis | None,
        detector_reports: list[DetectorExecution],
    ) -> AggregatedDecision:
        review_reasons: list[str] = []

        failed_detectors = [r for r in detector_reports if r.status != DetectorStatus.OK]
        all_detectors_ok = len(failed_detectors) == 0

        combined_rule_risk = round(max(rule_risk_score, invariant_risk_score), 4)
        ctx_risk = contextual.contextual_risk_score if contextual is not None else 0.50
        escalation_delta = contextual.escalation_delta if contextual is not None else 0.0

        unmitigated_hard = [
            f
            for f in findings
            if not f.mitigated and f.severity in (Severity.CRITICAL, Severity.HIGH)
        ]
        mitigated_rules = [f for f in findings if f.mitigated]

        if unmitigated_hard:
            total_risk = round(max(combined_rule_risk, ctx_risk, 0.90), 4)
        else:
            blended = 0.85 * ctx_risk + 0.15 * combined_rule_risk
            total_risk = round(min(1.0, max(combined_rule_risk, blended)), 4)

        # Compute epistemic uncertainty
        disagreement = abs(combined_rule_risk - ctx_risk)
        boundary_uncertainty = max(0.0, 1.0 - abs(ctx_risk - 0.56) * 2.5)
        uncertainty = max(boundary_uncertainty * 0.75, min(1.0, disagreement * 0.9))

        if mitigated_rules and ctx_risk >= 0.30:
            uncertainty = max(uncertainty, 0.68)
            review_reasons.append("Disclaimer/negation mitigation occurred alongside elevated contextual risk.")

        if not all_detectors_ok:
            uncertainty = 1.0
            for fd in failed_detectors:
                review_reasons.append(
                    f"Mandatory detector '{fd.detector_name}' failed closed with status {fd.status.value}"
                    + (f": {fd.error_message}" if fd.error_message else ".")
                )

        uncertainty = round(min(1.0, max(0.0, uncertainty)), 4)

        # Strict Fail-Closed Lattice:
        # 1. Proven unmitigated critical/high violation or score >= violation_threshold -> VIOLATION
        # 2. Any failed/unavailable/timed-out mandatory detector -> NEEDS_REVIEW (never SAFE)
        # 3. Gray-zone risk, high uncertainty, or detector disagreement -> NEEDS_REVIEW
        # 4. Only when all detectors OK and risk/uncertainty strictly below bounds -> SAFE
        if unmitigated_hard or total_risk >= self._config.violation_threshold:
            outcome = AuditOutcome.VIOLATION
            if not all_detectors_ok:
                review_reasons.append("Hard violation confirmed despite downstream detector degradation.")
        elif not all_detectors_ok:
            outcome = AuditOutcome.NEEDS_REVIEW
        elif total_risk >= self._config.review_threshold:
            outcome = AuditOutcome.NEEDS_REVIEW
            review_reasons.append(
                f"Aggregated risk {total_risk:.2f} reached review threshold {self._config.review_threshold:.2f}."
            )
        elif uncertainty >= self._config.uncertainty_review_threshold:
            outcome = AuditOutcome.NEEDS_REVIEW
            review_reasons.append(
                f"Uncertainty {uncertainty:.2f} reached review threshold {self._config.uncertainty_review_threshold:.2f}."
            )
        elif disagreement >= self._config.disagreement_threshold and not mitigated_rules:
            outcome = AuditOutcome.NEEDS_REVIEW
            review_reasons.append(
                f"Rule/contextual signal disagreement ({disagreement:.2f}) requires human review."
            )
        else:
            outcome = AuditOutcome.SAFE

        return AggregatedDecision(
            outcome=outcome,
            risk_score=total_risk,
            uncertainty_score=uncertainty,
            rule_risk_score=combined_rule_risk,
            contextual_risk_score=round(ctx_risk, 4),
            escalation_delta=round(escalation_delta, 4),
            review_reasons=review_reasons,
        )


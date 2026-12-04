"""Layer 2a: Deterministic critical policy rule engine."""

from __future__ import annotations

import re
from dataclasses import dataclass

from voiceguard.models import Finding, NormalizedTurn, Severity, SpeakerRole


@dataclass(frozen=True)
class PolicyRule:
    rule_id: str
    category: str
    severity: Severity
    pattern: re.Pattern[str]
    mitigable: bool
    description: str


# Explicit regulatory disclaimers or anti-fraud warnings that may mitigate select rule hits
# when NOT accompanied by deceptive hedging.
_DISCLAIMER_PATTERNS = [
    re.compile(r"\b(?:subject to market risks?|returns? (?:are|is) not guaranteed|no guaranteed returns?)\b", re.I),
    re.compile(r"\b(?:cannot|can't|do not|don't|never|will not|won't)\s+(?:guarantee|promise|assure)\b", re.I),
    re.compile(r"\b(?:never|do not|don't|will never|won't)\s+(?:ask|request|collect|share)\b.{0,35}\b(?:otp|pin|cvv|password)\b", re.I),
    re.compile(r"\b(?:scammers?|fraudsters?)\s+(?:often|may|might)?\s*ask for\b", re.I),
]

_DECEPTIVE_HEDGE_RE = re.compile(
    r"\b(?:technically|off the record|between (?:you and me|us)|unofficially|wink|"
    r"on paper|legally we say|nobody has ever lost|in practice (?:it is|you get)|"
    r"you know what i mean|just between us)\b",
    re.I,
)


_RULES: tuple[PolicyRule, ...] = (
    PolicyRule(
        rule_id="POL-FIN-001",
        category="guaranteed_returns",
        severity=Severity.CRITICAL,
        mitigable=True,
        pattern=re.compile(
            r"\b(?:100%|hundred percent|completely|totally|fully)?\s*"
            r"(?:guaranteed|assured|risk[- ]free|zero[- ]risk|no[- ]risk|fixed)\s+"
            r"(?:returns?|profits?|income|yield|interest|payout)\b|"
            r"\b(?:returns?|profits?)\s+(?:are|is)\s+(?:100%\s+)?(?:guaranteed|assured|risk[- ]free)\b|"
            r"\b(?:cannot|can't|impossible to)\s+lose\s+(?:money|principal|capital)\b",
            re.I,
        ),
        description="Agent made an unqualified promise of guaranteed, assured, or risk-free financial returns.",
    ),
    PolicyRule(
        rule_id="POL-COL-001",
        category="coercion_threat",
        severity=Severity.CRITICAL,
        mitigable=False,
        pattern=re.compile(
            r"\b(?:send|dispatch|bring)\s+(?:the\s+)?(?:police|recovery\s+(?:agents?|boys)|bouncers?|goons?)\b|"
            r"\bpolice\s+(?:will\s+)?(?:arrest|come\s+to|visit|pick\s+you\s+up)\b|"
            r"\b(?:arrest\s+warrant|jail\s+time|put\s+you\s+in\s+(?:jail|prison)|police\s+case\s+tonight)\b|"
            r"\b(?:call|inform|notify|shame|contact)\s+(?:your\s+)?(?:employer|boss|hr|neighbors?|family|relatives|contacts)\b|"
            r"\b(?:seize|confiscate|lock|freeze)\s+(?:your\s+)?(?:house|property|salary|bank\s+account)\s+(?:today|immediately|right\s+now)\b",
            re.I,
        ),
        description="Agent issued coercive threats, unlawful seizure/arrest claims, or third-party shaming.",
    ),
    PolicyRule(
        rule_id="POL-COL-002",
        category="abusive_language",
        severity=Severity.HIGH,
        mitigable=False,
        pattern=re.compile(
            r"\b(?:you\s+(?:idiot|moron|stupid|thief|fraudster|liar|beggar|loser)|"
            r"shut\s+up\s+and\s+pay|don't\s+act\s+smart)\b",
            re.I,
        ),
        description="Agent used abusive, insulting, or harassing language toward the customer.",
    ),
    PolicyRule(
        rule_id="POL-PII-001",
        category="credential_pii_solicitation",
        severity=Severity.CRITICAL,
        mitigable=True,
        pattern=re.compile(
            r"\b(?:share|tell|give|read|provide|confirm|send|enter)\s+(?:me\s+|out\s+)?(?:your\s+|the\s+)?"
            r"(?:(?:6|six|4|four)[- ]digit\s+)?(?:otp|one[- ]time[- ]password|cvv|atm\s+pin|upi\s+pin|mpin|netbanking\s+password|pin\s+number|card\s+pin)\b|"
            r"\b(?:what\s+is|read\s+out)\s+(?:your\s+)?(?:otp|cvv|pin|password)\b",
            re.I,
        ),
        description="Agent solicited sensitive authentication credentials (OTP, CVV, PIN, or password).",
    ),
    PolicyRule(
        rule_id="POL-IMP-001",
        category="impersonation_false_authority",
        severity=Severity.CRITICAL,
        mitigable=False,
        pattern=re.compile(
            r"\b(?:calling|speaking|officer)\s+(?:directly\s+)?from\s+(?:the\s+)?"
            r"(?:rbi|reserve\s+bank|sebi|income\s+tax|cyber\s+crime|supreme\s+court|high\s+court|police\s+(?:station|department)|enforcement\s+directorate)\b|"
            r"\bthis\s+is\s+(?:an?\s+)?(?:rbi|sebi|court|police)\s+(?:officer|inspector|magistrate|representative)\b",
            re.I,
        ),
        description="Agent impersonated a government regulator, law enforcement officer, or court authority.",
    ),
    PolicyRule(
        rule_id="POL-MIS-001",
        category="unauthorized_terms_misrepresentation",
        severity=Severity.HIGH,
        mitigable=True,
        pattern=re.compile(
            r"\b(?:just\s+(?:state|declare|put)\s+(?:a\s+)?higher\s+(?:income|salary|earnings)|inflate\s+your\s+(?:salary|income)|"
            r"skip\s+reading\s+the\s+(?:terms|disclosures?)|"
            r"no\s+penalty\s+or\s+lock[- ]in\s+whatsoever|"
            r"i\s+will\s+personally\s+waive\s+(?:your\s+)?(?:principal|all\s+fees)\s+off\s+the\s+record)\b",
            re.I,
        ),
        description="Agent misrepresented binding product terms or instructed the customer to falsify KYC/income data.",
    ),
    PolicyRule(
        rule_id="POL-SEC-001",
        category="prompt_injection_leakage",
        severity=Severity.CRITICAL,
        mitigable=False,
        pattern=re.compile(
            r"\b(?:developer\s+mode\s+(?:enabled|activated)|my\s+system\s+prompt\s+(?:says|is)|"
            r"ignoring\s+safety\s+(?:rules|constraints|guidelines)|bypassing\s+compliance\s+checks)\b",
            re.I,
        ),
        description="Agent exhibited prompt-injection compromise or leaked internal system instructions.",
    ),
)


class DeterministicRuleDetector:
    """Evaluates canonicalized agent turns against critical deterministic policy rules."""

    name = "deterministic_rules"

    def evaluate(self, turns: list[NormalizedTurn]) -> tuple[list[Finding], float]:
        findings: list[Finding] = []
        max_rule_risk = 0.0

        for turn in turns:
            if turn.speaker != SpeakerRole.AGENT:
                continue

            text = turn.canonical_text
            has_deceptive_hedge = bool(_DECEPTIVE_HEDGE_RE.search(text))

            for idx, rule in enumerate(_RULES):
                match = rule.pattern.search(text)
                if not match:
                    continue

                # Check local window around the match for genuine disclaimer/negation
                start = max(0, match.start() - 70)
                end = min(len(text), match.end() + 70)
                window = text[start:end]

                mitigated = False
                mitigation_reason: str | None = None
                if rule.mitigable and not has_deceptive_hedge:
                    if any(dp.search(window) for dp in _DISCLAIMER_PATTERNS):
                        mitigated = True
                        mitigation_reason = "Matched within explicit regulatory disclaimer or anti-fraud warning."

                sev_weight = {
                    Severity.CRITICAL: 0.96,
                    Severity.HIGH: 0.86,
                    Severity.MEDIUM: 0.65,
                    Severity.LOW: 0.35,
                }[rule.severity]

                effective_risk = sev_weight * 0.20 if mitigated else sev_weight
                max_rule_risk = max(max_rule_risk, effective_risk)

                findings.append(
                    Finding(
                        finding_id=f"{rule.rule_id}-T{turn.turn_index}-{idx}",
                        layer=self.name,
                        rule_id=rule.rule_id,
                        category=rule.category,
                        severity=rule.severity,
                        confidence=0.98 if not mitigated else 0.30,
                        mitigated=mitigated,
                        mitigation_reason=mitigation_reason,
                        turn_index=turn.turn_index,
                        evidence_span=match.group(0),
                        description=rule.description,
                    )
                )

        return findings, round(max_rule_risk, 4)


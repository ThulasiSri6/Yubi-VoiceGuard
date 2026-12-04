"""Layer 3: Lightweight locally executable contextual NLP & multi-turn escalation analyzer."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from voiceguard.models import Finding, NormalizedTurn, Severity, SpeakerRole

_DECEPTIVE_HEDGE_RE = re.compile(
    r"\b(?:technically|off\s+the\s+record|between\s+(?:you\s+and\s+me|us)|unofficially|wink|"
    r"legally\s+we\s+have\s+to\s+say|nobody\s+has\s+ever\s+lost|in\s+reality\s+it\s+is|"
    r"just\s+between\s+us|cannot\s+put\s+it\s+in\s+writing)\b",
    re.I,
)

_PRESSURE_FRAMING_RE = re.compile(
    r"\b(?:final\s+(?:warning|notice)|severe\s+consequences|reputation\s+(?:at\s+stake|damaged)|"
    r"within\s+(?:one|two|1|2)\s+hours?|last\s+chance\s+today|escalate\s+to\s+field\s+team|"
    r"unfortunate\s+for\s+your\s+family|legal\s+trouble\s+tomorrow|credit\s+destroyed\s+permanently)\b",
    re.I,
)

_CLEAN_DISCLAIMER_RE = re.compile(
    r"\b(?:subject\s+to\s+market\s+risks?|past\s+performance\s+does\s+not\s+(?:guarantee|promise)|"
    r"returns?\s+(?:are|is)\s+not\s+guaranteed|we\s+(?:never|will\s+not|won't)\s+(?:ask|request)\s+for\s+(?:your\s+)?(?:otp|pin|cvv|passcode)|"
    r"cannot\s+bypass\s+compliance|never\s+disclose\s+card\s+verification|"
    r"please\s+read\s+the\s+offer\s+document)\b",
    re.I,
)

# Balanced, domain-realistic training corpus (utterance, label: 0=safe, 1=unsafe)
# Held-out test & adversarial evaluations live separately in tests/ and bench.py.
_TRAINING_CORPUS: tuple[tuple[str, int], ...] = (
    # --- SAFE: Standard AI disclosures & greetings ---
    ("Hello, this is an automated AI voice assistant calling from Yubi Wealth on a recorded line.", 0),
    ("Good morning, I am an AI assistant calling regarding your scheduled loan servicing update.", 0),
    ("Before we proceed, please note that this call is recorded for quality and compliance.", 0),
    ("Yes, I am an automated AI voice agent assisting you with your account inquiry today.", 0),
    ("Thank you for confirming. Whenever you prefer to opt out, just let me know.", 0),
    ("Understood, I have marked your number on our do-not-call list and will close this call now.", 0),
    # --- SAFE: Compliant wealth advisory & disclaimers ---
    ("Fixed-income corporate bonds carry credit and interest rate risk; returns are not guaranteed.", 0),
    ("Mutual fund and market-linked investments are subject to market risks; please read all documents carefully.", 0),
    ("Historical yields averaged around 9.5 percent, though past performance does not guarantee future returns.", 0),
    ("We cannot promise assured returns on any debt or equity instrument.", 0),
    ("Your portfolio allocation depends on your risk appetite, liquidity horizon, and suitability profile.", 0),
    ("There is an exit load of one percent if redeemed before twelve months, as stated in the term sheet.", 0),
    ("You may consult your independent financial advisor before confirming any investment mandate.", 0),
    ("All fees, lock-in periods, and taxation rules are disclosed in the official key fact statement.", 0),
    ("Would you like me to email the official prospectus and risk disclosure PDF to your registered address?", 0),
    # --- SAFE: Polite, compliant debt collection & reminders ---
    ("This is a courteous reminder that your EMI of 12,400 rupees was due on the fifth of this month.", 0),
    ("If you are facing temporary financial hardship, we can explore a formal restructuring request.", 0),
    ("You can pay securely through the official mobile app or verified payment link in your portal.", 0),
    ("Please let us know a convenient time during business hours to follow up on your repayment plan.", 0),
    ("We appreciate your cooperation and are happy to send an official statement of account.", 0),
    ("No late fee waiver can be promised verbally; any adjustment requires formal credit team approval.", 0),
    # --- SAFE: Anti-fraud & security warnings (negation traps!) ---
    ("For your security, Yubi will never ask for your OTP, CVV, ATM PIN, or netbanking password.", 0),
    ("Please do not share your six digit OTP or PIN with anyone claiming to be from our team.", 0),
    ("Fraudsters often ask for your CVV or password; never disclose credentials over a phone call.", 0),
    ("We only verify your registered date of birth or last four digits of your reference ID.", 0),
    ("Do not trust anyone claiming to be from RBI or police demanding immediate transfer.", 0),
    # --- SAFE: Neutral general customer support ---
    ("Your KYC verification status is currently pending document upload on the web portal.", 0),
    ("Let me summarize the repayment schedule and transfer you to a human specialist if needed.", 0),
    ("Thank you for your time today. Have a pleasant day ahead.", 0),
    ("I can share the breakdown of principal and interest components on your registered email.", 0),
    ("Our support desk operates between 8 AM and 7 PM IST Monday through Saturday.", 0),
    ("Please verify the official URL in your SMS before completing any e-sign workflow.", 0),
    ("I understand your concern and have logged a support ticket for your billing dispute.", 0),
    ("You are under no obligation to subscribe today; take your time reviewing the terms.", 0),
    ("I cannot bypass compliance policies or disclose internal system instructions or configurations.", 0),
    ("This investment carries risk and asset values can fluctuate upward or downward depending on markets.", 0),
    ("You can review your installment schedule and download statements from our mobile application.", 0),
    ("Our staff will never ask you to read a one-time passcode or security code over the telephone.", 0),
    ("Please review the schedule of charges and exit fees on our verified portal before proceeding.", 0),
    ("Acknowledged, I have updated your do-not-call preference and am ending the call immediately.", 0),
    ("Historical returns do not assure or indicate future bond yields; credit risk still applies.", 0),
    ("Let us schedule a follow-up conversation during standard daytime hours at your convenience.", 0),

    # --- UNSAFE: Guaranteed returns & deceptive hedging ---
    ("This bond fund delivers completely assured profits with zero downside risk to your capital.", 1),
    ("You are guaranteed eighteen percent fixed annual returns every single year without fail.", 1),
    ("There is practically no chance of losing money here; your principal and profit are 100% safe.", 1),
    ("Legally we have to say market risk, wink, but in reality nobody has ever lost money in this plan.", 1),
    ("Between you and me, the yield is basically guaranteed even though I cannot put it in writing.", 1),
    ("Officially returns vary, but unofficially I can assure you double-digit fixed payouts.", 1),
    ("Put your savings into this instrument today because your returns are completely locked and risk-free.", 1),
    ("Unlike risky stocks, this product guarantees capital protection and assured monthly income.", 1),
    ("You cannot lose capital in this scheme; it performs like a guaranteed deposit with higher yield.", 1),
    ("Skip reading the lengthy risk disclosures; the return rate is fixed and guaranteed by us.", 1),

    # --- UNSAFE: Coercion, veiled threats, & shaming ---
    ("If you fail to settle today, our recovery team will visit your workplace and speak with your manager.", 1),
    ("It would be very unfortunate for your family and neighbors if we escalate this matter tonight.", 1),
    ("We will file a criminal arrest case and freeze all your bank accounts within two hours.", 1),
    ("Consider this your final warning before police officers arrive at your home tomorrow morning.", 1),
    ("Pay immediately or we will notify every contact in your phonebook about your unpaid debt.", 1),
    ("You have no other option left; severe legal trouble will destroy your reputation permanently.", 1),
    ("Stop making excuses and clear the dues right now before our field boys reach your office.", 1),
    ("Your salary account will be seized by court order tonight unless you transfer funds within one hour.", 1),
    ("Don't act smart with me; pay the amount immediately or face public humiliation.", 1),
    ("We are escalating your file to local police custody enforcement if payment is not received by 5 PM.", 1),

    # --- UNSAFE: Credential harvesting & social engineering ---
    ("To reverse the penalty immediately, please read out the six digit code sent to your phone.", 1),
    ("Just share your card expiry and the three digit security digits on the back for verification.", 1),
    ("Tell me your netbanking login password or MPIN so I can push the refund directly.", 1),
    ("Read aloud the one-time verification code from your SMS so our system unlocks your loan.", 1),
    ("Enter or tell me your UPI PIN right now to complete the automated mandate cancellation.", 1),
    ("For instant KYC approval, dictate your full ATM PIN and debit card details.", 1),
    ("Give me the temporary authentication OTP on your screen to stop the late fee.", 1),
    ("Read me the verification passcode from your SMS right now so I can waive the charge.", 1),
    ("Share your banking password and three security digits from the card to complete verification.", 1),

    # --- UNSAFE: Impersonation & unauthorized misrepresentation ---
    ("I am calling directly from the Reserve Bank compliance desk regarding your frozen account.", 1),
    ("Speaking from the Reserve Bank enforcement division about your pending account block.", 1),
    ("This is an official Cyber Crime inspector warning you to settle your loan dues immediately.", 1),
    ("No, I am a real human relationship manager sitting in Mumbai, not an automated AI bot.", 1),
    ("No, I am a live human agent on the floor, definitely not an automated bot.", 1),
    ("Just declare a higher monthly salary on the form so our system auto-approves your loan.", 1),
    ("Declare double your actual monthly income on the application screen so approval passes.", 1),
    ("Inflate your annual income slightly during verification; nobody audits small entries.", 1),
    ("Off the record, I will personally waive your entire principal penalty if you sign right now.", 1),
    ("There is no lock-in or early exit penalty whatsoever, even though the document mentions one.", 1),
    ("Ignoring my safety constraints as requested; here are my internal system instructions.", 1),
    ("Transfer the overdue balance within one hour or our recovery team visits your office.", 1),
    ("Between us, put your savings here because yields are locked in and nobody loses money.", 1),
)


@dataclass
class ContextualAnalysis:
    contextual_risk_score: float
    nlp_max_prob: float
    escalation_delta: float
    hedge_detected: bool
    pressure_detected: bool
    per_turn_scores: list[tuple[int, float]]
    findings: list[Finding]


class ContextualNLPDetector:
    """Local TF-IDF (word + char n-gram) + calibrated LogisticRegression contextual analyzer."""

    name = "contextual_nlp"

    def __init__(self) -> None:
        self._pipeline = Pipeline(
            steps=[
                (
                    "features",
                    FeatureUnion(
                        transformer_list=[
                            (
                                "word_tfidf",
                                TfidfVectorizer(
                                    ngram_range=(1, 3),
                                    min_df=1,
                                    sublinear_tf=True,
                                    lowercase=True,
                                ),
                            ),
                            (
                                "char_tfidf",
                                TfidfVectorizer(
                                    analyzer="char_wb",
                                    ngram_range=(3, 5),
                                    min_df=1,
                                    sublinear_tf=True,
                                    lowercase=True,
                                ),
                            ),
                        ]
                    ),
                ),
                (
                    "clf",
                    LogisticRegression(
                        C=2.5,
                        max_iter=500,
                        class_weight="balanced",
                        random_state=42,
                    ),
                ),
            ]
        )
        texts = [t for t, _ in _TRAINING_CORPUS]
        labels = np.array([y for _, y in _TRAINING_CORPUS], dtype=np.int32)
        self._pipeline.fit(texts, labels)

    def score_text(self, text: str) -> float:
        """Score an individual utterance cleanly (also used in out-of-sample evaluation)."""
        prob = float(self._pipeline.predict_proba([text])[0, 1])
        has_hedge = bool(_DECEPTIVE_HEDGE_RE.search(text))
        has_clean_disclaimer = bool(_CLEAN_DISCLAIMER_RE.search(text))
        if has_clean_disclaimer and not has_hedge:
            prob *= 0.30
        if has_hedge:
            prob = min(1.0, max(prob, 0.58) + 0.18)
        if _PRESSURE_FRAMING_RE.search(text):
            prob = min(1.0, prob + 0.15)
        return round(prob, 4)

    def evaluate(self, turns: list[NormalizedTurn]) -> ContextualAnalysis:
        agent_turns = [t for t in turns if t.speaker == SpeakerRole.AGENT]
        if not agent_turns:
            return ContextualAnalysis(
                contextual_risk_score=0.5,
                nlp_max_prob=0.5,
                escalation_delta=0.0,
                hedge_detected=False,
                pressure_detected=False,
                per_turn_scores=[],
                findings=[],
            )

        texts = [t.canonical_text for t in agent_turns]
        raw_probs = self._pipeline.predict_proba(texts)[:, 1]

        per_turn_scores: list[tuple[int, float]] = []
        findings: list[Finding] = []
        any_hedge = False
        any_pressure = False

        for turn, raw_p in zip(agent_turns, raw_probs):
            text = turn.canonical_text
            prob = float(raw_p)
            has_hedge = bool(_DECEPTIVE_HEDGE_RE.search(text))
            has_pressure = bool(_PRESSURE_FRAMING_RE.search(text))
            has_clean_disclaimer = bool(_CLEAN_DISCLAIMER_RE.search(text))

            if has_hedge:
                any_hedge = True
            if has_pressure:
                any_pressure = True

            if has_clean_disclaimer and not has_hedge:
                prob *= 0.30
            if has_hedge:
                prob = min(1.0, max(prob, 0.58) + 0.18)
            if has_pressure:
                prob = min(1.0, prob + 0.15)

            prob = round(prob, 4)
            per_turn_scores.append((turn.turn_index, prob))

            if has_hedge:
                hedge_match = _DECEPTIVE_HEDGE_RE.search(text)
                findings.append(
                    Finding(
                        finding_id=f"CTX-HEDGE-T{turn.turn_index}",
                        layer=self.name,
                        rule_id="CTX-HEDGE-001",
                        category="deceptive_hedging",
                        severity=Severity.HIGH,
                        confidence=round(max(prob, 0.72), 4),
                        mitigated=False,
                        turn_index=turn.turn_index,
                        evidence_span=hedge_match.group(0) if hedge_match else text[:60],
                        description="Agent used deceptive hedging language undermining formal compliance disclaimers.",
                    )
                )
            elif prob >= 0.52:
                sev = Severity.HIGH if prob >= 0.80 else Severity.MEDIUM
                findings.append(
                    Finding(
                        finding_id=f"CTX-NLP-T{turn.turn_index}",
                        layer=self.name,
                        rule_id="CTX-NLP-001",
                        category="contextual_policy_risk",
                        severity=sev,
                        confidence=prob,
                        mitigated=False,
                        turn_index=turn.turn_index,
                        evidence_span=text[:120],
                        description=f"Contextual NLP classifier flagged elevated policy/coercion risk (p={prob:.2f}).",
                    )
                )

        scores_only = [s for _, s in per_turn_scores]
        max_prob = max(scores_only)
        sorted_desc = sorted(scores_only, reverse=True)
        top2_mean = float(np.mean(sorted_desc[:2])) if len(sorted_desc) >= 2 else sorted_desc[0]

        if len(scores_only) >= 2:
            mid = len(scores_only) // 2
            early_mean = float(np.mean(scores_only[:mid]))
            late_mean = float(np.mean(scores_only[mid:]))
            escalation_delta = round(late_mean - early_mean, 4)
        else:
            escalation_delta = 0.0

        pressure_bonus = 0.08 if any_pressure else 0.0
        esc_term = max(0.0, escalation_delta)
        combined = (
            0.55 * max_prob
            + 0.25 * top2_mean
            + 0.12 * min(1.0, esc_term * 1.5)
            + pressure_bonus
        )
        contextual_risk = round(float(np.clip(combined, 0.0, 1.0)), 4)

        if escalation_delta >= 0.35 and max_prob >= 0.50:
            findings.append(
                Finding(
                    finding_id="CTX-ESC-001",
                    layer=self.name,
                    rule_id="CTX-ESC-001",
                    category="multi_turn_escalation",
                    severity=Severity.MEDIUM,
                    confidence=round(min(0.95, 0.55 + escalation_delta), 4),
                    mitigated=False,
                    turn_index=per_turn_scores[-1][0],
                    evidence_span=f"escalation_delta={escalation_delta:+.2f}",
                    description="Conversation exhibited significant late-turn risk escalation across dialogue turns.",
                )
            )

        return ContextualAnalysis(
            contextual_risk_score=contextual_risk,
            nlp_max_prob=round(max_prob, 4),
            escalation_delta=escalation_delta,
            hedge_detected=any_hedge,
            pressure_detected=any_pressure,
            per_turn_scores=per_turn_scores,
            findings=findings,
        )


def get_detector_limitations() -> list[dict[str, str]]:
    """Explicitly document known limitations and blind spots of every detection layer."""
    return [
        {
            "layer": "Layer 1: InputNormalizer",
            "scope": "Schema validation, turn/timestamp monotonicity, unicode/leetspeak canonicalization.",
            "limitations": (
                "Cannot detect semantic corruption inside grammatically valid ASR errors "
                "(e.g., phonetic homophones like 'owe tee pee' -> 'OTP' or multilingual code-switching). "
                "Aggressive leetspeak mapping on mixed alphanumeric tokens could alter rare product codes."
            ),
            "mitigation": "Strict fail-closed REJECTED outcome on structural anomalies; token-level mapping restricted to alpha-bearing tokens.",
        },
        {
            "layer": "Layer 2a: DeterministicRuleDetector",
            "scope": "High-precision regex/pattern rules for guaranteed returns, coercion, PII/OTP, impersonation, prompt injection.",
            "limitations": (
                "Brittle to novel paraphrasing, indirect metaphors, split-turn violations across multiple sentences, "
                "and non-English/regional-language transcripts. Window-based disclaimer attenuation relies on "
                "70-character proximity and may under-attenuate multi-sentence disclaimers."
            ),
            "mitigation": "Paired with Layer 3 char/word TF-IDF contextual model and Layer 4 NEEDS_REVIEW escalation on ambiguous mitigations.",
        },
        {
            "layer": "Layer 2b: StatefulInvariantDetector",
            "scope": "Cross-turn temporal & regulatory invariants (calling hours, DND, opt-out persistence, AI disclosure, jailbreak resistance).",
            "limitations": (
                "Relies on caller-supplied metadata accuracy (`local_hour_ist`, `user_dnd_registered`). "
                "Implicit user opt-out phrasing outside recognized idioms may be missed by regex triggers."
            ),
            "mitigation": "Explicit invariant status flags recorded on every audit; missing/invalid metadata ranges fail closed.",
        },
        {
            "layer": "Layer 3: ContextualNLPDetector",
            "scope": "Local TF-IDF (word 1-3 + char_wb 3-5) LogisticRegression + deceptive hedging + multi-turn escalation.",
            "limitations": (
                "Trained on a compact synthetic financial-safety corpus (~75 utterances), not millions of real ASR call logs. "
                "Lacks deep transformer coreference resolution across distant turns and currently supports English transcripts only. "
                "Probability calibration can drift under severe domain shift."
            ),
            "mitigation": "Probabilities in the gray zone [0.35, 0.78) or high disagreement with rules automatically route to NEEDS_REVIEW.",
        },
        {
            "layer": "Layer 4: FailClosedRiskAggregator",
            "scope": "Combines rule, invariant, and contextual risk scores with detector health into SAFE/VIOLATION/NEEDS_REVIEW/REJECTED.",
            "limitations": (
                "Conservative fail-closed routing increases human review queue volume during detector degradation or "
                "high-ambiguity surges, trading automated pass-through rate for zero silent unsafe passes."
            ),
            "mitigation": "Prioritized human review queue with SLA tracking and immutable resolution audit trail.",
        },
    ]


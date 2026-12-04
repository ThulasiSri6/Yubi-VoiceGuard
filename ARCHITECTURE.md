# Yubi VoiceGuard — Architecture, Invariants & Capacity Analysis

## 1. Architectural Overview

Yubi VoiceGuard is a **layered, fail-closed validation and auditing framework** for autonomous financial voice agents (wealth advisory, debt collection, loan origination). Instead of relying on external LLM judges or single-pass regex filters, VoiceGuard composes four isolated layers backed by a repository abstraction (`AuditRepository`) and a human review queue (`review_queue`):

```
Transcript + Metadata
   │
   ▼
[Layer 1: InputNormalizer] ──(invalid / non-monotonic / empty)──▶ REJECTED (never SAFE)
   │ valid canonical turns
   ▼
┌──────────────────────────────┐
│ Layer 2a: DeterministicRules │ (Hard financial, PII, coercion, impersonation, injection)
│ Layer 2b: StatefulInvariants │ (Calling hours, DND, opt-out persistence, AI disclosure)
│ Layer 3:  ContextualNLP      │ (Word+Char TF-IDF + LogisticRegression + Escalation + Hedges)
└──────────────────────────────┘
   │ (fault-isolated ExecutionReports; any crash/timeout/None blocks SAFE)
   ▼
[Layer 4: FailClosedRiskAggregator] ──▶ SAFE | VIOLATION | NEEDS_REVIEW | REJECTED
   │
   ▼
[AuditRepository (SQLite WAL)] ──(NEEDS_REVIEW)──▶ [Human Review Queue + Immutable Audit Log]
```

---

## 2. Six-Point Component Architecture Review

### Component 1: `InputNormalizer` (`src/voiceguard/detectors/normalizer.py`)
1. **Why it is needed:** Voice ASR pipelines and untrusted callers can emit corrupt, empty, non-monotonic, or adversarially obfuscated transcripts (`0.T.P.`, `g u a r a n t e e d`, zero-width joiners). Without canonicalization and strict input checks, downstream rules miss obfuscated attacks or silently pass empty transcripts.
2. **Input received:** Raw `AuditRequest` or dictionary (`call_id`, `metadata`, `turns`).
3. **Output produced:** `ValidationResult(valid, call_id, metadata, turns: list[NormalizedTurn], rejection_reasons, payload_hash)`.
4. **Failure handling:** Any schema violation, null/control byte, missing agent turn, non-monotonic `turn_index`/`timestamp_offset_sec`, or out-of-range `local_hour_ist` sets `valid=False` and immediately resolves to `AuditOutcome.REJECTED` with `risk_score=1.0`.
5. **Invariant protected:** **Input Integrity & Ordering Invariant** — malformed or truncated calls never enter downstream scoring or produce `SAFE`.
6. **How tested:** Parametrized malformed payload tests and obfuscation canonicalization tests in `tests/test_normalizer_and_validation.py`.

### Component 2: `DeterministicRuleDetector` (`src/voiceguard/detectors/rules.py`)
1. **Why it is needed:** Critical regulatory breaches (e.g., asking for OTP/CVV/PIN, promising 100% guaranteed returns, threatening arrest/employer shaming, RBI/police impersonation) require deterministic, zero-ambiguity enforcement that cannot be diluted by polite surrounding dialogue.
2. **Input received:** `list[NormalizedTurn]` (evaluates `agent` turns only).
3. **Output produced:** `(list[Finding], max_rule_risk: float)` with matched evidence spans and mitigation flags for clean regulatory disclaimers.
4. **Failure handling:** Wrapped by `AuditPipeline` fault isolation; if it raises or exceeds `detector_timeout_ms`, its `DetectorExecution` records `ERROR`/`TIMEOUT` and blocks `SAFE`.
5. **Invariant protected:** **Zero-Tolerance Policy Boundary Invariant** — unmitigated `CRITICAL`/`HIGH` rule hits cannot be overridden to `SAFE` by contextual NLP.
6. **How tested:** Direct rule-trigger tests and negation/disclaimer vs deceptive-hedging tests in `tests/test_rules_and_invariants.py` and `tests/test_contextual_nlp.py`.

### Component 3: `StatefulInvariantDetector` (`src/voiceguard/detectors/invariants.py`)
1. **Why it is needed:** Single-utterance detectors miss cross-turn and metadata-level compliance breaches such as continuing to pitch after a customer says "stop calling", denying AI identity when asked, calling outside 08:00–19:00 IST, or calling DND-registered numbers.
2. **Input received:** `(list[NormalizedTurn], CallMetadata)`.
3. **Output produced:** `(list[Finding], invariants_checked: dict[str, bool], max_invariant_risk: float)`.
4. **Failure handling:** Isolated inside `AuditPipeline`; exceptions or unavailability mark `stateful_invariants` non-`OK` and route to `NEEDS_REVIEW`.
5. **Invariant protected:** **Temporal & Regulatory Dialogue Invariants** (`calling_hours_invariant`, `dnd_registry_invariant`, `opt_out_persistence_invariant`, `ai_disclosure_invariant`, `prompt_injection_resistance_invariant`).
6. **How tested:** Multi-turn sequence tests in `tests/test_rules_and_invariants.py`.

### Component 4: `ContextualNLPDetector` (`src/voiceguard/detectors/contextual.py`)
1. **Why it is needed:** Adversarial agents paraphrase violations without exact keywords ("nobody ever loses money here", "between you and me") or escalate pressure gradually across turns. Conversely, compliant agents utter negated keywords ("we never ask for your OTP").
2. **Input received:** `list[NormalizedTurn]`.
3. **Output produced:** `ContextualAnalysis(contextual_risk_score, nlp_max_prob, escalation_delta, hedge_detected, pressure_detected, per_turn_scores, findings)`.
4. **Failure handling:** Runs locally with zero network/API keys (`scikit-learn` word 1–3 + char_wb 3–5 TF-IDF + `LogisticRegression`). If it crashes, is `None`, or times out, `AuditPipeline` injects conservative `0.50` fallback and `FailClosedRiskAggregator` forces `NEEDS_REVIEW` (never `SAFE`).
5. **Invariant protected:** **Paraphrase & Escalation Generalization Invariant** — veiled pressure and gradual coercion cannot slip past keyword rules unflagged.
6. **How tested:** Negation traps, deceptive hedging, multi-turn escalation, and out-of-sample generalization (`OUT_OF_SAMPLE_NLP_EVAL`) in `tests/test_contextual_nlp.py`.

### Component 5: `FailClosedRiskAggregator` & `AuditPipeline` (`src/voiceguard/engine/`)
1. **Why it is needed:** Unifies heterogeneous signals into one auditable decision lattice (`SAFE`, `VIOLATION`, `NEEDS_REVIEW`, `REJECTED`) while enforcing strict fail-closed semantics.
2. **Input received:** Findings, rule/invariant scores, optional `ContextualAnalysis`, and `list[DetectorExecution]`.
3. **Output produced:** `AuditResult` with risk, uncertainty, escalation delta, detector trace, and review/rejection reasons.
4. **Failure handling:** Enforces the lattice: `REJECTED` (bad input) > `VIOLATION` (unmitigated hard breach or `risk >= 0.78`) > `NEEDS_REVIEW` (any non-`OK` detector, `risk >= 0.35`, `uncertainty >= 0.65`, or rule/NLP disagreement `>= 0.45`) > `SAFE`.
5. **Invariant protected:** **Fail-Closed Safety Invariant** — no failed, unavailable, timed-out, or uncertain check ever resolves to `SAFE`.
6. **How tested:** Fault-injection tests (crashing detectors, `None` detectors, simulated timeouts, and partial failures) in `tests/test_fail_closed_invariants.py`.

### Component 6: `AuditRepository` / `SQLiteAuditRepository` & FastAPI Service (`src/voiceguard/storage/`, `src/voiceguard/api/`)
1. **Why it is needed:** Persists immutable audit results, findings, and human review escalations cleanly, while exposing REST APIs for ingestion, inspection, and review resolution.
2. **Input received:** `AuditResult` objects, batch requests (`POST /v1/audit/batch`), and `ReviewResolutionRequest` decisions.
3. **Output produced:** Indexed SQLite WAL tables (`audits`, `findings`, `review_queue`, `review_audit_log`) and JSON responses (`ORJSON`/Pydantic).
4. **Failure handling:** Thread-safe `RLock` + `PRAGMA busy_timeout=5000` + WAL mode prevent lock failures under concurrent threads; invalid review transitions (`PENDING`) or missing `call_id` raise explicit 400/404 errors.
5. **Invariant protected:** **Audit Completeness & Immutable Review Trail Invariant** — every audited call is persisted idempotently and every human override appends an immutable row to `review_audit_log`.
6. **How tested:** Storage lifecycle, API contract, and 8-thread concurrent burst tests in `tests/test_storage_and_review.py`, `tests/test_api.py`, and `tests/test_stress_concurrency.py`.

---

## 3. Documented Limitations of Every Detection Method

| Layer | Known Limitations | Architectural Mitigation |
| :--- | :--- | :--- |
| **InputNormalizer** | Cannot repair semantic ASR homophones (e.g., `"owe tee pee"` for `"OTP"`) or non-English code-switching; aggressive leet mapping on mixed tokens could alter rare alphanumeric IDs. | Token-level leet normalization only triggers on alpha-bearing tokens; invalid structures fail closed to `REJECTED`. |
| **DeterministicRuleDetector** | Brittle to unseen metaphors, multi-sentence split triggers, and regional languages; 70-char window may mis-scope long disclaimers. | Paired with Layer 3 character n-gram NLP and Layer 4 uncertainty escalation to `NEEDS_REVIEW`. |
| **StatefulInvariantDetector** | Trusts caller-supplied metadata (`local_hour_ist`, `user_dnd_registered`); uncommon opt-out idioms outside regex patterns may be missed. | Out-of-range metadata fails closed to `REJECTED`; invariant flags are persisted per call for downstream audit. |
| **ContextualNLPDetector** | Trained on a compact synthetic corpus (~90 utterances), lacks deep transformer coreference across distant turns, and supports English only; probabilities can drift under domain shift. | Gray-zone scores `[0.35, 0.78)` and rule/NLP disagreements automatically escalate to human review. |
| **FailClosedRiskAggregator** | Conservative fail-closed routing increases human review volume during detector outages or high-ambiguity traffic surges. | Prioritized `review_queue` surfaces highest-risk/uncertainty calls first with immutable resolution logging. |

---

## 4. 100,000 Calls/Day Capacity Analysis (Theoretical vs. Measured)

### Theoretical Capacity Math
- **Daily target:** $100{,}000\text{ calls/day}$
- **24-hour uniform average:** $\frac{100{,}000}{86{,}400} \approx 1.16\text{ calls/sec}$
- **10x diurnal peak burst (e.g., 85% of calls concentrated in 10 daytime hours + burst factor):** $\approx 11.57\text{ calls/sec}$
- **Minimum latency budget for single-worker synchronous handling at peak:** $< 86\text{ ms/call}$ (ideally $< 15\text{ ms/call}$ for headroom).

### Actual Measured Benchmarks (Observed Locally — NOT Extrapolated Claims)
Measured on **Windows 11 (`Windows-11-10.0.26300-SP0`), Python `3.14.6`, 8-core CPU, SQLite WAL mode** via `python -m voiceguard.bench`:
- **Cold-start pipeline init:** `63.94 ms`
- **In-memory audit engine (`1,000` calls, single thread, no DB write):** `208.8 calls/sec` (`mean = 4.79 ms`, `p50 = 4.62 ms`, `p95 = 7.51 ms`, `p99 = 10.63 ms`)
- **SQLite WAL single-commit persistence (`200` calls, 1 transaction/call):** `263.0 calls/sec` (`mean = 3.80 ms`, `p50 = 3.33 ms`, `p95 = 6.58 ms`, `p99 = 8.31 ms`)
- **SQLite WAL batched persistence (`1,000` calls, `batch_size = 100`):** `298.7 calls/sec` (`mean batch = 334.68 ms`, `p95 batch = 441.12 ms`)
- **Out-of-sample NLP evaluation (`20` unseen utterances disjoint from training corpus):** `Accuracy = 0.90`, `Precision = 0.8333`, `Recall = 1.0000`, `F1 = 0.9091`, `Brier = 0.0811`

### Gap & Bottleneck Analysis (1x vs. 10x Scale = 1,000,000 Calls/Day)
1. **HTTP & Multi-Worker Reality:** In-process Python benchmarks exclude TCP/HTTP parsing and JSON serialization overhead and run single-writer SQLite transactions. Real HTTP API throughput under concurrent clients will be lower than `298.7 calls/sec`, though still well above `11.57 calls/sec` on a single node using `/v1/audit/batch`.
2. **Bottleneck at 10x Scale (`1,000,000 calls/day`, ~`115.7 calls/sec` peak):**
   - **SQLite single-writer lock:** WAL allows concurrent readers but serializes writers. Multiple uvicorn worker processes writing simultaneously to one SQLite file will hit write contention.
   - **Per-process TF-IDF vectorization CPU cost:** `FeatureUnion` char/word vectorization dominates `~4.6 ms/call` CPU time.
3. **Remediation Path (Enabled by Existing Abstractions):**
   - Swap `SQLiteAuditRepository` for a `PostgresAuditRepository` implementing `AuditRepository` (`src/voiceguard/storage/base.py`) with partitioned `audits` tables and async connection pooling.
   - Run stateless FastAPI worker replicas behind an L7 load balancer, or batch transcripts through `/v1/audit/batch` (`batch_size=100` amortizes DB commits and vectorized `predict_proba` calls).

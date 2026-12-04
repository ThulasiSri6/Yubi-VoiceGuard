# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Thulasi Sri S  
**Roll Number:** 2023103508  
**Institution:** College of Engineering Guindy, Anna University  
**GitHub Repository Link:** https://github.com/ThulasiSri6/Yubi-VoiceGuard  
**Target Commit Hash:** 95f5729e132a2ee98a54907ad2bd0b44b2bc9b47

---

## 1. Problem Definition

Autonomous financial voice agents handling **100,000 calls/day** introduce risks such as guaranteed-return claims, OTP/PIN solicitation, impersonation, off-hour calls (08:00–19:00 IST), and ignored opt-outs. Keyword filters struggle with obfuscation and negation, while external LLM judges introduce cost and reliability concerns.

**Yubi VoiceGuard** receives transcripts and call metadata from upstream voice agents and audits them through a local, deterministic, fail-closed pipeline without external API keys.

## 2. Solution Approach with Use Case

Upstream voice agents submit transcripts and metadata through `POST /v1/audit` or `POST /v1/audit/batch`. VoiceGuard processes each call through four layers:

1. **Layer 1 – InputNormalizer:** Validates schema, timestamps, and turn order. Handles zero-width characters, spaced text, and leetspeak such as `0.T.P.`. Invalid inputs are rejected.
2. **Layer 2 – DeterministicRuleDetector + StatefulInvariantDetector:** Detects critical policy violations, calling-hour violations, DND, opt-out persistence, AI disclosure issues, and jailbreak attempts.
3. **Layer 3 – ContextualNLPDetector:** Uses local word (1,3) and character (3,5) TF-IDF features with Logistic Regression to identify contextual risks, deceptive hedging, and escalation.
4. **Layer 4 – FailClosedRiskAggregator:** Combines detector results and assigns `SAFE`, `VIOLATION`, `NEEDS_REVIEW`, or `REJECTED`. Uncertain cases enter the human review queue.

## 3. User Interface Design

The React + Vite dashboard provides:
- KPI cards and latency metrics.
- Transcript simulator with adversarial presets.
- Human Review Queue with `MARKED_SAFE`, `CONFIRMED_VIOLATION`, and `REJECTED` actions.
- Audit history and review inspection.
- Detector limitations.

## 4. System Architecture & Technical Approach

The system uses fail-closed risk aggregation:

- Critical or high-severity rule violations force `VIOLATION`.
- Contextual risk considers turn probabilities, escalation, and pressure indicators.
- Combined risk:

  `R_total = max(R_rule, 0.85*R_ctx + 0.15*R_rule)`

- Uncertainty and disagreement thresholds determine review or rejection.

`AuditRepository` separates auditing from SQLite storage. `SQLiteAuditRepository` uses WAL mode, locking, indexes, and batched commits.

## 5. Invariants, Concurrency & Edge Conditions

Verified through **32 automated tests**:

1. **Fail-Closed:** Crashed, missing, or timed-out detectors cannot produce `SAFE`.
2. **Input Integrity:** Invalid or non-monotonic inputs are rejected.
3. **Zero-Dilution and Negation:** Critical violations cannot be diluted by polite turns; genuine disclaimers are handled appropriately.
4. **Temporal and Opt-Out:** Post-opt-out pitching, DND calls, and off-hour collection are detected.
5. **Concurrency:** Eight-thread stress tests preserve record parity.

## 6. Empirical Benchmarks & Performance Metrics

Measured on Windows 11, Python 3.14.6, 8-core CPU, and SQLite WAL:

- Cold-start: **63.94 ms**
- In-memory (1,000 calls): **208.8 calls/sec**; P50 4.62 ms, P95 7.51 ms, P99 10.63 ms.
- SQLite single-commit (200 calls): **263 calls/sec**.
- SQLite batched-100 (1,000 calls): **298.7 calls/sec**.
- Out-of-sample NLP (20 disjoint utterances): Accuracy 0.90, Precision 0.8333, Recall 1.00, F1 0.9091, Brier 0.0811.

The 100,000 calls/day target equals 1.16 calls/sec on average and 11.57 calls/sec at 10x peak. These are local benchmarks, not production load-test results.

## 7. Trade-Off Analysis & Scalability Limits

SQLite WAL simplifies deployment but limits horizontal write scaling. At higher loads, single-writer contention and per-call TF-IDF processing may become bottlenecks.

Future improvements include PostgreSQL, connection pooling, table partitioning, stateless FastAPI replicas, and batch processing.

## 8. AI Assistance Audit Log

**AI Tools Used:**
- **Google Antigravity (Gemini 4 Hydrogen):** Used for code generation, frontend and backend implementation, debugging, and test creation.
- **ChatGPT (GPT-6):** Used for requirement analysis, architecture discussions, troubleshooting, and validation guidance.

**Diagnosed Bugs & Fixes:**

1. **Obfuscation Ordering:** `_SPACED_LETTERS_RE` in `normalizer.py` initially matched only `[a-zA-Z]` before leetspeak translation, missing `"0.T.P."`. Fixed with `(?<![a-zA-Z0-9])` boundaries and `alpha_count >= 2` so `"1.0.0"` stays intact while `"0.T.P."` normalizes to `"otp."`.

2. **Python 3.14 Windows `anyio` Deadlock:** Sync FastAPI routes and `TestClient` stalled in `socket._fallback_socketpair` (found via `faulthandler`). Fixed using `async def` routes/deps and `ASGITestClient` over `httpx.ASGITransport`.

3. **Review Sync Gap:** `resolve_review()` updated `review_queue.status` without updating `audits.outcome`, leaving KPIs stale; fixed by updating both tables atomically.

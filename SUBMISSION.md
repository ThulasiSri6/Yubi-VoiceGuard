# SUBMISSION.md

# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Thulasi Sri S  
**Roll Number:** 2023103508  
**Institution:** College of Engineering Guindy, Anna University  
**GitHub Repository Link:** https://github.com/ThulasiSri6/Yubi-VoiceGuard  
**Target Commit Hash:** 831ad691177d7200af09fca1c0c00be93437b041

---

## 1. Problem Definition
Autonomous financial voice agents targeting **100,000 calls/day** create severe regulatory and safety risks: guaranteed-return claims, coercive collection, OTP/CVV/PIN solicitation, RBI/police impersonation, off-hour calling (`08:00–19:00 IST`), ignored opt-outs, and deceptive hedging. Naive keyword filters fail on obfuscation and negation traps, while external LLM judges are costly, slow, and prone to fail-open errors. **Yubi VoiceGuard** receives text transcripts and call metadata from upstream autonomous voice agents and audits them locally through a deterministic, fail-closed pipeline with zero external API keys.

## 2. Solution Approach with Use Case
1. Upstream voice agents submit transcripts and metadata via `POST /v1/audit` or `POST /v1/audit/batch`.
2. **Layer 1 (`InputNormalizer`)** validates schema integrity, turn/timestamp monotonicity, and canonicalizes zero-width, spaced, and leetspeak obfuscation (`0.T.P.`, `g u a r a n t e e d`). Malformed inputs fail to `REJECTED`.
3. **Layer 2 (`DeterministicRuleDetector` + `StatefulInvariantDetector`)** checks critical policy rules and cross-turn invariants (calling hours, DND, opt-out persistence, AI disclosure, jailbreak resistance).
4. **Layer 3 (`ContextualNLPDetector`)** runs a local `scikit-learn` word `(1,3)` + char `(3,5)` TF-IDF `LogisticRegression` model with disclaimer attenuation, deceptive-hedging detection, and multi-turn escalation tracking.
5. **Layer 4 (`FailClosedRiskAggregator`)** resolves `SAFE`, `VIOLATION`, `NEEDS_REVIEW`, or `REJECTED`. Uncertain or degraded cases enqueue into SQLite `review_queue` with an immutable `review_audit_log`.

**Decision Trade-Off:** Local TF-IDF + linear classification and invariant automata replace LLM judges, trading deep cross-sentence coreference for sub-5ms CPU latency, reproducibility, and fail-closed review.

## 3. User Interface Design
A React + Vite dashboard (`frontend/`) consumes `/v1/audit`, `/v1/demo/seed`, `/v1/reviews`, `/v1/metrics`, and `/v1/detectors/limitations` to provide: (1) KPI cards and latency percentiles, (2) a call simulator with adversarial presets, (3) a Human Review Queue (`MARKED_SAFE`, `CONFIRMED_VIOLATION`, `REJECTED`) updating `audits.outcome` while keeping resolved calls in audit history, (4) an audit inspector with `review_history`, and (5) per-layer limitations.

## 4. System Architecture & Technical Approach
Audit scoring uses a constrained fail-closed risk lattice:
- Unmitigated `CRITICAL`/`HIGH` rule or invariant breaches force `VIOLATION` (`risk >= 0.90`).
- Contextual risk combines turn probabilities and escalation:
  `R_ctx = clip(0.55*p_max + 0.25*p_top2 + 0.12*min(1, 1.5*max(0, Delta_esc)) + 0.08*I_pressure, 0, 1)`.
- Combined risk `R_total = max(R_rule, 0.85*R_ctx + 0.15*R_rule)` and uncertainty `U` resolve via `REJECTED > VIOLATION > NEEDS_REVIEW > SAFE` (`VIOLATION >= 0.78`, `NEEDS_REVIEW >= 0.35`, `U >= 0.65`, disagreement `>= 0.45`).
- `AuditRepository` decouples auditing from `SQLiteAuditRepository` (WAL mode, `RLock`, indexed tables, batched commits).

## 5. Invariants, Concurrency & Edge Conditions
Verified across 32 automated tests (`tests/`):
1. **Fail-Closed Detector Invariant:** Crashed, `None`, or timed-out detectors set `uncertainty = 1.0` and block `SAFE` (`tests/test_fail_closed_invariants.py`).
2. **Input Integrity:** Empty turns, null bytes, invalid hours, or non-monotonic indices/timestamps resolve to `REJECTED`.
3. **Zero-Dilution & Negation:** Critical violations cannot be diluted by polite turns; genuine disclaimers (`"never ask for OTP"`) pass unless paired with deceptive hedging.
4. **Temporal & Opt-Out Persistence:** Post-opt-out pitching, AI denial, DND calls, and off-hour collection trigger `VIOLATION`.
5. **Concurrent Determinism:** 8-thread bursts preserve 100% record parity (`tests/test_stress_concurrency.py`).

## 6. Empirical Benchmarks & Performance Metrics
Measured on **Windows 11 (`Python 3.14.6`, 8-core CPU, SQLite WAL)** via `python -m voiceguard.bench`:
- **Cold-start init:** `63.94 ms`
- **In-memory engine (`1,000` calls):** `208.8 calls/sec` (`p50 = 4.62 ms`, `p95 = 7.51 ms`, `p99 = 10.63 ms`)
- **SQLite single-commit (`200` calls):** `263.0 calls/sec` (`p50 = 3.33 ms`, `p95 = 6.58 ms`, `p99 = 8.31 ms`)
- **SQLite batched-100 (`1,000` calls):** `298.7 calls/sec` (`mean batch = 334.68 ms`)
- **Out-of-sample NLP (`20` disjoint utterances):** `Accuracy = 0.90`, `Precision = 0.8333`, `Recall = 1.0000`, `F1 = 0.9091`, `Brier = 0.0811`.
- **100k/day Note:** Production 100k calls/day has not been end-to-end load-tested; theoretically, `100,000 calls/day` (`1.16 calls/sec` avg, `11.57 calls/sec` at 10x peak) sits below measured batched throughput (`298.7 calls/sec`, excluding HTTP overhead).

## 7. Trade-Off Analysis & Scalability Limits
SQLite WAL prioritizes zero-infrastructure deployment over horizontal write scaling. At **10x load (`1,000,000 calls/day`, ~`115.7 calls/sec` peak)**, SQLite's single-writer lock across multi-worker processes and per-call TF-IDF vectorization become bottlenecks. Remediation: swap in `PostgresAuditRepository` behind `AuditRepository` with partitioned tables, connection pooling, and stateless FastAPI replicas using `/v1/audit/batch`.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Used:** Antigravity and ChatGPT.
- **Diagnosed Bugs & Fixes:**
  1. **Obfuscation Ordering:** `_SPACED_LETTERS_RE` in `normalizer.py` initially matched only `[a-zA-Z]` before leetspeak translation, missing `"0.T.P."`. Fixed with `(?<![a-zA-Z0-9])` boundaries and `alpha_count >= 2` so `"1.0.0"` stays intact while `"0.T.P."` normalizes to `"otp."`.
  2. **Python 3.14 Windows `anyio` Deadlock:** Sync FastAPI routes and `TestClient` stalled in `socket._fallback_socketpair` (found via `faulthandler`). Fixed using `async def` routes/deps and `ASGITestClient` over `httpx.ASGITransport`.
  3. **Review Sync Gap:** `resolve_review()` updated `review_queue.status` without updating `audits.outcome`, leaving KPIs stale; fixed by updating both tables atomically.

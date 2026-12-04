# SUBMISSION.md

**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Thulasi Sri S
**Institution & Roll Identifier:** College of Engineering Guindy, Anna University | 2023103508
**GitHub Repository Link:** https://github.com/ThulasiSri6/Yubi-VoiceGuard
**Target Commit Hash:** [To be filled after final commit]

---

## 1. Problem Definition
Autonomous financial voice agents operating at **100,000 calls/day** pose severe regulatory and consumer-safety risks: promising guaranteed returns, coercive debt collection, soliciting OTP/CVV/PINs, impersonating RBI/police, calling outside permitted hours (`08:00–19:00 IST`), ignoring opt-outs, and deceptive hedging. Naive keyword filters fail on obfuscation and negation traps, while external LLM judges are costly, slow, and prone to silent fail-open failures. **Yubi VoiceGuard** is a deterministic, lightweight, fail-closed auditing framework running locally without external API keys.

## 2. Solution Approach with Use Case
1. Transcripts and metadata arrive via `POST /v1/audit` or batched `POST /v1/audit/batch`.
2. **Layer 1 (`InputNormalizer`)** validates schema integrity, turn/timestamp monotonicity, and canonicalizes leetspeak/spaced obfuscation (`0.T.P.`, `g u a r a n t e e d`). Malformed payloads fail immediately to `REJECTED`.
3. **Layer 2 (`DeterministicRuleDetector` + `StatefulInvariantDetector`)** catches critical policy breaches and cross-turn invariants (calling hours, DND registry, opt-out persistence, AI disclosure, jailbreak resistance).
4. **Layer 3 (`ContextualNLPDetector`)** runs a local `scikit-learn` word+char TF-IDF `LogisticRegression` model with disclaimer attenuation, deceptive-hedging detection, and multi-turn escalation tracking.
5. **Layer 4 (`FailClosedRiskAggregator`)** resolves `SAFE`, `VIOLATION`, `NEEDS_REVIEW`, or `REJECTED`. Uncertain or degraded cases enqueue into SQLite `review_queue` for human resolution with an immutable `review_audit_log`.

**Decision Trade-Off:** We chose local TF-IDF + linear classification plus invariant automata over transformer/LLM judges, trading deep cross-sentence coreference for sub-5ms CPU latency, zero external keys, deterministic reproducibility, and fail-closed human escalation.

## 3. User Interface Design
A React + Vite dashboard (`frontend/`) consumes `/v1/audit`, `/v1/reviews`, `/v1/metrics`, and `/v1/detectors/limitations` to provide: (1) KPI cards and latency percentiles, (2) a live call simulator with adversarial presets, (3) a Human Review Queue (`CONFIRMED_VIOLATION`, `MARKED_SAFE`, `ESCALATED`), (4) an audit inspector with review history, and (5) per-layer documented limitations.

## 4. System Architecture & Technical Approach
We model audit scoring as a constrained fail-closed lattice:
- Unmitigated `CRITICAL`/`HIGH` rule or invariant breaches force `VIOLATION` (`risk >= 0.90`).
- Contextual risk combines calibrated turn probabilities and dialogue escalation:
  `R_ctx = clip(0.55*p_max + 0.25*p_top2 + 0.12*max(0, 1.5*Delta_esc) + 0.08*I_pressure, 0, 1)`.
- Total risk `R_total = max(R_rule, 0.85*R_ctx + 0.15*R_rule)` and uncertainty `U` resolve via strict precedence: `REJECTED > VIOLATION > NEEDS_REVIEW > SAFE`.
- `AuditRepository` decouples auditing from `SQLiteAuditRepository` (WAL mode, `RLock`, indexed tables, batched commits).

## 5. Invariants, Concurrency & Edge Conditions
Guaranteed non-negotiable invariants:
1. **Fail-Closed Detector Invariant:** Any crashed, `None`, or timed-out detector sets `uncertainty = 1.0` and blocks `SAFE` (`tests/test_fail_closed_invariants.py`).
2. **Input Integrity Invariant:** Empty turns, null bytes, invalid hours, or non-monotonic indices/timestamps resolve to `REJECTED`.
3. **Zero-Dilution Policy Invariant:** Unmitigated critical violations cannot be averaged out by polite turns.
4. **Temporal & Opt-Out Persistence:** Post-opt-out pitching, AI denial, DND calls, and off-hour collection trigger `VIOLATION`.
5. **Concurrent Determinism:** 8-thread stress bursts preserve 100% record parity (`tests/test_stress_concurrency.py`).

## 6. Empirical Benchmarks & Performance Metrics
Measured locally on **Windows 11 (`Python 3.14.6`, 8-core CPU, SQLite WAL)** via `python -m voiceguard.bench`:
- **Cold-start init:** `63.94 ms`
- **In-memory engine (`1,000` calls):** `208.8 calls/sec` (`p50 = 4.62 ms`, `p95 = 7.51 ms`, `p99 = 10.63 ms`)
- **SQLite WAL single-commit (`200` calls):** `263.0 calls/sec` (`p50 = 3.33 ms`, `p95 = 6.58 ms`, `p99 = 8.31 ms`)
- **SQLite WAL batched-100 (`1,000` calls):** `298.7 calls/sec` (`mean batch = 334.68 ms`)
- **Out-of-sample NLP (`20` disjoint utterances):** `Accuracy = 0.90`, `Precision = 0.8333`, `Recall = 1.0000`, `F1 = 0.9091`, `Brier = 0.0811`.
- **100k/day Comparison:** `100,000 calls/day` equals `1.16 calls/sec` average (`11.57 calls/sec` at 10x peak). Measured batched throughput (`298.7 calls/sec`) provides `25.8x` peak headroom, excluding HTTP network overhead.

## 7. Trade-Off Analysis & Scalability Limits
Single-file SQLite WAL prioritizes zero-infrastructure deployment over horizontal write scaling. At **10x scale (`1,000,000 calls/day`, ~`115.7 calls/sec` peak)**, SQLite's single-writer lock across multi-worker processes and per-call TF-IDF vectorization become bottlenecks. Remediation: implement `PostgresAuditRepository` behind `AuditRepository` with partitioned tables and stateless FastAPI worker replicas using `/v1/audit/batch`.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Used:** Antigravity AI coding assistant (Gemini 4 Hydrogen).
- **Diagnosed Bugs & Fixes:**
  1. **Obfuscation Ordering Defect:** In `normalizer.py`, `_SPACED_LETTERS_RE` initially matched only `[a-zA-Z]` before leetspeak translation, missing `"0.T.P."` due to numeric `"0"` and trailing `"."`. Fix: expanded boundaries (`(?<![a-zA-Z0-9])`) with `alpha_count >= 2` guard so `"1.0.0"` stays untouched while `"0.T.P."` normalizes to `"otp."`.
  2. **Python 3.14 Windows `anyio` Deadlock:** Sync FastAPI routes and `TestClient` stalled inside `anyio.to_thread.run_sync` / `socket._fallback_socketpair` on Windows Python 3.14. Diagnosed via `faulthandler`; converted routes/deps to `async def` and added `ASGITestClient` over `httpx.ASGITransport`.

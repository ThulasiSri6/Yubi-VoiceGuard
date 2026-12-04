# Yubi VoiceGuard — AI Voice Agent Safety & Invariant Verification

A lightweight, locally executable, fail-closed validation framework for auditing autonomous financial voice agents at **100,000 calls/day** scale against regulatory policy violations, stateful dialogue invariants, and contextual coercion risks.

---

## One-Command Execution Routine

Run the entire application end-to-end (dependency verification, SQLite initialization, FastAPI backend, 60-call sample & adversarial evaluation, React dashboard, and automatic browser launch) with **one single command**:

```powershell
python run_demo.py
```

### What `python run_demo.py` Does Automatically
1. **Dependency & Environment Check:** Verifies pinned Python packages ([requirements.txt](requirements.txt)) and React/Node packages (`frontend/`), installing missing packages or reporting clear setup errors.
2. **Backend Startup:** Launches the FastAPI service at `http://127.0.0.1:8000` and waits for `/health` readiness.
3. **Sample & Adversarial Evaluation:** Executes 60 mixed safe, policy-violation, gray-zone, and malformed calls through the 4-layer pipeline and verifies the fail-closed invariant (`SAFE` blocked when a detector is unavailable).
4. **Frontend Startup & Browser Launch:** Starts the React dashboard at `http://127.0.0.1:5173` and automatically opens it in your default browser with live audit results and the Human Review Queue populated.
5. **Clean Shutdown:** Pressing `Ctrl+C` terminates both the React frontend and FastAPI backend cleanly.

---

## 4-Layer Fail-Closed Architecture

1. **Layer 1 (`InputNormalizer`)**: Schema integrity, strict turn/timestamp monotonicity, unicode/zero-width/leetspeak canonicalization. Malformed inputs return `REJECTED` (never `SAFE`).
2. **Layer 2a (`DeterministicRuleDetector`)**: Critical rules for guaranteed returns, coercive threats, OTP/CVV/PIN solicitation, RBI/police impersonation, KYC falsification, and prompt-injection leakage.
3. **Layer 2b (`StatefulInvariantDetector`)**: Cross-turn and metadata invariants for allowed calling hours (`08:00–19:00 IST`), DND registry compliance, opt-out persistence, AI identity disclosure, and jailbreak resistance.
4. **Layer 3 (`ContextualNLPDetector`)**: Local `scikit-learn` TF-IDF (word 1–3 + char 3–5 n-grams) + calibrated `LogisticRegression`, negation/disclaimer scoping, deceptive-hedging detection, and multi-turn escalation tracking. No external LLM keys or paid APIs required.
5. **Layer 4 (`FailClosedRiskAggregator`)**: Resolves explicit outcomes (`SAFE`, `VIOLATION`, `NEEDS_REVIEW`, `REJECTED`). Any failed, unavailable, or timed-out detector blocks `SAFE` and routes to `NEEDS_REVIEW` (or preserves confirmed `VIOLATION`).

---

## Repository Layout (Yubi Architecture Standard)

```text
yubi-voiceguard/
├── README.md            # Architectural execution flow & one-command run instructions
├── SUBMISSION.md        # Problem definition, approach & technical write-up (<= 800 words)
├── Dockerfile           # Production container definition
├── pyproject.toml       # Pinned project metadata & dependencies
├── requirements.txt     # Exact pinned Python lockfile
├── run_demo.py          # Single-command end-to-end execution routine
├── ARCHITECTURE.md      # 6-point component review, limitations & 100k/day analysis
├── src/                 # Modular codebase (detectors, engine, storage, api, data, bench)
├── tests/               # Automated unit, edge-case, fail-closed, API & concurrency tests
└── frontend/            # React + Vite operational & human-review dashboard
```

---

## Automated Tests & Empirical Benchmarks

- **Automated Test Suite (32 tests):** `pytest -v` (inside `.venv`: `.\.venv\Scripts\pytest.exe -v`)
- **Measured Benchmarks** (`Windows 11`, `Python 3.14.6`, 8-core CPU, SQLite WAL via `python -m voiceguard.bench`):
  - **Theoretical 100,000 calls/day:** `1.16 calls/sec` (24h average) / `11.57 calls/sec` (10x peak burst)
  - **In-memory engine (1,000 calls):** `208.8–410.6 calls/sec` (`p50 = 2.33–4.62 ms`, `p95 = 3.44–7.51 ms`)
  - **SQLite WAL batched-100 (1,000 calls):** `298.7–355.4 calls/sec`
  - **Out-of-sample NLP (20 disjoint utterances):** `Accuracy = 0.90`, `Precision = 0.8333`, `Recall = 1.0000`, `F1 = 0.9091`, `Brier = 0.0811`

See [ARCHITECTURE.md](ARCHITECTURE.md) for the complete 6-point architectural review of every component, detector limitations, and 10x scalability remediation.

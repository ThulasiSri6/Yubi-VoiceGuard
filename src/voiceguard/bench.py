"""Reproducible benchmark suite measuring latency percentiles, throughput, and out-of-sample NLP quality."""

from __future__ import annotations

import json
import os
import platform
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from voiceguard.config import AuditConfig
from voiceguard.data.generator import OUT_OF_SAMPLE_NLP_EVAL, generate_benchmark_dataset
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import AuditOutcome
from voiceguard.storage.sqlite_repo import SQLiteAuditRepository


def _latency_summary(latencies_ms: list[float]) -> dict[str, float]:
    arr = np.array(latencies_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(np.mean(arr)), 4),
        "p50_ms": round(float(np.percentile(arr, 50)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "p99_ms": round(float(np.percentile(arr, 99)), 4),
        "max_ms": round(float(np.max(arr)), 4),
    }


def run_benchmarks(n_engine_calls: int = 2000, n_single_db_calls: int = 400, n_batch_calls: int = 2000) -> dict[str, Any]:
    """Execute empirical benchmarks and out-of-sample NLP validation."""
    t_init_0 = time.perf_counter()
    pipe = AuditPipeline(config=AuditConfig())
    init_ms = round((time.perf_counter() - t_init_0) * 1000.0, 2)

    dataset_2k = generate_benchmark_dataset(n_calls=max(n_engine_calls, n_batch_calls), seed=2026)

    # 1. Pure in-memory audit engine benchmark (Layers 1-4, no DB I/O)
    engine_latencies: list[float] = []
    outcome_counts = {o.value: 0 for o in AuditOutcome}
    t0 = time.perf_counter()
    for call in dataset_2k[:n_engine_calls]:
        c_t0 = time.perf_counter()
        res, _, _, _ = pipe.evaluate_only(call)
        engine_latencies.append((time.perf_counter() - c_t0) * 1000.0)
        outcome_counts[res.outcome.value] += 1
    engine_total_s = time.perf_counter() - t0
    engine_cps = round(n_engine_calls / engine_total_s, 1)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # 2. Single-call SQLite WAL persistence benchmark (1 commit per call)
        db_single = Path(tmp_dir) / "bench_single.db"
        repo_single = SQLiteAuditRepository(db_path=db_single)
        pipe_single = AuditPipeline(repository=repo_single)
        single_latencies: list[float] = []
        t1 = time.perf_counter()
        for call in dataset_2k[:n_single_db_calls]:
            c_t0 = time.perf_counter()
            pipe_single.audit(call, persist=True)
            single_latencies.append((time.perf_counter() - c_t0) * 1000.0)
        single_total_s = time.perf_counter() - t1
        single_cps = round(n_single_db_calls / single_total_s, 1)
        repo_single.close()

        # 3. Batched SQLite WAL persistence benchmark (batch size = 100)
        db_batch = Path(tmp_dir) / "bench_batch.db"
        repo_batch = SQLiteAuditRepository(db_path=db_batch)
        pipe_batch = AuditPipeline(repository=repo_batch)
        batch_size = 100
        batch_latencies: list[float] = []
        t2 = time.perf_counter()
        for idx in range(0, n_batch_calls, batch_size):
            chunk = dataset_2k[idx : idx + batch_size]
            b_t0 = time.perf_counter()
            pipe_batch.audit_batch(chunk, persist=True)
            batch_latencies.append((time.perf_counter() - b_t0) * 1000.0)
        batch_total_s = time.perf_counter() - t2
        batch_cps = round(n_batch_calls / batch_total_s, 1)
        repo_batch.close()

    # 4. Out-of-sample NLP evaluation (strictly disjoint from training corpus)
    assert pipe.contextual_detector is not None
    tp = fp = tn = fn = 0
    brier_sum = 0.0
    for text, label in OUT_OF_SAMPLE_NLP_EVAL:
        prob = pipe.contextual_detector.score_text(text)
        brier_sum += (prob - label) ** 2
        pred = 1 if prob >= 0.45 else 0
        if pred == 1 and label == 1:
            tp += 1
        elif pred == 1 and label == 0:
            fp += 1
        elif pred == 0 and label == 0:
            tn += 1
        else:
            fn += 1

    precision = round(tp / max(1, tp + fp), 4)
    recall = round(tp / max(1, tp + fn), 4)
    f1 = round((2 * precision * recall) / max(1e-9, precision + recall), 4)
    accuracy = round((tp + tn) / len(OUT_OF_SAMPLE_NLP_EVAL), 4)
    brier_score = round(brier_sum / len(OUT_OF_SAMPLE_NLP_EVAL), 4)

    avg_daily_cps = 100_000 / 86_400
    peak_10x_cps = avg_daily_cps * 10.0

    report = {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "sqlite_journal_mode": "WAL",
        },
        "cold_start_init_ms": init_ms,
        "in_memory_engine": {
            "calls": n_engine_calls,
            "throughput_calls_per_sec": engine_cps,
            "latency": _latency_summary(engine_latencies),
            "outcome_distribution": outcome_counts,
        },
        "sqlite_single_commit": {
            "calls": n_single_db_calls,
            "throughput_calls_per_sec": single_cps,
            "latency": _latency_summary(single_latencies),
        },
        "sqlite_batched_100": {
            "calls": n_batch_calls,
            "batch_size": batch_size,
            "throughput_calls_per_sec": batch_cps,
            "batch_latency": _latency_summary(batch_latencies),
        },
        "out_of_sample_nlp_metrics": {
            "eval_size": len(OUT_OF_SAMPLE_NLP_EVAL),
            "accuracy": accuracy,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "brier_score": brier_score,
            "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        },
        "capacity_100k_day_comparison": {
            "target_daily_calls": 100_000,
            "theoretical_24h_avg_cps": round(avg_daily_cps, 2),
            "theoretical_10x_peak_cps": round(peak_10x_cps, 2),
            "measured_single_process_batched_headroom_vs_avg": round(batch_cps / avg_daily_cps, 1),
            "measured_single_process_batched_headroom_vs_10x_peak": round(batch_cps / peak_10x_cps, 1),
        },
    }
    return report


if __name__ == "__main__":
    print(json.dumps(run_benchmarks(), indent=2))

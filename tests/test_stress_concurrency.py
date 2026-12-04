"""Concurrency & stress tests verifying SQLite WAL thread safety and outcome determinism."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from voiceguard.data.generator import generate_benchmark_dataset
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.storage.sqlite_repo import SQLiteAuditRepository


def test_concurrent_audit_burst_preserves_all_records_and_determinism(
    pipeline: AuditPipeline,
    repo: SQLiteAuditRepository,
) -> None:
    calls = generate_benchmark_dataset(n_calls=120, seed=99)

    # Reference sequential outcomes (without persistence)
    expected = {c["call_id"]: pipeline.evaluate_only(c)[0].outcome for c in calls}

    def _worker(chunk: list[dict]) -> None:
        pipeline.audit_batch(chunk, persist=True)

    chunks = [calls[i : i + 15] for i in range(0, len(calls), 15)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, chunks))

    metrics = repo.get_metrics()
    assert metrics["total_audits"] == len(calls)

    for cid, exp_outcome in expected.items():
        stored = repo.get_audit(cid)
        assert stored is not None
        assert stored["outcome"] == exp_outcome.value


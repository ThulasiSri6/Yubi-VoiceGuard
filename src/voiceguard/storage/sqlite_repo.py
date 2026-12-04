"""Thread-safe SQLite implementation of AuditRepository using WAL mode."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from voiceguard.models import AuditOutcome, AuditResult, ReviewResolutionRequest, ReviewStatus
from voiceguard.storage.base import AuditRepository


class ReviewNotFoundError(KeyError):
    """Raised when attempting to resolve a call_id not in the review queue."""


class InvalidReviewTransitionError(ValueError):
    """Raised when an invalid review decision is submitted."""


class SQLiteAuditRepository(AuditRepository):
    """SQLite-backed audit store optimized for local concurrency and batch writes."""

    def __init__(self, db_path: str | Path = "data/voiceguard.db") -> None:
        self._db_path_str = str(db_path)
        if self._db_path_str != ":memory:":
            Path(self._db_path_str).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self._db_path_str,
            check_same_thread=False,
            timeout=10.0,
        )
        self._conn.row_factory = sqlite3.Row
        self.initialize()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def initialize(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            if self._db_path_str != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audits (
                    call_id TEXT PRIMARY KEY,
                    outcome TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    uncertainty_score REAL NOT NULL,
                    rule_risk_score REAL NOT NULL,
                    contextual_risk_score REAL NOT NULL,
                    escalation_delta REAL NOT NULL,
                    payload_hash TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    processing_time_ms REAL NOT NULL,
                    transcript_preview TEXT NOT NULL,
                    findings_count INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
                    audited_at TEXT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS findings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    call_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    layer TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    mitigated INTEGER NOT NULL,
                    turn_index INTEGER,
                    FOREIGN KEY (call_id) REFERENCES audits(call_id) ON DELETE CASCADE
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS review_queue (
                    call_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    uncertainty_score REAL NOT NULL,
                    review_reasons_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    reviewer_id TEXT,
                    notes TEXT,
                    FOREIGN KEY (call_id) REFERENCES audits(call_id) ON DELETE CASCADE
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS review_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    call_id TEXT NOT NULL,
                    previous_status TEXT NOT NULL,
                    new_status TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    changed_at TEXT NOT NULL,
                    FOREIGN KEY (call_id) REFERENCES audits(call_id) ON DELETE CASCADE
                );
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_audits_outcome_time ON audits(outcome, audited_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_audits_audited_at ON audits(audited_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_findings_cat_sev ON findings(category, severity);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_findings_call_id ON findings(call_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_review_status_time ON review_queue(status, created_at DESC);")
            self._conn.commit()

    def health_check(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1;").fetchone()
            return True
        except sqlite3.Error:
            return False

    def _upsert_one_locked(
        self,
        cur: sqlite3.Cursor,
        result: AuditResult,
        agent_id: str,
        domain: str,
        transcript_preview: str,
    ) -> None:
        audited_iso = result.audited_at.isoformat()
        result_json = result.model_dump_json()

        cur.execute(
            """
            INSERT INTO audits (
                call_id, outcome, risk_score, uncertainty_score, rule_risk_score,
                contextual_risk_score, escalation_delta, payload_hash, agent_id, domain,
                processing_time_ms, transcript_preview, findings_count, result_json, audited_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(call_id) DO UPDATE SET
                outcome=excluded.outcome,
                risk_score=excluded.risk_score,
                uncertainty_score=excluded.uncertainty_score,
                rule_risk_score=excluded.rule_risk_score,
                contextual_risk_score=excluded.contextual_risk_score,
                escalation_delta=excluded.escalation_delta,
                payload_hash=excluded.payload_hash,
                agent_id=excluded.agent_id,
                domain=excluded.domain,
                processing_time_ms=excluded.processing_time_ms,
                transcript_preview=excluded.transcript_preview,
                findings_count=excluded.findings_count,
                result_json=excluded.result_json,
                audited_at=excluded.audited_at;
            """,
            (
                result.call_id,
                result.outcome.value,
                result.risk_score,
                result.uncertainty_score,
                result.rule_risk_score,
                result.contextual_risk_score,
                result.escalation_delta,
                result.payload_hash,
                agent_id,
                domain,
                result.processing_time_ms,
                transcript_preview[:300],
                len(result.findings),
                result_json,
                audited_iso,
            ),
        )

        cur.execute("DELETE FROM findings WHERE call_id = ?;", (result.call_id,))
        if result.findings:
            cur.executemany(
                """
                INSERT INTO findings (
                    call_id, finding_id, layer, rule_id, category,
                    severity, confidence, mitigated, turn_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                [
                    (
                        result.call_id,
                        f.finding_id,
                        f.layer,
                        f.rule_id,
                        f.category,
                        f.severity.value,
                        f.confidence,
                        1 if f.mitigated else 0,
                        f.turn_index,
                    )
                    for f in result.findings
                ],
            )

        if result.outcome in (AuditOutcome.NEEDS_REVIEW, AuditOutcome.VIOLATION):
            reasons = result.review_reasons or [f.description for f in result.findings[:3]]
            initial_status = (
                ReviewStatus.PENDING.value
                if result.outcome == AuditOutcome.NEEDS_REVIEW
                else ReviewStatus.PENDING.value
            )
            # Only enqueue automatically for NEEDS_REVIEW; VIOLATION can still be reviewed if escalated manually,
            # or wait: enqueue NEEDS_REVIEW automatically so human queue stays focused on uncertain/high-risk cases.
            if result.outcome == AuditOutcome.NEEDS_REVIEW:
                cur.execute(
                    """
                    INSERT INTO review_queue (
                        call_id, status, risk_score, uncertainty_score,
                        review_reasons_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(call_id) DO UPDATE SET
                        status=CASE
                            WHEN review_queue.status = 'PENDING' THEN 'PENDING'
                            ELSE review_queue.status
                        END,
                        risk_score=excluded.risk_score,
                        uncertainty_score=excluded.uncertainty_score,
                        review_reasons_json=excluded.review_reasons_json;
                    """,
                    (
                        result.call_id,
                        initial_status,
                        result.risk_score,
                        result.uncertainty_score,
                        json.dumps(reasons),
                        audited_iso,
                    ),
                )

    def save_audit(
        self,
        result: AuditResult,
        agent_id: str,
        domain: str,
        transcript_preview: str,
    ) -> None:
        with self._lock:
            cur = self._conn.cursor()
            self._upsert_one_locked(cur, result, agent_id, domain, transcript_preview)
            self._conn.commit()

    def save_audit_batch(
        self,
        items: list[tuple[AuditResult, str, str, str]],
    ) -> None:
        if not items:
            return
        with self._lock:
            cur = self._conn.cursor()
            for result, agent_id, domain, preview in items:
                self._upsert_one_locked(cur, result, agent_id, domain, preview)
            self._conn.commit()

    def save_audit_batch_if_new(
        self,
        items: list[tuple[AuditResult, str, str, str]],
    ) -> tuple[int, int]:
        if not items:
            return (0, 0)
        inserted = 0
        skipped = 0
        with self._lock:
            cur = self._conn.cursor()
            call_ids = [item[0].call_id for item in items]
            placeholders = ",".join("?" for _ in call_ids)
            existing_rows = cur.execute(
                f"SELECT call_id FROM audits WHERE call_id IN ({placeholders});",
                call_ids,
            ).fetchall()
            existing_ids = {r["call_id"] for r in existing_rows}

            for result, agent_id, domain, preview in items:
                if result.call_id in existing_ids:
                    skipped += 1
                    continue
                existing_ids.add(result.call_id)
                self._upsert_one_locked(cur, result, agent_id, domain, preview)
                inserted += 1
            self._conn.commit()
        return (inserted, skipped)

    def get_audit(self, call_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM audits WHERE call_id = ?;",
                (call_id,),
            ).fetchone()
            if row is None:
                return None
            review_row = self._conn.execute(
                "SELECT * FROM review_queue WHERE call_id = ?;",
                (call_id,),
            ).fetchone()
            history_rows = self._conn.execute(
                "SELECT previous_status, new_status, reviewer_id, notes, changed_at FROM review_audit_log WHERE call_id = ? ORDER BY id ASC;",
                (call_id,),
            ).fetchall()

        parsed = json.loads(row["result_json"])
        parsed["agent_id"] = row["agent_id"]
        parsed["domain"] = row["domain"]
        parsed["transcript_preview"] = row["transcript_preview"]
        parsed["review"] = dict(review_row) if review_row is not None else None
        if parsed["review"] and "review_reasons_json" in parsed["review"]:
            parsed["review"]["review_reasons"] = json.loads(parsed["review"].pop("review_reasons_json"))
        parsed["review_history"] = [dict(h) for h in history_rows]
        return parsed

    def list_audits(
        self,
        outcome: AuditOutcome | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        with self._lock:
            if outcome is not None:
                rows = self._conn.execute(
                    """
                    SELECT call_id, outcome, risk_score, uncertainty_score, rule_risk_score,
                           contextual_risk_score, escalation_delta, agent_id, domain,
                           processing_time_ms, transcript_preview, findings_count, audited_at
                    FROM audits
                    WHERE outcome = ?
                    ORDER BY audited_at DESC
                    LIMIT ? OFFSET ?;
                    """,
                    (outcome.value, limit, offset),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT call_id, outcome, risk_score, uncertainty_score, rule_risk_score,
                           contextual_risk_score, escalation_delta, agent_id, domain,
                           processing_time_ms, transcript_preview, findings_count, audited_at
                    FROM audits
                    ORDER BY audited_at DESC
                    LIMIT ? OFFSET ?;
                    """,
                    (limit, offset),
                ).fetchall()
        return [dict(r) for r in rows]

    def list_review_queue(
        self,
        status: ReviewStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        with self._lock:
            base_query = """
                SELECT rq.call_id, rq.status, rq.risk_score, rq.uncertainty_score,
                       rq.review_reasons_json, rq.created_at, rq.resolved_at,
                       rq.reviewer_id, rq.notes, a.agent_id, a.domain,
                       a.transcript_preview, a.findings_count, a.outcome
                FROM review_queue rq
                JOIN audits a ON rq.call_id = a.call_id
            """
            if status is not None:
                rows = self._conn.execute(
                    base_query + " WHERE rq.status = ? ORDER BY rq.created_at DESC LIMIT ? OFFSET ?;",
                    (status.value, limit, offset),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    base_query + " ORDER BY CASE rq.status WHEN 'PENDING' THEN 0 ELSE 1 END, rq.created_at DESC LIMIT ? OFFSET ?;",
                    (limit, offset),
                ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["review_reasons"] = json.loads(item.pop("review_reasons_json"))
            items.append(item)
        return items

    def resolve_review(
        self,
        call_id: str,
        resolution: ReviewResolutionRequest,
    ) -> dict[str, Any]:
        if resolution.decision == ReviewStatus.PENDING:
            raise InvalidReviewTransitionError("Cannot resolve a review item back to PENDING.")

        decision_to_outcome = {
            ReviewStatus.MARKED_SAFE: AuditOutcome.SAFE.value,
            ReviewStatus.CONFIRMED_VIOLATION: AuditOutcome.VIOLATION.value,
            ReviewStatus.REJECTED: AuditOutcome.REJECTED.value,
            ReviewStatus.ESCALATED: AuditOutcome.NEEDS_REVIEW.value,
        }
        new_audit_outcome = decision_to_outcome[resolution.decision]

        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cur = self._conn.cursor()
            audit_row = cur.execute(
                "SELECT call_id, outcome, risk_score, uncertainty_score, result_json, audited_at FROM audits WHERE call_id = ?;",
                (call_id,),
            ).fetchone()
            if audit_row is None:
                raise ReviewNotFoundError(f"Unknown call_id '{call_id}'")

            existing = cur.execute(
                "SELECT status FROM review_queue WHERE call_id = ?;",
                (call_id,),
            ).fetchone()

            if existing is None:
                prev_status = "DIRECT_AUDIT"
                cur.execute(
                    """
                    INSERT INTO review_queue (
                        call_id, status, risk_score, uncertainty_score,
                        review_reasons_json, created_at, resolved_at, reviewer_id, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        call_id,
                        resolution.decision.value,
                        audit_row["risk_score"],
                        audit_row["uncertainty_score"],
                        json.dumps(["Manual review initiated"]),
                        audit_row["audited_at"],
                        now_iso,
                        resolution.reviewer_id,
                        resolution.notes,
                    ),
                )
            else:
                prev_status = existing["status"]
                cur.execute(
                    """
                    UPDATE review_queue
                    SET status = ?, resolved_at = ?, reviewer_id = ?, notes = ?
                    WHERE call_id = ?;
                    """,
                    (
                        resolution.decision.value,
                        now_iso,
                        resolution.reviewer_id,
                        resolution.notes,
                        call_id,
                    ),
                )

            # Update audits.outcome and result_json so dashboard totals and audit history stay accurate
            parsed_result = json.loads(audit_row["result_json"])
            parsed_result["outcome"] = new_audit_outcome
            cur.execute(
                "UPDATE audits SET outcome = ?, result_json = ? WHERE call_id = ?;",
                (new_audit_outcome, json.dumps(parsed_result), call_id),
            )

            cur.execute(
                """
                INSERT INTO review_audit_log (
                    call_id, previous_status, new_status, reviewer_id, notes, changed_at
                ) VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    call_id,
                    prev_status,
                    resolution.decision.value,
                    resolution.reviewer_id,
                    resolution.notes,
                    now_iso,
                ),
            )
            self._conn.commit()

        return {
            "call_id": call_id,
            "previous_status": prev_status,
            "new_status": resolution.decision.value,
            "updated_outcome": new_audit_outcome,
            "reviewer_id": resolution.reviewer_id,
            "notes": resolution.notes,
            "resolved_at": now_iso,
        }

    def get_metrics(self) -> dict[str, Any]:
        with self._lock:
            total_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM audits;").fetchone()
            total = int(total_row["cnt"]) if total_row else 0

            outcome_rows = self._conn.execute(
                "SELECT outcome, COUNT(*) AS cnt FROM audits GROUP BY outcome;"
            ).fetchall()
            outcomes = {o.value: 0 for o in AuditOutcome}
            for r in outcome_rows:
                outcomes[r["outcome"]] = int(r["cnt"])

            review_rows = self._conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM review_queue GROUP BY status;"
            ).fetchall()
            reviews = {s.value: 0 for s in ReviewStatus}
            for r in review_rows:
                reviews[r["status"]] = int(r["cnt"])

            top_cats = self._conn.execute(
                """
                SELECT category, severity, COUNT(*) AS cnt
                FROM findings
                WHERE mitigated = 0
                GROUP BY category, severity
                ORDER BY cnt DESC
                LIMIT 10;
                """
            ).fetchall()

            lat_rows = self._conn.execute(
                "SELECT processing_time_ms FROM audits ORDER BY audited_at DESC LIMIT 5000;"
            ).fetchall()

        latencies = [float(r["processing_time_ms"]) for r in lat_rows]
        if latencies:
            arr = np.array(latencies, dtype=np.float64)
            latency_stats = {
                "sample_size": len(latencies),
                "mean_ms": round(float(np.mean(arr)), 4),
                "p50_ms": round(float(np.percentile(arr, 50)), 4),
                "p95_ms": round(float(np.percentile(arr, 95)), 4),
                "p99_ms": round(float(np.percentile(arr, 99)), 4),
                "max_ms": round(float(np.max(arr)), 4),
            }
        else:
            latency_stats = {
                "sample_size": 0,
                "mean_ms": 0.0,
                "p50_ms": 0.0,
                "p95_ms": 0.0,
                "p99_ms": 0.0,
                "max_ms": 0.0,
            }

        return {
            "total_audits": total,
            "outcomes": outcomes,
            "review_queue": reviews,
            "top_violation_categories": [dict(r) for r in top_cats],
            "latency_ms": latency_stats,
        }


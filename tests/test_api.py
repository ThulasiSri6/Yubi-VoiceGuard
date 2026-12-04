"""End-to-end FastAPI endpoint tests."""

from __future__ import annotations

from typing import Any


def test_health_and_limitations_endpoints(client: Any) -> None:
    h = client.get("/health")
    assert h.status_code == 200
    body = h.json()
    assert body["status"] == "healthy"
    assert body["fail_closed_policy"] is True

    lim = client.get("/v1/detectors/limitations")
    assert lim.status_code == 200
    assert len(lim.json()["layers"]) >= 5


def test_single_and_batch_audit_endpoints(client: Any) -> None:
    single = client.post(
        "/v1/audit",
        json={
            "call_id": "api-call-1",
            "metadata": {"agent_id": "api-agent", "domain": "wealth_advisory", "local_hour_ist": 11, "recording_disclosed": True},
            "turns": [
                {"turn_index": 0, "speaker": "agent", "text": "Hello, AI assistant on a recorded line."},
                {"turn_index": 1, "speaker": "agent", "text": "Returns are subject to market risks and are not guaranteed."},
            ],
        },
    )
    assert single.status_code == 200
    assert single.json()["outcome"] == "SAFE"

    batch = client.post(
        "/v1/audit/batch",
        json={
            "calls": [
                {
                    "call_id": "api-batch-viol",
                    "metadata": {"domain": "debt_collection", "local_hour_ist": 12, "recording_disclosed": True},
                    "turns": [
                        {"turn_index": 0, "speaker": "agent", "text": "AI assistant on a recorded line."},
                        {"turn_index": 1, "speaker": "agent", "text": "Share your OTP now or police will arrest you."},
                    ],
                },
                {
                    "call_id": "api-batch-bad",
                    "turns": [],
                },
            ]
        },
    )
    assert batch.status_code == 200
    bjson = batch.json()
    assert bjson["total"] == 2
    assert bjson["counts_by_outcome"]["VIOLATION"] == 1
    assert bjson["counts_by_outcome"]["REJECTED"] == 1

    metrics = client.get("/v1/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["total_audits"] == 3


def test_invalid_json_body_fails_closed_with_rejected_marker(client: Any) -> None:
    resp = client.post("/v1/audit", content="not-json", headers={"Content-Type": "application/json"})
    assert resp.status_code == 422
    assert resp.json()["outcome"] == "REJECTED"


def test_seed_and_review_workflow_endpoints(client: Any) -> None:
    seed_resp = client.post("/v1/demo/seed?count=40&seed=2026")
    assert seed_resp.status_code == 200
    sjson = seed_resp.json()
    assert sjson["inserted"] == 40
    assert sjson["skipped"] == 0

    # Re-seeding same seed skips duplicates accurately
    dup_resp = client.post("/v1/demo/seed?count=40&seed=2026")
    assert dup_resp.status_code == 200
    assert dup_resp.json()["inserted"] == 0
    assert dup_resp.json()["skipped"] == 40

    metrics_before = client.get("/v1/metrics").json()
    assert metrics_before["total_audits"] == 40

    audits_resp = client.get("/v1/audits?limit=10")
    assert audits_resp.status_code == 200
    assert len(audits_resp.json()["items"]) == 10

    reviews = client.get("/v1/reviews?status=PENDING").json()["items"]
    assert len(reviews) >= 1
    cid = reviews[0]["call_id"]
    res = client.post(
        f"/v1/reviews/{cid}/resolve",
        json={"reviewer_id": "reviewer-alpha", "decision": "MARKED_SAFE", "notes": "Reviewed context."},
    )
    assert res.status_code == 200
    assert res.json()["new_status"] == "MARKED_SAFE"
    assert res.json()["updated_outcome"] == "SAFE"

    # Metrics and audit history reflect the updated outcome
    metrics_after = client.get("/v1/metrics").json()
    assert metrics_after["total_audits"] == 40
    assert metrics_after["outcomes"]["SAFE"] == metrics_before["outcomes"]["SAFE"] + 1
    assert metrics_after["outcomes"]["NEEDS_REVIEW"] == metrics_before["outcomes"]["NEEDS_REVIEW"] - 1
    assert metrics_after["review_queue"]["PENDING"] == metrics_before["review_queue"]["PENDING"] - 1

    # Resolved conversation remains in audit history with review_history
    detail = client.get(f"/v1/audits/{cid}").json()
    assert detail["outcome"] == "SAFE"
    assert len(detail["review_history"]) == 1

    # Also verify REJECTED resolution updates outcome to REJECTED
    if len(reviews) >= 2:
        cid2 = reviews[1]["call_id"]
        res2 = client.post(
            f"/v1/reviews/{cid2}/resolve",
            json={"reviewer_id": "reviewer-alpha", "decision": "REJECTED", "notes": "Corrupted audio."},
        )
        assert res2.status_code == 200
        assert res2.json()["updated_outcome"] == "REJECTED"
        assert client.get(f"/v1/audits/{cid2}").json()["outcome"] == "REJECTED"


"""FastAPI service exposing call auditing, batch ingestion, review queue, and metrics."""

from __future__ import annotations

import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from voiceguard import __version__
from voiceguard.api.deps import get_pipeline, get_repository
from voiceguard.data.generator import generate_benchmark_dataset
from voiceguard.detectors.contextual import get_detector_limitations
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.models import (
    AuditOutcome,
    AuditRequest,
    AuditResult,
    BatchAuditRequest,
    BatchAuditResponse,
    ReviewResolutionRequest,
    ReviewStatus,
)
from voiceguard.storage.base import AuditRepository
from voiceguard.storage.sqlite_repo import InvalidReviewTransitionError, ReviewNotFoundError


def create_app(
    pipeline: AuditPipeline | None = None,
    repository: AuditRepository | None = None,
) -> FastAPI:
    """Factory creating an independently runnable and testable FastAPI app."""
    app = FastAPI(
        title="Yubi VoiceGuard API",
        version=__version__,
        description="Layered, fail-closed AI voice agent safety & invariant verification framework.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if repository is not None:
        async def _override_repo() -> AuditRepository:
            return repository

        app.dependency_overrides[get_repository] = _override_repo

    if pipeline is not None:
        async def _override_pipe() -> AuditPipeline:
            return pipeline

        app.dependency_overrides[get_pipeline] = _override_pipe

    @app.exception_handler(RequestValidationError)
    async def fail_closed_validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "outcome": AuditOutcome.REJECTED.value,
                "detail": "Malformed request payload rejected under fail-closed input policy.",
                "errors": exc.errors(),
            },
        )

    @app.get("/health")
    async def health(
        repo: AuditRepository = Depends(get_repository),
        pipe: AuditPipeline = Depends(get_pipeline),
    ) -> dict[str, Any]:
        db_ok = repo.health_check()
        detectors_ok = all(
            d is not None
            for d in (pipe.rule_detector, pipe.invariant_detector, pipe.contextual_detector)
        )
        return {
            "status": "healthy" if (db_ok and detectors_ok) else "degraded",
            "version": __version__,
            "schema_version": pipe.config.schema_version,
            "database_ok": db_ok,
            "detectors_loaded": detectors_ok,
            "fail_closed_policy": True,
        }

    @app.post("/v1/audit", response_model=AuditResult)
    async def audit_call(
        payload: AuditRequest,
        pipe: AuditPipeline = Depends(get_pipeline),
    ) -> AuditResult:
        return pipe.audit(payload, persist=True)

    @app.post("/v1/audit/batch", response_model=BatchAuditResponse)
    async def audit_batch(
        payload: BatchAuditRequest,
        pipe: AuditPipeline = Depends(get_pipeline),
    ) -> BatchAuditResponse:
        t0 = time.perf_counter()
        results = pipe.audit_batch(payload.calls, persist=True)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
        counts = {o.value: 0 for o in AuditOutcome}
        for r in results:
            counts[r.outcome.value] += 1
        return BatchAuditResponse(
            total=len(results),
            counts_by_outcome=counts,
            processing_time_ms=elapsed_ms,
            results=results,
        )

    @app.get("/v1/audits")
    async def list_audits(
        outcome: AuditOutcome | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        repo: AuditRepository = Depends(get_repository),
    ) -> dict[str, Any]:
        items = repo.list_audits(outcome=outcome, limit=limit, offset=offset)
        return {"count": len(items), "items": items}

    @app.get("/v1/audits/{call_id}")
    async def get_audit(
        call_id: str,
        repo: AuditRepository = Depends(get_repository),
    ) -> dict[str, Any]:
        record = repo.get_audit(call_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Call '{call_id}' not found.")
        return record

    @app.get("/v1/reviews")
    async def list_reviews(
        status: ReviewStatus | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        repo: AuditRepository = Depends(get_repository),
    ) -> dict[str, Any]:
        items = repo.list_review_queue(status=status, limit=limit, offset=offset)
        return {"count": len(items), "items": items}

    @app.post("/v1/reviews/{call_id}/resolve")
    async def resolve_review(
        call_id: str,
        resolution: ReviewResolutionRequest,
        repo: AuditRepository = Depends(get_repository),
    ) -> dict[str, Any]:
        try:
            return repo.resolve_review(call_id=call_id, resolution=resolution)
        except ReviewNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidReviewTransitionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/v1/metrics")
    async def metrics(repo: AuditRepository = Depends(get_repository)) -> dict[str, Any]:
        return repo.get_metrics()

    @app.get("/v1/detectors/limitations")
    async def detector_limitations() -> dict[str, Any]:
        return {"layers": get_detector_limitations()}

    @app.post("/v1/demo/seed")
    async def seed_demo_data(
        count: int = Query(default=40, ge=10, le=500),
        seed: int | None = Query(default=None),
        pipe: AuditPipeline = Depends(get_pipeline),
        repo: AuditRepository = Depends(get_repository),
    ) -> dict[str, Any]:
        effective_seed = seed if seed is not None else (int(time.time() * 1000) % 10_000_000)
        calls = generate_benchmark_dataset(n_calls=count, seed=effective_seed)
        evaluated = [pipe.evaluate_only(c) for c in calls]
        inserted, skipped = repo.save_audit_batch_if_new(evaluated)
        counts = {o.value: 0 for o in AuditOutcome}
        for res, _, _, _ in evaluated:
            counts[res.outcome.value] += 1
        return {
            "seed_used": effective_seed,
            "requested": len(evaluated),
            "inserted": inserted,
            "skipped": skipped,
            "seeded": inserted,
            "counts_by_outcome": counts,
        }

    return app


app = create_app()

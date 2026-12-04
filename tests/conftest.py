"""Shared pytest fixtures for VoiceGuard test suites."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from voiceguard.api.app import create_app
from voiceguard.config import AuditConfig
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.storage.sqlite_repo import SQLiteAuditRepository


class ASGITestClient:
    """Sync wrapper around httpx.AsyncClient + ASGITransport (avoids anyio portal thread deadlock on Py 3.14)."""

    def __init__(self, app: Any) -> None:
        self._app = app

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        async def _call() -> httpx.Response:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self._app),
                base_url="http://testserver",
            ) as async_client:
                return await async_client.request(method, url, **kwargs)

        return asyncio.run(_call())

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self._request("POST", url, **kwargs)


@pytest.fixture()
def repo(tmp_path: Path) -> SQLiteAuditRepository:
    db_file = tmp_path / "test_voiceguard.db"
    repository = SQLiteAuditRepository(db_path=db_file)
    yield repository
    repository.close()


@pytest.fixture()
def pipeline(repo: SQLiteAuditRepository) -> AuditPipeline:
    return AuditPipeline(config=AuditConfig(sqlite_path=":memory:"), repository=repo)


@pytest.fixture()
def client(pipeline: AuditPipeline, repo: SQLiteAuditRepository) -> ASGITestClient:
    app = create_app(pipeline=pipeline, repository=repo)
    return ASGITestClient(app)

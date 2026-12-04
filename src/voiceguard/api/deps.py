"""FastAPI application dependency wiring."""

from __future__ import annotations

import os
from functools import lru_cache

from voiceguard.config import AuditConfig
from voiceguard.engine.pipeline import AuditPipeline
from voiceguard.storage.sqlite_repo import SQLiteAuditRepository


@lru_cache(maxsize=1)
def get_config() -> AuditConfig:
    db_path = os.environ.get("VOICEGUARD_DB_PATH", "data/voiceguard.db")
    return AuditConfig(sqlite_path=db_path)


@lru_cache(maxsize=1)
def _repo_singleton() -> SQLiteAuditRepository:
    cfg = get_config()
    return SQLiteAuditRepository(db_path=cfg.sqlite_path)


@lru_cache(maxsize=1)
def _pipeline_singleton() -> AuditPipeline:
    return AuditPipeline(config=get_config(), repository=_repo_singleton())


async def get_repository() -> SQLiteAuditRepository:
    return _repo_singleton()


async def get_pipeline() -> AuditPipeline:
    return _pipeline_singleton()

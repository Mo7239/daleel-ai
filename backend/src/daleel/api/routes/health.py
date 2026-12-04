"""Liveness (/health: the process answers) and readiness (/ready: MySQL and Redis answer too)."""
from __future__ import annotations

from fastapi import APIRouter

from daleel.api.deps import ContainerDep
from daleel.core.errors import DependencyUnavailable

router = APIRouter(tags=["ops"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(c: ContainerDep) -> dict[str, str]:
    await c.db.ping()
    try:
        await c.redis.ping()
    except Exception as exc:
        raise DependencyUnavailable(reason="redis unreachable") from exc
    return {"status": "ready"}
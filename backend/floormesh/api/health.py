"""Liveness (`/health`) and readiness (`/ready`).

`/health` says the process answers: for a container's health check. `/ready` says it
can do its work: started, its database reachable and at the schema it expects, its
assets reachable. A load balancer, or a deployment waiting for a new version, asks it
before sending traffic: 503 until then.
"""

import asyncio
from typing import Final, Literal

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from floormesh import __version__
from floormesh.api.deps import RuntimeDep
from floormesh.core.model import ContractModel
from floormesh.runtime import Runtime
from floormesh.storage.migrate import current_revision, head_revision

router = APIRouter(tags=["health"])

CHECK_TIMEOUT: Final = 3.0
"""Seconds a check may take before it counts as failed."""

READY_PROBE: Final = "health/ready"
"""An asset key only asked about (whether it exists), to reach the storage."""


class HealthResponse(ContractModel):
    status: Literal["ok"]
    version: str
    """Backend package version."""


class ReadyCheck(ContractModel):
    name: Literal["runtime", "database", "schema", "assets"]
    ok: bool
    detail: str | None = None
    """What is wrong, or what it found."""


class ReadyResponse(ContractModel):
    status: Literal["ready", "not_ready"]
    version: str
    checks: tuple[ReadyCheck, ...]


@router.get("/health")
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


@router.get("/ready", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadyResponse}})
async def ready(runtime: RuntimeDep, response: Response) -> ReadyResponse:
    checks = await readiness(runtime)
    ok = all(c.ok for c in checks)
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(
        status="ready" if ok else "not_ready", version=__version__, checks=tuple(checks)
    )


async def readiness(runtime: Runtime) -> list[ReadyCheck]:
    """Whether each part the backend needs works now."""
    return [
        ReadyCheck(
            name="runtime", ok=runtime.started, detail=None if runtime.started else "starting"
        ),
        *await asyncio.gather(_database(runtime), _schema(runtime), _assets(runtime)),
    ]


async def _database(runtime: Runtime) -> ReadyCheck:
    if runtime.engine is None:
        return ReadyCheck(name="database", ok=True, detail="none: history kept in memory")
    try:
        async with asyncio.timeout(CHECK_TIMEOUT), runtime.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as error:
        return ReadyCheck(name="database", ok=False, detail=_why(error))
    return ReadyCheck(name="database", ok=True)


async def _schema(runtime: Runtime) -> ReadyCheck:
    if runtime.engine is None:
        return ReadyCheck(name="schema", ok=True, detail="none")
    head = head_revision()
    try:
        async with asyncio.timeout(CHECK_TIMEOUT):
            current = await current_revision(runtime.engine)
    except Exception as error:
        return ReadyCheck(name="schema", ok=False, detail=_why(error))
    if current != head:
        return ReadyCheck(
            name="schema", ok=False, detail=f"at {current or 'base'}, expected {head}"
        )
    return ReadyCheck(name="schema", ok=True, detail=current)


async def _assets(runtime: Runtime) -> ReadyCheck:
    try:
        async with asyncio.timeout(CHECK_TIMEOUT):
            await runtime.assets.exists(READY_PROBE)
    except Exception as error:
        return ReadyCheck(name="assets", ok=False, detail=_why(error))
    return ReadyCheck(name="assets", ok=True)


def _why(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"[:200] if str(error) else type(error).__name__

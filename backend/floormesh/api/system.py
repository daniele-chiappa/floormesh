"""The System page's (DO2): what runs, since when, whether its parts work, and the last
warnings and errors of its log. Instance administrators only."""

import platform
from collections import Counter

from fastapi import APIRouter

from floormesh import __version__, logs
from floormesh.api.deps import AdminDep, RuntimeDep
from floormesh.api.health import ReadyCheck, readiness
from floormesh.capacity import CapacityReport, LoadReport
from floormesh.core.model import ContractModel
from floormesh.core.types import UtcDatetime
from floormesh.logs import LogEntry

router = APIRouter(prefix="/api/system", tags=["operations"])


class SystemInfo(ContractModel):
    version: str
    env: str
    started_at: UtcDatetime | None
    uptime_seconds: float | None
    python: str
    checks: tuple[ReadyCheck, ...]
    connectors: dict[str, int]
    """Enabled connector instances, by state."""

    entities: int
    live_sessions: int
    recent: tuple[LogEntry, ...]
    """The last warnings and errors of the log, newest first."""

    capacity: CapacityReport | None = None
    """What the server can carry on this machine, measured at start (ADR-0033); none when
    the measure is off or failed."""

    load: LoadReport
    """How much of it it carries now."""


@router.get("")
async def system(runtime: RuntimeDep, _: AdminDep) -> SystemInfo:
    started = runtime.started_at
    uptime = (runtime.clock() - started).total_seconds() if started is not None else None
    states = Counter(health.state for health in runtime.connectors.health())
    return SystemInfo(
        version=__version__,
        env=runtime.settings.env,
        started_at=started,
        uptime_seconds=uptime,
        python=platform.python_version(),
        checks=tuple(await readiness(runtime)),
        connectors=dict(sorted(states.items())),
        entities=len(runtime.store.snapshot()),
        live_sessions=len(runtime.live.sessions),
        recent=tuple(logs.recent()),
        capacity=runtime.capacity,
        load=runtime.load.report(),
    )

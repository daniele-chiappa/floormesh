"""Evacuations and their roll call (ADR-0028), through a view.

Reading the roll call needs `read` on the view (names only with `persons:full`);
calling an evacuation, and ending it, needs `evacuation:call`; checking someone out
of the roll call by hand needs it too, and `persons:full`. Audited.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends

from floormesh.alarms.evacuation import Evacuation
from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.auth.access import Principal
from floormesh.core.model import ContractModel
from floormesh.live.access import Grant
from floormesh.runtime import Runtime
from floormesh.storage import audit
from floormesh.views.errors import ForbiddenError, NotFoundError

router = APIRouter(
    prefix="/api/views/{view}/evacuation",
    tags=["evacuation"],
    dependencies=[Depends(csrf_protect)],
)


class EvacuationCall(ContractModel):
    note: str | None = None
    """Why (a fire in the paint shop, a drill)."""


async def _grant(runtime: Runtime, principal: Principal, view: str) -> Grant:
    if runtime.view_access is None:
        raise NotFoundError("views need a database")
    return await runtime.view_access.for_user(principal, view)


async def _may_call(runtime: Runtime, principal: Principal, view: str) -> Grant:
    grant = await _grant(runtime, principal, view)
    if not grant.view.can_call_evacuation:
        raise ForbiddenError("calling an evacuation needs the permission evacuation:call")
    return grant


async def _audit(
    runtime: Runtime,
    principal: Principal,
    grant: Grant,
    action: str,
    details: dict[str, str] | None = None,
) -> None:
    if runtime.sessions is None:
        return
    async with runtime.sessions.begin() as session:
        audit.record(
            session,
            workspace_id="default",
            actor_id=principal.user_id,
            action=action,
            resource_type="view",
            resource_id=grant.view.view_id,
            details={"view": grant.view.spec.id, **(details or {})},
        )


@router.get("")
async def roll_call(view: str, runtime: RuntimeDep, principal: UserDep) -> Evacuation:
    """The evacuation under way (or the last one) and its roll call, by place."""
    return runtime.evacuation.status(await _grant(runtime, principal, view))


@router.post("")
async def call_evacuation(
    view: str,
    runtime: RuntimeDep,
    principal: UserDep,
    body: Annotated[EvacuationCall | None, Body()] = None,
) -> Evacuation:
    """Everyone out: every siren sounds the evacuation tone, the roll call starts."""
    grant = await _may_call(runtime, principal, view)
    runtime.evacuation.start(
        principal.display_name or principal.username, (body or EvacuationCall()).note
    )
    await _audit(runtime, principal, grant, "evacuation.started")
    return runtime.evacuation.status(grant)


@router.delete("")
async def end_evacuation(view: str, runtime: RuntimeDep, principal: UserDep) -> Evacuation:
    """It is over: the sirens stop, people go back."""
    grant = await _may_call(runtime, principal, view)
    runtime.evacuation.end(principal.display_name or principal.username)
    await _audit(runtime, principal, grant, "evacuation.ended")
    return runtime.evacuation.status(grant)


@router.post("/people/{badge}/out")
async def check_out(view: str, badge: str, runtime: RuntimeDep, principal: UserDep) -> Evacuation:
    """Someone the roll call counts who is not inside (a clock-out forgotten): out of the
    roll call, and no longer clocked in. For those who call evacuations and see
    people as they are, who alone see the badges."""
    grant = await _may_call(runtime, principal, view)
    if grant.view.persons != "full":
        raise ForbiddenError("checking someone out needs to see people as they are")
    runtime.evacuation.check_out(badge, principal.display_name or principal.username)
    await _audit(runtime, principal, grant, "attendance.checked_out", {"badge": badge})
    return runtime.evacuation.status(grant)

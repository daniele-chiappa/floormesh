"""Assignments in a view (ADR-0041): who is assigned to what the view shows, and when.

Writing needs `assignments:edit` on the view; reading it, or `people:manage`; the history
of an assignment, `persons:full`. Assignments carry their revision as an `ETag`; changes
take `If-Match` (412 on a stale one). Another system writes its own by its id
(`PUT …/assignments/external/{source}/{external_id}`): writing the same again changes
nothing.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response, status

from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.api.replay import AccessDep
from floormesh.core.types import Identifier
from floormesh.people.assignment_service import AssignmentService
from floormesh.people.assignments import (
    AssignablePeople,
    Assignment,
    AssignmentList,
    AssignmentRevision,
    AssignmentTarget,
    AssignmentWrite,
    TargetKind,
    ViewShifts,
)
from floormesh.views.errors import InvalidError

router = APIRouter(prefix="/api/views", tags=["assignments"], dependencies=[Depends(csrf_protect)])

IfMatch = Annotated[str | None, Header(alias="If-Match")]
LONGEST: Final = timedelta(days=92)
"""The longest range listed at once."""


def get_assignments(runtime: RuntimeDep) -> AssignmentService:
    if runtime.assignments is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "assignments need a database")
    return runtime.assignments


AssignmentsDep = Annotated[AssignmentService, Depends(get_assignments)]


@router.get("/{slug}/assignments")
async def list_assignments(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    since: Annotated[datetime | None, Query(alias="from")] = None,
    until: Annotated[datetime | None, Query(alias="to")] = None,
    target: Identifier | None = None,
    target_kind: TargetKind = "entity",
    person: uuid.UUID | None = None,
) -> AssignmentList:
    """The assignments of what the view shows running at some time from `from` (now) to
    `to` (a day later), by start: of one `target`, or of one `person`, if asked."""
    start = _utc(since) if since is not None else runtime.clock()
    end = _utc(until) if until is not None else start + timedelta(days=1)
    if end <= start or end - start > LONGEST:
        raise InvalidError("`to` must come after `from`, 92 days later at most")
    grant = await access.for_user(principal, slug)
    wanted = AssignmentTarget(kind=target_kind, id=target) if target is not None else None
    return await assignments.between(
        principal, grant.view, start, end, target=wanted, person=person
    )


@router.get("/{slug}/assignments/people")
async def assignable_people(
    slug: str,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> AssignablePeople:
    """The people of the registry planners may assign here: the active ones, by name."""
    grant = await access.for_user(principal, slug)
    return assignments.people(principal, grant.view, q, limit=limit)


@router.get("/{slug}/assignments/shifts")
async def view_shifts(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    day: Annotated[date | None, Query(alias="date")] = None,
) -> ViewShifts:
    """The shifts of the view's places on a date (today, by default, in UTC)."""
    grant = await access.for_user(principal, slug)
    return assignments.shifts(principal, grant.view, day or runtime.clock().date())


@router.post("/{slug}/assignments", status_code=status.HTTP_201_CREATED)
async def create_assignment(
    slug: str,
    write: Annotated[AssignmentWrite, Body()],
    response: Response,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
) -> Assignment:
    grant = await access.for_user(principal, slug)
    return _tagged(response, await assignments.create(principal, grant.view, write))


@router.put("/{slug}/assignments/external/{source}/{external_id}")
async def upsert_assignment(
    slug: str,
    source: Identifier,
    external_id: str,
    write: Annotated[AssignmentWrite, Body()],
    response: Response,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> Assignment:
    """The source's assignment with this id, created (201) or changed."""
    grant = await access.for_user(principal, slug)
    assignment, created = await assignments.upsert(
        principal, grant.view, source, external_id, write, revision=_revision(if_match)
    )
    if created:
        response.status_code = status.HTTP_201_CREATED
    return _tagged(response, assignment)


@router.get("/{slug}/assignments/{assignment_id}")
async def get_assignment(
    slug: str,
    assignment_id: uuid.UUID,
    response: Response,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
) -> Assignment:
    grant = await access.for_user(principal, slug)
    return _tagged(response, await assignments.get(principal, grant.view, assignment_id))


@router.put("/{slug}/assignments/{assignment_id}")
async def update_assignment(
    slug: str,
    assignment_id: uuid.UUID,
    write: Annotated[AssignmentWrite, Body()],
    response: Response,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> Assignment:
    grant = await access.for_user(principal, slug)
    changed = await assignments.update(
        principal, grant.view, assignment_id, write, revision=_revision(if_match)
    )
    return _tagged(response, changed)


@router.delete("/{slug}/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def end_assignment(
    slug: str,
    assignment_id: uuid.UUID,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> None:
    """Ends it: it is gone, its history stays."""
    grant = await access.for_user(principal, slug)
    await assignments.end(principal, grant.view, assignment_id, revision=_revision(if_match))


@router.get("/{slug}/assignments/{assignment_id}/revisions")
async def assignment_revisions(
    slug: str,
    assignment_id: uuid.UUID,
    access: AccessDep,
    assignments: AssignmentsDep,
    principal: UserDep,
) -> list[AssignmentRevision]:
    """Its history, oldest first, also once it ended: who changed what, when."""
    grant = await access.for_user(principal, slug)
    return await assignments.revisions(grant.view, assignment_id)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _tagged(response: Response, assignment: Assignment) -> Assignment:
    response.headers["ETag"] = f'"{assignment.revision}"'
    return assignment


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the assignment's revision number")
    return int(value)

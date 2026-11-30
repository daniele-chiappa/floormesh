"""The registry of people (ADR-0041): everything here needs `people:manage`.

People carry their revision as an `ETag`; changes take `If-Match` (412 on a stale one).
The personnel system upserts people by its own id, one at a time
(`PUT /api/people/external/{external_id}`) or as a CSV file (`POST /api/people/import`,
whose report tells line by line what was not applied).
"""

import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Body,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)

from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.api.documents import read_body
from floormesh.people.imports import MAX_BYTES
from floormesh.people.models import MAX_LISTED, PeopleImport, PeoplePage, Person, PersonWrite
from floormesh.people.service import PeopleService
from floormesh.views.errors import InvalidError

router = APIRouter(prefix="/api/people", tags=["people"], dependencies=[Depends(csrf_protect)])

IfMatch = Annotated[str | None, Header(alias="If-Match")]


def get_people(runtime: RuntimeDep) -> PeopleService:
    if runtime.people is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the registry needs a database")
    return runtime.people


PeopleDep = Annotated[PeopleService, Depends(get_people)]


@router.get("")
async def list_people(
    people: PeopleDep,
    principal: UserDep,
    q: Annotated[str, Query(max_length=200)] = "",
    active: bool | None = None,
    department: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LISTED)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PeoplePage:
    """People by name: those whose name, external id, badge or department hold `q`."""
    return people.find(
        principal, query=q, active=active, department=department, limit=limit, offset=offset
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_person(
    write: Annotated[PersonWrite, Body()], response: Response, people: PeopleDep, principal: UserDep
) -> Person:
    return _tagged(response, await people.create(principal, write))


@router.post("/import")
async def import_people(
    request: Request,
    people: PeopleDep,
    principal: UserDep,
    dry_run: bool = False,
    deactivate_missing: bool = False,
) -> PeopleImport:
    """A CSV file's people, upserted by `external_id`: the lines with problems are left out
    and told, the others applied (`dry_run`: what would be). `deactivate_missing`: the
    people with an external id that the file does not list become inactive."""
    data = await read_body(request, MAX_BYTES)
    return await people.import_csv(
        principal, data, dry_run=dry_run, deactivate_missing=deactivate_missing
    )


@router.get("/export")
async def export_people(people: PeopleDep, principal: UserDep) -> Response:
    """The registry as CSV, as an import reads it back."""
    return Response(
        people.export_csv(principal),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="people.csv"'},
    )


@router.put("/external/{external_id}")
async def upsert_person(
    external_id: str,
    write: Annotated[PersonWrite, Body()],
    response: Response,
    people: PeopleDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> Person:
    """The person with this external id, created (201) or changed: what a personnel
    system writes when someone joins or changes. Saying the same again changes nothing."""
    person, created = await people.upsert(
        principal, external_id, write, revision=_revision(if_match)
    )
    if created:
        response.status_code = status.HTTP_201_CREATED
    return _tagged(response, person)


@router.get("/{person_id}")
async def get_person(
    person_id: uuid.UUID, response: Response, people: PeopleDep, principal: UserDep
) -> Person:
    return _tagged(response, people.get(principal, person_id))


@router.put("/{person_id}")
async def update_person(
    person_id: uuid.UUID,
    write: Annotated[PersonWrite, Body()],
    response: Response,
    people: PeopleDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> Person:
    updated = await people.update(principal, person_id, write, revision=_revision(if_match))
    return _tagged(response, updated)


@router.delete("/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_person(
    person_id: uuid.UUID, people: PeopleDep, principal: UserDep, if_match: IfMatch = None
) -> None:
    """Removes the person. Deactivating them instead keeps them for the plans naming them."""
    await people.delete(principal, person_id, revision=_revision(if_match))


def _tagged(response: Response, person: Person) -> Person:
    response.headers["ETag"] = f'"{person.revision}"'
    return person


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the person's revision number")
    return int(value)

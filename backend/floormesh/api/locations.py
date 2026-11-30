"""Storage locations of published maps and their state (ADR-0040): read by whoever reads
the map, the state written with `locations:write`."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from floormesh.api.deps import MapsDep, RuntimeDep, UserDep, csrf_protect
from floormesh.core.locations import (
    MAX_LISTED,
    Location,
    LocationList,
    LocationState,
    LocationStateBatch,
    LocationStateEntry,
    LocationStatesWritten,
    LocationStateWrite,
)
from floormesh.views.errors import NotFoundError
from floormesh.views.location_states import LocationStateService

router = APIRouter(prefix="/api/maps", tags=["locations"], dependencies=[Depends(csrf_protect)])


@router.get("/{slug}/locations")
async def list_locations(
    slug: str,
    maps: MapsDep,
    runtime: RuntimeDep,
    principal: UserDep,
    floor: str | None = None,
    prefix: Annotated[str, Query(max_length=64)] = "",
    limit: Annotated[int, Query(ge=1, le=MAX_LISTED)] = 1000,
) -> LocationList:
    """The published map's locations by code: those of a floor, or starting with `prefix`."""
    await maps.get(principal, slug)  # reading the map, or no such map
    return runtime.locations.find(slug, floor=floor, prefix=prefix, limit=limit)


@router.get("/{slug}/locations/{code:path}")
async def get_location(
    slug: str, code: str, maps: MapsDep, runtime: RuntimeDep, principal: UserDep
) -> Location:
    """One location of the published map, by its code (URL-encoded)."""
    await maps.get(principal, slug)
    location = runtime.locations.get(slug, code)
    if location is None:
        raise NotFoundError(f"no location {code!r} in the published map {slug!r}")
    return location


def _states(runtime: RuntimeDep) -> LocationStateService:
    if runtime.location_states is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "location states need a database")
    return runtime.location_states


@router.get("/{slug}/location-states")
async def list_states(
    slug: str,
    maps: MapsDep,
    runtime: RuntimeDep,
    principal: UserDep,
    floor: str | None = None,
    prefix: Annotated[str, Query(max_length=64)] = "",
) -> list[LocationState]:
    """The states the warehouse system gave the published map's locations, by code."""
    await maps.get(principal, slug)
    codes = (
        location.code
        for location in runtime.locations.find(slug, floor=floor, prefix=prefix).locations
    )
    return _states(runtime).states(slug, codes)


@router.get("/{slug}/location-states/{code:path}")
async def get_state(
    slug: str, code: str, maps: MapsDep, runtime: RuntimeDep, principal: UserDep
) -> LocationState:
    await maps.get(principal, slug)
    state = _states(runtime).state(slug, code)
    if state is None:
        raise NotFoundError(f"no state of location {code!r} in map {slug!r}")
    return state


@router.post("/{slug}/location-states")
async def write_states(
    slug: str,
    body: Annotated[LocationStateBatch, Body()],
    runtime: RuntimeDep,
    principal: UserDep,
) -> LocationStatesWritten:
    """Replace the states of many locations at once (5,000 at most)."""
    return await _states(runtime).write(principal, slug, body.states)


@router.put("/{slug}/location-states/{code:path}")
async def write_state(
    slug: str,
    code: str,
    body: Annotated[LocationStateWrite, Body()],
    runtime: RuntimeDep,
    principal: UserDep,
) -> LocationStatesWritten:
    """Replace one location's state."""
    service = _states(runtime)
    if runtime.locations.get(slug, code) is None:
        await service.may_write(principal, slug)  # only those who may write learn it
        raise NotFoundError(f"no location {code!r} in the published map {slug!r}")
    entry = LocationStateEntry(code=code, **body.model_dump(exclude_unset=True))
    return await service.write(principal, slug, [entry])


@router.delete("/{slug}/location-states/{code:path}", status_code=status.HTTP_204_NO_CONTENT)
async def clear_state(slug: str, code: str, runtime: RuntimeDep, principal: UserDep) -> None:
    """Forget a location's state."""
    await _states(runtime).clear(principal, slug, code)

"""Storage locations (ADR-0040): the slots of racks with codes, and locations drawn by hand.

They are an index, not entities: built in memory from each map's published version
(`floormesh.mapping.locations`), again whenever what is published changes. Their state
(occupancy, the items held) is what the warehouse system says, kept by map and code.
"""

import json
from collections.abc import Iterable
from typing import Annotated, Final, Literal

from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveInt,
    StringConstraints,
    field_validator,
)

from floormesh.core.geometry import Ring
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier, UtcDatetime

LocationCode = Annotated[str, StringConstraints(min_length=1, max_length=64)]
"""The warehouse system's code: any printable text."""

MAX_LISTED: Final = 5000
"""Locations one listing returns at most: the scale of a large warehouse's floor."""


class Location(ContractModel):
    """A storage location: where, and what holds it."""

    code: LocationCode
    map: Identifier
    floor: FloorId
    source: Identifier
    """The scene primitive it comes from: a rack, or a location drawn by hand."""

    bay: PositiveInt | None = None
    """A rack's slot: its bay, level, slot and side, counted from 1 from the rack's start."""

    level: PositiveInt | None = None
    slot: PositiveInt | None = None
    side: PositiveInt | None = None
    footprint: Ring
    """Its outline on the floor, in site metres."""

    base: NonNegativeFloat
    """Its bottom, metres above the floor."""

    height: NonNegativeFloat
    """0 for a location on the floor, drawn flat."""


class LocationList(ContractModel):
    locations: tuple[Location, ...]
    total: int = Field(ge=0)
    """Locations that match, of which the first `limit` are listed."""


class LocationIndex:
    """Every published map's locations, by map and code."""

    def __init__(self) -> None:
        self._maps: dict[str, dict[str, Location]] = {}

    def replace(self, locations: Iterable[Location]) -> None:
        """Take these in place of all the ones known. A code given twice keeps its first:
        publishing refuses such maps, but older versions may hold some."""
        maps: dict[str, dict[str, Location]] = {}
        for location in locations:
            maps.setdefault(location.map, {}).setdefault(location.code, location)
        self._maps = maps

    def get(self, map_slug: str, code: str) -> Location | None:
        return self._maps.get(map_slug, {}).get(code)

    def count(self, map_slug: str | None = None) -> int:
        if map_slug is not None:
            return len(self._maps.get(map_slug, {}))
        return sum(len(codes) for codes in self._maps.values())

    def find(
        self,
        map_slug: str,
        *,
        floor: str | None = None,
        prefix: str = "",
        limit: int = MAX_LISTED,
    ) -> LocationList:
        """A map's locations by code, those of a floor or starting with `prefix` (any case)."""
        wanted = prefix.casefold()
        found = [
            location
            for code, location in sorted(self._maps.get(map_slug, {}).items())
            if (floor is None or location.floor == floor) and code.casefold().startswith(wanted)
        ]
        return LocationList(locations=tuple(found[:limit]), total=len(found))


# --- state -----------------------------------------------------------------------------------

Occupancy = Literal["empty", "partial", "full", "blocked"]

MAX_ITEMS: Final = 100
"""Items one location's state lists at most."""

MAX_ATTRIBUTES: Final = 4096
"""Bytes of a state's attributes, as JSON."""

MAX_BATCH: Final = 5000
"""States one request writes at most."""


class LocationItem(ContractModel):
    """What a location holds of one article, as the warehouse system says it."""

    article: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    description: Annotated[str, StringConstraints(max_length=500)] | None = None
    qty: float | None = None
    unit: Annotated[str, StringConstraints(max_length=32)] | None = None
    lot: Annotated[str, StringConstraints(max_length=128)] | None = None


class LocationStateFields(ContractModel):
    occupancy: Occupancy | None = None
    """`None` when the warehouse system does not say it."""

    items: tuple[LocationItem, ...] = Field(default=(), max_length=MAX_ITEMS)
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """Anything else the warehouse system says (a type, a weight, a blocking reason)."""

    @field_validator("attributes")
    @classmethod
    def _small(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(value)) > MAX_ATTRIBUTES:
            raise ValueError(f"attributes of more than {MAX_ATTRIBUTES} bytes as JSON")
        return value


class LocationStateWrite(LocationStateFields):
    """A location's whole state, as written: it replaces what was there."""

    at: UtcDatetime | None = None
    """When it was so, by the source's clock: an older write than the one kept is dropped.
    Without it, now."""


class LocationStateEntry(LocationStateWrite):
    """One location's state in a batch."""

    code: LocationCode


class LocationStateBatch(ContractModel):
    states: tuple[LocationStateEntry, ...] = Field(min_length=1, max_length=MAX_BATCH)


class LocationState(LocationStateFields):
    """A location's state, as kept."""

    code: LocationCode
    updated_at: UtcDatetime
    """When it was so: the source's time, or when it was written."""

    source: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    """Who said it: a connector, an API token's account, a person."""


class LocationStatesWritten(ContractModel):
    """What a write did."""

    changed: int = Field(ge=0)
    """States that are now different (the others said the same again)."""

    stale: tuple[LocationCode, ...] = ()
    """Codes whose write was older than the state kept: dropped."""

    unknown: tuple[LocationCode, ...] = ()
    """Codes the published map does not have: dropped."""


class LocationChange(ContractModel):
    """A location's new state; `None` when it was cleared."""

    code: LocationCode
    state: LocationState | None

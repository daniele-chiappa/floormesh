"""Zone membership: which zones each entity is in, and when that changes.

Zones are polygons on a floor, typed by the map (`zone:danger` → type `danger`).
A point on a zone's boundary counts as inside; a point in a hole does not.

Positions jitter: on a zone's edge, a raw test would enter and leave it again
and again. Two settings of a zone steady it:

- `exit_margin` (metres): an entity inside leaves only once it is farther than
  this outside the zone;
- `min_dwell` (seconds): a visit shorter than this is no visit. The entity is
  in the zone, and `zone.entered` is published (with the time it came in),
  once it has stayed that long; `confirm` checks the entities that stopped
  reporting meanwhile.

Every stay's start is kept, so that `zone.exited` says how long it lasted.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import shapely
from pydantic import NonNegativeFloat

from floormesh.core.entity import Position
from floormesh.core.events import ZoneRef
from floormesh.core.geometry import Ring
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier, Kind


class Zone(ContractModel):
    id: Identifier
    floor: FloorId
    type: Kind
    name: str | None = None
    shape: Ring
    holes: tuple[Ring, ...] = ()
    parent: Identifier | None = None
    """The zone it belongs to (ADR-0025): a department's, for a work centre."""

    level: Kind | None = None
    """Makes it a place: `department`, `work_centre`... (free labels, after ISA-95)."""

    exit_margin: NonNegativeFloat = 0.0
    """Metres outside the zone an entity inside must go before it has left."""

    min_dwell: NonNegativeFloat = 0.0
    """Seconds an entity must stay before it has entered: shorter visits do not count."""

    private: bool = False
    """People in it are neither shown nor recorded (a privacy zone, ADR-0028: a toilet)."""

    def ref(self) -> ZoneRef:
        return ZoneRef(id=self.id, type=self.type, name=self.name)


@dataclass(frozen=True, slots=True)
class ZoneTransition:
    """Zones an entity entered and left with one position change, sorted by id."""

    entered: tuple[Zone, ...] = ()
    exited: tuple[Zone, ...] = ()
    since: Mapping[str, datetime] = field(default_factory=dict)
    """When each stay entered or left began (by zone id), when known."""

    def __bool__(self) -> bool:
        return bool(self.entered or self.exited)


@dataclass(slots=True)
class _FloorIndex:
    zones: list[Zone] = field(default_factory=list)
    tree: shapely.STRtree | None = None


@dataclass(slots=True)
class _Arrival:
    """An entity inside a zone with a `min_dwell`, not long enough yet."""

    since: datetime
    """The time of the first position inside (the source's)."""

    seen: datetime
    """When the server received it: how long it stayed is measured on the server's clock."""


class ZoneEngine:
    def __init__(self, zones: Iterable[Zone] = ()) -> None:
        self._zones: dict[str, Zone] = {}
        self._polygons: dict[str, shapely.Polygon] = {}
        self._floors: dict[str, _FloorIndex] = {}
        self._membership: dict[str, frozenset[str]] = {}
        self._stays: dict[str, dict[str, datetime]] = {}
        self._arrivals: dict[str, dict[str, _Arrival]] = {}
        self._last: dict[str, Position] = {}
        self.set_zones(zones)

    @property
    def zones(self) -> tuple[Zone, ...]:
        return tuple(self._zones.values())

    def private_at(self, position: Position | None) -> bool:
        """Whether a position is in a privacy zone."""
        return any(self._zones[z].private for z in self.locate(position) if z in self._zones)

    def set_zones(self, zones: Iterable[Zone]) -> None:
        """Replace every zone, e.g. when a map version is published.

        Memberships in zones that no longer exist are dropped without events;
        entities enter new zones on their next position update.
        """
        by_id: dict[str, Zone] = {}
        floors: dict[str, _FloorIndex] = {}
        polygons: dict[str, list[shapely.Polygon]] = {}
        by_zone: dict[str, shapely.Polygon] = {}
        for zone in zones:
            if zone.id in by_id:
                raise ValueError(f"duplicate zone id {zone.id!r}")
            polygon = shapely.Polygon(zone.shape, zone.holes)
            if not polygon.is_valid:
                reason = shapely.is_valid_reason(polygon)
                raise ValueError(f"zone {zone.id!r} has an invalid outline: {reason}")
            by_id[zone.id] = zone
            by_zone[zone.id] = polygon
            floors.setdefault(zone.floor, _FloorIndex()).zones.append(zone)
            polygons.setdefault(zone.floor, []).append(polygon)
        for floor, index in floors.items():
            index.tree = shapely.STRtree(polygons[floor])
            for polygon in polygons[floor]:
                shapely.prepare(polygon)

        self._zones = by_id
        self._polygons = by_zone
        self._floors = floors
        self._membership = {
            entity_id: frozenset(zone_id for zone_id in zone_ids if zone_id in by_id)
            for entity_id, zone_ids in self._membership.items()
        }
        for table in (self._stays, self._arrivals):
            for zone_ids in table.values():
                for zone_id in [z for z in zone_ids if z not in by_id]:
                    del zone_ids[zone_id]

    def locate(self, position: Position | None) -> frozenset[str]:
        """Ids of the zones that contain `position`."""
        if position is None:
            return frozenset()
        index = self._floors.get(position.floor)
        if index is None or index.tree is None:
            return frozenset()
        hits = index.tree.query(shapely.Point(position.x, position.y), predicate="covered_by")
        return frozenset(index.zones[int(i)].id for i in hits)

    def membership(self, entity_id: str) -> frozenset[str]:
        return self._membership.get(entity_id, frozenset())

    def update(self, entity_id: str, position: Position | None) -> ZoneTransition:
        """Record the entity's new position and report the zones it entered and left."""
        before = self.membership(entity_id)
        inside = self.locate(position)
        stays = self._stays.setdefault(entity_id, {})
        arrivals = self._arrivals.setdefault(entity_id, {})
        kept = frozenset(z for z in before if z in inside or self._near(z, position))
        exited = before - kept
        since = {z: stays.pop(z) for z in exited if z in stays}
        entered = (
            self._arrive(sorted(inside - before), position, stays, arrivals, since)
            if position is not None
            else set()
        )
        for zone_id in [z for z in arrivals if z not in inside]:
            del arrivals[zone_id]  # gone before it had stayed long enough: no visit
        self._set(entity_id, kept | entered, position)
        return ZoneTransition(
            entered=self._sorted(entered), exited=self._sorted(exited), since=since
        )

    def _arrive(
        self,
        zone_ids: list[str],
        position: Position,
        stays: dict[str, datetime],
        arrivals: dict[str, _Arrival],
        since: dict[str, datetime],
    ) -> set[str]:
        """Of the zones a position is newly inside, those it has now entered."""
        entered: set[str] = set()
        for zone_id in zone_ids:
            zone = self._zones[zone_id]
            arrival = arrivals.get(zone_id)
            if zone.min_dwell <= 0:
                entered.add(zone_id)
                stays[zone_id] = since[zone_id] = position.ts_source
            elif arrival is None:
                arrivals[zone_id] = _Arrival(position.ts_source, position.ts_received)
            elif position.ts_received - arrival.seen >= timedelta(seconds=zone.min_dwell):
                entered.add(zone_id)
                stays[zone_id] = since[zone_id] = arrival.since
                del arrivals[zone_id]
        return entered

    def confirm(self, now: datetime) -> dict[str, ZoneTransition]:
        """Entries due by now (server time) of entities that have not reported since."""
        due: dict[str, ZoneTransition] = {}
        for entity_id, arrivals in list(self._arrivals.items()):
            ready = [
                zone_id
                for zone_id, arrival in arrivals.items()
                if now - arrival.seen >= timedelta(seconds=self._zones[zone_id].min_dwell)
            ]
            if not ready:
                continue
            stays = self._stays.setdefault(entity_id, {})
            since = {}
            for zone_id in ready:
                stays[zone_id] = since[zone_id] = arrivals.pop(zone_id).since
            self._set(entity_id, self.membership(entity_id) | set(ready), self._last.get(entity_id))
            due[entity_id] = ZoneTransition(entered=self._sorted(ready), since=since)
        return due

    def forget(self, entity_id: str) -> ZoneTransition:
        """Drop the entity, reporting the zones it was in (and since when)."""
        stays = self._stays.pop(entity_id, {})
        self._arrivals.pop(entity_id, None)
        self._last.pop(entity_id, None)
        exited = self._membership.pop(entity_id, frozenset())
        return ZoneTransition(
            exited=self._sorted(exited), since={z: stays[z] for z in exited if z in stays}
        )

    def _near(self, zone_id: str, position: Position | None) -> bool:
        """Whether a position is within a zone's exit margin (outside it, on its floor)."""
        zone = self._zones[zone_id]
        if position is None or zone.exit_margin <= 0 or position.floor != zone.floor:
            return False
        point = shapely.Point(position.x, position.y)
        return bool(self._polygons[zone_id].distance(point) <= zone.exit_margin)

    def _set(self, entity_id: str, zones: frozenset[str], position: Position | None) -> None:
        if zones:
            self._membership[entity_id] = zones
        else:
            self._membership.pop(entity_id, None)
        if position is not None:
            self._last[entity_id] = position
        if not self._stays.get(entity_id):
            self._stays.pop(entity_id, None)
        if not self._arrivals.get(entity_id):
            self._arrivals.pop(entity_id, None)

    def _sorted(self, zone_ids: Iterable[str]) -> tuple[Zone, ...]:
        return tuple(self._zones[zone_id] for zone_id in sorted(zone_ids))

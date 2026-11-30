"""Evacuation and roll call (ADR-0028).

Someone with `evacuation:call` on a view calls an evacuation: every siren
sounds the evacuation tone, simulated people walk to their nearest muster
point, and the roll call starts. Who is **present** is who was clocked in when
it was called (time clocks, ADR-0025); a person has **arrived** once seen in a
muster point (an amenity zone of kind `muster_point`), by their badge; the
others are **missing**. A muster point on another floor counts as well: people
come down from the floors above (ADR-0065). The roll call is by place: the places
of the time clock each one clocked in at, and all of it; and where those missing
were seen last, by floor, for whoever looks for them. It is counts: names only
for those who see people as they are (`persons:full`), from the registry of
people (ADR-0041), else from the tracked person with the badge, with the floor
each one is on. Ending the evacuation silences the sirens and sends people back.

The evacuation lives in memory (one at a time); its start and end are events
kept with the history (`evacuation.started`, `evacuation.ended`).
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import shapely

from floormesh.core.bus import EventBus
from floormesh.core.containment import PERSON_KINDS
from floormesh.core.events import EvacuationEnded, EvacuationStarted
from floormesh.core.model import ContractModel
from floormesh.core.places import PlaceTree
from floormesh.core.state import EntityStore
from floormesh.core.types import FloorId, Identifier, Kind, UtcDatetime
from floormesh.live.access import Grant
from floormesh.views.errors import ConflictError, NotFoundError
from floormesh.views.navigation import NavigationService

MUSTER: Final = "muster_point"
ALL: Final = "all"
"""The roll call's line for all of it."""


class RollCallPlace(ContractModel):
    place: Identifier
    """A place, or `all`."""

    name: str | None = None
    level: Kind | None = None
    present: int
    arrived: int
    missing: int


class RollCallFloor(ContractModel):
    floor: FloorId | None
    """A floor of the view; `null`: not seen, or on a floor the view does not show (in a
    privacy zone, say)."""

    missing: int
    """Those missing seen last there."""


class RollCallPerson(ContractModel):
    badge: str
    name: str | None = None
    places: tuple[Identifier, ...]
    """Where they clocked in."""

    floor: FloorId | None = None
    """Where they are seen last, of the view's floors."""

    clocked_in_at: UtcDatetime | None = None
    """When: a clock-in of yesterday is a clock-out forgotten, more likely than someone
    still inside."""

    arrived: bool


class Evacuation(ContractModel):
    active: bool
    started_at: UtcDatetime | None = None
    started_by: str | None = None
    ended_at: UtcDatetime | None = None
    note: str | None = None
    roll_call: tuple[RollCallPlace, ...] = ()
    """All of it first, then by place, as the view shows its places."""

    missing_on: tuple[RollCallFloor, ...] = ()
    """Where those missing were seen last: the view's floors by id, then elsewhere; only
    where some are."""

    people: tuple[RollCallPerson, ...] | None = None
    """Who, only to those who see people as they are (`persons:full`)."""

    can_call: bool = False
    """You may call an evacuation, or end it, here (`evacuation:call`)."""


@dataclass(slots=True)
class _Call:
    started_at: datetime
    started_by: str | None
    note: str | None
    present: dict[str, str]
    """badge → the time clock they clocked in at."""

    since: dict[str, datetime] = field(default_factory=dict)
    """badge → when."""

    arrived: set[str] = field(default_factory=set)
    ended_at: datetime | None = None


class EvacuationService:
    def __init__(
        self,
        bus: EventBus,
        entities: EntityStore,
        navigation: NavigationService,
        *,
        present: Callable[[], dict[str, str]],
        places_of: Callable[[str], frozenset[str]],
        places: Callable[[], PlaceTree],
        names: Callable[[str], str | None] = lambda badge: None,
        clocked_in: Callable[[str], datetime | None] = lambda badge: None,
        check_out: Callable[[str, str | None], object] = lambda badge, actor: None,
        clock: Callable[[], datetime],
    ) -> None:
        """`present` gives who is clocked in (badge → time clock), `clocked_in` since when;
        `places_of` the places an entity is in; `names` who has a badge, by the registry of
        people (ADR-0041); `check_out` clocks someone out by hand."""
        self._bus = bus
        self._entities = entities
        self._navigation = navigation
        self._present = present
        self._places_of = places_of
        self._places = places
        self._names = names
        self._clocked_in = clocked_in
        self._check_out = check_out
        self._clock = clock
        self._call: _Call | None = None

    @property
    def active(self) -> bool:
        return self._call is not None and self._call.ended_at is None

    def start(self, actor: str | None, note: str | None = None) -> None:
        if self.active:
            raise ConflictError("an evacuation is under way already")
        now = self._clock()
        # Clocked in at a time clock still on the maps (not one gone since, with its badges).
        present = {b: c for b, c in self._present().items() if self._entities.get(c) is not None}
        since = {b: t for b in present if (t := self._clocked_in(b)) is not None}
        self._call = _Call(now, actor, note, present, since)
        self.step()
        self._bus.publish(
            EvacuationStarted(ts=now, actor=actor, note=note, present=len(self._call.present))
        )

    def end(self, actor: str | None) -> None:
        call = self._call
        if call is None or call.ended_at is not None:
            raise ConflictError("no evacuation is under way")
        self.step()
        call.ended_at = self._clock()
        arrived = len(call.arrived & call.present.keys())
        self._bus.publish(
            EvacuationEnded(
                ts=call.ended_at, actor=actor, arrived=arrived, missing=len(call.present) - arrived
            )
        )

    def check_out(self, badge: str, actor: str | None) -> None:
        """Someone counted present who is not inside (a clock-out forgotten): out of the
        roll call, and no longer clocked in."""
        call = self._call
        if call is None or call.ended_at is not None:
            raise ConflictError("no evacuation is under way")
        if badge not in call.present:
            raise NotFoundError(f"{badge!r} is not in the roll call")
        if badge in call.arrived:
            raise ConflictError(f"{badge!r} has reached a muster point already")
        del call.present[badge]
        call.since.pop(badge, None)
        self._check_out(badge, actor)

    def step(self) -> None:
        """Who reached a muster point now (once there, they have arrived)."""
        call = self._call
        if call is None or call.ended_at is not None:
            return
        musters: dict[str, list[shapely.Polygon]] = {}
        for entity in self._entities.snapshot():
            badge = entity.attributes.get("badge")
            if entity.kind not in PERSON_KINDS or entity.position is None:
                continue
            if not isinstance(badge, str) or badge not in call.present or badge in call.arrived:
                continue
            floor = entity.position.floor
            if floor not in musters:
                musters[floor] = [a.area for a in self._navigation.amenities(floor, MUSTER)]
            point = shapely.Point(entity.position.x, entity.position.y)
            if any(area.covers(point) for area in musters[floor]):
                call.arrived.add(badge)

    def status(self, grant: Grant) -> Evacuation:
        """The evacuation as the view may tell it."""
        view = grant.view
        call = self._call
        if call is None:
            return Evacuation(active=False, can_call=view.can_call_evacuation)
        tree = self._places()
        shown = {
            p
            for p in tree.places
            if tree.zone(p).floor in view.floors
            and (not view.spec.filters.zones or p in view.zone_filter)
        }
        counts: dict[str, list[int]] = {}
        people: list[RollCallPerson] = []
        seen = self._floors(view.floors)
        missing_on: dict[str | None, int] = {}
        for badge, clock_id in sorted(call.present.items()):
            places = tuple(sorted(self._places_of(clock_id) & shown))
            arrived = badge in call.arrived
            if not arrived:
                missing_on[seen.get(badge)] = missing_on.get(seen.get(badge), 0) + 1
            for place in (ALL, *places):
                line = counts.setdefault(place, [0, 0])
                line[0] += 1
                line[1] += arrived
            people.append(
                RollCallPerson(
                    badge=badge,
                    name=self._name(badge),
                    places=places,
                    clocked_in_at=call.since.get(badge),
                    floor=seen.get(badge),
                    arrived=arrived,
                )
            )
        order = [ALL, *(p for p, _ in tree.depth_first(shown) if p in counts)]
        counts.setdefault(ALL, [0, 0])
        lines = []
        for place in order:
            there, came = counts[place]
            zone = tree.zone(place) if place != ALL else None
            lines.append(
                RollCallPlace(
                    place=place,
                    name=zone.name if zone is not None else None,
                    level=zone.level if zone is not None else None,
                    present=there,
                    arrived=came,
                    missing=there - came,
                )
            )
        return Evacuation(
            active=call.ended_at is None,
            started_at=call.started_at,
            started_by=call.started_by,
            ended_at=call.ended_at,
            note=call.note,
            roll_call=tuple(lines),
            missing_on=tuple(
                RollCallFloor(floor=floor, missing=missing_on[floor])
                for floor in (*sorted(view.floors), None)
                if floor in missing_on
            ),
            people=tuple(people) if view.persons == "full" else None,
            can_call=view.can_call_evacuation,
        )

    def _floors(self, floors: Collection[str]) -> dict[str, str]:
        """badge → the floor its person is on, of `floors` (none in a privacy zone: no
        position)."""
        found = {}
        for entity in self._entities.snapshot():
            badge = entity.attributes.get("badge")
            if entity.kind not in PERSON_KINDS or not isinstance(badge, str):
                continue
            if entity.position is not None and entity.position.floor in floors:
                found[badge] = entity.position.floor
        return found

    def _name(self, badge: str) -> str | None:
        """By the registry of people, else the tracked person with the badge."""
        if (registered := self._names(badge)) is not None:
            return registered
        for entity in self._entities.snapshot():
            if entity.kind in PERSON_KINDS and entity.attributes.get("badge") == badge:
                name = entity.attributes.get("name")
                return str(name) if name else entity.id
        return None

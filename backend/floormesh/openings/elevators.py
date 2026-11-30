"""Elevator cars (ADR-0064): where a car is, and the landing doors it opens.

A car is an entity of kind `elevator` whose `attributes.elevator` names its shaft (an
`elevator` of the published maps, by its id), reported on any floor the shaft joins, `z`
above it, and as open as its doors are (`attributes.doors`, 0 closed to 1 open). Its
connector need not know the map's floors: the server places it as it takes it in
(`ElevatorService.place`), on the highest floor the shaft serves at or below it, `z` above
that floor, at the shaft's middle, facing out of the landing door there. It adds what
drawing it takes, `attributes.car`:

- `size`: its depth (front to back), width (along its door) and height, the shaft's
  inside;
- `plan`: its footprint along the map's `x` and `y`, metres, to draw it unturned in 2D;
- `door`: how wide its door is, the landing door's width (`null` with no landing door);
- `leaf`: how far each of its door's two leaves has slid open, metres;
- `level`: the floor it is level with (within `LEVEL`), `null` between floors.

The landing door of the floor a car is level with is as open as the car's doors; the
others stay closed (`ElevatorService.actuator`, for `floormesh.openings.service`). A shaft
with no car leaves its landing doors to the devices linked to them, if any.

Who rides a car (ADR-0068): an entity other than a car (a person, a vehicle, a tagged thing)
whose source says where it is on a floor and not how high (`z` 0: a VDA 5050 vehicle, a tag
located in 2D) gets in a car inside its footprint, on the floor the car is level with, and
is in it while it stays inside its footprint, on whatever floor its source says (it may not
know the car went). It is then on the car's floor and at its height, each time its source
says where it is, and has the attribute `riding`: the car's id. Out of the car, it is where
its source says again. In a shaft without a car (none reported), it is only `riding` the
shaft (its id): a vehicle that goes from one map to another there is on the first floor and
then on the other, and clients take it up the shaft between the two. One whose source ever
says it is above its floor (`z`: a simulated person on the stairs or in an elevator of its
own, a 3D locating system) is never placed in a car, so that the server never undoes what
its source says: it is only `riding` a car whose footprint it is in at the car's height
(`ALONG`), a simulated person in a simulator's car (iteration 21).

Who is on stairs or a ramp (iteration 21): one whose source says it is on a floor and not
how high, inside a stairs' or a ramp's footprint, on the floor it is drawn on or on the
floor it reaches where that floor has no floor of its own (its hole, or past its edge), is
on the floor it is drawn on, as high as its flights or runs are there along its axis. A
vehicle's map is often the floor it left until it is off a ramp: it no longer floats over
the ramp or rides under it, to jump half a metre at an end.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

import shapely
from shapely.geometry.base import BaseGeometry
from shapely.prepared import PreparedGeometry, prep

from floormesh.core.entity import Entity, Position
from floormesh.core.state import EntityStore
from floormesh.mapping.journeys import along_line, climb_knots, height_at
from floormesh.mapping.navigation import vertical_ends
from floormesh.mapping.primitives import ExtrusionPrimitive, OpeningPrimitive, PolygonPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.verticals import CAR_GAP, car_frame

KIND: Final = "elevator"
"""The kind of a car's entity."""

LEVEL: Final = 0.02
"""How near a floor, metres, a car is level with it: its landing door may open."""

HEIGHT: Final = 2.3
"""How high a car is, metres."""

RIDING: Final = "riding"
"""A rider's attribute while in a car: the car's id, or its shaft's in a shaft without one."""

RIDING_IN: Final = "riding_in"
"""Which `riding` names, `car` or `shaft` (iteration 22): a view that leaves the car out
still says it is a car."""

INSIDE: Final = 0.05
"""How far out of a car's footprint, metres, a rider still is in it (rounding, jitter)."""

ALONG: Final = 0.3
"""How near a car's height, metres, one whose source says how high it is is in it."""

GAP: Final = CAR_GAP
"""Between a car and its shaft's walls, each side, metres."""

type Pt = tuple[float, float]
type Prepared = PreparedGeometry[BaseGeometry]
"""A geometry prepared for many `covers` (lazily: `PreparedGeometry` takes no type at run time)."""
type ShaftKey = tuple[str, str]
"""A shaft by the floor it starts from and its id: ids are unique on a floor alone."""


@dataclass(frozen=True, slots=True)
class Landing:
    """A floor a shaft serves, with its landing door."""

    floor: str
    elevation: float
    door: str | None = None
    """The landing door's id (an opening's)."""

    theta: float | None = None
    """A car's heading there, out of the landing door."""

    centre: Pt | None = None
    size: tuple[float, float] | None = None
    """A car's depth and width there, facing its landing door."""

    width: float = 0.0
    """The landing door's."""


@dataclass(frozen=True, slots=True)
class Shaft:
    key: ShaftKey
    joins: frozenset[str]
    """The floors it goes through, its ends' among them."""

    landings: tuple[Landing, ...]
    """The floors it serves (published), by elevation."""

    centre: Pt
    size: tuple[float, float]
    """A car's depth and width facing `+x`, when no landing door says which way it faces."""


@dataclass(frozen=True, slots=True)
class Flight:
    """A stairs or a ramp, for who is on it: where it is, how high along its axis."""

    key: ShaftKey
    top: str
    """The floor it reaches."""

    area: Prepared
    """Its footprint, on the floor it is drawn on."""

    axis: tuple[Pt, ...]
    knots: tuple[tuple[float, float], ...]
    """How high it is along its axis (`climb_knots`)."""

    above: Prepared | None
    """The floor it reaches where that floor has floor of its own: one standing there is
    on it, not on the flight below."""


@dataclass(slots=True)
class _Seen:
    """What the scenes say of a shaft."""

    outline: tuple[Pt, ...] = ()
    joins: tuple[str, ...] = ()
    serves: tuple[str, ...] = ()
    wall: float = 0.0
    doors: dict[str, OpeningPrimitive] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Shafts:
    """The published floors' shafts, and what finding them takes."""

    elevations: dict[str, float] = field(default_factory=dict)
    by_key: dict[ShaftKey, Shaft] = field(default_factory=dict)
    by_id: dict[str, tuple[Shaft, ...]] = field(default_factory=dict)
    """By their ids, the lowest first."""

    doors: dict[str, tuple[ShaftKey, str]] = field(default_factory=dict)
    """Landing doors' ids: their shafts', and their floors."""

    flights: tuple[Flight, ...] = ()
    """The stairs and ramps that reach another floor."""


def shafts_of(scenes: Iterable[FloorScene]) -> Shafts:
    """The shafts of these floors, their landings and landing doors."""
    scenes = list(scenes)
    elevations = {s.floor.id: s.floor.elevation for s in scenes}
    seen: dict[ShaftKey, _Seen] = {}
    for scene in scenes:
        floor = scene.floor.id
        for p in scene.primitives:
            said = p.properties
            if isinstance(p, PolygonPrimitive) and p.kind == KIND:
                drawn = seen.setdefault((floor, p.id), _Seen())
                drawn.outline = tuple((x, y) for x, y in p.shape)
                drawn.joins = _floors(said.get("floors")) or (floor,)
                drawn.serves = _floors(said.get("serves")) or (floor,)
                continue
            lift, bottom = said.get("elevator"), said.get("from")
            if not isinstance(lift, str) or not isinstance(bottom, str):
                continue
            if isinstance(p, ExtrusionPrimitive) and p.kind == "wall":
                thickness = said.get("thickness")
                if isinstance(thickness, int | float) and not isinstance(thickness, bool):
                    seen.setdefault((bottom, lift), _Seen()).wall = float(thickness)
            elif isinstance(p, OpeningPrimitive) and said.get("landing") == floor:
                seen.setdefault((bottom, lift), _Seen()).doors.setdefault(floor, p)
    by_key = {
        key: shaft
        for key, what in sorted(seen.items())
        if (shaft := _shaft(key, what, elevations)) is not None
    }
    by_id: dict[str, list[Shaft]] = {}
    for shaft in sorted(by_key.values(), key=lambda s: elevations[s.key[0]]):
        by_id.setdefault(shaft.key[1], []).append(shaft)
    doors: dict[str, tuple[ShaftKey, str]] = {}
    for shaft in by_key.values():
        for landing in shaft.landings:
            if landing.door is not None:
                doors.setdefault(landing.door, (shaft.key, landing.floor))
    by_floor = {s.floor.id: s for s in scenes}
    flights = tuple(_flights(scenes, by_floor, elevations))
    return Shafts(elevations, by_key, {k: tuple(v) for k, v in by_id.items()}, doors, flights)


def _flights(
    scenes: Iterable[FloorScene],
    by_floor: dict[str, FloorScene],
    elevations: dict[str, float],
) -> Iterable[Flight]:
    """The stairs and ramps of these floors that reach another of them."""
    grounds: dict[str, Prepared | None] = {}
    for scene in scenes:
        floor = scene.floor.id
        drawn = {
            p.id: p
            for p in scene.primitives
            if isinstance(p, PolygonPrimitive) and p.kind in ("stairs", "ramp")
        }
        for end in vertical_ends(scene):
            primitive = drawn.get(end.vertical)
            if end.to is None or end.to not in elevations or primitive is None or not end.line:
                continue
            if end.to not in grounds:
                grounds[end.to] = _ground(by_floor.get(end.to))
            rise = elevations[end.to] - elevations[floor]
            yield Flight(
                key=(floor, end.vertical),
                top=end.to,
                area=prep(shapely.Polygon(primitive.shape, primitive.holes)),
                axis=end.line,
                knots=climb_knots(end.line, end.slopes, rise),
                above=grounds[end.to],
            )


def _ground(scene: FloorScene | None) -> Prepared | None:
    """Where a floor has floor of its own: its floors, cut where stairs come up."""
    if scene is None:
        return None
    floors = [
        shapely.Polygon(p.shape, p.holes)
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive) and p.kind == "floor"
    ]
    return prep(shapely.union_all(floors)) if floors else None


def _shaft(key: ShaftKey, seen: _Seen, elevations: dict[str, float]) -> Shaft | None:
    if len(seen.outline) < 3 or key[0] not in elevations:
        return None  # its floor's outline is not published
    inset = seen.wall + GAP
    landings = []
    for floor in seen.serves:
        if floor not in elevations:
            continue
        door = seen.doors.get(floor)
        if door is None:
            landings.append(Landing(floor, elevations[floor]))
            continue
        theta = _angle(door.theta - math.pi / 2)
        centre, size = car_frame(seen.outline, theta, inset)
        landings.append(Landing(floor, elevations[floor], door.id, theta, centre, size, door.width))
    if not landings:
        return None
    landings.sort(key=lambda landing: landing.elevation)
    centre, size = car_frame(seen.outline, 0.0, inset)
    return Shaft(key, frozenset(seen.joins), tuple(landings), centre, size)


class ElevatorService:
    def __init__(self, store: EntityStore) -> None:
        self._store = store
        self.shafts = Shafts()
        """Replaced whole (`set_shafts`): what reads it takes it once."""

        self._car_of: dict[ShaftKey, str] = {}
        self._shaft_of: dict[str, ShaftKey] = {}
        """Cars by their shafts, and back."""

        self._own_height: set[str] = set()
        """Entities whose sources said once how high they are: they ride nothing."""

    def set_shafts(self, shafts: Shafts) -> None:
        """The published floors' shafts now (`shafts_of`, which may run in a thread)."""
        self.shafts = shafts

    # --- cars ---------------------------------------------------------------------------

    def place(self, entity: Entity, moved: bool = True) -> Entity:
        """An entity as the server keeps it (the ingestion's, before it is stored): a car
        placed in its shaft, with `car`; one in a car on the car's floor and at its height,
        `riding` it; any other as it is. `moved`: the patch said where it is."""
        if entity.kind != KIND:
            return self._ride(entity, moved)
        if entity.position is None:
            return entity
        reported, shafts = entity.position, self.shafts
        shaft = _find(shafts, entity.attributes.get("elevator"), reported.floor)
        if shaft is None:
            return entity
        height = shafts.elevations[reported.floor] + reported.z
        landing = next(
            (s for s in reversed(shaft.landings) if s.elevation <= height + LEVEL),
            shaft.landings[0],
        )
        z = round(height - landing.elevation, 4)
        facing = landing if landing.theta is not None else next(
            (s for s in shaft.landings if s.theta is not None), None
        )  # fmt: skip
        centre = facing.centre if facing is not None and facing.centre else shaft.centre
        size = facing.size if facing is not None and facing.size else shaft.size
        theta = facing.theta if facing is not None else reported.theta
        width = facing.width if facing is not None else 0.0
        doors = _fraction(entity.attributes.get("doors"))
        turn = theta or 0.0
        across = (abs(size[0] * math.cos(turn)) + abs(size[1] * math.sin(turn)),
                  abs(size[0] * math.sin(turn)) + abs(size[1] * math.cos(turn)))  # fmt: skip
        car: dict[str, object] = {
            "size": [size[0], size[1], HEIGHT],
            "plan": [round(across[0], 4), round(across[1], 4)],
            "door": width or None,
            "leaf": round(doors * width / 2, 4),
            "level": landing.floor if abs(z) <= LEVEL else None,
        }
        self._car_of[shaft.key] = entity.id
        self._shaft_of[entity.id] = shaft.key
        position = reported.model_copy(
            update={"floor": landing.floor, "x": centre[0], "y": centre[1], "z": z,
                    "theta": theta, "orientation": None}
        )  # fmt: skip
        return entity.model_copy(
            update={"position": position, "attributes": {**entity.attributes, "car": car}}
        )

    # --- riders ---------------------------------------------------------------------------

    def _ride(self, entity: Entity, moved: bool) -> Entity:
        """An entity in a car (`riding` it) or not, as its source says where it is now."""
        if not moved:
            return entity  # where it was placed stands
        position = entity.position
        if position is not None and position.z > LEVEL:
            self._own_height.add(entity.id)
        if position is not None and entity.id in self._own_height:
            along = self._along(position)
            return _riding(entity, along.id if along is not None else None, "car")
        found = (
            self._around(position, entity.attributes.get(RIDING)) if position is not None else None
        )
        if found is None:
            on = self._on_flight(position) if position is not None else None
            if on is not None and position is not None:
                floor, z = on
                moved_to = position.model_copy(update={"floor": floor, "z": z})
                entity = entity.model_copy(update={"position": moved_to})
            return _riding(entity, None)
        car, shaft = found
        update: dict[str, object] = {
            "attributes": {
                **entity.attributes,
                RIDING: car.id if car else shaft.key[1],
                RIDING_IN: "car" if car else "shaft",
            }
        }
        if car is not None and car.position is not None and position is not None:
            update["position"] = position.model_copy(
                update={"floor": car.position.floor, "z": car.position.z}
            )
        return entity.model_copy(update=update)

    def _around(self, position: Position, riding: object) -> tuple[Entity | None, Shaft] | None:
        """The car a position is in, on a floor its shaft goes through: one it is `riding`
        already, wherever the car is, or one level with its floor (getting on); or, in a
        shaft without a car, the shaft."""
        point = (position.x, position.y)
        for shaft in self.shafts.by_key.values():
            if position.floor not in shaft.joins:
                continue
            car_id = self._car_of.get(shaft.key)
            car = self._store.get(car_id) if car_id is not None else None
            said = car.attributes.get("car") if car is not None else None
            if car is not None and car.position is not None and isinstance(said, dict):
                at = car.position
                size = _pair(said.get("size"))
                aboard = riding == car.id or said.get("level") == position.floor
                if aboard and size and _inside(point, (at.x, at.y), at.theta or 0.0, size):
                    return car, shaft
                continue
            landing = next((s for s in shaft.landings if s.floor == position.floor), None)
            if landing is not None and landing.centre and landing.size:
                frame = landing.centre, landing.theta or 0.0, landing.size
            else:
                frame = shaft.centre, 0.0, shaft.size
            if _inside(point, *frame):
                return None, shaft
        return None

    def _on_flight(self, position: Position) -> tuple[str, float] | None:
        """The floor and the height of one on a stairs or a ramp, which its source says
        nothing of: on the floor it is drawn on, as high as it is there."""
        point = (position.x, position.y)
        at = shapely.Point(point)
        for flight in self.shafts.flights:
            bottom = flight.key[0]
            if position.floor not in (bottom, flight.top) or not flight.area.covers(at):
                continue
            above = flight.above
            if position.floor == flight.top and above is not None and above.covers(at):
                continue  # on the floor it reaches, not on the flight under it
            z = height_at(flight.knots, along_line(flight.axis, point))
            return bottom, round(z, 4)
        return None

    def _along(self, position: Position) -> Entity | None:
        """The car whose footprint a position is in, at the car's height."""
        elevations = self.shafts.elevations
        if position.floor not in elevations:
            return None
        height = elevations[position.floor] + position.z
        for shaft in self.shafts.by_key.values():
            car_id = self._car_of.get(shaft.key)
            car = self._store.get(car_id) if car_id is not None else None
            said = car.attributes.get("car") if car is not None else None
            if car is None or car.position is None or not isinstance(said, dict):
                continue
            at = car.position
            size = _pair(said.get("size"))
            if at.floor not in elevations or size is None:
                continue
            if abs(elevations[at.floor] + at.z - height) > ALONG:
                continue
            if _inside((position.x, position.y), (at.x, at.y), at.theta or 0.0, size):
                return car
        return None

    def doors_of(self, entity: Entity) -> set[str]:
        """The landing doors a car's change may change: its shaft's."""
        key = self._shaft_of.get(entity.id)
        shaft = self.shafts.by_key.get(key) if key is not None else None
        if shaft is None:
            return set()
        return {landing.door for landing in shaft.landings if landing.door is not None}

    def actuator(self, door: OpeningPrimitive) -> Entity | None:
        """What drives a landing door: its shaft's car, as an actuator as open as the car's
        doors when level with the door's floor, else closed. `None` for an opening that is
        no landing door, or a shaft with no car."""
        found = self.shafts.doors.get(door.id)
        if found is None:
            return None
        key, floor = found
        car_id = self._car_of.get(key)
        car = self._store.get(car_id) if car_id is not None else None
        if car is None or car.kind != KIND:
            return None
        said = car.attributes.get("car")
        level = said.get("level") if isinstance(said, dict) else None
        position = _fraction(car.attributes.get("doors")) if level == floor else 0.0
        return Entity(
            id=car.id,
            kind="actuator",
            source=car.source,
            status=car.status,
            attributes={"position": position},
        )


def _riding(entity: Entity, name: str | None, kind: str = "car") -> Entity:
    """An entity `riding` this car (or shaft, `kind`), or none: its position as it is."""
    said = entity.attributes
    if said.get(RIDING) == name and said.get(RIDING_IN) == (kind if name is not None else None):
        return entity
    attributes = {k: v for k, v in said.items() if k not in (RIDING, RIDING_IN)}
    if name is not None:
        attributes[RIDING] = name
        attributes[RIDING_IN] = kind
    return entity.model_copy(update={"attributes": attributes})


def _inside(point: Pt, centre: Pt, theta: float, size: tuple[float, float]) -> bool:
    """Whether a point is in a footprint: `size` its depth along `theta` and its width."""
    dx, dy = point[0] - centre[0], point[1] - centre[1]
    along = dx * math.cos(theta) + dy * math.sin(theta)
    across = -dx * math.sin(theta) + dy * math.cos(theta)
    return abs(along) <= size[0] / 2 + INSIDE and abs(across) <= size[1] / 2 + INSIDE


def _pair(value: object) -> tuple[float, float] | None:
    """The first two numbers of a list (a car's `size`: its depth and width)."""
    if not isinstance(value, list) or len(value) < 2:
        return None
    a, b = value[0], value[1]
    if not isinstance(a, int | float) or not isinstance(b, int | float):
        return None
    return float(a), float(b)


def _find(shafts: Shafts, name: object, floor: str) -> Shaft | None:
    """The shaft of this id through this floor (the lowest, should two be)."""
    if not isinstance(name, str) or floor not in shafts.elevations:
        return None
    return next((s for s in shafts.by_id.get(name, ()) if floor in s.joins), None)


def _floors(value: object) -> tuple[str, ...]:
    return tuple(f for f in value if isinstance(f, str)) if isinstance(value, list) else ()


def _fraction(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    return min(1.0, max(0.0, float(value)))


def _angle(theta: float) -> float:
    """In `(-π, π]`."""
    turned = math.atan2(math.sin(theta), math.cos(theta))
    return math.pi if turned == -math.pi else turned

"""AMRs speaking VDA 5050 2.0 or 3.0 over MQTT, emulated for demos and tests (iteration 21).

`floormesh emulate vda5050 FILE` runs a small fleet on a site's floors as its master control
and its vehicles would, for the `vda5050` connector to read as it reads a real one. Each
vehicle speaks its `version`, on `<interface>/v2/<manufacturer>/<serial>/...` or `/v3/...`,
over a connection of its own:

- **Missions**: once its `dwell` at one of its `stations` is over, an AMR goes to another
  at random (the `seed` says which), by the quickest way its `profile` takes on the site's
  maps (ADR-0066), as an order of its master control: a node at each turn of the way, an
  edge between two, reported as a vehicle reports them (`orderId`, `nodeStates`,
  `edgeStates`, `lastNodeId`).
- **Orders by hand** (`order`, `instantActions`): an order from FloorMesh suspends the
  mission, is driven node to node, and the mission goes on once it is done. `startPause`,
  `stopPause`, `cancelOrder`, `stateRequest` and `factsheetRequest` are carried out.
- **Maps**: one a floor (`maps`), in the site's frame. Between two nodes on two floors'
  maps in an elevator's shaft, the AMR takes the elevator: it books the car through
  FloorMesh (`floormesh`: the car's `call-for-vehicle` action, as a fleet calls a lift
  through its controller), waits on the landing until the car is there with its doors open
  and it alone booked in it, drives in, stays localised on the map of the floor it got on
  at while the car goes, and is on the other floor's map once the doors open there. It says
  each time whether it is in the car (`aboard`), so that the doors wait for it.
  Without `floormesh`, or for a shaft whose car it does not know, it waits `TIMED_WAIT`
  and rides at `LIFT_SPEED`. Two nodes on two floors' maps elsewhere (a ramp's ends): it
  drives on and is on the other map once there.
- **Messages**: `connection` (`ONLINE`, retained, and a broken connection as the broker's
  last will), `factsheet` (the profile's length and width, its speed; retained), `state`
  every `state_every` and as soon as something happens, `visualization` every
  `visualization_every`.
"""

import asyncio
import contextlib
import itertools
import json
import logging
import math
import os
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal, Protocol, Self

import aiomqtt
import httpx
import structlog
from pydantic import Field, SecretStr, model_validator

from floormesh.connectors.base import ConnectorConfig
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.mqtt import BrokerConfig, client, payload_bytes
from floormesh.connectors.vda5050 import Vda5050Config
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, FloorId, Identifier
from floormesh.mapping.journeys import LIFT_SPEED, FloorPoint, Journey, Journeys
from floormesh.mapping.manifest import Profile
from floormesh.yamlio import load_yaml

log = structlog.get_logger(__name__)

TIMED_WAIT: Final = 10.0
"""Seconds an AMR waits for a car it cannot book (no `floormesh`), before it gets in."""

DOORS: Final = 4.0
"""Seconds a timed ride adds to the travel for the doors."""

REBOOK: Final = 20.0
"""Seconds after which an AMR still waiting for its car books it again (the car forgets a
booking its fleet has not said again for a while, and one may be lost)."""

RETRY: Final = 5.0
"""Seconds an AMR with no way to its next station waits before it looks again."""

ARRIVED: Final = 1e-3
"""Metres from a node at which an AMR is there."""

OPEN: Final = 0.95
"""How open a car's doors are, at least, for an AMR to drive in or out."""

DRAIN: Final = 0.02
"""Battery a second an AMR uses while it drives, percent."""

CHARGE: Final = 0.2
"""Battery a second an AMR gets back while it dwells at a station, percent."""

ACTIONS_KEPT: Final = 10
"""Instant actions' states a state reports, the latest."""

type Major = Literal["v2", "v3"]

MAJORS: Final[dict[str, Major]] = {"2.0.0": "v2", "3.0.0": "v3"}

NAME: Final = r"^[^/+#]+$"
"""An MQTT topic level: no `/`, `+` nor `#`."""


# --- configuration ------------------------------------------------------------------------


class FloorMeshAccess(ConnectorConfig):
    """Where the AMRs book elevators' cars: a FloorMesh server, a view showing the cars, and
    a user who may run their actions (`entities:operate`)."""

    url: str = "http://localhost:8000"
    view: Identifier
    user: str = Field(min_length=1)
    password: SecretStr
    entity_id: str = "{manufacturer}-{serial_number}"
    """What FloorMesh calls a vehicle: its `vda5050` instance's `id`."""

    cars: dict[Identifier, Identifier] = Field(min_length=1)
    """An elevator's shaft (its id on the map) → its car's entity id."""

    every: Duration = timedelta(milliseconds=500)
    """How often it looks at the cars, while an AMR waits for one or rides it."""


class Station(ConnectorConfig):
    floor: FloorId
    at: Vec2


class EmulatedAmr(ConnectorConfig):
    serial: str = Field(min_length=1, max_length=64, pattern=NAME)
    version: Literal["2.0.0", "3.0.0"] = "3.0.0"
    stations: tuple[Identifier, ...] = Field(min_length=2)
    """Where it stops: it starts at the first."""

    dwell: Duration = timedelta(seconds=30)
    battery: float = Field(default=90.0, ge=0, le=100)
    series: str = "Delivery AMR"

    @model_validator(mode="after")
    def _stations_apart(self) -> Self:
        if len(set(self.stations)) != len(self.stations):
            raise ValueError(f"AMR {self.serial!r}: a station said twice")
        return self


class Vda5050Emulator(ConnectorConfig):
    broker: BrokerConfig = BrokerConfig()
    interface: str = Field(default="uagv", pattern=NAME)
    manufacturer: str = Field(default="FloorMesh", pattern=NAME)
    site: Path
    """The site directory whose maps its master control knows (relative to the file)."""

    profile: Identifier
    """Its AMRs' profile on the site's map: where they go, how fast, their size."""

    maps: dict[str, FloorId] = Field(min_length=1)
    """VDA 5050 `mapId` → the floor it is the map of, in the site's frame."""

    floormesh: FloorMeshAccess | None = None
    stations: dict[Identifier, Station] = Field(min_length=2)
    vehicles: tuple[EmulatedAmr, ...] = Field(min_length=1)
    tick: Duration = timedelta(milliseconds=100)
    state_every: Duration = timedelta(seconds=1)
    visualization_every: Duration = timedelta(milliseconds=250)
    seed: int = 0

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.maps.values())) != len(self.maps):
            raise ValueError("a floor with two maps")
        serials = [amr.serial for amr in self.vehicles]
        if len(set(serials)) != len(serials):
            raise ValueError("an AMR's serial said twice")
        for amr in self.vehicles:
            if unknown := [name for name in amr.stations if name not in self.stations]:
                raise ValueError(f"AMR {amr.serial!r}: no station {', '.join(unknown)}")
        floors = set(self.maps.values())
        for name, station in self.stations.items():
            if station.floor not in floors:
                raise ValueError(f"station {name!r}: no map of floor {station.floor!r}")
        return self

    @classmethod
    def load(cls, path: Path, environ: Mapping[str, str] | None = None) -> Self:
        """The emulator's YAML file, `${NAME}` taken from the environment; its `site` is
        relative to the file."""
        data = substitute(
            load_yaml(path.read_text(encoding="utf-8")) or {},
            os.environ if environ is None else environ,
        )
        config = cls.model_validate(data)
        return config.model_copy(update={"site": (path.parent / config.site).resolve()})


# --- the site, as its master control knows it -------------------------------------------


class Routes(Protocol):
    """The ways an AMR goes and the elevators it takes."""

    @property
    def profile(self) -> Profile: ...

    @property
    def elevations(self) -> Mapping[str, float]: ...

    def journey(self, start: FloorPoint, goal: FloorPoint) -> Journey | None: ...

    def shaft_at(self, floor: str, point: Vec2, to: str) -> str | None:
        """The elevator's shaft whose car a point of a floor is in, if it serves `to` too."""
        ...

    def car_at(self, shaft: str, floor: str) -> Vec2:
        """Where the shaft's car stands on a floor."""
        ...


class SiteRoutes:
    """A site directory's floors, built: the journeys of a profile of its map, and its
    elevators' shafts."""

    def __init__(self, root: Path, profile: str) -> None:
        from floormesh.mapping.builder import SitePipeline
        from floormesh.mapping.navigation import NavGrid
        from floormesh.mapping.profiles import profiles
        from floormesh.mapping.sitedir import load_site_directory
        from floormesh.openings.elevators import shafts_of

        manifest, files = load_site_directory(root)
        known = profiles(manifest)
        if profile not in known:
            raise ValueError(f"the site's map has no profile {profile!r}: {', '.join(known)}")
        self._profile = known[profile]
        scenes = [floor.scene for floor in SitePipeline().build(manifest, files).floors.values()]
        self._journeys = Journeys(NavGrid.from_scene(s, profile=self._profile) for s in scenes)
        self._shafts = shafts_of(scenes)

    @property
    def profile(self) -> Profile:
        return self._profile

    @property
    def elevations(self) -> Mapping[str, float]:
        return self._shafts.elevations

    def journey(self, start: FloorPoint, goal: FloorPoint) -> Journey | None:
        return self._journeys.journey(start, goal, profile=self._profile)

    def shaft_at(self, floor: str, point: Vec2, to: str) -> str | None:
        for shaft in self._shafts.by_key.values():
            served = {landing.floor: landing for landing in shaft.landings}
            if floor not in served or to not in served:
                continue
            landing = served[floor]
            centre = landing.centre or shaft.centre
            size = landing.size or shaft.size
            if _inside(point, centre, landing.theta or 0.0, size):
                return shaft.key[1]
        return None

    def car_at(self, shaft: str, floor: str) -> Vec2:
        found = next(s for s in self._shafts.by_key.values() if s.key[1] == shaft)
        landing = next((s for s in found.landings if s.floor == floor), None)
        return landing.centre if landing is not None and landing.centre else found.centre


def _inside(point: Vec2, centre: Vec2, theta: float, size: tuple[float, float]) -> bool:
    dx, dy = point[0] - centre[0], point[1] - centre[1]
    along = dx * math.cos(theta) + dy * math.sin(theta)
    across = -dx * math.sin(theta) + dy * math.cos(theta)
    return abs(along) <= size[0] / 2 + 0.05 and abs(across) <= size[1] / 2 + 0.05


# --- the fleet ------------------------------------------------------------------------------


@dataclass(slots=True)
class Node:
    id: str
    sequence: int
    x: float
    y: float
    map_id: str
    floor: str


@dataclass(slots=True)
class Order:
    id: str
    update: int
    nodes: list[Node]
    """Ahead, the next first."""

    edges: list[tuple[str, int]]
    """Ahead: an edge's id and `sequenceId`."""

    mission: str | None = None
    """For a mission of its master control, the station it goes to; `None`: sent by hand."""


@dataclass(slots=True)
class LiftRide:
    shaft: str
    car: str | None
    """Its car's entity id in FloorMesh, to book it; `None`: timed."""

    floor: str
    to: str
    entry: Vec2 | None
    """Where it drives to in the car; `None`: in it already."""

    since: float
    stage: Literal["waiting", "boarding", "aboard"] = "waiting"
    booked: float = -math.inf


@dataclass(frozen=True, slots=True)
class CarSeen:
    """A car as FloorMesh shows it."""

    level: str | None
    """The floor it is level with; `None` between two."""

    open: bool
    vehicle: str | None
    """The vehicle in it (or booked in it, at its stop)."""


@dataclass(frozen=True, slots=True)
class Booking:
    car: str
    vehicle: str
    floor: str
    to: str
    aboard: bool = False
    """Whether the vehicle is in the car now: said each time, so that the car's doors wait
    for it to be in and to be out."""


@dataclass(slots=True)
class Amr:
    config: EmulatedAmr
    major: Major
    entity_id: str
    """What FloorMesh calls it."""

    floor: str
    map_id: str
    x: float
    y: float
    station: str
    """Where it is, or where its mission started."""

    battery: float
    theta: float = 0.0
    order: Order | None = None
    order_id: str = ""
    order_update: int = 0
    last_node: str = ""
    last_sequence: int = 0
    driving: bool = False
    paused: bool = False
    dwell: float = 0.0
    suspended: str | None = None
    """The station of a mission an order by hand suspended: it goes there once it is done."""

    lift: LiftRide | None = None
    pending: Order | None = None
    """An order by hand that came in the car: driven once out of it."""

    cancelled: bool = False
    """Its order was cancelled in the car: it stops once out of it."""

    missions: int = 0
    actions: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    changed: bool = True
    """Something happened: a state goes out now."""

    factsheet_asked: bool = False
    docked: bool = False
    """At the station its mission took it to: it charges while it dwells."""


class Fleet:
    """The AMRs and their master control, stepped (`step`) and told (`receive`): what goes
    out is read from them (`state`, `visualization`, `factsheet`, `connection`), the cars to
    book from `bookings`, and what FloorMesh shows of the cars goes into `cars`."""

    def __init__(self, config: Vda5050Emulator, routes: Routes, rng: random.Random) -> None:
        self.config = config
        self.routes = routes
        self._rng = rng
        self._map_of = {floor: map_id for map_id, floor in config.maps.items()}
        self.now = 0.0
        self.cars: dict[str, CarSeen] = {}
        self.bookings: list[Booking] = []
        access = config.floormesh
        naming = Vda5050Config(id=access.entity_id) if access is not None else Vda5050Config()
        self.amrs = []
        for amr in config.vehicles:
            first = config.stations[amr.stations[0]]
            self.amrs.append(
                Amr(
                    amr,
                    MAJORS[amr.version],
                    naming.entity_id(config.manufacturer, amr.serial),
                    first.floor,
                    self._map_of[first.floor],
                    *first.at,
                    station=amr.stations[0],
                    battery=amr.battery,
                    dwell=rng.uniform(0, 5),
                )
            )
        self._headers: dict[tuple[str, str], itertools.count[int]] = {}
        self._warned: dict[str, str] = {}
        """AMR → the station the log said it has no way to."""

    # --- time -------------------------------------------------------------------------

    def step(self, seconds: float) -> None:
        self.now += seconds
        for amr in self.amrs:
            before = (amr.x, amr.y, amr.map_id)
            self._drive(amr, seconds)
            amr.driving = (amr.x, amr.y, amr.map_id) != before
            charging = amr.docked and amr.order is None and amr.dwell > 0
            if amr.driving:
                amr.battery = max(amr.battery - DRAIN * seconds, 0.0)
            elif charging:
                amr.battery = min(amr.battery + CHARGE * seconds, 100.0)

    def wants_cars(self) -> set[str]:
        """The cars AMRs wait for or ride now."""
        return {a.lift.car for a in self.amrs if a.lift is not None and a.lift.car is not None}

    def _drive(self, amr: Amr, seconds: float) -> None:
        if amr.paused:
            return
        if amr.lift is not None:
            self._ride(amr, amr.lift, seconds)
            return
        order = amr.order
        if order is None or not order.nodes:
            if order is not None:
                self._done(amr, order)
            if amr.dwell > 0:
                amr.dwell = max(amr.dwell - seconds, 0.0)
                return
            self._mission(amr)
            return
        target = order.nodes[0]
        if target.map_id != amr.map_id:
            here = (amr.x, amr.y)
            if (shaft := self.routes.shaft_at(amr.floor, here, target.floor)) is not None:
                self._board(amr, shaft, target.floor, None)  # in the car already (by hand)
                return
            there = (target.x, target.y)
            if (shaft := self.routes.shaft_at(target.floor, there, amr.floor)) is not None:
                self._board(amr, shaft, target.floor, self.routes.car_at(shaft, amr.floor))
                return
        elif len(order.nodes) > 1 and order.nodes[1].map_id != amr.map_id:
            then = order.nodes[1]
            shaft = self.routes.shaft_at(amr.floor, (target.x, target.y), then.floor)
            if shaft is not None:  # into a car, to another floor: it books the car first
                self._board(amr, shaft, then.floor, (target.x, target.y))
                return
        self._towards(amr, (target.x, target.y), seconds * self.routes.profile.pace)
        if math.dist((amr.x, amr.y), (target.x, target.y)) <= ARRIVED:
            self._reach(amr, order)

    def _towards(self, amr: Amr, point: Vec2, stride: float) -> None:
        dx, dy = point[0] - amr.x, point[1] - amr.y
        distance = math.hypot(dx, dy)
        if distance > ARRIVED:
            amr.theta = math.atan2(dy, dx)
        if distance <= stride:
            amr.x, amr.y = point
        else:
            amr.x, amr.y = amr.x + dx * stride / distance, amr.y + dy * stride / distance

    def _reach(self, amr: Amr, order: Order) -> None:
        """At its order's next node: off the edge to it, and on that node's map."""
        node = order.nodes.pop(0)
        amr.x, amr.y = node.x, node.y
        amr.last_node, amr.last_sequence = node.id, node.sequence
        while order.edges and order.edges[0][1] < node.sequence:
            order.edges.pop(0)
        amr.floor, amr.map_id = node.floor, node.map_id
        amr.changed = True

    def _done(self, amr: Amr, order: Order) -> None:
        amr.order = None
        amr.changed = True
        if order.mission is not None:
            amr.station = order.mission
            amr.dwell = amr.config.dwell.total_seconds()
            amr.docked = True
        else:
            amr.dwell = RETRY  # a moment, then on with what it was doing

    # --- missions ---------------------------------------------------------------------

    def _mission(self, amr: Amr) -> None:
        stations = self.config.stations
        if amr.suspended is not None:
            to = amr.suspended
        else:
            to = self._rng.choice([s for s in amr.config.stations if s != amr.station])
        goal = stations[to]
        journey = self.routes.journey(
            FloorPoint(floor=amr.floor, x=amr.x, y=amr.y),
            FloorPoint(floor=goal.floor, x=goal.at[0], y=goal.at[1]),
        )
        if journey is None:
            if self._warned.get(amr.config.serial) != to:
                self._warned[amr.config.serial] = to
                log.warning("no way for an AMR", amr=amr.config.serial, station=to)
            amr.dwell = RETRY
            return
        self._warned.pop(amr.config.serial, None)
        amr.suspended = None
        amr.missions += 1
        order = self._order_of(amr, journey, f"{amr.config.serial}-mission-{amr.missions}", to)
        self._start(amr, order)

    def _order_of(self, amr: Amr, journey: Journey, order_id: str, to: str) -> Order:
        """A journey as its master control's order: a node where the AMR is, one at each
        turn, and on an elevator one where it waits, one in the car on each floor and one
        where it gets out."""
        points: list[tuple[float, float, str]] = [(amr.x, amr.y, amr.floor)]
        for leg in journey.legs:
            if leg.kind == "walk":
                points += [(x, y, leg.floor) for x, y in leg.points[1:]]
                continue
            *on, last = leg.points
            if leg.kind == "elevator":
                wait, car, other, out = leg.points
                points += [(*wait, leg.floor), (*car, leg.floor), (*other, leg.to), (*out, leg.to)]
            else:  # a ramp: on the other floor's map at its top
                points += [(x, y, leg.floor) for x, y in on[1:]] + [(*last, leg.to)]
        kept = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
        nodes = [
            Node(f"{order_id}-n{i}", 2 * i, round(x, 3), round(y, 3), self._map_of[f], f)
            for i, (x, y, f) in enumerate(kept)
        ]
        edges = [(f"{order_id}-e{i}", 2 * i + 1) for i in range(len(nodes) - 1)]
        return Order(order_id, 0, nodes, edges, mission=to)

    def _start(self, amr: Amr, order: Order) -> None:
        amr.order = order
        amr.docked = False
        amr.order_id, amr.order_update = order.id, order.update
        amr.dwell = 0.0
        amr.cancelled = False
        amr.changed = True

    # --- elevators --------------------------------------------------------------------

    def _board(self, amr: Amr, shaft: str, to: str, entry: Vec2 | None) -> None:
        access = self.config.floormesh
        car = access.cars.get(shaft) if access is not None else None
        amr.lift = LiftRide(shaft, car, amr.floor, to, entry, since=self.now)
        amr.changed = True
        if car is not None:  # called where it waits, as one presses the button
            amr.lift.booked = self.now
            self.bookings.append(Booking(car, amr.entity_id, amr.floor, to))
            self.cars.pop(car, None)  # what was seen of it before counts no more

    def _ride(self, amr: Amr, lift: LiftRide, seconds: float) -> None:
        """Wait for the car on the landing, drive in, ride, and be on the other floor's map
        once its doors open there."""
        if lift.stage == "waiting":
            if not self._car_ready(amr, lift):
                return
            lift.stage, lift.since = "boarding", self.now
        if lift.stage == "boarding":
            if lift.entry is not None:
                self._towards(amr, lift.entry, seconds * self.routes.profile.pace)
                if math.dist((amr.x, amr.y), lift.entry) > ARRIVED:
                    return
                order = amr.order
                node = order.nodes[0] if order is not None and order.nodes else None
                if order is not None and node is not None and node.map_id == amr.map_id:
                    self._reach(amr, order)  # the node in the car, on this floor's map
            lift.stage, lift.since = "aboard", self.now
            self._say(amr, lift, aboard=True)  # in: the doors close
            amr.changed = True
        if not self._car_arrived(lift):
            if lift.car is not None and self.now - lift.booked >= REBOOK:
                self._say(amr, lift, aboard=True)  # still in it, as it goes
            return
        amr.lift = None
        if lift.car is not None:
            self._say(amr, lift, aboard=False)  # out: the doors close
        amr.floor, amr.map_id = lift.to, self._map_of[lift.to]
        order = amr.order
        if order is not None and order.nodes and order.nodes[0].floor == lift.to:
            self._reach(amr, order)  # the node in the car, on the other floor's map
        amr.changed = True
        if amr.pending is not None:
            self._start(amr, amr.pending)
            amr.pending = None
        elif amr.cancelled and order is not None:  # out of the car, then it stops
            order.nodes, order.edges = order.nodes[:1], order.edges[:1]
            order.mission, amr.suspended, amr.cancelled = None, None, False

    def _car_ready(self, amr: Amr, lift: LiftRide) -> bool:
        """The car is on the landing with its doors open, booked for it (booked again now
        and then while it waits); or, with no car to book, it waited long enough."""
        if lift.car is None:
            return self.now - lift.since >= TIMED_WAIT
        if self.now - lift.booked >= REBOOK:
            self._say(amr, lift, aboard=False)
        seen = self.cars.get(lift.car)
        return (
            seen is not None
            and seen.level == lift.floor
            and seen.open
            and seen.vehicle == amr.entity_id
        )

    def _say(self, amr: Amr, lift: LiftRide, *, aboard: bool) -> None:
        """Book its car again, saying whether it is in it."""
        if lift.car is not None:
            lift.booked = self.now
            self.bookings.append(Booking(lift.car, amr.entity_id, lift.floor, lift.to, aboard))

    def _car_arrived(self, lift: LiftRide) -> bool:
        if lift.car is None:
            rise = abs(self.routes.elevations[lift.to] - self.routes.elevations[lift.floor])
            return self.now - lift.since >= rise / LIFT_SPEED + DOORS
        seen = self.cars.get(lift.car)
        return seen is not None and seen.level == lift.to and seen.open

    # --- what it is told ----------------------------------------------------------------

    def receive(self, amr: Amr, topic: str, message: Mapping[str, Any]) -> None:
        """An `order` or `instantActions` for one of its AMRs; one it cannot read is an
        error in its state."""
        try:
            if topic == "order":
                self._order(amr, message)
            elif topic == "instantActions":
                for action in message.get("actions", ()):
                    if isinstance(action, Mapping):
                        self._instant(amr, action)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            self._error(amr, "validationError", f"{topic}: {error!r}"[:200])
        amr.changed = True

    def _order(self, amr: Amr, message: Mapping[str, Any]) -> None:
        """An order by hand: it suspends the mission (gone on with once it is done)."""
        order_id = str(message.get("orderId", ""))
        update = message.get("orderUpdateId", 0)
        update = update if isinstance(update, int) else 0
        if order_id == amr.order_id and update <= amr.order_update:
            return  # one it has
        nodes = []
        for node in sorted(message.get("nodes", ()), key=lambda n: n.get("sequenceId", 0)):
            where = node.get("nodePosition") or {}
            floor = self.config.maps.get(str(where.get("mapId")))
            if not node.get("released", True):
                continue
            if floor is None or not isinstance(where.get("x"), int | float):
                self._error(amr, "orderError", f"node {node.get('nodeId')!r}: no position here")
                return
            nodes.append(
                Node(
                    str(node["nodeId"]),
                    int(node["sequenceId"]),
                    float(where["x"]),
                    float(where["y"]),
                    str(where["mapId"]),
                    floor,
                )
            )
        if not nodes:
            self._error(amr, "orderError", "no released node")
            return
        edges = [
            (str(e["edgeId"]), int(e["sequenceId"]))
            for e in message.get("edges", ())
            if e.get("released", True)
        ]
        order = Order(order_id, update, nodes, sorted(edges, key=lambda e: e[1]))
        amr.errors = []
        if amr.order is not None and amr.order.mission is not None:
            amr.suspended = amr.order.mission
        if amr.lift is not None:
            amr.pending = order
            return
        self._start(amr, order)

    def _instant(self, amr: Amr, action: Mapping[str, Any]) -> None:
        kind = str(action.get("actionType", ""))
        status = "FINISHED"
        if kind == "startPause":
            amr.paused = True
        elif kind == "stopPause":
            amr.paused = False
        elif kind == "cancelOrder":
            if amr.lift is not None:
                amr.cancelled, amr.pending = True, None
            else:
                self._cancel(amr)
        elif kind == "factsheetRequest":
            amr.factsheet_asked = True
        elif kind != "stateRequest":
            status = "FAILED"
        amr.actions = [
            *amr.actions,
            {
                "actionId": str(action.get("actionId", "")),
                "actionType": kind,
                "actionStatus": status,
            },
        ][-ACTIONS_KEPT:]

    def _cancel(self, amr: Amr) -> None:
        """Its order dropped where it is: it waits, then on to a station of its own."""
        if amr.order is not None:
            amr.order.nodes, amr.order.edges = [], []
        amr.order = None
        amr.suspended = None
        amr.cancelled = False
        amr.dwell = amr.config.dwell.total_seconds()

    def _error(self, amr: Amr, kind: str, description: str) -> None:
        amr.errors = [{"errorType": kind, "errorLevel": "WARNING", "errorDescription": description}]

    # --- what it says -----------------------------------------------------------------

    def topic(self, amr: Amr, name: str) -> str:
        return (
            f"{self.config.interface}/{amr.major}/{self.config.manufacturer}/"
            f"{amr.config.serial}/{name}"
        )

    def _header(self, amr: Amr, topic: str) -> dict[str, Any]:
        counter = self._headers.setdefault((amr.config.serial, topic), itertools.count(1))
        return {
            "headerId": next(counter),
            "timestamp": datetime.now(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "version": amr.config.version,
            "manufacturer": self.config.manufacturer,
            "serialNumber": amr.config.serial,
        }

    def _position(self, amr: Amr) -> dict[str, Any]:
        position = {
            "x": round(amr.x, 3),
            "y": round(amr.y, 3),
            "theta": round(amr.theta, 4),
            "mapId": amr.map_id,
            "localizationScore": 0.95,
        }
        name = "localized" if amr.major == "v3" else "positionInitialized"
        return {**position, name: True}

    def state(self, amr: Amr) -> dict[str, Any]:
        amr.changed = False
        order = amr.order
        nodes = order.nodes if order is not None else []
        edges = order.edges if order is not None else []
        charging = amr.docked and amr.order is None and amr.dwell > 0
        pace = self.routes.profile.pace if amr.driving else 0.0
        state: dict[str, Any] = {
            **self._header(amr, "state"),
            "orderId": amr.order_id,
            "orderUpdateId": amr.order_update,
            "lastNodeId": amr.last_node,
            "lastNodeSequenceId": amr.last_sequence,
            "nodeStates": [
                {
                    "nodeId": n.id,
                    "sequenceId": n.sequence,
                    "released": True,
                    "nodePosition": {"x": n.x, "y": n.y, "mapId": n.map_id},
                }
                for n in nodes
            ],
            "edgeStates": [
                {"edgeId": edge_id, "sequenceId": sequence, "released": True}
                for edge_id, sequence in edges
            ],
            "driving": amr.driving,
            "paused": amr.paused,
            "newBaseRequest": False,
            "distanceSinceLastNode": 0.0,
            "operatingMode": "AUTOMATIC",
            "velocity": {
                "vx": round(pace * math.cos(amr.theta), 3),
                "vy": round(pace * math.sin(amr.theta), 3),
                "omega": 0.0,
            },
            "loads": [],
            "actionStates": amr.actions,
            "errors": amr.errors,
            "information": [],
        }
        battery = round(amr.battery, 1)
        if amr.major == "v3":
            state["mobileRobotPosition"] = self._position(amr)
            state["powerSupply"] = {"stateOfCharge": battery, "charging": charging}
            state["safetyState"] = {"activeEmergencyStop": "NONE", "fieldViolation": False}
        else:
            state["agvPosition"] = self._position(amr)
            state["batteryState"] = {"batteryCharge": battery, "charging": charging}
            state["safetyState"] = {"eStop": "NONE", "fieldViolation": False}
        return state

    def visualization(self, amr: Amr) -> dict[str, Any]:
        name = "mobileRobotPosition" if amr.major == "v3" else "agvPosition"
        return {**self._header(amr, "visualization"), name: self._position(amr)}

    def factsheet(self, amr: Amr) -> dict[str, Any]:
        """What it is: its profile's length and width, its speed (a 3.0 factsheet names them
        as 3.0 does)."""
        amr.factsheet_asked = False
        profile = self.routes.profile
        length, width = profile.length or 0.8, profile.width or 0.6
        if amr.major == "v3":
            physical = {
                "speedMin": 0.01,
                "maximumSpeed": profile.pace,
                "maximumHeight": 0.5,
                "width": width,
                "length": length,
            }
            kind = {
                "seriesName": amr.config.series,
                "mobileRobotKinematics": "DIFF",
                "mobileRobotClass": "CARRIER",
            }
        else:
            physical = {
                "speedMin": 0.01,
                "speedMax": profile.pace,
                "heightMax": 0.5,
                "width": width,
                "length": length,
            }
            kind = {"seriesName": amr.config.series, "agvKinematic": "DIFF", "agvClass": "CARRIER"}
        return {
            **self._header(amr, "factsheet"),
            "typeSpecification": {
                **kind,
                "localizationTypes": ["NATURAL"],
                "navigationTypes": ["AUTONOMOUS"],
            },
            "physicalParameters": physical,
        }

    def connection(self, amr: Amr, state: Literal["ONLINE", "OFFLINE", "BROKEN"]) -> dict[str, Any]:
        said: str = state
        if state == "BROKEN":
            said = "CONNECTION_BROKEN" if amr.major == "v3" else "CONNECTIONBROKEN"
        return {**self._header(amr, "connection"), "connectionState": said}


# --- FloorMesh, for the cars ------------------------------------------------------------

CARS_QUERY: Final = (
    "query($slug: String!) { view(slug: $slug) { live { entities { id attributes } } } }"
)


class FloorMeshLifts:
    """Elevators' cars through a FloorMesh server: what it shows of them, and their
    `call-for-vehicle` action, as a signed-in user runs it."""

    def __init__(
        self, access: FloorMeshAccess, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.access = access
        self._http = httpx.AsyncClient(
            base_url=access.url.rstrip("/"),
            headers={"X-FloorMesh-Request": "1"},
            timeout=10,
            transport=transport,
        )
        self._signed_in = False
        self.says = True
        """Whether it says if a vehicle is aboard: not to a car whose action has no such field
        (an `elevator` widget of before 0.3.0)."""

    async def close(self) -> None:
        await self._http.aclose()

    async def _sign_in(self) -> None:
        response = await self._http.post(
            "/api/auth/login",
            json={
                "identifier": self.access.user,
                "password": self.access.password.get_secret_value(),
            },
        )
        response.raise_for_status()
        self._signed_in = True

    async def _request(self, method: str, path: str, body: Mapping[str, Any]) -> httpx.Response:
        if not self._signed_in:
            await self._sign_in()
        response = await self._http.request(method, path, json=body)
        if response.status_code == httpx.codes.UNAUTHORIZED:  # its session ended
            await self._sign_in()
            response = await self._http.request(method, path, json=body)
        response.raise_for_status()
        return response

    async def cars(self, wanted: set[str]) -> dict[str, CarSeen]:
        response = await self._request(
            "POST", "/graphql", {"query": CARS_QUERY, "variables": {"slug": self.access.view}}
        )
        data = response.json().get("data") or {}
        entities = ((data.get("view") or {}).get("live") or {}).get("entities") or []
        found = {}
        for entity in entities:
            if entity.get("id") not in wanted:
                continue
            said = entity.get("attributes") or {}
            car = said.get("car")
            level = car.get("level") if isinstance(car, dict) else None
            doors = said.get("doors")
            vehicle = said.get("vehicle")
            found[entity["id"]] = CarSeen(
                level=level if isinstance(level, str) else None,
                open=isinstance(doors, int | float) and doors >= OPEN,
                vehicle=vehicle if isinstance(vehicle, str) else None,
            )
        return found

    async def book(self, booking: Booking) -> str | None:
        """Book a car for a vehicle; what FloorMesh says when it does not."""
        fields: dict[str, str] = {
            "vehicle": booking.vehicle,
            "floor": booking.floor,
            "to": booking.to,
        }
        if self.says:
            fields["aboard"] = "yes" if booking.aboard else "no"
        try:
            response = await self._request(
                "POST",
                f"/api/views/{self.access.view}/entities/{booking.car}/actions/call-for-vehicle",
                {"fields": fields},
            )
        except httpx.HTTPStatusError as error:
            if self.says and "unknown field(s) aboard" in error.response.text:
                self.says = False  # a car that does not take it: booked as before
                return await self.book(booking)
            raise
        outcome = response.json()
        if outcome.get("outcome") in ("done", "accepted"):
            return None
        return str(outcome.get("message") or outcome.get("outcome"))


# --- running ------------------------------------------------------------------------------


async def emulate(config: Vda5050Emulator, routes: Routes | None = None) -> None:
    """Run the fleet until cancelled."""
    if routes is None:
        routes = await asyncio.to_thread(SiteRoutes, config.site, config.profile)
    fleet = Fleet(config, routes, random.Random(config.seed))  # noqa: S311 - a demo's story
    logging.getLogger("httpx").setLevel(logging.WARNING)  # not a line a request
    clients: dict[str, aiomqtt.Client] = {}
    log.info("VDA 5050 emulator started", amrs=[a.config.serial for a in fleet.amrs])
    async with asyncio.TaskGroup() as tasks:
        for amr in fleet.amrs:
            tasks.create_task(_connected(config, fleet, amr, clients))
        tasks.create_task(_ticks(config, fleet, clients))
        if config.floormesh is not None:
            tasks.create_task(_cars(FloorMeshLifts(config.floormesh), fleet, config.floormesh))


async def _connected(
    config: Vda5050Emulator, fleet: Fleet, amr: Amr, clients: dict[str, aiomqtt.Client]
) -> None:
    """An AMR's own connection to the broker, made again when it breaks."""
    serial = amr.config.serial
    broker = config.broker.model_copy(update={"client_id": f"{config.manufacturer}-{serial}"})
    will = aiomqtt.Will(
        fleet.topic(amr, "connection"),
        json.dumps(fleet.connection(amr, "BROKEN")),
        qos=1,
        retain=True,
    )
    while True:
        try:
            async with client(broker, serial, will=will, coalesce=False) as mqtt:
                await _publish(
                    mqtt,
                    fleet.topic(amr, "connection"),
                    fleet.connection(amr, "ONLINE"),
                    retain=True,
                )
                await _publish(
                    mqtt, fleet.topic(amr, "factsheet"), fleet.factsheet(amr), retain=True
                )
                for name in ("order", "instantActions"):
                    await mqtt.subscribe(fleet.topic(amr, name), qos=1)
                clients[serial] = mqtt
                try:
                    async for message in mqtt.messages:
                        name = str(message.topic).rsplit("/", 1)[-1]
                        with contextlib.suppress(ValueError):
                            body = json.loads(payload_bytes(message.payload))
                            if isinstance(body, dict):
                                fleet.receive(amr, name, body)
                finally:
                    clients.pop(serial, None)
        except aiomqtt.MqttError as error:
            log.warning("AMR off the broker", amr=serial, error=str(error))
            await asyncio.sleep(2)


async def _ticks(config: Vda5050Emulator, fleet: Fleet, clients: dict[str, aiomqtt.Client]) -> None:
    tick = config.tick.total_seconds()
    states = _every(config.state_every.total_seconds())
    views = _every(config.visualization_every.total_seconds())
    while True:
        fleet.step(tick)
        state_due, view_due = states(fleet.now), views(fleet.now)
        for amr in fleet.amrs:
            mqtt = clients.get(amr.config.serial)
            if mqtt is None:
                continue
            with contextlib.suppress(aiomqtt.MqttError):
                if amr.factsheet_asked:
                    await _publish(
                        mqtt, fleet.topic(amr, "factsheet"), fleet.factsheet(amr), retain=True
                    )
                if state_due or amr.changed:
                    await _publish(mqtt, fleet.topic(amr, "state"), fleet.state(amr))
                if view_due:
                    await _publish(
                        mqtt, fleet.topic(amr, "visualization"), fleet.visualization(amr), qos=0
                    )
        await asyncio.sleep(tick)


async def _cars(lifts: FloorMeshLifts, fleet: Fleet, access: FloorMeshAccess) -> None:
    """While AMRs wait for cars or ride them: what FloorMesh shows of the cars, and the
    bookings sent."""
    every = access.every.total_seconds()
    said = ""
    try:
        while True:
            await asyncio.sleep(every)
            bookings, fleet.bookings = fleet.bookings, []
            wanted = fleet.wants_cars()
            try:
                for booking in bookings:
                    if (refused := await lifts.book(booking)) is not None:
                        log.warning("a car not booked", car=booking.car, reason=refused)
                if wanted:
                    fleet.cars.update(await lifts.cars(wanted))
                else:
                    fleet.cars.clear()  # nobody looks: it would be old news next time
                said = ""
            except (httpx.HTTPError, ValueError) as error:
                if str(error) != said:  # once a problem, not every half second
                    said = str(error)
                    log.warning("FloorMesh not reached for the cars", error=said)
    finally:
        await lifts.close()


def _every(seconds: float) -> Callable[[float], bool]:
    """Whether it is time again, `seconds` after the last time."""
    last = -math.inf

    def due(now: float) -> bool:
        nonlocal last
        if now - last >= seconds - 1e-9:
            last = now
            return True
        return False

    return due


async def _publish(
    mqtt: aiomqtt.Client,
    topic: str,
    message: Mapping[str, Any],
    *,
    qos: int = 1,
    retain: bool = False,
) -> None:
    await mqtt.publish(topic, json.dumps(message), qos=qos, retain=retain)

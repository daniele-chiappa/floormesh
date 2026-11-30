"""`simulator` connector: a fleet of AGVs, people walking around and sensors.

Everything is driven by simulated time and a seeded random generator, so a
given configuration always produces the same story:

- **AGVs** drive around a closed route at constant speed, evenly spaced. Their
  battery drains while they move and is swapped back to 100% below 5%. Their
  `load` flips at the end of every lap. Scheduled `faults` stop an AGV in
  status `error` for a while.
- **People** walk between random points of an area, pausing now and then.
  They carry identifying attributes (`name`, `badge`), so that privacy rules
  have something to hide.
- **Sensors** sit at random fixed points and report a slowly oscillating
  `temperature`; status `alarm` above a threshold. Scheduled `silences` keep a
  sensor quiet for a while (its widget's presence then marks it offline).
- **Doors** (optional): a motorised door (ADR-0022) opened and closed in
  cycles by what commands it (a radio receiver's `command`), its actuator
  moving (`position`, `moving`) and its opening contact following
  (`contact`). Some cycles the door does not move (a fault), and now and then
  it is opened by hand while closed (forced), both drawn from the seed.
- **WiFi** (optional): each AGV hears the access points (entities of a kind,
  wherever they are now, so moving one by hand changes who hears it) with a
  log-distance path loss, less what the `obstacles` in between take (racks,
  walls), associates with the strongest one, roams only when another is
  stronger by `hysteresis`, and reports `ap`, `ap_rssi` and the other
  `ap_candidates`. Out of reach of every access point, it reports none.
- **Stock** (optional): a warehouse system's state of a map's storage locations
  (`connectors.stock`, ADR-0040). Its tasks go to the AGVs in turn: each heads for one
  (`target`, a location's code), done when it is given the next.
- **Elevators** (optional): cars called by who takes them, people and vehicles, and from
  outside as a controller is (`call`), doors opening where they stop; one nobody calls
  stays where it is, or with `idle: random` is called to a stop at random
  (`connectors.elevators`, ADR-0064, ADR-0068).
- **Vehicles on missions** (optional, iteration 21): each sent from one of its `stations`
  to another at random once its dwell is over, by the quickest way its profile of the map
  takes (ADR-0066), calling the simulated cars and riding them alone. They report what a
  VDA 5050 vehicle would: `moving` or `idle`, the `route` ahead with its floors, their
  `mission` (`from`, `to`) or the `station` they are at, their `profile` and its `size`.
"""

import asyncio
import math
import random
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Final, Self

import shapely
from pydantic import Field, JsonValue, PositiveFloat, PositiveInt, model_validator

from floormesh.connectors import walks
from floormesh.connectors.base import CommandOutcome, ConnectorConfig, InboundConnector
from floormesh.connectors.crew import MUSTER, Crew, CrewSimulation
from floormesh.connectors.elevators import ElevatorSimulation, SharedLifts, SimulatedElevator
from floormesh.connectors.meters import Meters, MeterSimulation
from floormesh.connectors.stock import StockSimulation, WarehouseStock
from floormesh.connectors.walks import Pose, Way
from floormesh.core.bus import Subscription
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import AlarmRaised, EvacuationEnded, EvacuationStarted
from floormesh.core.geometry import Ring, Vec2
from floormesh.core.types import Duration, FloorId, Identifier, Kind, Tag
from floormesh.mapping.journeys import ON_FOOT, FloorPoint
from floormesh.mapping.manifest import VEHICLE_SPEED, Profile

BATTERY_SWAP_BELOW = 5.0

RETRY: Final = 5.0
"""Seconds a vehicle with no way to its mission's station waits before it looks again."""

ROUTE_POINTS: Final = 500
"""The most points of a vehicle's `route` it reports."""


CALLED_BY: Final = frozenset({"urgent", "high"})
"""The alarms about a bench its team leader walks to: those a medium one (a low OEE, a
stop with no reason) is not, for the shift's review rather than a walk."""


class Recurring(ConnectorConfig):
    """Something that happens `after` a while, for `duration`, and again `every` period."""

    after: Duration
    """Simulated time of the first occurrence."""

    duration: Duration
    every: Duration | None = None
    """Repeat period; `null` for a single occurrence."""

    def active(self, t: timedelta) -> bool:
        if t < self.after:
            return False
        offset = t - self.after
        if self.every is not None and self.every > timedelta(0):
            offset = offset % self.every
        return offset < self.duration


class Fault(Recurring):
    agv: PositiveInt
    """1-based AGV number: `3` is `agv-03`."""

    code: str = "E12"
    text: str = "Drive overcurrent: stopped"
    """The error message the AGV says when the fault starts (its journal)."""


class Silence(Recurring):
    """A sensor that stops reporting for a while (presence, ADR-0037)."""

    sensor: PositiveInt
    """1-based sensor number: `4` is `sensor-04`."""


class AgvFleet(ConnectorConfig):
    id_prefix: Identifier = "agv"
    kind: Kind = "agv"
    count: int = Field(default=5, ge=0, le=500)
    route: Ring
    """Closed loop the AGVs drive around, in meters."""

    speed: PositiveFloat = 1.2
    """Meters per second."""

    battery_start: tuple[float, ...] = ()
    """Initial battery per AGV in percent; missing ones start between 40 and 100."""

    battery_drain_per_minute: float = Field(default=1.0, ge=0)
    tags: tuple[Tag, ...] = ()
    faults: tuple[Fault, ...] = ()

    @model_validator(mode="after")
    def _faults_target_existing_agvs(self) -> Self:
        for fault in self.faults:
            if fault.agv > self.count:
                raise ValueError(f"fault targets AGV {fault.agv}, but the fleet has {self.count}")
        return self


class Crowd(ConnectorConfig):
    id_prefix: Identifier = "person"
    count: int = Field(default=10, ge=0, le=1000)
    area: Ring
    speed: PositiveFloat = 0.9
    max_pause: Duration = timedelta(seconds=5)


class SensorGrid(ConnectorConfig):
    id_prefix: Identifier = "sensor"
    count: int = Field(default=10, ge=0, le=1000)
    area: Ring
    every: Duration = timedelta(seconds=2)
    """Reporting period."""

    base: float = 21.0
    amplitude: float = 3.0
    period: Duration = timedelta(minutes=5)
    alarm_above: float = 24.0
    height: float = 2.5
    """Mounting height above the floor, in meters."""

    silences: tuple[Silence, ...] = ()

    @model_validator(mode="after")
    def _silences_target_existing_sensors(self) -> Self:
        for silence in self.silences:
            if silence.sensor > self.count:
                raise ValueError(
                    f"silence targets sensor {silence.sensor}, but there are {self.count}"
                )
        return self


class WifiObstacle(ConnectorConfig):
    """Something the signal goes through, weaker for it: a rack row, a wall."""

    shape: Ring
    """Its footprint, in metres."""

    loss: float = Field(default=8.0, ge=0)
    """dB taken from a signal crossing it."""


class WifiModel(ConnectorConfig):
    access_points: Kind = "access_point"
    """Kind of the entities AGVs associate with; their live positions are used."""

    tx_power: float = -30.0
    """Received power at 1 m, dBm."""

    exponent: float = Field(default=2.8, gt=0)
    """Path-loss exponent of the log-distance model (2 in free space, more indoors)."""

    noise: float = Field(default=2.0, ge=0)
    """Random variation of each reading, ± dB."""

    hysteresis: float = Field(default=6.0, ge=0)
    """How much stronger (dB) another access point must be for an AGV to roam."""

    candidates: int = Field(default=3, ge=0, le=10)
    """Other access points reported, strongest first."""

    min_rssi: float = -80.0
    """Weaker access points are not heard."""

    obstacles: tuple[WifiObstacle, ...] = ()
    every: Duration = timedelta(seconds=1)


class SimulatedDoor(ConnectorConfig):
    """A motorised door, as its devices report it: link them to a door of the map."""

    receiver: Identifier
    actuator: Identifier
    contact: Identifier
    at: Vec2
    """Where the devices stand, in metres."""

    height: float = 2.0
    every: Duration = timedelta(seconds=90)
    """A cycle: the command to open, then to close, then a pause."""

    travel: Duration = timedelta(seconds=8)
    """How long it takes to open, or to close."""

    open_for: Duration = timedelta(seconds=25)
    faults: float = Field(default=0.15, ge=0, le=1)
    """Share of the cycles in which it does not move."""

    forced: float = Field(default=0.15, ge=0, le=1)
    """Share of the cycles in which, closed, it is opened by hand for a few seconds."""


TONES: Final = ("continuous", "intermittent", "evacuation")


class SimulatedSiren(ConnectorConfig):
    """A siren (ADR-0027): it sounds the tone it is told until silenced, and tests itself."""

    id: Identifier
    at: Vec2 | None = None
    """Where it hangs; without it, it reports without a position (the device of a siren
    drawn on the map, `sources: "horn:<id>"`)."""

    height: float = 2.6
    test_for: Duration = timedelta(seconds=5)
    broken: bool = False
    """It answers no command: out of order, and nobody knows until it is told to sound."""

    report_every: Duration = timedelta(seconds=30)


class Station(ConnectorConfig):
    """Where vehicles on missions stop: a point of a floor."""

    floor: FloorId
    at: Vec2


class MissionVehicle(ConnectorConfig):
    """A vehicle sent from station to station (iteration 21): once its `dwell` at one is
    over, to one of its others, at random, by the quickest way its profile takes."""

    id: Identifier
    kind: Kind = "agv"
    profile: Identifier
    """Its profile on the map of its stations' floors (ADR-0066): where it goes, at what
    pace, by which ramps and elevators, and its size."""

    stations: tuple[Identifier, ...] = Field(min_length=2)
    """Where it stops: it starts at the first."""

    dwell: Duration = timedelta(seconds=30)
    tags: tuple[Tag, ...] = ()

    @model_validator(mode="after")
    def _stations_apart(self) -> Self:
        if len(set(self.stations)) != len(self.stations):
            raise ValueError(f"vehicle {self.id!r}: a station said twice")
        return self


class SimulatorConfig(ConnectorConfig):
    floor: FloorId
    floors: tuple[FloorId, ...] = ()
    """Other floors its people may go to (ADR-0065): the crew to the nearest amenity of a
    kind, everyone to the nearest muster point in an evacuation."""

    tick: Duration = timedelta(milliseconds=200)
    seed: int = 0
    agvs: AgvFleet | None = None
    people: Crowd | None = None
    sensors: SensorGrid | None = None
    wifi: WifiModel | None = None
    doors: tuple[SimulatedDoor, ...] = ()
    sirens: tuple[SimulatedSiren, ...] = ()
    crew: Crew | None = None
    """Operators at benches, a time clock and maybe a team leader (`connectors.crew`)."""

    stock: WarehouseStock | None = None
    """A warehouse system's state of a map's storage locations (`connectors.stock`)."""

    meters: Meters | None = None
    """Meters drawing what the crew's benches use (`connectors.meters`, ADR-0048)."""

    elevators: tuple[SimulatedElevator, ...] = ()
    """Cars called from floor to floor (`connectors.elevators`, ADR-0064)."""

    stations: dict[Identifier, Station] = Field(default_factory=dict)
    """Where its `vehicles` stop, by name."""

    vehicles: tuple[MissionVehicle, ...] = ()
    """Vehicles sent from station to station, maybe by elevator to another floor."""

    @model_validator(mode="after")
    def _positive_tick(self) -> Self:
        if self.tick <= timedelta(0):
            raise ValueError("tick must be positive")
        return self

    @model_validator(mode="after")
    def _vehicles_at_known_stations(self) -> Self:
        seen: set[str] = set()
        for vehicle in self.vehicles:
            if vehicle.id in seen:
                raise ValueError(f"vehicle {vehicle.id!r} said twice")
            seen.add(vehicle.id)
            unknown = [name for name in vehicle.stations if name not in self.stations]
            if unknown:
                raise ValueError(f"vehicle {vehicle.id!r}: no station {', '.join(unknown)}")
        return self


class _Route:
    """A closed polyline walked by distance."""

    def __init__(self, points: tuple[Vec2, ...]) -> None:
        self.points = points
        self.segments = [(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]
        self.lengths = [math.dist(a, b) for a, b in self.segments]
        self.length = sum(self.lengths)
        if self.length <= 0:
            raise ValueError("route has zero length")

    def at(self, distance: float) -> tuple[float, float, float]:
        """Point and heading at `distance` along the loop."""
        remaining = distance % self.length
        for (a, b), length in zip(self.segments, self.lengths, strict=True):
            if remaining <= length and length > 0:
                f = remaining / length
                heading = math.atan2(b[1] - a[1], b[0] - a[0])
                return a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), heading
            remaining -= length
        a, b = self.segments[-1]
        return b[0], b[1], math.atan2(b[1] - a[1], b[0] - a[0])


class _Area:
    def __init__(self, ring: tuple[Vec2, ...], rng: random.Random) -> None:
        self._polygon = shapely.Polygon(ring)
        self._rng = rng

    def random_point(self) -> Vec2:
        min_x, min_y, max_x, max_y = self._polygon.bounds
        for _ in range(100):
            x, y = self._rng.uniform(min_x, max_x), self._rng.uniform(min_y, max_y)
            if self._polygon.covers(shapely.Point(x, y)):
                return x, y
        point = self._polygon.representative_point()
        return point.x, point.y


@dataclass(slots=True)
class _Agv:
    id: str
    distance: float
    battery: float
    load: bool = False
    wifi: dict[str, Any] = field(default_factory=dict)
    """Its last WiFi reading: `ap`, `ap_rssi`, `ap_candidates`."""

    stopped: bool = False
    """Stopped by a command (ADR-0025) until resumed."""

    faulty: bool = False
    target: str | None = None
    """The storage location of its task, when the simulator keeps a stock."""


@dataclass(slots=True)
class _Person:
    id: str
    pose: Pose
    target: Vec2
    """On the simulator's floor, but a muster point's in an evacuation."""

    pause: float = 0.0
    way: Way = field(default_factory=Way)
    """Ahead to `target`, on the walking routes (ADR-0028), maybe by other floors."""


@dataclass(slots=True)
class _Sensor:
    id: str
    x: float
    y: float
    offset: float
    phase: float
    next_report: float = 0.0


@dataclass(slots=True)
class _Door:
    config: SimulatedDoor
    cycle: int = -1
    fault: bool = False
    forced_at: float | None = None
    last: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _Siren:
    config: SimulatedSiren
    sound: str = "off"
    test_until: float | None = None
    next_report: float = 0.0


@dataclass(slots=True)
class _Vehicle:
    config: MissionVehicle
    pose: Pose
    station: str
    """Where it is, or where its mission started."""

    to: str | None = None
    """Its mission's station; `None`: at `station`."""

    way: Way | None = None
    """Ahead to `to`; `None`: not found yet."""

    pause: float = 0.0
    """Seconds left at `station` before its next mission, or before it looks again for a
    way to `to`."""

    profile: Profile | None = None
    """As the map says, once it has (without routes, it goes at `VEHICLE_SPEED`)."""


@dataclass(slots=True)
class _World:
    agvs: list[_Agv] = field(default_factory=list)
    people: list[_Person] = field(default_factory=list)
    sensors: list[_Sensor] = field(default_factory=list)
    doors: list[_Door] = field(default_factory=list)
    sirens: list[_Siren] = field(default_factory=list)
    vehicles: list[_Vehicle] = field(default_factory=list)


class SimulatorConnector(InboundConnector[SimulatorConfig]):
    config_model = SimulatorConfig

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # A seeded generator makes runs reproducible; nothing here is security-related.
        self._rng = random.Random(self.config.seed)  # noqa: S311
        self.elapsed = timedelta(0)
        """Simulated time since the start."""

        self._radio = random.Random(self.config.seed + 1)  # noqa: S311
        self._next_scan = timedelta(0)
        self._obstacles: list[tuple[shapely.Polygon, float]] | None = None

        self._world = self._populate()
        self._crew = (
            CrewSimulation(
                self.config.crew,
                self.config.floor,
                random.Random(self.config.seed + 2),  # noqa: S311
                navigation=lambda: self.context.navigation,
                clock=self.context.clock,
                floors=self.config.floors,
                lifts=lambda: self.lifts,
            )
            if self.config.crew is not None
            else None
        )
        self._stock = (
            StockSimulation(
                self.config.stock,
                random.Random(self.config.seed + 3),  # noqa: S311
                seed=self.config.seed,
                source=self.id,
                sink=lambda: self.context.locations,
            )
            if self.config.stock is not None
            else None
        )
        self._meters = (
            MeterSimulation(
                self.config.meters,
                random.Random(self.config.seed + 4),  # noqa: S311
                doing=self._bench_phase,
            )
            if self.config.meters is not None
            else None
        )
        self._elevators = (
            ElevatorSimulation(
                self.config.elevators,
                random.Random(self.config.seed + 5),  # noqa: S311
            )
            if self.config.elevators
            else None
        )
        self._tasks = 0
        """Tasks given to the AGVs so far: the next goes to the next AGV."""

        self._missions = random.Random(self.config.seed + 6)  # noqa: S311
        self._problems: dict[str, tuple[str, bool]] = {}
        """Vehicle → why it cannot go on its mission, and whether the log has said so."""

        self._alarms: Subscription | None = None
        self.evacuating = False
        """An evacuation is under way: everyone to their muster point (ADR-0028)."""

        self.leaving: list[str] = []
        self.said: list[tuple[str, Fault]] = []
        """AGVs whose fault started at the last step: their error message, once emitted."""
        """People of the crew who left the site in the last step."""

    async def run(self) -> None:
        tick = self.config.tick
        shared = self.context.lifts
        if shared is not None and self._elevators is not None:
            shared.add(self._elevators)  # who walks in other simulators takes its cars
        try:
            while True:
                for patch in self.step(tick):
                    self.emit(patch)
                for entity_id in self.leaving:
                    self.remove(entity_id)
                for entity_id, fault in self.said:
                    self.message(entity_id, fault.text, severity="error", code=fault.code)
                await asyncio.sleep(tick.total_seconds())
        finally:
            if shared is not None and self._elevators is not None:
                shared.remove(self._elevators)

    @property
    def lifts(self) -> SharedLifts | ElevatorSimulation | None:
        """The cars its people and crews take: every simulator's, or its own."""
        return self.context.lifts or self._elevators

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        """Simulated AGVs `stop` where they are and `resume` their route; sirens
        `activate` (with a `tone`), `silence` and `test`; cars are `call`ed to a `floor`, or
        for a `vehicle` from a `floor` `to` another, its fleet saying whether it is `aboard`
        (`yes` or `no`; `connectors.elevators`)."""
        siren = next((s for s in self._world.sirens if s.config.id == entity.id), None)
        if siren is not None:
            return self._siren_command(siren, name, args)
        elevators = self._elevators
        if elevators is not None and any(c.config.id == entity.id for c in elevators.cars):
            if name != "call":
                return "refused", f"unknown command {name!r}"
            floor, to, vehicle = (_said(args.get(key)) for key in ("floor", "to", "vehicle"))
            if floor is None:
                return "refused", "call it to a floor"
            aboard = {"yes": True, "no": False}.get(str(args.get("aboard")))
            if args.get("aboard") not in (None, "") and aboard is None:
                return "refused", "aboard is yes or no"
            problem = elevators.call(entity.id, floor, to, vehicle, aboard)
            if problem is not None:
                return "refused", problem
            return "done", f"called to {floor}" + (f" for {vehicle}, to {to}" if vehicle else "")
        agv = next((a for a in self._world.agvs if a.id == entity.id), None)
        if agv is None:
            return "refused", f"{entity.id} takes no commands"
        if name not in ("stop", "resume"):
            return "refused", f"unknown command {name!r}"
        agv.stopped = name == "stop"
        return "done", None

    def _siren_command(
        self, siren: _Siren, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        if siren.config.broken:
            return "timed_out", "no answer"
        if name == "activate":
            tone = args.get("tone", "continuous")
            if tone not in TONES:
                return "refused", f"unknown tone {tone!r}"
            siren.sound, siren.test_until = str(tone), None
        elif name == "silence":
            siren.sound, siren.test_until = "off", None
        elif name == "test":
            siren.sound = "test"
            siren.test_until = (self.elapsed + siren.config.test_for).total_seconds()
        else:
            return "refused", f"unknown command {name!r}"
        siren.next_report = 0.0  # tells it at once
        return "done", None

    def step(self, dt: timedelta) -> list[EntityPatch]:
        """Advance the simulation by `dt` and return the resulting patches."""
        self.elapsed += dt
        seconds = dt.total_seconds()
        self._step_stock()
        return [
            *self._step_agvs(seconds),
            *self._step_people(seconds),
            *self._step_vehicles(seconds),
            *self._step_sensors(),
            *self._step_doors(),
            *self._step_sirens(),
            *self._step_crew(seconds),
            *self._step_meters(seconds),
            *self._step_elevators(seconds),
        ]

    def _step_elevators(self, seconds: float) -> list[EntityPatch]:
        if self._elevators is None:
            return []
        patches = []
        for report in self._elevators.step(self.elapsed.total_seconds(), seconds):
            fields = dict(report.fields)
            fields["position"] = self._position(*fields["position"])
            patches.append(self.patch(report.entity_id, kind="elevator", **fields))
        return patches

    def _bench_phase(self, bench_id: str) -> str | None:
        return self._crew.phase(bench_id) if self._crew is not None else None

    def _step_meters(self, seconds: float) -> list[EntityPatch]:
        if self._meters is None:
            return []
        patches = []
        for reading in self._meters.step(seconds):
            x, y = self._meters.meters[reading.entity_id].config.at
            patches.append(
                self.patch(
                    reading.entity_id,
                    kind="meter",
                    status="ok",
                    attributes=reading.attributes,
                    position=self._position(x, y, 0.0, z=1.5),
                )
            )
        return patches

    def _step_stock(self) -> None:
        """The warehouse's tasks due: each to the next AGV, which leaves the last one done."""
        stock = self._stock
        if stock is None or not stock.ready(self.elapsed):
            return
        for _ in range(stock.due(self.elapsed)):
            code = stock.next_location()
            if code is None:
                return
            agvs = self._world.agvs
            if not agvs:
                stock.complete(code)
                continue
            agv = agvs[self._tasks % len(agvs)]
            self._tasks += 1
            if agv.target is not None:
                stock.complete(agv.target)
            agv.target = code

    def _listen(self) -> None:
        """Alarms (for the team leader) and evacuations (for everyone)."""
        if self._alarms is None:
            self._alarms = self.context.bus.subscribe(
                AlarmRaised, EvacuationStarted, EvacuationEnded, name=f"{self.id}:world"
            )
        for event in self._alarms.drain():
            if isinstance(event, AlarmRaised) and self._crew is not None:
                if event.priority in CALLED_BY:
                    self._crew.alarm(event.subject)
            elif isinstance(event, EvacuationStarted | EvacuationEnded):
                self._evacuate(isinstance(event, EvacuationStarted))

    def _evacuate(self, on: bool) -> None:
        self.evacuating = on
        if self._crew is not None:
            self._crew.evacuate(on)
        navigation = self.context.navigation
        floors = (self.config.floor, *self.config.floors)
        for person in self._world.people:
            person.way, person.pause = Way(), 0.0
            if not on:
                person.target = self._crowd_area.random_point()  # back home, maybe upstairs
            elif navigation is not None:
                # The nearest by the way there, on any of its floors, never by elevator
                # (ADR-0065).
                pose = person.pose
                here = FloorPoint(floor=pose.floor, x=pose.x, y=pose.y)
                found = navigation.nearest(here, MUSTER, ON_FOOT, floors)
                if found is None:
                    person.pause = math.inf  # no way to one: they stay, missing
                    continue
                person.target = found[0].centre
                person.way = walks.of(found[1])

    def _step_crew(self, seconds: float) -> list[EntityPatch]:
        crew = self._crew
        self.leaving = []
        self._listen()
        if crew is None:
            return []
        patches = []
        for report in crew.step(self.elapsed.total_seconds(), seconds):
            fields = dict(report.fields)
            if "position" in fields:
                fields["position"] = self._position(*fields["position"])
            patches.append(self.patch(report.entity_id, kind=report.kind, **fields))
        self.leaving = list(crew.gone)
        return patches

    # --- population --------------------------------------------------------------

    def _populate(self) -> _World:
        world = _World()
        config = self.config
        if config.agvs is not None and config.agvs.count:
            fleet = config.agvs
            self._route = _Route(fleet.route)
            spacing = self._route.length / fleet.count
            for i in range(fleet.count):
                battery = (
                    fleet.battery_start[i]
                    if i < len(fleet.battery_start)
                    else self._rng.uniform(40, 100)
                )
                world.agvs.append(_Agv(_numbered(fleet.id_prefix, i), i * spacing, battery))
        if config.people is not None:
            self._crowd_area = _Area(config.people.area, self._rng)
            for i in range(config.people.count):
                x, y = self._crowd_area.random_point()
                world.people.append(
                    _Person(
                        _numbered(config.people.id_prefix, i),
                        Pose(config.floor, x, y),
                        self._crowd_area.random_point(),
                    )
                )
        if config.sensors is not None:
            area = _Area(config.sensors.area, self._rng)
            for i in range(config.sensors.count):
                x, y = area.random_point()
                world.sensors.append(
                    _Sensor(
                        _numbered(config.sensors.id_prefix, i),
                        x,
                        y,
                        offset=self._rng.uniform(-2, 2),
                        phase=self._rng.uniform(0, math.tau),
                    )
                )
        world.doors = [_Door(door) for door in config.doors]
        world.sirens = [_Siren(siren) for siren in config.sirens]
        for vehicle in config.vehicles:
            first = vehicle.stations[0]
            station = config.stations[first]
            pose = Pose(station.floor, *station.at)
            world.vehicles.append(_Vehicle(vehicle, pose, first))
        return world

    # --- behaviour -----------------------------------------------------------------

    def _position(
        self, x: float, y: float, theta: float, z: float = 0.0, floor: str | None = None
    ) -> dict[str, Any]:
        now = self.context.clock()
        return {
            "x": round(x, 3),
            "y": round(y, 3),
            "z": round(z, 3),
            "theta": round(theta, 4),
            "floor": floor or self.config.floor,
            "ts_source": now,
            "ts_received": now,
        }

    def _step_agvs(self, seconds: float) -> list[EntityPatch]:
        fleet = self.config.agvs
        if fleet is None:
            return []
        wifi = self.config.wifi if self.elapsed >= self._next_scan else None
        access_points: list[tuple[str, float, float]] = []
        if wifi is not None:
            self._next_scan = self.elapsed + wifi.every
            access_points = self._access_points(wifi)
        patches = []
        self.said = []
        for number, agv in enumerate(self._world.agvs, start=1):
            fault = next(
                (f for f in fleet.faults if f.agv == number and f.active(self.elapsed)), None
            )
            faulty = fault is not None
            if fault is not None and not agv.faulty:
                self.said.append((agv.id, fault))  # says so as it stops
            agv.faulty = faulty
            if not faulty and not agv.stopped:
                lap = int(agv.distance // self._route.length)
                agv.distance += fleet.speed * seconds
                if int(agv.distance // self._route.length) > lap:
                    agv.load = not agv.load
                agv.battery -= fleet.battery_drain_per_minute * seconds / 60
                if agv.battery < BATTERY_SWAP_BELOW:
                    agv.battery = 100.0
            x, y, heading = self._route.at(agv.distance)
            if wifi is not None:
                agv.wifi = self._associate(wifi, agv, x, y, access_points)
            patches.append(
                self.patch(
                    agv.id,
                    kind=fleet.kind,
                    status="error" if faulty else "stopped" if agv.stopped else "moving",
                    position=self._position(x, y, heading),
                    attributes={
                        "battery": round(agv.battery, 1),
                        "load": agv.load,
                        "lift_height": 0.1 if agv.load else 0.0,
                        **agv.wifi,
                        **({"target": agv.target} if self._stock is not None else {}),
                    },
                    tags=fleet.tags,
                )
            )
        return patches

    def _access_points(self, wifi: WifiModel) -> list[tuple[str, float, float]]:
        """Access points on the floor, where they are now (people may have moved them)."""
        return sorted(
            (e.id, e.position.x, e.position.y)
            for e in self.context.ingestor.store.snapshot()
            if e.kind == wifi.access_points
            and e.position is not None
            and e.position.floor == self.config.floor
            and e.status != "offline"
        )

    def _obstacle_loss(self, wifi: WifiModel, a: Vec2, b: Vec2) -> float:
        """What the obstacles between two points take from a signal, in dB."""
        if not wifi.obstacles:
            return 0.0
        if self._obstacles is None:
            self._obstacles = [(shapely.Polygon(o.shape), o.loss) for o in wifi.obstacles]
            shapely.prepare([shape for shape, _ in self._obstacles])
        line = shapely.LineString([a, b])
        return sum(loss for shape, loss in self._obstacles if shape.intersects(line))

    def _associate(
        self,
        wifi: WifiModel,
        agv: _Agv,
        x: float,
        y: float,
        access_points: list[tuple[str, float, float]],
    ) -> dict[str, Any]:
        heard = []
        for ap, ax, ay in access_points:
            distance = max(1.0, math.hypot(ax - x, ay - y))
            rssi = wifi.tx_power - 10 * wifi.exponent * math.log10(distance)
            rssi -= self._obstacle_loss(wifi, (ax, ay), (x, y))
            rssi += self._radio.uniform(-wifi.noise, wifi.noise)
            if rssi >= wifi.min_rssi:
                heard.append((round(rssi, 1), ap))
        heard.sort(reverse=True)
        if not heard:
            return {"ap": None, "ap_rssi": None, "ap_candidates": []}
        strength = {ap: rssi for rssi, ap in heard}
        current = agv.wifi.get("ap")
        best_rssi, best = heard[0]
        # Stay on the current access point unless another one is clearly stronger.
        if current in strength and best_rssi < strength[current] + wifi.hysteresis:
            best, best_rssi = current, strength[current]
        others = [{"id": ap, "rssi": rssi} for rssi, ap in heard if ap != best]
        return {"ap": best, "ap_rssi": best_rssi, "ap_candidates": others[: wifi.candidates]}

    def _step_people(self, seconds: float) -> list[EntityPatch]:
        crowd = self.config.people
        if crowd is None:
            return []
        patches = []
        for number, person in enumerate(self._world.people, start=1):
            if person.pause > 0:
                person.pause = max(person.pause - seconds, 0.0)
            else:
                if not person.way:
                    person.way = self._way_to(person)
                walks.walk(person.pose, person.way, seconds, crowd.speed, self.lifts, person.id)
                if not person.way and self.evacuating:
                    person.pause = math.inf  # at the muster point: until it is over
                elif not person.way:
                    person.target = self._crowd_area.random_point()
                    person.pause = self._rng.uniform(0, crowd.max_pause.total_seconds())
            pose = person.pose
            patches.append(
                self.patch(
                    person.id,
                    kind="person",
                    status="idle" if person.pause > 0 else "walking",
                    position=self._position(pose.x, pose.y, pose.theta, pose.z, pose.floor),
                    attributes={
                        "name": f"Person {number:02d}",
                        "badge": f"B-{1000 + number}",
                        "role": "maintenance" if number % 4 == 0 else "operator",
                    },
                )
            )
        return patches

    def _step_vehicles(self, seconds: float) -> list[EntityPatch]:
        patches = []
        for vehicle in self._world.vehicles:
            pose = vehicle.pose
            before = (pose.floor, pose.x, pose.y, pose.z)
            self._drive(vehicle, seconds)
            moving = vehicle.to is not None and (pose.floor, pose.x, pose.y, pose.z) != before
            config = vehicle.config
            profile = vehicle.profile
            attributes: dict[str, Any] = {
                "profile": config.profile,
                "station": vehicle.station if vehicle.to is None else None,
                "mission": {"from": vehicle.station, "to": vehicle.to} if vehicle.to else None,
                "route": _ahead(vehicle.way) if vehicle.way is not None else [],
            }
            if profile is not None and profile.length is not None and profile.width is not None:
                attributes["size"] = [profile.length, profile.width]
            patches.append(
                self.patch(
                    config.id,
                    kind=config.kind,
                    status="moving" if moving else "idle",  # at a station, or waiting
                    position=self._position(pose.x, pose.y, pose.theta, pose.z, pose.floor),
                    attributes=attributes,
                    tags=config.tags,
                )
            )
        return patches

    def _drive(self, vehicle: _Vehicle, seconds: float) -> None:
        """Its dwell at a station, then a mission to another: the way there, and along it,
        taking the simulated cars as a vehicle (alone in the car)."""
        if vehicle.pause > 0:
            vehicle.pause = max(vehicle.pause - seconds, 0.0)
            return
        config = vehicle.config
        if vehicle.to is None:
            others = [name for name in config.stations if name != vehicle.station]
            vehicle.to = self._missions.choice(others)
        if vehicle.way is None:
            vehicle.way = self._mission_way(vehicle, self.config.stations[vehicle.to])
            if vehicle.way is None:
                vehicle.pause = RETRY
                return
        profile = vehicle.profile
        walks.walk(
            vehicle.pose,
            vehicle.way,
            seconds,
            profile.pace if profile is not None else VEHICLE_SPEED,
            self.lifts,
            config.id,
            vehicle=profile is None or profile.kind == "vehicle",
        )
        if not vehicle.way:  # there: its dwell, then its next mission
            vehicle.station, vehicle.to, vehicle.way = vehicle.to, None, None
            vehicle.pause = config.dwell.total_seconds()

    def _mission_way(self, vehicle: _Vehicle, goal: Station) -> Way | None:
        """The quickest way to a station its profile takes (ADR-0066), maybe by elevator to
        another floor; without routes, straight to one of its floor. `None`: none yet."""
        config = vehicle.config
        pose = vehicle.pose
        navigation = self.context.navigation
        if navigation is None:
            if goal.floor != pose.floor:
                self._cannot(vehicle, f"no routes to {vehicle.to} on {goal.floor}")
                return None
            return walks.on_floor(goal.floor, [goal.at])
        try:
            vehicle.profile = navigation.profile(pose.floor, config.profile)
        except LookupError as error:  # maybe its map is not published, or not yet
            self._cannot(vehicle, str(error))
            return None
        here = FloorPoint(floor=pose.floor, x=pose.x, y=pose.y)
        there = FloorPoint(floor=goal.floor, x=goal.at[0], y=goal.at[1])
        journey = navigation.journey(here, there, profile=config.profile)
        if journey is None:
            self._cannot(vehicle, f"no way from {vehicle.station} to {vehicle.to}")
            return None
        self._problems.pop(config.id, None)
        return walks.of(journey)

    def _cannot(self, vehicle: _Vehicle, problem: str) -> None:
        """Why a vehicle cannot go on its mission, in the log once it is so twice in a row
        (at the start, its map's routes may not be built yet)."""
        name = vehicle.config.id
        last, said = self._problems.get(name, ("", False))
        if problem != last:
            self._problems[name] = (problem, False)
        elif not said:
            self._problems[name] = (problem, True)
            self.log.warning("a vehicle cannot go on its mission", vehicle=name, problem=problem)

    def _way_to(self, person: _Person) -> Way:
        """The way to the person's target on the walking routes, from another floor by a
        journey (ADR-0065); without routes, straight. A target off the routes (a rack, off
        the walkways) gives way to another one."""
        navigation = self.context.navigation
        floor = self.config.floor
        if navigation is None:
            return walks.on_floor(floor, [person.target])
        pose = person.pose
        for _ in range(5):
            if pose.floor == floor:
                route = navigation.path(floor, (pose.x, pose.y), person.target)
                if route:
                    return walks.on_floor(floor, list(route[1:]) or [person.target])
            else:
                here = FloorPoint(floor=pose.floor, x=pose.x, y=pose.y)
                goal = FloorPoint(floor=floor, x=person.target[0], y=person.target[1])
                found = navigation.journey(here, goal)
                if found is not None:
                    return walks.of(found)
            person.target = self._crowd_area.random_point()
        return Way()  # nowhere to go from here: stays a moment

    def _step_doors(self) -> list[EntityPatch]:
        now = self.elapsed.total_seconds()
        patches = []
        for door in self._world.doors:
            config = door.config
            period = max(config.every.total_seconds(), 1.0)
            cycle, t = divmod(now, period)
            if int(cycle) != door.cycle:  # a new cycle: will it move, will it be forced?
                door.cycle = int(cycle)
                door.fault = self._rng.random() < config.faults
                quiet = config.travel.total_seconds() * 2 + config.open_for.total_seconds() + 5
                room = period - quiet - FORCED_FOR - 2
                door.forced_at = (
                    quiet + self._rng.uniform(0, room)
                    if room > 0 and self._rng.random() < config.forced
                    else None
                )
            state = _door_state(door, t)
            if state == door.last:
                continue
            door.last = state
            x, y = config.at
            where = self._position(x, y, 0.0, config.height)
            patches += [
                self.patch(
                    config.receiver,
                    kind="receiver",
                    position=where,
                    attributes={"command": state["command"]},
                ),
                self.patch(
                    config.actuator,
                    kind="actuator",
                    position=where,
                    attributes={"position": state["position"], "moving": state["moving"]},
                ),
                self.patch(
                    config.contact,
                    kind="contact",
                    position=where,
                    attributes={"contact": state["contact"]},
                ),
            ]
        return patches

    def _step_sirens(self) -> list[EntityPatch]:
        now = self.elapsed.total_seconds()
        patches = []
        for siren in self._world.sirens:
            if siren.test_until is not None and now >= siren.test_until:
                siren.sound, siren.test_until, siren.next_report = "off", None, 0.0
            if now < siren.next_report:
                continue
            siren.next_report = now + siren.config.report_every.total_seconds()
            config = siren.config
            where = (
                self._position(*config.at, 0.0, config.height) if config.at is not None else None
            )
            patches.append(
                self.patch(
                    config.id,
                    kind="siren",
                    status="ok",
                    attributes={"sound": siren.sound},
                    **({"position": where} if where is not None else {}),
                )
            )
        return patches

    def _step_sensors(self) -> list[EntityPatch]:
        grid = self.config.sensors
        if grid is None:
            return []
        now = self.elapsed.total_seconds()
        period = max(grid.period.total_seconds(), 1e-9)
        patches = []
        for number, sensor in enumerate(self._world.sensors, start=1):
            if now < sensor.next_report:
                continue
            sensor.next_report = now + grid.every.total_seconds()
            if any(s.sensor == number and s.active(self.elapsed) for s in grid.silences):
                continue  # says nothing for now
            wave = math.sin(math.tau * now / period + sensor.phase)
            noise = self._rng.gauss(0, 0.1)
            temperature = round(grid.base + sensor.offset + grid.amplitude * wave + noise, 2)
            patches.append(
                self.patch(
                    sensor.id,
                    kind="sensor",
                    status="alarm" if temperature > grid.alarm_above else "ok",
                    position=self._position(sensor.x, sensor.y, 0.0, grid.height),
                    attributes={"temperature": temperature, "unit": "°C"},
                )
            )
        return patches


FORCED_FOR: Final = 8.0
"""Seconds a door opened by hand stays open."""


def _door_state(door: _Door, t: float) -> dict[str, Any]:
    """What a door's devices say `t` seconds into its cycle."""
    config = door.config
    travel = max(config.travel.total_seconds(), 0.1)
    held = config.open_for.total_seconds()
    closing = travel + held
    if door.fault:
        position = 0.0
    elif t < travel:
        position = t / travel
    elif t < closing:
        position = 1.0
    else:
        position = max(0.0, 1.0 - (t - closing) / travel)
    moving = None
    if not door.fault and t < travel:
        moving = "opening"
    elif not door.fault and closing <= t < closing + travel:
        moving = "closing"
    forced = door.forced_at is not None and door.forced_at <= t < door.forced_at + FORCED_FOR
    return {
        "command": "open" if t < closing else "close",
        "position": round(position, 2),
        "moving": moving,
        "contact": "open" if position > 0.02 or forced else "closed",
    }


def _ahead(way: Way) -> list[list[float | str]]:
    """The points ahead on a way, each with its floor (`[x, y, floor]`, as a VDA 5050 vehicle's
    `route`, ADR-0067): those at a stairs', a ramp's or an elevator's top are on the floor one
    gets off at."""
    points: list[list[float | str]] = []
    for stretch in way.stretches:
        top = stretch.points[-1][2] if stretch.points else 0.0
        for x, y, z in stretch.points:
            off = stretch.to != stretch.floor and top != 0 and math.isclose(z, top)
            points.append([round(x, 3), round(y, 3), stretch.to if off else stretch.floor])
            if len(points) == ROUTE_POINTS:
                return points
    return points


def _said(value: object) -> str | None:
    """A command's text argument: `None` when it is not there or empty (a field left
    empty in a window)."""
    return str(value) if value not in (None, "") else None


def _numbered(prefix: str, index: int) -> str:
    return f"{prefix}-{index + 1:02d}"

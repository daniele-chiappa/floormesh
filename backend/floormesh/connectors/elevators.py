"""Simulated elevators (ADR-0064): a simulator's `elevators`.

A car waits at a stop with its doors closed until it is called: by who takes it, the
simulator's people and crews (`take`, iteration 21). Called, it goes to the oldest call,
and from there on in its direction, stopping at the nearest stop where one aboard gets off
or one calls to go its way, until there is none: then it turns. It goes at `speed`
(speeding up and slowing down at `acceleration`), opens its doors, holds them open, closes
them, and waits again. Who called it gets in at their stop while its doors are open, if
there is room (the elevator's `capacity` of people, as the map says; a vehicle rides
alone; who gets off there makes room) and the car goes their way, rides it, and gets off
at theirs. With `idle: random`, a
car nobody calls is called to a stop at random after a while, as before.

It may be called from outside too, as its controller would be (`call`, step 10): to a stop,
where it opens, as a button does; or by a fleet for one of its vehicles, from a stop to
another: the vehicle is in once the car opens at its stop and lets it in (alone), and off
once the car has closed its doors at the other. A fleet that says when its vehicle is in
the car and when it is out (`aboard`), as an elevator's interface for vehicles has it, has
the doors wait for it, `hold_for` at most: not in by then, the vehicle waits again, its turn
kept; still in at its floor by then, it is out.

It reports itself as a car is reported to the server: on its shaft's bottom stop's floor,
`z` above it (the server places it on the floor it is at), with its shaft (`elevator`), how
open its doors are (`doors`), which way it goes (`direction`), where (`target`) and how
many ride it (`riders`), and the vehicle in it (`vehicle`, its id): every step while it
moves, every `report_every` while it waits.
"""

import math
import random
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Final, Literal, Self

from pydantic import Field, PositiveFloat, model_validator

from floormesh.connectors.base import ConnectorConfig
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, FloorId, Identifier


class Stop(ConnectorConfig):
    """A floor the car stops at, and how high it is above the first stop's floor."""

    floor: FloorId
    z: float


class SimulatedElevator(ConnectorConfig):
    id: Identifier
    """The car's entity id."""

    elevator: Identifier
    """Its shaft: an `elevator` of the map, by its id."""

    at: Vec2
    """Where the shaft is, in metres (the server puts the car at its middle)."""

    stops: tuple[Stop, ...] = Field(min_length=2)
    """The floors it serves, from the bottom one, the stops' `z` above its floor."""

    speed: PositiveFloat = 1.0
    """Metres a second."""

    acceleration: PositiveFloat = 0.6
    """Metres a second, a second."""

    doors_travel: Duration = timedelta(seconds=2)
    open_for: Duration = timedelta(seconds=4)
    hold_for: Duration = timedelta(seconds=30)
    """The longest its doors wait, open, for a vehicle whose fleet says when it is in and when
    it is out (`call` with `aboard`)."""

    wait: Duration = timedelta(seconds=10)
    """With `idle: random`, the longest it waits, doors closed, before it is called again (a
    random time)."""

    idle: Literal["stay", "random"] = "stay"
    """What it does when nobody calls it: stays where it is, or is called at random."""

    report_every: Duration = timedelta(seconds=10)
    """While it waits: it says it still is there."""

    @model_validator(mode="after")
    def _stops_apart(self) -> Self:
        floors = [stop.floor for stop in self.stops]
        if len(set(floors)) != len(floors):
            raise ValueError("an elevator stops once at a floor")
        return self


type Phase = Literal["waiting", "moving", "opening", "open", "closing"]

STALE: Final = 5.0
"""Seconds after which one who called a car, or rides it, and has not said so since has
gone another way (an evacuation): the car forgets them."""

BOOKED_FOR: Final = 180.0
"""Seconds a vehicle booked from outside (`call`) is kept, waiting or aboard, after its fleet
last said so: then it went another way."""


@dataclass(slots=True)
class _Call:
    """One who takes a car: from a stop to another."""

    start: int
    to: int
    since: float
    """When they called it."""

    seen: float
    """When they last said they still take it."""

    capacity: int | None = None
    """How many people the car carries, as the map says (`None`: as many as come)."""

    vehicle: bool = False
    booked: bool = False
    """Called from outside (`call`), for a vehicle: in once the car opens at `start` and lets
    it in, off once the car has closed its doors at `to`."""

    says: bool = False
    """Its fleet says when the vehicle is in the car and when it is out (`aboard`): the doors
    wait for it."""

    inside: bool = False
    """Its fleet said it is in."""

    let_in: float = 0.0
    """When the car let it in."""

    @property
    def way(self) -> int:
        return 1 if self.to > self.start else -1


@dataclass(frozen=True, slots=True)
class Ride:
    """Where one who takes a car is: waiting for it, in it, or getting off."""

    z: float | None
    """In it: metres above the floor they got on at. `None`: still waiting for it."""

    off: bool = False
    """At their stop, its doors open: they get off."""


@dataclass(slots=True)
class _Car:
    config: SimulatedElevator
    stop: int = 0
    """The stop it is at, or leaves from."""

    target: int | None = None
    phase: Phase = "waiting"
    t: float = 0.0
    """Seconds into its phase."""

    until: float = 0.0
    """How long its phase lasts."""

    z: float = 0.0
    doors: float = 0.0
    next_report: float = 0.0
    way: int = 0
    """Which way it goes from call to call: 1 up, -1 down, 0 none."""

    waiting: dict[str, _Call] = field(default_factory=dict)
    aboard: dict[str, _Call] = field(default_factory=dict)
    buttons: set[int] = field(default_factory=set)
    """Stops it was called to from outside with no one to take (`call`): it opens there."""


@dataclass(frozen=True, slots=True)
class CarReport:
    """What a car reports this step (as a patch has it)."""

    entity_id: str
    fields: dict[str, Any]


def travel(distance: float, speed: float, acceleration: float) -> tuple[float, float, float]:
    """A trip's time, and how long it speeds up and how fast it goes at most."""
    ramp = speed / acceleration
    if acceleration * ramp * ramp >= distance:  # never at full speed
        top = math.sqrt(acceleration * distance)
        return 2 * top / acceleration, top / acceleration, top
    return 2 * ramp + (distance - acceleration * ramp * ramp) / speed, ramp, speed


def gone(t: float, distance: float, speed: float, acceleration: float) -> float:
    """How far a trip has gone `t` seconds in."""
    total, ramp, top = travel(distance, speed, acceleration)
    if t >= total:
        return distance
    if t < ramp:
        return acceleration * t * t / 2
    if t > total - ramp:
        return distance - acceleration * (total - t) ** 2 / 2
    return acceleration * ramp * ramp / 2 + top * (t - ramp)


class ElevatorSimulation:
    """The elevators of a simulator: `step` them for what they report."""

    def __init__(self, elevators: tuple[SimulatedElevator, ...], rng: random.Random) -> None:
        self._rng = rng
        self.cars = [_Car(config, z=config.stops[0].z) for config in elevators]
        for car in self.cars:
            car.until = rng.uniform(0, car.config.wait.total_seconds())
        self._by_shaft: dict[str, _Car] = {}
        for car in self.cars:
            self._by_shaft.setdefault(car.config.elevator, car)
        self._now = 0.0

    # --- who takes them -----------------------------------------------------------------

    def call(
        self,
        car_id: str,
        floor: str,
        to: str | None = None,
        vehicle: str | None = None,
        aboard: bool | None = None,
    ) -> str | None:
        """Call a car from outside, as its controller would be: to a floor, where it opens
        (a button); or for a vehicle (its entity id) from `floor` to `to`, said again now and
        then while it waits or rides (`BOOKED_FOR`). With `aboard`, its fleet says whether
        the vehicle is in the car now: from then on the doors wait for it to be in and to be
        out. What is wrong with the call, if something is."""
        car = next((c for c in self.cars if c.config.id == car_id), None)
        if car is None:
            return f"no car {car_id!r}"
        stops = [stop.floor for stop in car.config.stops]
        if floor not in stops:
            return f"{car_id} does not stop at {floor!r}"
        start = stops.index(floor)
        if vehicle is None:
            car.buttons.add(start)
            return None
        if to is None or to not in stops or to == floor:
            return f"{car_id} does not take a vehicle from {floor!r} to {to!r}"
        end = stops.index(to)
        known = car.aboard.get(vehicle) or car.waiting.get(vehicle)
        if known is not None and (known.start, known.to) == (start, end):
            known.seen = self._now
            if aboard is not None:
                known.says = True
                self._told(car, vehicle, known, aboard=aboard)
            return None
        car.aboard.pop(vehicle, None)
        car.waiting[vehicle] = _Call(
            start, end, self._now, self._now, vehicle=True, booked=True, says=aboard is not None
        )
        return None

    def _told(self, car: _Car, who: str, call: _Call, *, aboard: bool) -> None:
        """What a vehicle's fleet says of it: in the car, or out of it."""
        open_here = car.phase in ("opening", "open")
        if who in car.aboard:
            if aboard:
                call.inside = True
            elif call.inside and open_here and car.stop == call.to:
                del car.aboard[who]  # off at its floor
                self._let_in(car, saying=True)  # who waits there gets in as it gets out
        elif aboard and open_here and car.stop == call.start and self._admits(car, call):
            # In by its fleet's account, though the car had given up on it.
            del car.waiting[who]
            car.aboard[who] = call
            call.inside, call.let_in = True, self._now

    def serves(self, shaft: str, floor: str, to: str) -> bool:
        """Whether a car of this shaft stops at both floors."""
        car = self._by_shaft.get(shaft)
        floors = [stop.floor for stop in car.config.stops] if car is not None else []
        return floor != to and floor in floors and to in floors

    def take(
        self,
        shaft: str,
        who: str,
        floor: str,
        to: str,
        capacity: int | None = None,
        *,
        vehicle: bool = False,
    ) -> Ride:
        """Take this shaft's car from a floor to another, as one who says so at each step:
        called the first time, got in once it is there with its doors open, room and going
        their way, ridden, and got off at `to` (`serves` first)."""
        car = self._by_shaft[shaft]
        stops = [stop.floor for stop in car.config.stops]
        start, end = stops.index(floor), stops.index(to)
        heights = [stop.z for stop in car.config.stops]
        riding = car.aboard.get(who)
        if riding is not None:
            riding.seen = self._now
            z = round(car.z - heights[riding.start], 4)
            if car.stop == riding.to and car.phase == "open":
                del car.aboard[who]
                return Ride(z, off=True)
            return Ride(z)
        call = car.waiting.get(who)
        if call is None or (call.start, call.to) != (start, end):
            call = _Call(start, end, self._now, self._now, capacity, vehicle)
            car.waiting[who] = call
        call.seen = self._now
        if car.phase == "open" and car.stop == start and self._admits(car, call):
            del car.waiting[who]
            car.aboard[who] = call
            return Ride(round(car.z - heights[start], 4))
        return Ride(None)

    @staticmethod
    def _admits(car: _Car, call: _Call) -> bool:
        """Whether one who called the car gets in: room, and the car going their way. Those
        who get off where its doors are open make room already: a vehicle booked there gets
        in as they get out, before those who called after it (it lost its turn otherwise,
        each time the car came with someone for that floor). A vehicle that gets off is in
        it until the doors close, as its fleet drives it off."""
        leaving = car.phase == "open"
        riders = [
            r for r in car.aboard.values() if not (leaving and r.to == car.stop and not r.booked)
        ]
        if any(r.vehicle for r in riders) or (call.vehicle and riders):
            return False  # a vehicle rides alone
        if call.capacity is not None and len(riders) >= call.capacity:
            return False
        return all(r.way == call.way for r in riders)

    def step(self, now: float, seconds: float) -> list[CarReport]:
        self._now = now
        reports = []
        for car in self.cars:
            changed = self._advance(car, seconds)
            if not changed and now < car.next_report:
                continue
            car.next_report = now + car.config.report_every.total_seconds()
            reports.append(self._report(car))
        return reports

    def _advance(self, car: _Car, seconds: float) -> bool:
        """Move the car on by `seconds`; whether it moved or its doors did."""
        config = car.config
        before = (car.z, car.doors, car.phase, len(car.aboard))
        car.t += seconds
        if car.phase == "waiting":
            self._forget(car)
            target = self._next(car)
            nobody = not car.waiting and not car.aboard and not car.buttons
            if target is None and nobody and config.idle == "random" and car.t >= car.until:
                target = self._rng.choice([n for n in range(len(config.stops)) if n != car.stop])
            if target == car.stop:
                car.phase, car.t, car.until = "opening", 0.0, config.doors_travel.total_seconds()
            elif target is not None:
                car.target, car.phase, car.t = target, "moving", 0.0
                car.until = travel(self._distance(car), config.speed, config.acceleration)[0]
        if car.phase == "moving":
            start, end = config.stops[car.stop].z, config.stops[car.target or 0].z
            way = gone(car.t, abs(end - start), config.speed, config.acceleration)
            car.z = start + math.copysign(way, end - start)
            if car.t >= car.until:
                car.stop, car.target, car.z = car.target or 0, None, end
                car.phase, car.t, car.until = "opening", 0.0, config.doors_travel.total_seconds()
        travel_doors = max(config.doors_travel.total_seconds(), 1e-6)
        if car.phase == "opening":
            car.doors = min(car.t / travel_doors, 1.0)
            if car.t >= car.until:
                car.phase, car.t, car.until = "open", 0.0, config.open_for.total_seconds()
                self._opened(car)
        if car.phase == "open" and car.t >= car.until and not self._held(car):
            car.phase, car.t, car.until = "closing", 0.0, travel_doors
            for who, call in list(car.aboard.items()):
                if call.says and call.start == car.stop and not call.inside:
                    del car.aboard[who]
                    car.waiting[who] = call  # not in: it waits again, its turn kept
        if car.phase == "closing":
            car.doors = max(1.0 - car.t / travel_doors, 0.0)
            if car.t >= car.until:
                car.doors, car.phase, car.t = 0.0, "waiting", 0.0
                car.until = self._rng.uniform(1, max(config.wait.total_seconds(), 1))
                for who in [w for w, r in car.aboard.items() if r.booked and r.to == car.stop]:
                    del car.aboard[who]  # out by now: its fleet drove it off
        return (car.z, car.doors, car.phase, len(car.aboard)) != before

    def _opened(self, car: _Car) -> None:
        """Its doors open at a stop: a button there is answered, and the vehicles booked from
        there get in."""
        car.buttons.discard(car.stop)
        self._let_in(car)

    def _let_in(self, car: _Car, *, saying: bool = False) -> None:
        """The vehicles booked from where its doors are open get in, if it lets them in, the
        oldest first (`saying`: only those whose fleet says when they are in, whom the doors
        wait for)."""
        booked = [
            (w, c)
            for w, c in car.waiting.items()
            if c.booked and c.start == car.stop and (c.says or not saying)
        ]
        for who, call in sorted(booked, key=lambda found: found[1].since):
            if self._admits(car, call):
                del car.waiting[who]
                car.aboard[who] = call
                call.let_in = self._now

    def _held(self, car: _Car) -> bool:
        """Whether its open doors wait, `hold_for` at most, for a vehicle whose fleet says
        when it is in and out: let in here and not in yet, or in and at its floor."""
        hold = car.config.hold_for.total_seconds()
        for call in car.aboard.values():
            if not call.says:
                continue
            if call.start == car.stop and not call.inside and self._now - call.let_in < hold:
                return True
            if call.to == car.stop and call.inside and car.t < hold:
                return True
        return False

    def _forget(self, car: _Car) -> None:
        """Those who have not said they take the car for `STALE` seconds went another way
        (`BOOKED_FOR`, a vehicle booked from outside)."""
        for calls in (car.waiting, car.aboard):
            for who in [
                w
                for w, call in calls.items()
                if self._now - call.seen > (BOOKED_FOR if call.booked else STALE)
            ]:
                del calls[who]

    @staticmethod
    def _next(car: _Car) -> int | None:
        """The stop a waiting car goes to next (where it is: it opens), `None` with no one to
        take: from the oldest call on in its direction, the nearest stop where one aboard gets
        off or one calls to go its way."""
        here = car.stop
        ends = [r.to for r in car.aboard.values()] + sorted(car.buttons)
        calls = sorted(car.waiting.values(), key=lambda c: c.since)
        if here in ends:
            return here  # one aboard did not get off yet, or a button here

        def ahead(stop: int, way: int) -> bool:
            return (stop - here) * way > 0

        if ends:
            way = car.way
            if not way or not any(ahead(end, way) for end in ends):
                nearest = min(ends, key=lambda end: abs(end - here))
                way = 1 if nearest > here else -1
            stops = [e for e in ends if ahead(e, way)]
            stops += [c.start for c in calls if c.way == way and ahead(c.start, way)]
        elif calls:
            oldest = calls[0].start
            if oldest == here:
                return here
            way = 1 if oldest > here else -1
            stops = [oldest]
            stops += [c.start for c in calls if c.way == way and ahead(c.start, way)]
            stops = [s for s in stops if abs(s - here) <= abs(oldest - here)]
        else:
            car.way = 0
            return None
        if any(c.start == here and ElevatorSimulation._admits(car, c) for c in calls):
            car.way = way
            return here  # one here who gets in: it opens (not for one it has no room for)
        car.way = way
        return min(stops, key=lambda stop: abs(stop - here))

    def _distance(self, car: _Car) -> float:
        stops = car.config.stops
        return abs(stops[car.target or 0].z - stops[car.stop].z)

    def _report(self, car: _Car) -> CarReport:
        config = car.config
        direction = None
        if car.target is not None:
            up = config.stops[car.target].z > config.stops[car.stop].z
            direction = "up" if up else "down"
        x, y = config.at
        return CarReport(
            config.id,
            {
                "position": (x, y, 0.0, car.z, config.stops[0].floor),
                "status": "ok",
                "attributes": {
                    "elevator": config.elevator,
                    "doors": round(car.doors, 2),
                    "direction": direction,
                    "target": config.stops[car.target].floor if car.target is not None else None,
                    "riders": len(car.aboard),
                    "vehicle": next((w for w, r in car.aboard.items() if r.vehicle), None),
                },
            },
        )


class SharedLifts:
    """The simulators' cars, by their shafts: who walks in any simulator of the server takes
    them, whichever simulator has the car (a building's floors may be simulated apart)."""

    def __init__(self) -> None:
        self._simulations: list[ElevatorSimulation] = []

    def add(self, simulation: ElevatorSimulation) -> None:
        self._simulations.append(simulation)

    def remove(self, simulation: ElevatorSimulation) -> None:
        if simulation in self._simulations:
            self._simulations.remove(simulation)

    def _of(self, shaft: str, floor: str, to: str) -> ElevatorSimulation | None:
        return next((s for s in self._simulations if s.serves(shaft, floor, to)), None)

    def serves(self, shaft: str, floor: str, to: str) -> bool:
        return self._of(shaft, floor, to) is not None

    def take(
        self,
        shaft: str,
        who: str,
        floor: str,
        to: str,
        capacity: int | None = None,
        *,
        vehicle: bool = False,
    ) -> Ride:
        simulation = self._of(shaft, floor, to)
        if simulation is None:
            return Ride(None)  # its simulator stopped: there is no car to come
        return simulation.take(shaft, who, floor, to, capacity, vehicle=vehicle)

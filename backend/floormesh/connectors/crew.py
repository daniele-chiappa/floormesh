"""Simulated operators on a shop floor (ADR-0028): a simulator's `crew`.

Each bench has its operator. An operator comes in at the entrance, badges in
at the time clock's reader, walks to the bench and works there: its counter
counts pieces and its terminal says `running`. Now and then they go to the
toilet or the coffee machine, and every so often on a break (the nearest
amenity of the kind); while they are away the bench is `paused` and counts
nothing. At the end of their shift they badge out and leave, to come back
after a while; with `stagger`, one after the other rather than all at once.
Everyone walks the floor's walking routes (`context.navigation`), or straight
when it has none.

Benches slow down now and then (tooling wears, material jams). With `stop_every`
they also stop now and then, for a reason the operator says at the terminal, or none
(to be given afterwards, ADR-0055); with `setup_for` each operator's shift starts by
setting the bench up for a new order. A bench keeps `pace` of the ideal pace its
orders say (`cycle_time`, from its `rate`), and `scrap` of its pieces are scrapped. A
team leader, when there is one, waits at their post; told of an urgent or high alarm
about a bench (`alarm.raised`), they walk to it, set it right in a moment (a stop
ends), and walk back.

What it reports, for the benches and time clocks drawn on the map (ADR-0025):
the people (kind `person`, with their `badge`), each bench's counter (`count`,
`scrap`), terminal (`phase`, `order`, the `reason` of a stop, the order's
`cycle_time`) and badge reader (`badge` of who works there), and the time clock's
reader (`badge`, `direction`, `result`, `at`).
"""

import math
import random
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Final

from pydantic import Field, PositiveFloat

from floormesh.connectors import walks
from floormesh.connectors.base import ConnectorConfig, Navigation
from floormesh.connectors.walks import Lifts, Pose, Way
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, Identifier
from floormesh.mapping.journeys import ON_FOOT, Avoid, FloorPoint

TOILET: Final = "toilet"
COFFEE: Final = "coffee"
BREAK: Final = "break_area"
EXIT: Final = "exit"
MUSTER: Final = "muster_point"


def likelier_first[T](rng: random.Random, choices: Sequence[T]) -> T:
    """One of `choices`, the first the likeliest: the n-th as likely as 1/n."""
    return rng.choices(choices, weights=[1 / (n + 1) for n in range(len(choices))])[0]


class CrewBench(ConnectorConfig):
    id: Identifier
    """The bench's entity (the station drawn on the map), as alarms name it."""

    at: Vec2
    """Where its operator stands."""

    counter: Identifier
    terminal: Identifier
    badge: Identifier | None = None
    rate: PositiveFloat = 120.0
    """Pieces an hour at the ideal pace: its orders' ideal cycle (`cycle_time`)."""


class CrewClock(ConnectorConfig):
    reader: Identifier
    """The time clock's badge reader (`sources: "reader:<id>"`)."""

    at: Vec2


class Crew(ConnectorConfig):
    entrance: Vec2
    """Where people come in, and go out."""

    clock: CrewClock
    benches: tuple[CrewBench, ...] = Field(min_length=1)
    leader: Vec2 | None = None
    """Where the team leader waits; none: no team leader."""

    shift: Duration = timedelta(minutes=40)
    off: Duration = timedelta(minutes=4)
    """How long they are away between shifts."""

    stagger: bool = False
    """Spread the operators' shifts and breaks: the first shift of the n-th of k operators,
    and the wait for their first break, last n k-ths of theirs, so that they change and go
    on breaks one after the other, and the floor is never empty. Off: all of them at once."""

    break_every: Duration = timedelta(minutes=15)
    break_for: Duration = timedelta(minutes=3)
    needs_every: Duration = timedelta(minutes=12)
    """On average, between two trips to the toilet or the coffee machine."""

    needs_for: Duration = timedelta(seconds=90)
    slow_every: Duration = timedelta(minutes=10)
    """On average, between two benches slowing down."""

    slow_factor: float = Field(default=0.4, gt=0, le=1)
    pace: float = Field(default=1.0, gt=0, le=1)
    """The share of their ideal pace the benches keep at full speed."""

    scrap: float = Field(default=0.0, ge=0, le=0.5)
    """The share of the pieces scrapped."""

    stop_every: Duration | None = None
    """On average, between two stops of a bench nobody planned; none: they do not stop."""

    stop_for: Duration = timedelta(minutes=3)
    """A stop lasts this long, on average."""

    reasons: tuple[str, ...] = ("material", "tooling", "quality", "breakdown")
    """Why benches stop, the first the most often (twice the second, …)."""
    unexplained: float = Field(default=0.25, ge=0, le=1)
    """The share of stops whose reason the operator does not say: given afterwards."""

    setup_for: Duration = timedelta(0)
    """At the start of each of its operator's shifts, the bench is set up for a new order."""
    fix_for: Duration = timedelta(seconds=20)
    """How long the team leader takes to set a bench right."""

    speed: PositiveFloat = 1.2
    """Walking, m/s."""

    id_prefix: str = "op-"
    badge_prefix: str = "B-2"


class Doing(StrEnum):
    OFF = "off"
    COMING = "coming"
    TO_BENCH = "to_bench"
    WORKING = "working"
    AWAY = "away"
    BACK = "back"
    LEAVING = "leaving"
    GOING = "going"
    EVACUATING = "evacuating"


@dataclass(slots=True)
class _Walker:
    id: str
    badge: str
    pose: Pose
    way: Way = field(default_factory=Way)
    doing: Doing = Doing.OFF
    until: float = 0.0
    """When what they do now ends (seconds of simulated time)."""

    shift_ends: float = 0.0
    next_break: float = 0.0
    next_need: float = 0.0
    first: float = 1.0
    """The share of a shift, and of the time to a break, their first shift lasts
    (`stagger`); 1 after it."""

    errand: str = ""
    """The amenity kind they went to."""

    shown: bool = False

    @property
    def walking(self) -> bool:
        return bool(self.way)


@dataclass(slots=True)
class _Bench:
    config: CrewBench
    operator: _Walker
    count: int = 0
    scrap: int = 0
    carry: float = 0.0
    slow: bool = False
    order: str = ""
    stopped_until: float | None = None
    reason: str | None = None
    """Of the stop it is in, as the operator says it."""

    setup_until: float | None = None
    shifts: int = 0
    last: dict[str, Any] = field(default_factory=dict)

    def phase(self, now: float) -> str:
        if self.operator.doing is not Doing.WORKING:
            return "paused"
        if self.setup_until is not None and now < self.setup_until:
            return "setup"
        if self.stopped_until is not None and now < self.stopped_until:
            return "stopped"
        return "running"


@dataclass(slots=True)
class Report:
    """What an entity reports this step: its id, kind and fields (as a patch has them)."""

    entity_id: str
    kind: str
    fields: dict[str, Any]


class CrewSimulation:
    def __init__(
        self,
        config: Crew,
        floor: str,
        rng: random.Random,
        *,
        navigation: Callable[[], Navigation | None],
        clock: Callable[[], datetime],
        floors: Iterable[str] = (),
        lifts: Callable[[], Lifts | None] = lambda: None,
    ) -> None:
        """`floor` is the crew's, its benches', time clock's and entrance's; `floors` are
        others it may go to (ADR-0065): to the nearest amenity of a kind, to evacuate."""
        self.config = config
        self.floor = floor
        self.floors = (floor, *(f for f in floors if f != floor))
        self._rng = rng
        self._navigation = navigation
        self._lifts = lifts
        """The simulator's elevators' cars, taken as they go (iteration 21)."""
        self._clock = clock
        x, y = config.entrance
        self.benches = [
            _Bench(
                bench,
                _Walker(
                    f"{config.id_prefix}{n:02d}", f"{config.badge_prefix}{n:03d}", Pose(floor, x, y)
                ),
                order=f"ORD-{4100 + n}",
            )
            for n, bench in enumerate(config.benches, start=1)
        ]
        for number, bench in enumerate(self.benches):
            # They come in one after the other, a few seconds apart.
            bench.operator.until = 2.0 + 4.0 * number
            if config.stagger:
                bench.operator.first = (number + 1) / len(self.benches)
        self.leader: _Walker | None = None
        if config.leader is not None:
            lx, ly = config.leader
            self.leader = _Walker(
                f"{config.id_prefix}lead", f"{config.badge_prefix}999", Pose(floor, lx, ly)
            )
            self.leader.doing = Doing.WORKING
            self.leader.shown = True
        self._next_slow = self._later(config.slow_every)
        self._next_stop = (
            self._later(config.stop_every) if config.stop_every is not None else math.inf
        )
        self._next_order = 4101 + len(self.benches)
        self._now = 0.0
        self._calls: list[str] = []
        """Benches the team leader is called to, first first."""

        self._fixing: _Bench | None = None
        self._readings: list[tuple[str, str]] = []
        """Badges read at the clock this step: (badge, direction)."""

        self.gone: list[str] = []
        """People who left the site this step."""

        self.evacuating = False

    # --- what the world tells --------------------------------------------------------

    def evacuate(self, on: bool) -> None:
        """Everyone out, to the nearest muster point; then back to work (ADR-0028)."""
        self.evacuating = on
        walkers = [b.operator for b in self.benches]
        if self.leader is not None:
            walkers.append(self.leader)
        for walker in walkers:
            if walker.doing is Doing.OFF:
                continue
            if on:
                walker.doing = Doing.EVACUATING
                way = self._nearest(walker, MUSTER)
                if way is not None:
                    walker.way = way
                else:  # out by the entrance, if they can get there on foot
                    self._go(walker, self.config.entrance, ON_FOOT)
            elif walker is self.leader:
                walker.doing = Doing.BACK
                self._go(walker, self.config.leader or self.config.entrance)
            else:
                bench = next(b for b in self.benches if b.operator is walker)
                walker.doing = Doing.BACK
                self._go(walker, bench.config.at)

    def alarm(self, subject: str) -> None:
        """An alarm about `subject`: a bench? the team leader goes."""
        if self.leader is None or subject in self._calls:
            return
        if any(b.config.id == subject for b in self.benches):
            self._calls.append(subject)

    # --- a step ----------------------------------------------------------------------

    def step(self, now: float, seconds: float) -> list[Report]:
        """Advance `seconds` to `now` (simulated seconds since the start); what changed."""
        self._readings = []
        self.gone = []
        self._now = now
        if now >= self._next_slow:
            self._next_slow = now + self._later(self.config.slow_every)
            working = [b for b in self.benches if not b.slow]
            if working:
                self._rng.choice(working).slow = True
        if now >= self._next_stop and self.config.stop_every is not None:
            self._next_stop = now + self._later(self.config.stop_every)
            running = [b for b in self.benches if b.phase(now) == "running"]
            if running:
                self._stop(self._rng.choice(running), now)
        for bench in self.benches:
            self._operator(bench, now, seconds)
            self._work(bench, now, seconds)
        if self.leader is not None:
            self._lead(self.leader, now, seconds)
        return self._reports()

    def _later(self, mean: timedelta) -> float:
        return self._rng.expovariate(1 / max(mean.total_seconds(), 1.0))

    def _operator(self, bench: _Bench, now: float, seconds: float) -> None:
        walker = bench.operator
        if walker.walking:
            self._walk(walker, seconds)
            if walker.walking:
                return
            self._arrived(bench, walker, now)
            return
        config = self.config
        if walker.doing is Doing.OFF and now >= walker.until and not self.evacuating:
            walker.doing, walker.shown = Doing.COMING, True
            self._go(walker, config.clock.at)
        elif walker.doing is Doing.WORKING:
            if now >= walker.shift_ends:
                walker.doing = Doing.LEAVING
                self._go(walker, config.clock.at)
            elif now >= walker.next_break:
                walker.next_break = now + config.break_every.total_seconds()
                self._errand(walker, (BREAK, COFFEE), config.break_for, now)
            elif now >= walker.next_need:
                walker.next_need = now + self._later(config.needs_every)
                kind = TOILET if self._rng.random() < 0.6 else COFFEE
                self._errand(walker, (kind,), config.needs_for, now)
        elif walker.doing is Doing.AWAY and now >= walker.until:
            walker.doing = Doing.BACK
            self._go(walker, bench.config.at)

    def _arrived(self, bench: _Bench, walker: _Walker, now: float) -> None:
        config = self.config
        if walker.doing is Doing.COMING:
            self._readings.append((walker.badge, "in"))
            walker.doing = Doing.TO_BENCH
            self._go(walker, bench.config.at)
        elif walker.doing in (Doing.TO_BENCH, Doing.BACK):
            if walker.doing is Doing.TO_BENCH:
                share, walker.first = walker.first, 1.0
                walker.shift_ends = now + config.shift.total_seconds() * share
                walker.next_break = now + config.break_every.total_seconds() * share
                walker.next_need = now + self._later(config.needs_every)
                self._set_up(bench, now)
            walker.doing = Doing.WORKING
        elif walker.doing in (Doing.AWAY, Doing.EVACUATING):
            pass  # there: they stay `until`, or until the evacuation ends
        elif walker.doing is Doing.LEAVING:
            self._readings.append((walker.badge, "out"))
            walker.doing = Doing.GOING
            self._out(walker)
        elif walker.doing is Doing.GOING:
            walker.doing = Doing.OFF  # seen at the exit once more, then gone
            walker.until = now + config.off.total_seconds()
            self.gone.append(walker.id)

    def _errand(self, walker: _Walker, kinds: Iterable[str], stay: timedelta, now: float) -> None:
        """Off to the nearest amenity of the first of `kinds` there is."""
        for kind in kinds:
            way = self._nearest(walker, kind)
            if way is not None:
                walker.doing, walker.errand = Doing.AWAY, kind
                walker.way = way
                walker.until = now + self._walk_time(walker) + stay.total_seconds()
                return

    def _nearest(self, walker: _Walker, kind: str) -> Way | None:
        """The way to the amenity of a kind the walker gets to the quickest, on any of the
        crew's floors; a muster point on foot (ADR-0065)."""
        navigation = self._navigation()
        if navigation is None:
            return None
        found = navigation.nearest(
            self._here(walker), kind, ON_FOOT if kind == MUSTER else (), self.floors
        )
        return walks.of(found[1]) if found is not None else None

    def _out(self, walker: _Walker) -> None:
        """To the nearest exit, else the entrance."""
        way = self._nearest(walker, EXIT)
        if way is not None:
            walker.way = way
        else:
            self._go(walker, self.config.entrance)

    def _lead(self, leader: _Walker, now: float, seconds: float) -> None:
        if leader.doing is Doing.EVACUATING:
            self._walk(leader, seconds)
            return
        if leader.walking:
            self._walk(leader, seconds)
            if leader.walking:
                return
            if leader.doing is Doing.TO_BENCH:
                leader.doing, leader.until = Doing.AWAY, now + self.config.fix_for.total_seconds()
            elif leader.doing is Doing.BACK:
                leader.doing = Doing.WORKING
            return
        if leader.doing is Doing.AWAY and now >= leader.until:
            if self._fixing is not None:
                self._fixing.slow = False  # set right: it goes at full speed again
                if self._fixing.stopped_until is not None:
                    self._fixing.stopped_until = min(self._fixing.stopped_until, now)
                self._fixing = None
            leader.doing = Doing.BACK
            self._go(leader, self.config.leader or self.config.entrance)
        elif leader.doing is Doing.WORKING and self._calls:
            called = self._calls.pop(0)
            bench = next(b for b in self.benches if b.config.id == called)
            self._fixing = bench
            leader.doing = Doing.TO_BENCH
            bx, by = bench.config.at
            self._go(leader, (bx + 1.0, by))

    # --- walking ---------------------------------------------------------------------

    def _here(self, walker: _Walker) -> FloorPoint:
        pose = walker.pose
        return FloorPoint(floor=pose.floor, x=pose.x, y=pose.y)

    def _go(self, walker: _Walker, target: Vec2, avoid: Collection[Avoid] = ()) -> None:
        """To a point of the crew's floor: from another floor by a journey (none: they
        stay)."""
        navigation = self._navigation()
        pose = walker.pose
        if pose.floor == self.floor:
            here = (pose.x, pose.y)
            route = navigation.path(self.floor, here, target) if navigation is not None else None
            walker.way = walks.on_floor(self.floor, list(route[1:]) if route else [target])
            return
        goal = FloorPoint(floor=self.floor, x=target[0], y=target[1])
        found = navigation.journey(self._here(walker), goal, avoid) if navigation else None
        walker.way = walks.of(found) if found is not None else Way()

    def _walk(self, walker: _Walker, seconds: float) -> None:
        walks.walk(walker.pose, walker.way, seconds, self.config.speed, self._lifts(), walker.id)

    def _walk_time(self, walker: _Walker) -> float:
        return walks.duration(walker.pose, walker.way, self.config.speed)

    # --- the benches -----------------------------------------------------------------

    def _stop(self, bench: _Bench, now: float) -> None:
        """A stop nobody planned: its reason said at the terminal, or not."""
        config = self.config
        bench.stopped_until = now + self._later(config.stop_for)
        unsaid = self._rng.random() < config.unexplained or not config.reasons
        bench.reason = None if unsaid else likelier_first(self._rng, config.reasons)

    def _set_up(self, bench: _Bench, now: float) -> None:
        """An operator's shift starts: the bench set up, for a new order after the first."""
        bench.shifts += 1
        if bench.shifts > 1:
            bench.order = f"ORD-{self._next_order}"
            self._next_order += 1
        if self.config.setup_for > timedelta(0):
            bench.setup_until = now + self.config.setup_for.total_seconds()

    def _work(self, bench: _Bench, now: float, seconds: float) -> None:
        if bench.phase(now) != "running":
            return
        config = self.config
        rate = bench.config.rate * config.pace * (config.slow_factor if bench.slow else 1.0)
        bench.carry += rate / 3600 * seconds
        made = int(bench.carry)
        bench.carry -= made
        bench.count += made
        if config.scrap:
            bench.scrap += sum(1 for _ in range(made) if self._rng.random() < config.scrap)

    # --- what they report ------------------------------------------------------------

    def _reports(self) -> list[Report]:
        reports: list[Report] = []
        walkers = [b.operator for b in self.benches]
        if self.leader is not None:
            walkers.append(self.leader)
        for walker in walkers:
            if not walker.shown:
                continue
            pose = walker.pose
            status = (
                "walking"
                if walker.walking
                else "working"
                if walker.doing is Doing.WORKING
                else "idle"
            )
            reports.append(
                Report(
                    walker.id,
                    "person",
                    {
                        "status": status,
                        "position": (pose.x, pose.y, pose.theta, pose.z, pose.floor),
                        "attributes": {
                            "badge": walker.badge,
                            "role": "team_leader" if walker is self.leader else "operator",
                        },
                    },
                )
            )
            if walker.doing is Doing.OFF:
                walker.shown = False
        for bench in self.benches:
            reports += self._bench_reports(bench)
        now = self._clock().isoformat()
        for badge, direction in self._readings:
            reports.append(
                Report(
                    self.config.clock.reader,
                    "badge_reader",
                    {
                        "status": "ok",
                        "attributes": {
                            "badge": badge,
                            "direction": direction,
                            "result": "ok",
                            "reason": None,
                            "at": now,
                        },
                    },
                )
            )
        return reports

    def _bench_reports(self, bench: _Bench) -> list[Report]:
        config = bench.config
        present = bench.operator.doing is Doing.WORKING
        phase = bench.phase(self._now)
        state = {
            "count": bench.count,
            "scrap": bench.scrap,
            "phase": phase,
            "reason": bench.reason if phase == "stopped" else None,
            "order": bench.order,
            "badge": bench.operator.badge if present else None,
        }
        if state == bench.last:
            return []
        bench.last = state
        terminal = {
            "phase": phase,
            "order": bench.order,
            "reason": state["reason"],
            "cycle_time": round(3600 / config.rate, 3),
        }
        reports = [
            Report(
                config.counter,
                "counter",
                {"status": "ok", "attributes": {"count": bench.count, "scrap": bench.scrap}},
            ),
            Report(config.terminal, "terminal", {"status": "ok", "attributes": terminal}),
        ]
        if config.badge is not None:
            reports.append(
                Report(
                    config.badge,
                    "badge_reader",
                    {"status": "ok", "attributes": {"badge": state["badge"]}},
                )
            )
        return reports

    def doing(self, walker_id: str) -> str | None:
        """What a walker does now (for tests and logs)."""
        for walker in (*(b.operator for b in self.benches), self.leader):
            if walker is not None and walker.id == walker_id:
                return walker.doing.value
        return None

    def phase(self, bench_id: str) -> str | None:
        """What a bench does now, for the meters it draws through: `running` while its
        operator works there and it runs, `paused` while they are on shift but away from
        it, or it is stopped or set up, `None` off shift (or for a bench of another
        crew)."""
        bench = next((b for b in self.benches if b.config.id == bench_id), None)
        if bench is None:
            return None
        doing = bench.operator.doing
        if doing is Doing.WORKING:
            return "running" if bench.phase(self._now) == "running" else "paused"
        if doing in (Doing.TO_BENCH, Doing.AWAY, Doing.BACK, Doing.EVACUATING):
            return "paused"
        return None

    def bench(self, bench_id: str) -> _Bench:
        return next(b for b in self.benches if b.config.id == bench_id)

"""Iteration 9's performance criterion: 200 workbenches with their metrics, 50 alarm
rules and 30 sirens, worked out in the alarm tick with a p95 under 100 ms.

Ticks are timed in the process's CPU time: what the code costs, whatever else the
machine runs meanwhile (a CI runner's neighbours), the database's side aside. The
time on the clock, the database's included, is only kept from going far off."""

import random
import statistics
import time
from typing import Any

import pytest
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.config import AlarmsFile
from floormesh.alarms.engine import AlarmEngine, entity_alarms
from floormesh.alarms.models import AlarmRuleSpec
from floormesh.alarms.sirens import SirenController
from floormesh.alarms.store import AlarmStore
from floormesh.connectors.base import CommandOutcome
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityAlarm, EntityPatch
from floormesh.core.events import AlarmRaised, EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.metrics import MetricsEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.alarms.test_engine import MONDAY_9, square
from tests.live.conftest import EXAMPLES
from tests.support import FakeClock, pos

pytestmark = pytest.mark.performance

DEPARTMENTS = 10
BENCHES = 20  # a department's
SIRENS = 3  # a department's


def zones() -> list[Zone]:
    out = []
    for d in range(DEPARTMENTS):
        x0 = 40.0 * d
        out.append(square(f"dep-{d}", x0, x0 + 40, level="department"))
        out.append(square(f"wc-{d}-a", x0, x0 + 20, level="work_centre", parent=f"dep-{d}"))
        out.append(square(f"wc-{d}-b", x0 + 20, x0 + 40, level="work_centre", parent=f"dep-{d}"))
    return out


def rules() -> list[AlarmRuleSpec]:
    specs: list[dict[str, Any]] = []
    for n in range(20):  # slower than the shift, each its own threshold and delay
        specs.append(
            {"id": f"slow-{n}", "title": "Slow", "priority": "high", "kinds": ["workbench"],
             "when": "attributes.phase == 'running' and metrics.vs_shift != null"
                     f" and metrics.vs_shift < 0.{50 + n}",
             "delay": f"{30 + n}s", "in_shift": True, "message": "{id} at {metrics.vs_shift}"}
        )  # fmt: skip
    for n in range(10):  # a department's benches stopped: urgent ones sound its sirens
        specs.append(
            {"id": f"stopped-{n}", "title": "Stopped",
             "priority": "urgent" if n < 3 else "medium", "kinds": ["workbench"],
             "places": [f"dep-{n}"], "when": "attributes.phase == 'stopped'",
             "clear_delay": "2s"}
        )  # fmt: skip
    for n in range(10):  # places: who is there, how they run
        specs.append(
            {"id": f"place-{n}", "title": "Place", "scope": "place",
             "levels": ["work_centre" if n % 2 else "department"],
             "when": f"people > {n} or metrics.running < 0.{n + 1}"}
        )  # fmt: skip
    for n in range(10):  # events
        specs.append(
            {"id": f"event-{n}", "title": "Event", "scope": "event", "on": "door.forced",
             "clear_after": "1m"}
        )  # fmt: skip
    return [AlarmRuleSpec.model_validate(s) for s in specs]


class Hall:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.clock = FakeClock(MONDAY_9)
        self.bus = EventBus()
        self.store = EntityStore()
        places = zones()
        self.zones = ZoneEngine(places)
        self.tree = PlaceTree(places)
        self.ingestor = Ingestor(store=self.store, bus=self.bus, zones=self.zones, clock=self.clock)
        registry = WidgetRegistry.load([EXAMPLES])
        calendar = ShiftCalendar(
            ShiftsFile.model_validate(
                {"timezone": "Europe/Rome",
                 "calendars": [{"id": "all", "places": [f"dep-{d}" for d in range(DEPARTMENTS)],
                                "shifts": [{"id": "day", "start": "06:00", "end": "22:00"}]}]}
            )
        )  # fmt: skip

        def schedule_of(entity_id: str) -> Any:
            return calendar.schedule(sorted(self.tree.holding(self.zones.membership(entity_id))))

        self.metrics = MetricsEngine(
            registry, self.store, self.ingestor.set_metrics, schedule_of=schedule_of
        )
        self.alarms = AlarmStore(sessions)
        self.engine = AlarmEngine(
            self.alarms,
            self.bus,
            self.store,
            WidgetEngine(registry, self.store, self.bus),
            membership=self.zones.membership,
            places=lambda: self.tree,
            schedule_of=schedule_of,
            place_schedule=lambda place: calendar.schedule([place, *self.tree.ancestors(place)]),
            present=lambda: {},
        )
        policy = AlarmsFile.model_validate({"sirens": {"tones": {"urgent": "continuous"}}})
        self.sirens = SirenController(
            self.engine,
            self.bus,
            self.store,
            membership=self.zones.membership,
            places=lambda: self.tree,
            placed=lambda entity: None,
            config=lambda: policy,
            command=self.command,
            clock=self.clock,
        )
        self.changes = self.bus.subscribe(EntityUpdated, name="metrics")
        self.raised = self.bus.subscribe(AlarmRaised, name="raised")
        self.marks: dict[str, EntityAlarm] = {}
        self.pieces: dict[str, int] = {}
        self.stopped: dict[str, int] = {}
        self.sounded: set[str] = set()
        self.random = random.Random(9)  # noqa: S311

    def report(self, entity_id: str, kind: str, x: float, **attributes: JsonValue) -> None:
        self.ingestor.ingest(
            EntityPatch.model_validate(
                {"id": entity_id, "source": "sim", "kind": kind, "position": pos(x, 5),
                 "attributes": attributes}
            )
        )  # fmt: skip

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
    ) -> tuple[CommandOutcome, str | None]:
        sound = str(args["tone"]) if name == "activate" else "off"
        if name == "activate":
            self.sounded.add(entity.id)
        self.report(entity.id, "siren", entity.position.x if entity.position else 0, sound=sound)
        return "done", None

    def work(self) -> None:
        """A second of the hall: every bench tells its count (a piece made, or not), and
        stops now and then (one of them every few seconds, for a few seconds)."""
        for d in range(DEPARTMENTS):
            for b in range(BENCHES):
                bench = f"wb-{d}-{b}"
                self.pieces[bench] = self.pieces.get(bench, 0) + (self.random.random() < 0.8)
                if self.random.random() < 0.0015:
                    self.stopped[bench] = 5
                self.stopped[bench] = max(0, self.stopped.get(bench, 0) - 1)
                phase = "stopped" if self.stopped[bench] else "running"
                self.report(bench, "workbench", 40 * d + 1 + 2 * b,
                            phase=phase, pieces=self.pieces[bench])  # fmt: skip

    def metrics_tick(self) -> None:
        """The runtime's metrics loop, every 2 s: what changed read, metrics worked out."""
        for event in self.changes.drain():
            if isinstance(event, EntityUpdated) and event.changed not in (("metrics",), ("alarm",)):
                self.metrics.observe(event.entity, event.ts)
        self.metrics.tick(self.clock())

    async def alarm_tick(self) -> None:
        """The runtime's alarm loop, every second: rules, sirens, alarms on entities."""
        now = self.clock()
        await self.engine.step(now)
        await self.sirens.step(now)
        await self.sirens.settle()
        marks = entity_alarms(self.engine.open, now)
        for entity_id in self.marks.keys() | marks.keys():
            if marks.get(entity_id) != self.marks.get(entity_id):
                self.ingestor.set_alarm(entity_id, marks.get(entity_id))
        self.marks = marks


def p95(timings: list[float]) -> float:
    return statistics.quantiles(timings, n=20)[18]


async def test_the_alarm_tick_keeps_up_with_a_busy_hall(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    hall = Hall(sessions)
    for d in range(DEPARTMENTS):
        for s in range(SIRENS):
            hall.report(f"sir-{d}-{s}", "siren", 40 * d + 5 + 15 * s, sound="off")
    for spec in rules():
        await hall.alarms.create_rule(spec, None)
    await hall.engine.load(hall.clock())
    assert len(hall.engine.rules) == 50

    alarms: list[float] = []
    metrics: list[float] = []
    clock: list[float] = []
    for second in range(240):
        hall.clock.advance(1)
        hall.work()
        warm = second >= 60  # metrics have seen a minute, alarms are open
        if second % 2 == 0:
            started = time.process_time()
            hall.metrics_tick()
            if warm:
                metrics.append(time.process_time() - started)
        started, began = time.process_time(), time.perf_counter()
        await hall.alarm_tick()
        if warm:
            alarms.append(time.process_time() - started)
            clock.append(time.perf_counter() - began)
    assert len(hall.store.snapshot()) == 230
    assert len(hall.raised.drain()) > 10  # benches stopped, alarms raised
    assert hall.sounded  # urgent alarms sounded their departments' sirens
    print(f"p95: alarm tick {p95(alarms) * 1000:.0f} ms, metrics {p95(metrics) * 1000:.0f} ms")
    assert p95(alarms) < 0.1, f"alarm tick: p95 {p95(alarms) * 1000:.0f} ms"
    assert p95(metrics) < 0.1, f"metrics: p95 {p95(metrics) * 1000:.0f} ms"
    assert p95(clock) < 0.2, f"alarm tick on the clock: p95 {p95(clock) * 1000:.0f} ms"

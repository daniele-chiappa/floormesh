"""Iteration 13's performance criteria (ADR-0048): 500 meters read every 10 seconds, their
metrics and hourly totals worked out within the metrics' budget (iteration 9's p95 of
100 ms, and a fifth more). A year of a place, day by day, read in under a second:
`tests/api/test_energy_year.py`.

Ticks are timed in the process's CPU time, as in `tests/alarms/test_performance.py`:
what the code costs, whatever else the machine runs meanwhile. The objects earlier tests
left are frozen out of the garbage collector first: a full collection over them (300 ms
after a few hundred tests) falling in a timed minute made it look slow.
"""

import gc
import random
import statistics
import time
from typing import Any

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.widgets.metrics import MetricsEngine
from floormesh.widgets.registry import WidgetRegistry
from floormesh.widgets.totals import InMemoryTotals, TotalsEngine
from tests.alarms.test_engine import MONDAY_9, square
from tests.live.conftest import EXAMPLES
from tests.support import FakeClock, pos

pytestmark = pytest.mark.performance

METERS = 500
DEPARTMENTS = 10
EVERY = 10  # seconds between a meter's readings
BUDGET = 0.1 * 1.2


def p95(timings: list[float]) -> float:
    return statistics.quantiles(timings, n=20)[18]


class Plant:
    """500 electricity meters in 10 departments, each read every 10 seconds."""

    def __init__(self) -> None:
        self.clock = FakeClock(MONDAY_9)
        self.bus = EventBus()
        self.store = EntityStore()
        places = [square(f"dep-{d}", 100.0 * d, 100.0 * d + 100, level="department")
                  for d in range(DEPARTMENTS)]  # fmt: skip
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
        self.sink = InMemoryTotals()
        self.totals = TotalsEngine(
            lambda entity: registry.match(entity).spec.totals,
            self.sink,
            seen=self.ingestor.last_seen.get,
            current=self.store.get,
            clock=self.clock,
        )
        self.for_metrics = self.bus.subscribe(EntityUpdated, name="metrics")
        self.for_totals = self.bus.subscribe(EntityUpdated, name="totals")
        self.energy = [10_000.0 * random.Random(m).random() for m in range(METERS)]  # noqa: S311
        self.random = random.Random(13)  # noqa: S311

    def read(self, second: int) -> None:
        """The meters whose turn it is report their counter and their power."""
        for m in range(second % EVERY, METERS, EVERY):
            power = 5 + 20 * self.random.random()
            self.energy[m] += power * EVERY / 3600
            department = m * DEPARTMENTS // METERS
            self.ingestor.ingest(
                EntityPatch(
                    id=f"M-{m}",
                    source="meters",
                    kind="meter",
                    position=pos(100 * department + 1 + (m % 50), 5),
                    attributes={
                        "carrier": "electricity",
                        "energy": round(self.energy[m], 3),
                        "power": round(power, 3),
                    },
                )
            )

    def metrics_tick(self) -> None:
        """The runtime's metrics loop, every 2 s."""
        for event in self.for_metrics.drain():
            if isinstance(event, EntityUpdated) and event.changed not in (("metrics",),):
                self.metrics.observe(event.entity, event.ts)
        self.metrics.tick(self.clock())

    def totals_read(self) -> None:
        """The runtime's totals loop, every second: what changed."""
        for event in self.for_totals.drain():
            if isinstance(event, EntityUpdated) and event.changed not in (("metrics",),):
                self.totals.observe(event.entity, event.ts)

    def totals_tick(self) -> None:
        """The runtime's totals loop, every 10 s: entities reported without a change."""
        self.totals.tick(self.clock())


async def test_500_meters_within_the_metrics_budget() -> None:
    gc.collect()
    gc.freeze()  # what earlier tests left, not collected again while this one is timed
    try:
        await _within_the_budget()
    finally:
        gc.unfreeze()


async def _within_the_budget() -> None:
    plant = Plant()
    metrics: list[float] = []
    totals: list[float] = []
    flushes: list[float] = []
    written = 0
    for second in range(20 * 60):
        plant.clock.advance(1)
        plant.read(second)
        warm = second >= 120  # every meter read a dozen times
        if second % 2 == 0:
            started = time.process_time()
            plant.metrics_tick()
            if warm:
                metrics.append(time.process_time() - started)
        started = time.process_time()
        plant.totals_read()
        if second % EVERY == 0:
            plant.totals_tick()
        if warm:
            totals.append(time.process_time() - started)
        if second % 60 == 59:
            started = time.process_time()
            written += await plant.totals.flush()
            flushes.append(time.process_time() - started)

    assert plant.totals.counters == METERS
    assert (plant.for_metrics.dropped, plant.for_totals.dropped) == (0, 0)
    assert written >= METERS * 20  # a row a meter and minute, at least
    meter = plant.store.get("M-0")
    assert meter is not None
    assert meter.metrics is not None
    assert meter.metrics["power"] is not None  # the 15 minutes' mean power
    print(
        f"p95: metrics {p95(metrics) * 1000:.1f} ms, totals {p95(totals) * 1000:.1f} ms,"
        f" a minute's rows written {max(flushes) * 1000:.1f} ms at most"
    )
    assert p95(metrics) < BUDGET, f"metrics: p95 {p95(metrics) * 1000:.0f} ms"
    assert p95(totals) < BUDGET, f"totals: p95 {p95(totals) * 1000:.0f} ms"
    assert max(flushes) < BUDGET, f"a minute's rows: {max(flushes) * 1000:.0f} ms"

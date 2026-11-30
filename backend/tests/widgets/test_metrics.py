"""Derived metrics (ADR-0026): rates, sums, means, counts and shares over a window."""

import random
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.ingest import Ingestor
from floormesh.core.shifts import ShiftCalendar
from floormesh.core.state import EntityStore
from floormesh.widgets.metrics import MetricsEngine
from floormesh.widgets.models import MetricSpec, WidgetSpec
from floormesh.widgets.package import build_package
from floormesh.widgets.registry import WidgetRegistry
from tests.live.test_links import ICON
from tests.support import FakeClock, at, pos

BENCH = build_package(
    {
        "id": "bench",
        "match": {"kind": "workbench"},
        "attributes_schema": {"pieces": "number", "phase": "string", "temperature": "number"},
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
        "metrics": [
            {"id": "rate", "kind": "rate", "of": "attributes.pieces", "window": "10m"},
            {"id": "made", "kind": "sum", "of": "attributes.pieces", "window": "10m"},
            {"id": "mean_temp", "kind": "mean", "of": "attributes.temperature", "window": "10m"},
            {
                "id": "stops",
                "kind": "count",
                "when": "attributes.phase == 'stopped'",
                "window": "10m",
            },
            {
                "id": "running",
                "kind": "time_in",
                "when": "attributes.phase == 'running'",
                "window": "10m",
            },
            {"id": "hour", "kind": "rate", "of": "attributes.pieces", "window": "1h"},
            {"id": "vs_hour", "kind": "ratio", "ratio": ["rate", "hour"]},
        ],
    },
    {"icon.svg": ICON},
    label="bench",
)


class Site:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.store = EntityStore()
        self.bus = EventBus()
        generic = WidgetRegistry.load().get("generic")
        assert generic is not None
        self.ingestor = Ingestor(store=self.store, bus=self.bus, clock=clock)
        self.engine = MetricsEngine(
            WidgetRegistry([generic, BENCH]), self.store, self.ingestor.set_metrics
        )

    def report(self, minute: float, kind: str = "workbench", **attributes: Any) -> None:
        self.clock.now = at(minute * 60)
        result = self.ingestor.ingest(
            EntityPatch.model_validate(
                {
                    "id": f"{kind}-1",
                    "source": "mes",
                    "kind": kind,
                    "position": pos(1, 1),
                    "attributes": attributes,
                }
            )
        )
        assert result.entity is not None
        self.engine.observe(result.entity, self.clock.now)

    def metrics(self, minute: float, id: str = "workbench-1") -> dict[str, float | None]:
        self.clock.now = at(minute * 60)
        self.engine.tick(self.clock.now)
        entity = self.store.get(id)
        assert entity is not None
        return entity.metrics


def test_metrics_over_a_window(clock: FakeClock) -> None:
    site = Site(clock)
    site.report(0, pieces=100, phase="running", temperature=20)
    assert site.metrics(0.5)["rate"] is None  # half a minute: too early to tell
    site.report(2, pieces=110, temperature=30)
    site.report(4, pieces=120, phase="stopped")
    site.report(5, pieces=120, phase="running")
    site.report(6, pieces=130)
    got = site.metrics(10)
    assert got["made"] == 30  # grew by 30 in the 10 minutes seen
    assert got["rate"] == 180  # 30 pieces in 10 minutes: 180 an hour
    assert got["mean_temp"] == 28  # 20 for 2 minutes, then 30 for 8
    assert got["stops"] == 1
    assert got["running"] == 0.9  # stopped from minute 4 to 5
    assert got["hour"] == 180  # an hour's window that has seen 10 minutes
    assert got["vs_hour"] == 1


def test_windows_slide_and_counters_reset(clock: FakeClock) -> None:
    site = Site(clock)
    site.report(0, pieces=0, phase="running")
    site.report(10, pieces=60)
    site.report(12, pieces=5)  # the counter was reset, then made 5
    got = site.metrics(20)
    assert got["made"] == 5 + (60 * 0)  # the window is [10, 20]: 5 made after the reset
    assert got["hour"] == 65 / 20 * 60  # the hour has seen 20 minutes: 65 pieces
    assert got["vs_hour"] == pytest.approx(30 / 195, rel=1e-3)


def test_metrics_are_set_on_the_entity_for_everyone_to_see(clock: FakeClock) -> None:
    site = Site(clock)
    seen = site.bus.subscribe(name="test")
    site.report(0, pieces=0)
    site.report(3, pieces=9)
    seen.drain()
    assert site.engine.tick(at(300)) == 1
    [event] = seen.drain()
    assert event.changed == ("metrics",)  # type: ignore[attr-defined]
    assert site.engine.tick(at(300)) == 0  # nothing new: nothing sent


def test_people_have_no_metrics(clock: FakeClock) -> None:
    person_widget = build_package(
        {
            "id": "worker",
            "match": {"kind": "person"},
            "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
            "attributes_schema": {"pieces": "number"},
            "metrics": [{"id": "rate", "kind": "rate", "of": "attributes.pieces"}],
        },
        {"icon.svg": ICON},
        label="worker",
    )
    site = Site(clock)
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    site.engine.set_registry(WidgetRegistry([generic, person_widget, BENCH]))
    site.report(0, kind="person", pieces=0)
    site.report(5, kind="person", pieces=50)
    assert site.metrics(10, "person-1") == {}


@pytest.mark.parametrize(
    ("metric", "why"),
    [
        ({"id": "a", "kind": "rate"}, "needs `of`"),
        ({"id": "a", "kind": "time_in", "of": "attributes.x"}, "needs `when`"),
        ({"id": "a", "kind": "rate", "of": "attributes.x", "when": "true"}, "takes no `when`"),
        ({"id": "a", "kind": "ratio", "ratio": ["b", "c"], "of": "attributes.x"}, "takes no `of`"),
        ({"id": "a", "kind": "mean", "of": "attributes.x", "window": "0s"}, "positive"),
    ],
)
def test_a_metric_says_what_it_reads(metric: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        MetricSpec.model_validate(metric)


def test_ratios_divide_metrics_declared_before_them() -> None:
    with pytest.raises(ValidationError, match="not declared before it: later"):
        WidgetSpec.model_validate(
            {
                "id": "w",
                "base": {"view2d": {"icon": "i.svg", "size": [1, 1]}},
                "metrics": [
                    {"id": "r", "kind": "ratio", "ratio": ["later", "later"]},
                    {"id": "later", "kind": "sum", "of": "attributes.x"},
                ],
            }
        )


def test_the_history_brings_metrics_back(clock: FakeClock) -> None:
    site = Site(clock)
    past = [
        (
            Entity.model_validate(
                {
                    "id": "workbench-1",
                    "kind": "workbench",
                    "source": "mes",
                    "attributes": {"pieces": n},
                }
            ),
            at(minute * 60),
        )
        for minute, n in ((0, 0), (5, 30))
    ]
    site.engine.warm(past)
    assert site.engine.tick(at(600)) == 0  # not reported yet: kept for when it is
    site.report(10, pieces=30)
    assert site.metrics(10)["made"] == 30
    assert timedelta(hours=1) == site.engine.longest_window


def test_productive_metrics_leave_planned_stops_out(clock: FakeClock) -> None:
    from floormesh.core.shifts import ShiftCalendar, ShiftsFile

    calendar = ShiftCalendar(
        ShiftsFile.model_validate(
            {
                "calendars": [
                    {
                        "id": "day",
                        # The test clock starts at noon.
                        "shifts": [{"id": "day", "start": "12:00", "end": "20:00"}],
                        "stops": [{"id": "coffee", "start": "12:04", "end": "12:08"}],
                    }
                ]
            }
        )
    )
    productive = build_package(
        {
            "id": "bench",
            "match": {"kind": "workbench"},
            "attributes_schema": {"pieces": "number"},
            "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
            "metrics": [
                {"id": "all", "kind": "rate", "of": "attributes.pieces", "window": "10m"},
                {
                    "id": "work",
                    "kind": "rate",
                    "of": "attributes.pieces",
                    "window": "10m",
                    "productive": True,
                },
                {"id": "shift", "kind": "sum", "of": "attributes.pieces", "window": "shift"},
            ],
        },
        {"icon.svg": ICON},
        label="bench",
    )
    site = Site(clock)
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    site.engine = MetricsEngine(
        WidgetRegistry([generic, productive]),
        site.store,
        site.ingestor.set_metrics,
        schedule_of=lambda _: calendar.schedule(()),
    )
    site.report(0, pieces=0)
    site.report(4, pieces=24)  # 6 a minute until the coffee break
    site.report(8, pieces=24)  # nothing made during it
    site.report(10, pieces=36)
    got = site.metrics(10)
    assert got["all"] == 216  # 36 in 10 minutes
    assert got["work"] == 360  # 36 in the 6 minutes of work: the break does not lower it
    assert got["shift"] == 36  # since the shift began, at noon


def test_a_window_covers_the_time_since_its_first_value_not_since_the_entity_came(
    clock: FakeClock,
) -> None:
    """A bench made before a break, its counter reporting only after it, had a
    shift's rate over the minutes before the break too, counter or not."""
    from floormesh.core.shifts import ShiftCalendar, ShiftsFile

    calendar = ShiftCalendar(
        ShiftsFile.model_validate(
            {
                "calendars": [
                    {
                        "id": "day",
                        "shifts": [{"id": "day", "start": "12:00", "end": "20:00"}],
                        "stops": [{"id": "coffee", "start": "12:10", "end": "12:25"}],
                    }
                ]
            }
        )
    )
    bench = build_package(
        {
            "id": "bench",
            "match": {"kind": "workbench"},
            "attributes_schema": {"pieces": "number"},
            "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
            "metrics": [
                {
                    "id": "rate",
                    "kind": "rate",
                    "of": "attributes.pieces",
                    "window": "15m",
                    "productive": True,
                },
                {
                    "id": "shift_rate",
                    "kind": "rate",
                    "of": "attributes.pieces",
                    "window": "shift",
                    "productive": True,
                },
                {"id": "vs_shift", "kind": "ratio", "ratio": ["rate", "shift_rate"]},
            ],
        },
        {"icon.svg": ICON},
        label="bench",
    )
    site = Site(clock)
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    site.engine = MetricsEngine(
        WidgetRegistry([generic, bench]),
        site.store,
        site.ingestor.set_metrics,
        schedule_of=lambda _: calendar.schedule(()),
    )
    site.report(6)  # on the map at 12:06, no counter yet
    site.report(26, pieces=0)  # its counter, after the break
    for minute in range(27, 30):
        site.report(minute, pieces=(minute - 26) * 5)  # 5 pieces a minute
    got = site.metrics(29)
    assert got["rate"] == 300  # 15 pieces in the 3 minutes since the counter came
    assert got["shift_rate"] == 300  # the same 3 minutes: not 7, with those before the break
    assert got["vs_shift"] == 1


# --- running totals, against the reference ------------------------------------------


def _metric(kind: str, window: str, productive: bool) -> MetricSpec:
    reads = {"when": "attributes.on"} if kind in ("count", "time_in") else {"of": "attributes.v"}
    return MetricSpec.model_validate(
        {"id": "m", "kind": kind, "window": window, "productive": productive, **reads}
    )


def _reading(kind: str, rng: random.Random, counter: float) -> tuple[float | bool | None, float]:
    """A reading of a metric of `kind`, and the counter after it."""
    if kind in ("count", "time_in"):
        return rng.random() < 0.5, counter
    if rng.random() < 0.05:
        return None, counter  # nothing to read, for once
    if kind == "mean":
        return round(rng.uniform(10, 40), 1), counter
    counter = rng.uniform(0, 5) if rng.random() < 0.03 else counter + rng.randint(0, 3)
    return float(counter), counter  # a counter, reset now and then


@pytest.mark.parametrize("kind", ["rate", "sum", "count", "time_in", "mean"])
@pytest.mark.parametrize(("window", "productive"), [("15m", False), ("1h", True), ("shift", True)])
def test_running_totals_give_what_going_over_the_readings_gives(
    kind: str, window: str, productive: bool
) -> None:
    """Readings every few seconds across the morning's break, the calendar changed on
    the way (its totals worked out again), metrics worked out now and then."""
    from floormesh.widgets.metrics import _Series, compute
    from tests.core.test_shifts import CALENDAR, SHIFTS, local
    from tests.widgets.metrics_reference import reference

    rng = random.Random(f"{kind}-{window}-{productive}")  # noqa: S311
    metric = _metric(kind, window, productive)
    schedule = CALENDAR.schedule(["assembly"])
    series = _Series()
    at, counter, checked = local(0, 9, 30), 0.0, 0
    while at < local(0, 11):
        at += timedelta(seconds=rng.uniform(0.5, 40))
        value, counter = _reading(kind, rng, counter)
        series.add(at, value, metric.kind)
        if rng.random() < 0.2:
            if at > local(0, 10, 30) and schedule is CALENDAR.schedule(["assembly"]):
                schedule = ShiftCalendar(SHIFTS).schedule(["assembly"])  # the file reloaded
            now = at + timedelta(seconds=rng.uniform(-5, 60))
            window_of = SimpleNamespace(first=series.first, points=series.points[series.head :])
            expected = reference(metric, window_of, now, {}, schedule)
            got = compute(metric, series, now, {}, schedule)
            assert (got is None) == (expected is None), (now, got, expected)
            if got is not None:
                assert got == pytest.approx(expected, rel=1e-9, abs=1e-9), now
                checked += 1
            series.trim(now - metric.span)
    assert checked > 20


def test_readings_left_behind_are_let_go() -> None:
    from floormesh.widgets.metrics import COMPACT, _Series, compute

    metric = _metric("rate", "2m", False)
    series = _Series()
    for n in range(6 * COMPACT):
        now = at(n * 2.0)
        series.add(now, float(n), metric.kind)
        assert compute(metric, series, now, {}) == (None if n < 30 else 1800)  # a piece in 2 s
        series.trim(now - metric.span)
    assert len(series.points) < 3 * COMPACT


def test_a_counter_going_back_a_little_did_not_grow(clock: FakeClock) -> None:
    site = Site(clock)
    site.report(0, pieces=1000, phase="running")
    site.report(1, pieces=1010)
    site.report(2, pieces=1002)  # a device restarted, a little behind
    site.report(3, pieces=1012)
    assert site.metrics(10)["made"] == 20  # 10, nothing for the slip, then 10 again
    site.report(4, pieces=5)  # replaced: from zero
    assert site.metrics(10)["made"] == 25


def test_an_entity_that_produces_gets_its_live_oee_as_metrics(clock: FakeClock) -> None:
    """Its widget's `oee`, without metrics of its own: what the OEE engine works out for
    it is set with the metrics (ADR-0055)."""
    press = build_package(
        {
            "id": "press",
            "match": {"kind": "press"},
            "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
            "totals": [{"id": "pieces", "of": "attributes.pieces"}],
            "oee": {"running": "status == 'run'", "pieces": "pieces", "cycle": "10s"},
        },
        {"icon.svg": ICON},
        label="press",
    )
    site = Site(clock)
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    site.engine = MetricsEngine(
        WidgetRegistry([generic, press, BENCH]),
        site.store,
        site.ingestor.set_metrics,
        extra=lambda entity_id, _: (
            {"oee": 0.61, "oee_hour": None} if entity_id == "press-1" else {}
        ),
    )
    site.report(0, kind="press", pieces=1)
    assert site.metrics(1, "press-1") == {"oee": 0.61, "oee_hour": None}
    site.report(0, pieces=1)
    assert "oee" not in site.metrics(1)  # the bench's widget has no `oee`
    with pytest.raises(ValidationError, match="the OEE's"):
        WidgetSpec.model_validate(
            {
                "id": "w",
                "base": {"view2d": {"icon": "i.svg", "size": [1, 1]}},
                "totals": [{"id": "pieces", "of": "attributes.pieces"}],
                "metrics": [{"id": "oee", "kind": "rate", "of": "attributes.pieces"}],
                "oee": {"running": "status == 'run'", "pieces": "pieces", "cycle": "10s"},
            }
        )

"""A demo's past of OEE (ADR-0055): the time in each state, by the hour, and each stop."""

from collections import defaultdict
from datetime import datetime, timedelta

import pytest

from floormesh.connectors.crew import Crew
from floormesh.emulators.opcua import OpcUaEmulator
from floormesh.energy.backfill import backfill_rows
from floormesh.oee.backfill import EmulatedMachine, emulated
from floormesh.oee.figures import Figures
from floormesh.oee.names import PLANNED, SETUP
from floormesh.oee.stops import Stop
from floormesh.widgets.totals import TotalRow
from tests.connectors.test_crew import CREW
from tests.energy.test_backfill import DEMO, SCHEDULE, UNTIL

BENCHES = Crew.model_validate(
    {
        **CREW,
        "benches": [{"id": "wb-1", "at": [1, 1], "counter": "C1", "terminal": "T1", "rate": 60}],
        "stop_every": "5m",
        "scrap": 0.02,
        "unexplained": 0.25,
        "reasons": ["material", "tooling"],
    }
)
PRESS = EmulatedMachine("PR-1", cycle=18, ideal=16, scrap=0.015, setup=600, stops=1.5,
                        stop_for=240)  # fmt: skip
CUT = UNTIL - timedelta(days=1)
"""The press's first real hour: its past ends there."""


def past() -> tuple[list[TotalRow], list[Stop]]:
    rows: list[TotalRow] = []
    stops: list[Stop] = []
    for batch in backfill_rows(
        [(BENCHES, None)],
        (),
        SCHEDULE,
        since=UNTIL - timedelta(days=7),
        until=UNTIL,
        firsts={("PR-1", PLANNED): CUT},
        machines=[PRESS],
        stops=stops,
    ):
        rows += batch
    return rows, stops


def figures(rows: list[TotalRow]) -> dict[tuple[str, datetime], Figures]:
    found: dict[tuple[str, datetime], Figures] = defaultdict(Figures)
    for row in rows:
        found[row.entity_id, row.ts].take(row.total, row.growth, "pieces", "scrap")
    return found


def test_a_week_of_benches_and_machines_hour_by_hour() -> None:
    rows, _ = past()
    hours = figures(rows)
    for (entity, at), hour in hours.items():
        assert hour.planned <= 3600, (entity, at)
        assert hour.run + hour.setup + hour.stopped <= hour.planned + 0.5, (entity, at)
        if hour.run > 1800:  # enough pieces for the pace to show
            low, high = (0.8, 1.0) if entity == "wb-1" else (16 / 18 * 0.9, 16 / 18 * 1.1)
            assert low <= hour.ideal / hour.run <= high, (entity, at)
    assert {r.ts.hour for r in rows if r.total == SETUP} == {6}  # when the shift starts
    oee = [r.ts for r in rows if r.entity_id == "PR-1" and r.total.startswith("oee.")]
    assert max(oee) < CUT  # then it is real (its pieces, from their own first hour)
    week: dict[str, Figures] = defaultdict(Figures)
    for (entity, _), hour in hours.items():
        week[entity].add(hour)
    bench, press = week["wb-1"], week["PR-1"]
    assert bench.planned == pytest.approx(7 * 7.75 * 3600)  # 8 hours a day, less the break
    assert 0.55 < (bench.oee or 0) < 0.85
    assert 0.95 < (bench.quality or 0) < 1
    assert set(bench.stops) <= {"material", "tooling", None}
    assert None in bench.stops  # a quarter of the stops with no reason said
    assert bench.stops["material"] > bench.stops["tooling"]  # the first reason the likeliest
    assert 0.6 < (press.oee or 0) < 0.9
    assert set(press.stops) <= {"material", "tooling", "quality", "breakdown"}


def test_each_stop_kept_as_its_hours_say_it() -> None:
    rows, stops = past()
    by_rows: dict[tuple[str, str | None], float] = defaultdict(float)
    for (entity, _), hour in figures(rows).items():
        for reason, seconds in hour.stops.items():
            by_rows[entity, reason] += seconds
    by_stops: dict[tuple[str, str | None], float] = defaultdict(float)
    for stop in stops:
        assert stop.ended_at is not None
        by_stops[stop.entity_id, stop.reason] += (stop.ended_at - stop.started_at).total_seconds()
        assert (stop.given_by is None) == (stop.reason is None)
    assert by_stops == pytest.approx(by_rows, abs=1)
    assert max(s.started_at for s in stops if s.entity_id == "PR-1") < CUT
    again, more = past()
    assert (again, [s.id for s in more]) == (rows, [s.id for s in stops])  # drawn alike


def test_the_demo_s_presses_as_their_emulator_serves_them() -> None:
    file = DEMO / "emulators" / "opcua.yaml"
    presses = {m.id: m for m in emulated(OpcUaEmulator.load(file))}
    assert sorted(presses) == ["PR-1", "PR-2", "PR-3"]
    assert (presses["PR-1"].cycle, presses["PR-1"].ideal) == (18, 16)

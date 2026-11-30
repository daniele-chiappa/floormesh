"""The time an entity spends in each state, kept by the hour (ADR-0055)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.entity import Entity
from floormesh.core.shifts import Schedule, ShiftCalendar, ShiftsFile
from floormesh.oee.engine import (
    IDEAL,
    MICRO,
    PLANNED,
    RUN,
    SETUP,
    OeeEngine,
    Producing,
    minutes_between,
    reason_key,
)
from floormesh.widgets.models import OeeSpec, TotalSpec, WidgetSpec
from floormesh.widgets.totals import LastReading, TotalRow
from floormesh.yamlio import load_yaml

SHIFTS = """
timezone: UTC
calendars:
  - id: plant
    shifts: [{ id: day, start: "06:00", end: "14:00" }]
    stops: [{ id: break, start: "10:00", end: "10:15" }]
"""


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 10, 12, hour, minute, second, tzinfo=UTC)


def calendar() -> Schedule | None:
    return ShiftCalendar(ShiftsFile.model_validate(load_yaml(SHIFTS))).schedule(())


def producing(scrap: bool = False, **fields: Any) -> Producing:
    oee = OeeSpec.model_validate(
        {
            "running": "attributes.phase == 'running'",
            "setup": "attributes.phase == 'setup'",
            "stopped": "attributes.phase == 'stopped'",
            "reason": "attributes.reason",
            "pieces": "pieces",
            "cycle": "30s",
        }
        | fields
    )
    pieces = TotalSpec.model_validate({"id": "pieces", "of": "attributes.pieces"})
    scrapped = TotalSpec.model_validate({"id": "scrap", "of": "attributes.scrap"})
    return Producing("workbench", oee, pieces, scrapped if scrap else None)


def bench(phase: str | None, pieces: float | None = 0, **attributes: Any) -> Entity:
    return Entity.model_validate(
        {
            "id": "wb-1",
            "kind": "workbench",
            "source": "map",
            "attributes": {"phase": phase, "pieces": pieces, **attributes},
        }
    )


def engine(found: Producing | None = None, schedule: Schedule | None = None) -> OeeEngine:
    return OeeEngine(lambda _: found or producing(), lambda _: schedule)


def seconds(rows: list[TotalRow]) -> dict[tuple[str, int], float]:
    """Seconds by (total, hour of the day)."""
    found: dict[tuple[str, int], float] = {}
    for row in rows:
        key = (row.total, row.ts.hour)
        found[key] = found.get(key, 0.0) + row.growth
    return {key: round(value, 3) for key, value in found.items()}


def test_time_goes_to_the_state_and_to_the_time_planned() -> None:
    oee = engine(schedule=calendar())
    oee.observe(bench("running"), at(8))
    oee.observe(bench("stopped", reason="Material"), at(8, 30))
    oee.tick(at(8, 35))  # as time passes
    oee.observe(bench("running"), at(8, 40))
    oee.observe(bench("setup"), at(9, 10))
    oee.observe(bench("done"), at(9, 20))  # no state: planned, given to none
    oee.tick(at(10, 30))  # the break is not planned
    rows = oee.take()
    assert seconds(rows) == {
        (PLANNED, 8): 3600,
        (RUN, 8): 3000,
        ("oee.stop.material", 8): 600,
        (PLANNED, 9): 3600,
        (RUN, 9): 600,
        (SETUP, 9): 600,
        (PLANNED, 10): 900,  # 10:15 to 10:30
    }
    assert {row.kind for row in rows} == {"workbench"}
    assert oee.take() == []


def test_out_of_shifts_nothing_is_planned() -> None:
    oee = engine(schedule=calendar())
    oee.observe(bench("running"), at(13, 30))
    oee.tick(at(15))
    assert seconds(oee.take()) == {(PLANNED, 13): 1800, (RUN, 13): 1800}


def test_without_a_calendar_all_the_time_is_planned() -> None:
    oee = engine()
    oee.observe(bench("running"), at(23, 30))
    oee.tick(at(23, 45))
    assert seconds(oee.take()) == {(PLANNED, 23): 900, (RUN, 23): 900}


def test_the_ideal_time_of_the_pieces_made() -> None:
    oee = engine(producing(cycle="30s", cycle_of="attributes.cycle_time"))
    oee.observe(bench("running", pieces=100), at(8))
    oee.observe(bench("running", pieces=110), at(8, 10))  # 10 pieces at 30 s
    oee.observe(bench("running", pieces=114, cycle_time=45), at(8, 20))  # 4 at 45 s
    oee.observe(bench("running", pieces=3, cycle_time=45), at(8, 30))  # reset: 3 more
    oee.observe(bench("running", pieces=2.5, cycle_time=45), at(8, 31))  # a reading off
    found = seconds(oee.take())
    assert found[(IDEAL, 8)] == 10 * 30 + 4 * 45 + 3 * 45


def test_the_pieces_since_a_restart_count_from_when_it_is_followed() -> None:
    """Restarted: the counter's last reading kept from before. The pieces made while its
    states were not known have no run time to be ideal time of."""
    oee = engine()
    oee.restore([LastReading("wb-1", "pieces", "workbench", at(7, 50), 40.0)])
    oee.observe(bench("running", pieces=None), at(7, 55))  # followed again, no count yet
    oee.observe(bench("running", pieces=42), at(8))  # 2 pieces since 7:50: 1 since 7:55
    oee.observe(bench("running", pieces=52), at(8, 10))
    found = seconds(oee.take())
    assert (found[(IDEAL, 7)], found[(IDEAL, 8)]) == (30, 300)
    assert found[(RUN, 7)] == 300  # from 7:55
    late = engine()
    late.restore([LastReading("wb-1", "pieces", "workbench", at(7, 50), 40.0)])
    late.observe(bench("running", pieces=42), at(8))  # all of it before
    assert (IDEAL, 7) not in seconds(late.take())


def test_short_stops_are_run_time() -> None:
    oee = engine(producing(micro_stop="2m"))
    oee.observe(bench("running"), at(8))
    oee.observe(bench("stopped"), at(8, 10))
    oee.tick(at(8, 11))
    oee.observe(bench("running"), at(8, 11, 30))  # 90 s: short
    oee.observe(bench("stopped"), at(8, 20))
    oee.tick(at(8, 21))
    oee.observe(bench("stopped", reason="tooling"), at(8, 21, 30))  # its reason, later
    oee.tick(at(8, 23))  # past 2 minutes: a stop
    oee.observe(bench("running"), at(8, 30))
    oee.tick(at(8, 40))
    assert seconds(oee.take()) == {
        (PLANNED, 8): 2400,
        (RUN, 8): 600 + 90 + 510 + 600,
        (MICRO, 8): 90,  # in run time too: lost to performance
        ("oee.stop.tooling", 8): 600,  # all of it, its reason said in the middle
    }


def test_an_entity_gone_has_its_time_up_to_then() -> None:
    oee = engine()
    oee.observe(bench("running"), at(8))
    oee.forget("wb-1", at(8, 6))
    oee.tick(at(9))
    assert seconds(oee.take()) == {(PLANNED, 8): 360, (RUN, 8): 360}
    assert oee.tracked == 0


def test_rows_not_written_wait_again() -> None:
    oee = engine()
    oee.observe(bench("running"), at(8))
    oee.tick(at(8, 1))
    rows = oee.take()
    oee.give_back(rows)
    oee.tick(at(8, 2))
    assert seconds(oee.take()) == {(PLANNED, 8): 120, (RUN, 8): 120}


def test_reasons_as_totals_name_them() -> None:
    assert reason_key("Tooling change") == "tooling_change"
    assert reason_key("  ") is None
    assert reason_key(None) is None
    assert reason_key(True) is None
    assert reason_key("x" * 40) == "x" * 22
    assert reason_key(3) == "3"


def test_a_widget_counts_its_own_totals() -> None:
    base = {"id": "w", "base": {"view2d": {"icon": "i.svg", "size": [1, 1]}}}
    oee = {"running": "status == 'run'", "pieces": "made", "cycle": "10s"}
    with pytest.raises(ValidationError, match="not in `totals`: made"):
        WidgetSpec.model_validate(base | {"oee": oee})
    totals = [{"id": "made", "of": "attributes.count"}]
    assert WidgetSpec.model_validate(base | {"oee": oee, "totals": totals}).oee is not None
    with pytest.raises(ValidationError, match="the ideal cycle"):
        OeeSpec.model_validate({"running": "true", "pieces": "made"})
    with pytest.raises(ValidationError, match="a `reason` is a stop's"):
        OeeSpec.model_validate(
            {"running": "true", "pieces": "m", "cycle": "1s", "reason": "attributes.reason"}
        )


def test_minutes_between() -> None:
    assert list(minutes_between(at(8, 0, 30), at(8, 2, 15))) == [
        (at(8, 0), 30.0),
        (at(8, 1), 60.0),
        (at(8, 2), 15.0),
    ]
    assert [m for m, _ in minutes_between(at(8, 59, 30), at(9, 0, 30))] == [at(8, 59), at(9)]


def test_the_live_oee_of_the_shift_and_of_the_last_hour() -> None:
    oee = engine(producing(scrap=True, cycle="60s"), schedule=calendar())
    oee.observe(bench("running", pieces=0, scrap=0), at(9))
    oee.observe(bench("running", pieces=40, scrap=4), at(9, 50))  # 40 at a minute in 50
    oee.observe(bench("stopped", pieces=40, scrap=4), at(9, 50))
    oee.tick(at(10))  # 10 minutes stopped
    shift = oee.live("wb-1", at(10))
    assert shift["availability"] == pytest.approx(50 / 60, rel=1e-3)
    assert shift["performance"] == pytest.approx(40 / 50, rel=1e-3)
    assert shift["quality"] == pytest.approx(36 / 40)
    assert shift["oee"] == pytest.approx(50 / 60 * 40 / 50 * 36 / 40, rel=1e-3)
    assert shift["oee_hour"] == shift["oee"]
    assert shift["unexplained"] == 600  # stopped at 9:50, with no reason
    current = oee.current_stop("wb-1")
    assert current is not None
    oee.give_reason("wb-1", current[0], "material", "operator", at(10))
    assert oee.live("wb-1", at(10, 5))["unexplained"] is None

    oee.tick(at(10, 15))  # the break: nothing planned
    oee.observe(bench("running", pieces=40, scrap=4), at(10, 15))
    oee.tick(at(10, 45))
    later = oee.live("wb-1", at(10, 45))
    assert later["availability"] == pytest.approx(80 / 90, rel=1e-3)  # the shift's, so far
    hour, shift_oee = later["oee_hour"], later["oee"]
    assert hour is not None
    assert shift_oee is not None
    assert hour < shift_oee  # the last hour: no pieces in its last 30 minutes

    oee.tick(at(14, 30))  # out of shifts
    assert oee.live("wb-1", at(14, 30))["oee"] is None
    assert oee.live("nobody", at(14, 30)) == {}

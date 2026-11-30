"""An energy report (ADR-0048): the site's days, weeks, months and shifts; indicators."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import pytest

from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.energy.indicators import IndicatorSpec, PlacedMeter
from floormesh.energy.meters import Meter, MeterTree
from floormesh.energy.report import EnergyError, build_report, periods_between
from floormesh.widgets.totals import TotalRow

ROME = ZoneInfo("Europe/Rome")
SCHEDULE = ShiftCalendar(
    ShiftsFile.model_validate(
        {
            "timezone": "Europe/Rome",
            "calendars": [
                {
                    "id": "plant",
                    "shifts": [
                        {"id": "morning", "start": "06:00", "end": "14:00"},
                        {"id": "night", "start": "22:00", "end": "06:00"},
                    ],
                }
            ],
        }
    )
).schedule(())


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def rome(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, tzinfo=ROME)


def test_days_in_the_site_time_with_the_change_of_hour() -> None:
    days = periods_between(utc(2026, 10, 24, 12), rome(2026, 10, 27), "day", ROME, None)

    assert [p.label for p in days] == ["2026-10-24", "2026-10-25", "2026-10-26"]
    assert days[0].start == datetime(2026, 10, 24, tzinfo=ROME)  # midnight in Rome
    hours = [(p.end - p.start) / timedelta(hours=1) for p in days]
    assert hours == [24, 25, 24]  # summer time ends on the 25th


def test_weeks_months_and_hours() -> None:
    weeks = periods_between(utc(2026, 10, 7), rome(2026, 10, 20), "week", ROME, None)
    assert [p.label for p in weeks] == ["2026-W41", "2026-W42", "2026-W43"]
    assert weeks[0].start == datetime(2026, 10, 5, tzinfo=ROME)  # a Monday
    months = periods_between(utc(2025, 12, 15), rome(2026, 2, 1), "month", ROME, None)
    assert [p.label for p in months] == ["2025-12", "2026-01"]
    hours = periods_between(utc(2026, 10, 6, 21, 30), utc(2026, 10, 6, 23), "hour", ROME, None)
    assert [p.label for p in hours] == ["2026-10-06 23:00", "2026-10-07 00:00"]


def test_shifts_of_the_calendar() -> None:
    # From 06:00 in Rome: the night before has just ended; the morning, and the night after.
    shifts = periods_between(utc(2026, 10, 6, 4), utc(2026, 10, 7), "shift", ROME, SCHEDULE)

    assert [p.label for p in shifts] == ["2026-10-06 morning", "2026-10-06 night"]
    assert shifts[0].start == datetime(2026, 10, 6, 6, tzinfo=ROME)
    assert shifts[1].end == datetime(2026, 10, 7, 6, tzinfo=ROME)


def test_limits() -> None:
    with pytest.raises(EnergyError, match="not after"):
        periods_between(utc(2026, 1, 2), utc(2026, 1, 1), "day", ROME, None)
    with pytest.raises(EnergyError, match="three years"):
        periods_between(utc(2020, 1, 1), utc(2026, 1, 1), "month", ROME, None)
    with pytest.raises(EnergyError, match="at most 2000 periods"):
        periods_between(utc(2026, 1, 1), utc(2026, 6, 1), "hour", ROME, None)
    with pytest.raises(EnergyError, match="no shifts"):
        periods_between(utc(2026, 1, 1), utc(2026, 1, 2), "shift", ROME, None)


def test_an_indicator_is_its_energy_over_its_production_never_a_mean_of_ratios() -> None:
    """A hall of two cells over two days: one cell used 100 kWh for 10 pieces the first
    day, the other 20 kWh for 90 the second. The hall's week is 120 kWh over 100 pieces,
    1.2 a piece; a mean of ratios, the cells' or the days', would say 5.1."""
    a = Meter("m-a", "electricity", "energy", "kWh", measures="cell-a")
    b = Meter("m-b", "electricity", "energy", "kWh", measures="cell-b")
    meters = [
        PlacedMeter(a, {}, frozenset({"cell-a", "hall"})),
        PlacedMeter(b, {}, frozenset({"cell-b", "hall"})),
    ]
    production = {
        "hall": [("workbench", "wb-a"), ("workbench", "wb-b")],
        "cell-a": [("workbench", "wb-a")],
        "cell-b": [("workbench", "wb-b")],
    }
    indicators = [
        IndicatorSpec.model_validate(
            {
                "id": f"{place}-kwh",
                "place": place,
                "energy": {"carrier": "electricity"},
                "per": {"kinds": ["workbench"], "metric": "made", "total": "pieces"},
            }
        )
        for place in production
    ]
    rows = [
        TotalRow("m-a", "energy", utc(2026, 10, 6, 8), "meter", 100.0, 360, 3600.0),
        TotalRow("wb-a", "pieces", utc(2026, 10, 6, 8), "workbench", 10.0, 360, 3600.0),
        TotalRow("m-b", "energy", utc(2026, 10, 7, 8), "meter", 20.0, 360, 3600.0),
        TotalRow("wb-b", "pieces", utc(2026, 10, 7, 8), "workbench", 90.0, 360, 3600.0),
    ]

    def report(by: Literal["day", "week"]) -> dict[str, tuple[float | None, ...]]:
        periods = periods_between(rome(2026, 10, 6), rome(2026, 10, 8), by, ROME, None)
        built = build_report(rows, periods, meters, MeterTree([a, b]), list(production),
                             production, indicators, by=by, timezone="Europe/Rome",
                             now=rome(2026, 10, 12))  # fmt: skip
        return {i.id: i.values for i in built.indicators}

    week = report("week")
    assert week["hall-kwh"] == (1.2,)
    assert week["cell-a-kwh"] + week["cell-b-kwh"] == pytest.approx((10.0, 0.222), abs=1e-3)
    assert report("day")["hall-kwh"] == pytest.approx((10.0, 0.222), abs=1e-3)

    good = IndicatorSpec.model_validate(
        {
            "id": "hall-kwh-good",
            "place": "hall",
            "energy": {"carrier": "electricity"},
            "per": {
                "kinds": ["workbench"],
                "metric": "made",
                "total": "pieces",
                "less": {"metric": "scrapped", "total": "scrap"},
            },
        }
    )
    rows.append(TotalRow("wb-a", "scrap", utc(2026, 10, 6, 9), "workbench", 4.0, 360, 3600.0))
    indicators.append(good)
    # 120 kWh over 96 good pieces: the scrap's energy is lost with it.
    assert report("week")["hall-kwh-good"] == (1.25,)
    assert report("day")["hall-kwh-good"] == (16.67, 0.2222)  # 100 kWh over 6 good, 20 over 90

"""Shifts and planned stops (ADR-0026): which shift runs when, and what is productive."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from floormesh.core.shifts import ShiftCalendar, ShiftsFile

SHIFTS = ShiftsFile.model_validate(
    {
        "timezone": "Europe/Rome",
        "calendars": [
            {
                "id": "production",
                "places": ["assembly"],
                "days": ["mon", "tue", "wed", "thu", "fri"],
                "shifts": [
                    {"id": "morning", "start": "06:00", "end": "14:00"},
                    {"id": "night", "start": "22:00", "end": "06:00"},
                ],
                "stops": [
                    {"id": "break", "start": "10:00", "end": "10:15", "shifts": ["morning"]},
                    {"id": "meal", "start": "02:00", "end": "02:30", "shifts": ["night"]},
                ],
            },
            {"id": "office", "shifts": [{"id": "day", "start": "08:00", "end": "17:00"}]},
        ],
    }
)
CALENDAR = ShiftCalendar(SHIFTS)
MONDAY = datetime(2026, 9, 28, tzinfo=UTC)  # Rome is two hours ahead, in summer time


def local(day: int, hour: int, minute: int = 0) -> datetime:
    """A time in Rome, as UTC: `day` 0 is Monday 28 September 2026."""
    return MONDAY + timedelta(days=day, hours=hour - 2, minutes=minute)


def test_shifts_and_stops_as_they_run() -> None:
    production = CALENDAR.schedule(["cell-3", "assembly"])
    assert production is not None
    assert production.calendar.id == "production"
    morning = production.shift_at(local(0, 9))
    assert morning is not None
    assert (morning.id, morning.start, morning.end) == ("morning", local(0, 6), local(0, 14))
    assert production.stop_at(local(0, 9)) is None
    stop = production.stop_at(local(0, 10, 5))
    assert stop is not None
    assert stop.id == "break"
    assert production.shift_at(local(0, 15)) is None
    # A night shift belongs to the day it starts: Friday's runs into Saturday.
    night = production.shift_at(local(5, 3))
    assert night is not None
    assert (night.id, night.start) == ("night", local(4, 22))
    meal = production.stop_at(local(5, 2, 10))
    assert meal is not None
    assert meal.id == "meal"
    assert production.shift_at(local(5, 23)) is None  # Saturday: no shift starts


def test_a_shift_on_a_day_as_assignments_name_it() -> None:
    production = CALENDAR.schedule(["assembly"])
    assert production is not None
    friday = MONDAY.date() + timedelta(days=4)
    night = production.shift("night", friday)
    assert night is not None
    assert (night.start, night.end) == (local(4, 22), local(5, 6))  # into Saturday
    assert production.shift("night", friday + timedelta(days=1)) is None  # not on Saturdays
    assert production.shift("evening", friday) is None


def test_productive_time_leaves_out_stops_and_what_is_between_shifts() -> None:
    production = CALENDAR.schedule(["assembly"])
    assert production is not None
    spans = production.productive(local(0, 9), local(0, 15))
    assert spans == [(local(0, 9), local(0, 10)), (local(0, 10, 15), local(0, 14))]


def test_places_take_the_nearest_calendar_or_the_default() -> None:
    office = CALENDAR.schedule(["reception"])
    assert office is not None
    assert office.calendar.id == "office"
    assert ShiftCalendar().schedule(["assembly"]) is None  # no calendar: always working


@pytest.mark.parametrize(
    ("calendars", "why"),
    [
        (
            [
                {"id": "a", "places": ["x"], "shifts": [{"id": "s", "start": 360, "end": 840}]},
                {"id": "b", "places": ["x"], "shifts": [{"id": "s", "start": 360, "end": 840}]},
            ],
            "in two calendars",
        ),
        (
            [
                {
                    "id": "a",
                    "shifts": [{"id": "s", "start": "06:00", "end": "14:00"}],
                    "stops": [{"id": "b", "start": "10:00", "end": "10:10", "shifts": ["night"]}],
                }
            ],
            "unknown shift",
        ),
        ([{"id": "a", "shifts": []}], "at least 1"),
    ],
)
def test_calendars_are_checked(calendars: list[object], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        ShiftsFile.model_validate({"calendars": calendars})
    with pytest.raises(ValidationError, match="unknown time zone"):
        ShiftsFile.model_validate({"timezone": "Mars/Olympus"})


def test_the_file_reads_unquoted_times(tmp_path: Path) -> None:
    path = tmp_path / "shifts.yaml"
    path.write_text("calendars:\n  - id: a\n    shifts: [{id: s, start: 06:00, end: 14:00}]\n")
    shift = ShiftsFile.load(path).calendars[0].shifts[0]
    assert (shift.start.hour, shift.end.hour) == (6, 14)

from datetime import timedelta
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from floormesh.core.events import EVENT_TYPES, ZoneEntered
from floormesh.core.types import Duration

durations: TypeAdapter[timedelta] = TypeAdapter(Duration)


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("200ms", 0.2),
        ("10s", 10),
        ("1.5s", 1.5),
        (" 5m ", 300),
        ("1h", 3600),
        (30, 30),
        (0.25, 0.25),
        ("PT10S", 10),
        (timedelta(minutes=2), 120),
    ],
)
def test_durations(value: Any, seconds: float) -> None:
    assert durations.validate_python(value) == timedelta(seconds=seconds)


@pytest.mark.parametrize("value", ["10 minutes", "s", "-5s", -1, "5 parsecs"])
def test_invalid_durations(value: Any) -> None:
    with pytest.raises(ValidationError):
        durations.validate_python(value)


def test_event_types_are_indexed_by_name() -> None:
    assert EVENT_TYPES["zone.entered"] is ZoneEntered
    assert set(EVENT_TYPES) == {
        "entity.updated",
        "entity.removed",
        "zone.entered",
        "zone.exited",
        "link.updated",
        "link.removed",
        "door.opened",
        "door.closed",
        "door.forced",
        "door.fault",
        "attendance.clock_in",
        "attendance.clock_out",
        "attendance.rejected",
        "attendance.cleared",
        *(
            f"alarm.{name}"
            for name in (
                "raised",
                "reactivated",
                "returned",
                "acknowledged",
                "shelved",
                "unshelved",
                "silenced",
                "assigned",
                "escalated",
                "closed",
            )
        ),
        "siren.fault",
        "evacuation.started",
        "evacuation.ended",
        "connector.lost",
        "connector.restored",
        "entity.message",
        "location.state",
        "assignment.created",
        "assignment.changed",
        "assignment.ended",
    }

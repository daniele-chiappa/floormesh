"""Storage locations' changes in the history (ADR-0040): a row each, by code."""

from datetime import UTC, datetime

from floormesh.core.events import EVENT_TYPES, LocationStates
from floormesh.core.locations import LocationChange, LocationState
from floormesh.core.recorders import EventRecorder, InMemoryRecords

T0 = datetime(2026, 10, 3, 12, tzinfo=UTC)


def test_a_batch_of_changes_is_a_row_per_location() -> None:
    records = InMemoryRecords()
    recorder = EventRecorder(records)
    full = LocationState.model_validate(
        {"code": "A-1", "occupancy": "full", "updated_at": T0, "source": "wms"}
    )

    recorder.offer(
        LocationStates(
            ts=T0,
            map="hall",
            changes=(
                LocationChange(code="A-1", state=full),
                LocationChange(code="A-2", state=None),
            ),
        )
    )

    rows = list(recorder._buffer)
    assert [(r.type, r.subject, r.entity_id) for r in rows] == [
        ("location.state", "A-1", None),
        ("location.state", "A-2", None),
    ]
    one = EVENT_TYPES["location.state"].model_validate(rows[1].data)
    assert isinstance(one, LocationStates)
    assert (one.map, one.changes) == ("hall", (LocationChange(code="A-2", state=None),))

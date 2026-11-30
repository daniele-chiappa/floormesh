"""Alarms in the history (ADR-0027): the timeline, replays and analyses of a view."""

import uuid
from dataclasses import replace
from typing import Any

import pytest

from floormesh.alarms.engine import event_of
from floormesh.alarms.models import AlarmOccurrence
from floormesh.core.events import (
    AlarmAcknowledged,
    AlarmClosed,
    AlarmEvent,
    AlarmRaised,
    AlarmReturned,
    SirenFault,
)
from floormesh.live.analysis import Analyses
from tests.live.conftest import live_view
from tests.live.recorded import Recorded
from tests.support import at


def occurrence(n: int, subject: str = "agv-1", **fields: Any) -> AlarmOccurrence:
    return AlarmOccurrence.model_validate(
        {
            "id": uuid.UUID(int=n),
            "rule": "stuck",
            "title": "An AGV stuck",
            "priority": "high",
            "subject": subject,
            "subject_type": "entity",
            "active": True,
            "acknowledged": False,
            "raised_at": at(10),
            "data": {"floor": "A1"},
            **fields,
        }
    )


@pytest.fixture
async def site() -> Recorded:
    """agv-1 has an alarm from 10 s to 30 s, taken in charge at 20 s; the hall one from 15 s;
    a place of another floor one at 16 s."""
    site = Recorded()
    await site.at(0, "agv-1", "agv", x=1, y=1)
    await site.at(0, "fork-1", "forklift", x=2, y=1)

    async def tell(t: float, kind: type[AlarmEvent], alarm: AlarmOccurrence) -> None:
        site.clock.now = at(t)
        site.bus.publish(event_of(kind, alarm, at(t)))
        await site.settle()

    stuck = occurrence(1)
    await tell(10, AlarmRaised, stuck)
    hall = occurrence(2, "hall", subject_type="place", rule="crowded", title="Crowded")
    await tell(15, AlarmRaised, hall)
    elsewhere = occurrence(3, "attic", subject_type="place", data={"floor": "B2"})
    await tell(16, AlarmRaised, elsewhere)
    await tell(18, AlarmRaised, occurrence(4, "fork-1"))  # not in the view
    await tell(20, AlarmAcknowledged, stuck.model_copy(update={"acknowledged": True}))
    returned = stuck.model_copy(update={"acknowledged": True, "active": False})
    await tell(30, AlarmReturned, returned)
    await tell(30, AlarmClosed, returned)
    site.clock.now = at(35)
    site.bus.publish(SirenFault(ts=at(35), entity_id="agv-1", command="activate", reason="no"))
    await site.settle()
    return site


VIEW: dict[str, Any] = {"filters": {"kinds": ["agv"]}}


async def test_the_timeline_has_the_alarms_of_what_the_view_showed(site: Recorded) -> None:
    found = await site.replayer(live_view(**VIEW)).events(at(0), at(60))
    assert [(e.type, e.entity_id, e.data.get("subject")) for e in found.events] == [
        ("alarm.raised", "agv-1", "agv-1"),
        ("alarm.raised", None, "hall"),  # a place on the view's floor
        ("alarm.acknowledged", "agv-1", "agv-1"),
        ("alarm.returned", "agv-1", "agv-1"),
        ("alarm.closed", "agv-1", "agv-1"),
        ("siren.fault", "agv-1", None),
    ]
    assert found.events[0].data["title"] == "An AGV stuck"
    zoned = await site.replayer(live_view(filters={"kinds": ["agv"], "zones": ["dock"]})).events(
        at(0), at(60)
    )
    assert "hall" not in [e.data.get("subject") for e in zoned.events]
    shared = replace(live_view(**VIEW), anonymous=True)
    assert [e.type for e in (await site.replayer(shared).events(at(0), at(60))).events] == [
        "siren.fault"  # share links get no alarms
    ]


async def test_replays_show_entities_alarms_as_they_were(site: Recorded) -> None:
    chunk = await site.replayer(live_view(**VIEW)).chunk(at(12), at(40))
    [agv] = chunk.start.entities
    assert agv.alarm is not None
    assert agv.alarm.model_dump() == {
        "priority": "high",
        "active": True,
        "acknowledged": False,
        "count": 1,
    }
    marks = [(c.ts, c.entity.alarm) for c in chunk.changes if c.entity is not None]
    assert [(ts, (a.active, a.acknowledged) if a else None) for ts, a in marks] == [
        (at(20), (True, True)),  # taken in charge
        (at(30), (False, True)),  # returned
        (at(30), None),  # closed
    ]


async def test_analyses_count_alarms_by_rule(site: Recorded) -> None:
    view = live_view(**VIEW)
    result = await Analyses(site.reader()).compute(view, site.replayer(view), at(5), at(60))
    stats = {s.rule: s for s in result.alarms}
    assert set(stats) == {"stuck", "crowded"}
    stuck = stats["stuck"]
    assert (stuck.title, stuck.priority, stuck.raised, stuck.acknowledged) == (
        "An AGV stuck",
        "high",
        1,
        1,
    )
    assert (stuck.mean_to_acknowledge, stuck.longest_to_acknowledge, stuck.active) == (10, 10, 20)
    assert (stats["crowded"].acknowledged, stats["crowded"].active) == (0, 45)  # still active
    assert result.siren_faults == 1

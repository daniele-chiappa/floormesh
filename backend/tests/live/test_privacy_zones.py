"""Privacy zones (ADR-0028): people in them are neither shown nor recorded, anywhere."""

import pytest

from floormesh.core.events import ZoneEntered, ZoneExited
from floormesh.core.zones import Zone
from floormesh.live.heatmap import Heatmaps
from floormesh.mapping.scene import Bounds
from tests.live.conftest import DANGER, live_view
from tests.live.recorded import Recorded
from tests.support import at

TOILET = Zone(
    id="toilet",
    floor="A1",
    type="amenity",
    name="Toilet",
    shape=((30, 0), (34, 0), (34, 4), (30, 4)),
    private=True,
)
HALL = Zone(
    id="hall",
    floor="A1",
    type="area",
    shape=((0, 0), (40, 0), (40, 20), (0, 20)),
    level="department",
)


@pytest.fixture
async def site() -> Recorded:
    """person-1 walks into the toilet at 10 s, moves in it at 15 s and comes out at 30 s; an
    AGV goes in and out the same way."""
    site = Recorded()
    site.zones.set_zones([DANGER, TOILET, HALL])
    site.heard = site.bus.subscribe(ZoneEntered, ZoneExited, name="test-zones")  # type: ignore[attr-defined]
    for kind, entity_id in (("person", "person-1"), ("agv", "agv-1")):
        await site.at(0, entity_id, kind, x=25, y=2)
        await site.at(10, entity_id, kind, x=31, y=2, status="in")
        await site.at(15, entity_id, kind, x=33, y=3)
        await site.at(30, entity_id, kind, x=25, y=2, status="out")
    return site


def heard(site: Recorded) -> list[tuple[str, str, str]]:
    events = site.heard.drain()  # type: ignore[attr-defined]
    return [(e.type, e.entity_id, e.zone.id) for e in events]


async def test_people_in_a_privacy_zone_have_no_position_and_no_events(site: Recorded) -> None:
    assert heard(site) == [
        ("zone.entered", "person-1", "hall"),  # the department: the toilet is in it
        ("zone.entered", "agv-1", "hall"),
        ("zone.entered", "agv-1", "toilet"),  # not a person: as any zone
        ("zone.exited", "agv-1", "toilet"),
    ]
    await site.at(40, "person-1", "person", x=32, y=2)
    person = site.store.get("person-1")
    assert person is not None
    assert person.position is None  # in the toilet: nowhere, for everyone
    assert site.zones.membership("person-1") == {"hall", "toilet"}  # to know when out
    await site.at(45, "person-1", "person", status="still in")  # no position: still inside
    assert site.store.get("person-1").position is None  # type: ignore[union-attr]
    assert live_view().subject(site.store.get("person-1")) is None  # type: ignore[arg-type]


async def test_nothing_of_them_is_recorded_while_inside(site: Recorded) -> None:
    reader = site.reader()
    samples = await reader.positions_between(at(5), at(29), limit=1000)
    assert {(s.entity_id, s.position.x) for s in samples} == {("agv-1", 31), ("agv-1", 33)}
    rows = [(r.ts, r.op) for r in await reader.states_between(at(1), at(40), ["person-1"])]
    assert rows == [(at(10), "removed"), (at(30), "full")]  # gone, then back


async def test_replays_and_heatmaps_do_not_see_them_inside(site: Recorded) -> None:
    replayer = site.replayer(live_view(persons="full"))
    chunk = await replayer.chunk(at(12), at(25))
    assert [e.id for e in chunk.start.entities] == ["agv-1"]
    assert all(c.entity is None or c.entity.id != "person-1" for c in chunk.changes)
    after = await replayer.chunk(at(31), at(31))
    assert {e.id for e in after.start.entities} == {"agv-1", "person-1"}  # out again
    people = live_view(persons="full", filters={"kinds": ["person"]})
    heatmap = await Heatmaps(site.reader(), now=lambda: at(3600)).compute(
        people,
        "A1",
        Bounds(min=(0, 0), max=(40, 20)),
        "occupancy",
        at(9),
        at(29),
        cell=1.0,
        locate=site.zones.locate,
    )
    inside = [
        heatmap.values[row * heatmap.columns + col]
        for row in range(heatmap.rows)
        for col in range(heatmap.columns)
        if 30 <= heatmap.origin[0] + col < 34 and heatmap.origin[1] + row < 4
    ]
    assert not any(inside)  # no one's time in the toilet

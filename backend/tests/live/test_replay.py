"""Replays as it was (ADR-0023): the view at an instant, and what changed after it."""

import asyncio
from typing import Any

import pytest

from floormesh.core.events import LinkUpdated
from floormesh.core.links import LinkEndpoint, LinkSegment, LinkSpec
from floormesh.live.privacy import pseudonym
from floormesh.live.replay import ReplayError
from floormesh.views.models import PersonsPrivacy
from tests.live.conftest import KEY, live_view
from tests.live.recorded import Recorded
from tests.support import at


@pytest.fixture
def site() -> Recorded:
    return Recorded()


def ids(entities: Any) -> list[str]:
    return [e.id for e in entities]


async def test_an_entity_appears_only_while_it_matched_the_filter(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=1, y=1, status="idle")
    await site.at(10, "agv-1", "agv", tags=["line-3"], status="moving")
    await site.at(15, "agv-1", "agv", x=3, y=1)
    await site.at(20, "agv-1", "agv", tags=[])
    await site.at(30, "agv-1", "agv", tags=["line-3"])  # today it matches again
    replayer = site.replayer(live_view(filters={"tags_any": ["line-3"]}))

    assert ids((await replayer.frame(at(5))).entities) == []  # it did not match then
    then = await replayer.frame(at(12))
    assert ids(then.entities) == ["agv-1"]
    assert then.entities[0].status == "moving"  # as it was then, not now

    chunk = await replayer.chunk(at(5), at(25))
    changes = [
        (c.ts, c.entity.id if c.entity else None, c.removed)
        for c in chunk.changes
        if c.entity or c.removed
    ]
    assert changes == [(at(10), "agv-1", None), (at(20), None, "agv-1")]
    track = chunk.tracks["agv-1"]
    assert (track.t, track.x, track.floor) == ((10.0,), (3.0,), ("A1",))  # 10 s after since


async def test_people_under_todays_privacy(site: Recorded) -> None:
    await site.at(0, "badge-1", "person", x=1, y=1, attributes={"name": "Ada"})
    anonymized = live_view("anonymized")

    [shown] = (await site.replayer(anonymized).frame(at(1))).entities
    assert shown.id == pseudonym(KEY, anonymized.view_id, "badge-1")  # the live pseudonym
    assert "name" not in shown.attributes
    assert (await site.replayer(live_view("hidden")).frame(at(1))).entities == ()
    counted = await site.replayer(live_view("aggregated")).frame(at(1))
    assert counted.entities == ()
    assert counted.persons is not None
    assert counted.persons[0].count == 1


async def test_widget_events_states_and_the_timeline_of_then(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=1, y=5, attributes={"battery": 80})
    await site.at(10, "agv-1", "agv", x=12, y=5)  # into the press area: a danger-zone event
    await site.at(15, "agv-1", "agv", attributes={"battery": 12})
    await site.at(40, "agv-1", "agv", x=25, y=5)  # out of it
    replayer = site.replayer(live_view(filters={"kinds": ["agv"]}))

    during = (await replayer.frame(at(12))).entities[0]
    assert "danger-zone" in during.widget.events  # its 10 s pulse, under way then
    assert "low-battery" not in during.widget.states
    later = (await replayer.frame(at(30))).entities[0]
    assert "danger-zone" not in later.widget.events  # expired
    assert "low-battery" in later.widget.states

    chunk = await replayer.chunk(at(0), at(45))
    timeline = [(e.ts, e.type, e.subject) for e in chunk.events]
    assert (at(10), "zone.entered", "press-area") in timeline
    assert (at(10), "widget.event", "danger-zone") in timeline
    assert any(e.type == "zone.exited" and e.data["since"] for e in chunk.events)
    for event in chunk.events:
        assert event.entity_id == "agv-1"
        assert not {"entity_id", "instance"} & set(event.data)


async def test_relations_and_cables_as_they_were(site: Recorded) -> None:
    await site.at(0, "AP-01", "access_point", x=5, y=5)
    await site.at(0, "AP-02", "access_point", x=30, y=5)
    await site.at(0, "agv-1", "agv", x=6, y=5, attributes={"ap": "AP-01"})
    await site.at(20, "agv-1", "agv", attributes={"ap": "AP-02"})  # roamed
    cable = LinkSpec(
        id="c1", kind="ethernet", a=LinkEndpoint(entity="AP-01"), b=LinkEndpoint(entity="AP-02")
    )
    route = (LinkSegment(floor="A1", points=((5, 5, 3), (30, 5, 3))),)
    site.clock.now = at(25)
    site.bus.publish(LinkUpdated(ts=at(25), link=cable, previous=None, segments=route, length=25))
    await site.settle()
    replayer = site.replayer(live_view())

    early = await replayer.frame(at(10))
    assert {link.id for link in early.links} == {"ap:agv-1:AP-01"}  # no cable yet
    late = await replayer.frame(at(30))
    assert {link.id for link in late.links} == {"ap:agv-1:AP-02", "c1"}
    chunk = await replayer.chunk(at(10), at(30))
    new_links = [link.id for change in chunk.changes for link in change.links]
    assert new_links == ["ap:agv-1:AP-02", "c1"]
    assert [r for change in chunk.changes for r in change.removed_links] == ["ap:agv-1:AP-01"]


async def test_doors_as_open_as_they_were(site: Recorded) -> None:
    await site.at(0, "bay-1", "sectional_door", x=15, y=0, attributes={"openness": 0.0})
    await site.at(10, "bay-1", "sectional_door", attributes={"openness": 1.0}, status="open")
    replayer = site.replayer(live_view())

    assert (await replayer.frame(at(5))).entities[0].attributes["openness"] == 0.0
    opened = (await replayer.frame(at(12))).entities[0]
    assert (opened.status, opened.attributes["openness"]) == ("open", 1.0)


async def test_bad_ranges_and_long_chunks(site: Recorded) -> None:
    for t in range(0, 20):
        await site.at(t, "agv-1", "agv", x=t, y=1)
    replayer = site.replayer(live_view(), max_samples=5)

    with pytest.raises(ReplayError, match="until is before since"):
        await replayer.chunk(at(10), at(5))
    chunk = await replayer.chunk(at(0), at(19))
    assert chunk.truncated
    assert len(chunk.tracks["agv-1"].t) <= 5


async def test_a_replay_lets_the_live_views_run_meanwhile(site: Recorded) -> None:
    for t in range(0, 60):
        await site.at(t, "agv-1", "agv", x=t, y=1)
    ticks = 0

    async def live() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0)

    task = asyncio.create_task(live())
    await asyncio.sleep(0)
    before = ticks
    await site.replayer(live_view(), yield_every=10).chunk(at(0), at(60))
    task.cancel()
    assert ticks > before + 1  # the loop was not held for the whole replay


async def test_people_have_no_trail_unless_shown_as_they_are() -> None:
    site = Recorded()
    await site.at(0, "p-1", "person", x=1, y=1)
    await site.at(0, "agv-1", "agv", x=2, y=2)

    async def trails(persons: PersonsPrivacy) -> dict[str, float]:
        frame = await site.replayer(live_view(persons)).frame(at(1))
        return {e.kind: e.widget.view2d.trail for e in frame.entities}

    anonymized, full = await trails("anonymized"), await trails("full")

    assert anonymized["person"] == 0  # where someone went is not shown under a pseudonym
    assert full["person"] == 10
    assert anonymized["agv"] == full["agv"] > 0


async def test_a_busy_site_does_not_crowd_a_view_s_timeline_out() -> None:
    """The limit is on the events the view shows, not on those of the whole site."""
    from floormesh.core.entity import Entity
    from floormesh.core.events import ZoneEntered, ZoneRef
    from floormesh.core.history import InMemoryHistorySink
    from floormesh.core.recorders import EventRecorder, InMemoryRecords, StateRecorder
    from floormesh.core.timeline import InMemoryHistory
    from floormesh.live.replay import Replayer
    from tests.live.conftest import live_view
    from tests.support import at, pos

    records = InMemoryRecords()
    states = StateRecorder(records, clock=lambda: at(0))
    zone = ZoneRef(id="press-area", type="danger")
    for n in range(30):
        states.offer(
            Entity(id=f"other-{n}", kind="forklift", source="sim", position=pos(1, 1)), at(0)
        )
    states.offer(Entity(id="agv-1", kind="agv", source="sim", position=pos(1, 1)), at(0))
    states.collect()
    await states.flush()
    events = EventRecorder(records, kind_of=lambda i: "agv" if i == "agv-1" else "forklift")
    for n in range(30):  # the site's first...
        events.offer(ZoneEntered(ts=at(1 + n / 100), entity_id=f"other-{n}", zone=zone))
    events.offer(ZoneEntered(ts=at(5), entity_id="agv-1", zone=zone))  # ...then the view's
    await events.flush()
    from floormesh.core.bus import EventBus
    from floormesh.core.state import EntityStore
    from floormesh.widgets.engine import WidgetEngine
    from floormesh.widgets.registry import WidgetRegistry

    replayer = Replayer(
        live_view(filters={"kinds": ["agv"]}),
        InMemoryHistory(InMemoryHistorySink(), records),
        WidgetEngine(WidgetRegistry.load(), EntityStore(), EventBus()),
        locate=lambda _: frozenset(),
        now=lambda: at(10),
    )
    found = await replayer.events(at(0), at(10), limit=5)
    assert [e.entity_id for e in found.events] == ["agv-1"]
    assert not found.truncated


@pytest.mark.parametrize("filters", [{}, {"where": "status != 'offline'"}])
async def test_an_entity_from_a_floor_the_view_does_not_show_comes_and_goes(
    site: Recorded, filters: dict[str, Any]
) -> None:
    """Its positions elsewhere only move it; on the view's floor it is shown, and off it
    again it is gone, with or without a filter that sends each sample through the view."""
    await site.at(0, "agv-2", "agv", x=1, y=1, floor="B2", status="moving")
    for t in range(1, 15):
        await site.at(t, "agv-2", "agv", x=1 + t, y=1, floor="B2")
    await site.at(15, "agv-2", "agv", x=5, y=5)  # by the lift, onto A1
    await site.at(20, "agv-2", "agv", x=6, y=5)
    await site.at(25, "agv-2", "agv", x=1, y=1, floor="B2")
    replayer = site.replayer(live_view(filters=filters))

    assert ids((await replayer.frame(at(10))).entities) == []
    chunk = await replayer.chunk(at(0), at(30))
    changes = [
        (c.ts, c.entity.id if c.entity else None, c.removed)
        for c in chunk.changes
        if c.entity or c.removed
    ]
    assert changes[0] == (at(15), "agv-2", None)
    assert changes[-1] == (at(25), None, "agv-2")
    assert ids((await replayer.frame(at(22))).entities) == ["agv-2"]


def test_past_events_leave_out_what_was_over_before_they_are_asked() -> None:
    """Occurrences over before `since` are never under way from then on: left out, the
    answers are the same."""
    from floormesh.core.entity import Entity
    from floormesh.core.recorders import WIDGET_EVENT, WIDGET_EVENT_ENDED, EventRow
    from floormesh.live.replay import PastEvents

    def started(t: float, instance: str, expires: float | None) -> EventRow:
        data = {
            "widget": "agv-generic",
            "index": 0,
            "instance": instance,
            "entity_id": "agv-1",
            "source": None,
            "expires": at(expires).isoformat() if expires is not None else None,
        }
        return EventRow(at(t), WIDGET_EVENT, "agv-1", "agv", None, data)

    rows = [started(t, f"zone-{t}", t + 10) for t in range(0, 600, 20)]
    rows.append(started(100, "door", None))  # under way until it ends
    rows.append(EventRow(at(700), WIDGET_EVENT_ENDED, "agv-1", "agv", None, {"instance": "door"}))
    agv = Entity(id="agv-1", kind="agv", source="sim")
    every, later = PastEvents(rows), PastEvents(rows, since=at(400))

    for t in (400, 405, 415, 590, 650, 710):
        assert later.active(agv, "agv-1", at(t)) == every.active(agv, "agv-1", at(t)), t
    assert later.boundaries(at(400), at(800)) == every.boundaries(at(400), at(800))
    assert len(later.boundaries(at(0), at(800))) < len(every.boundaries(at(0), at(800)))

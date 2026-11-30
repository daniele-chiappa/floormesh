"""Analyses of a view's past (ADR-0023): stays in zones, roaming, doors and gates."""

from collections.abc import Callable

import pytest

from floormesh.core.events import DoorClosed, DoorEvent, DoorFault, DoorForced, DoorOpened
from floormesh.core.zones import ZoneEngine
from floormesh.live.analysis import Analyses, Analysis, AnalysisError
from floormesh.live.view import LiveView
from tests.live.conftest import DANGER, live_view
from tests.live.recorded import Recorded
from tests.support import at


@pytest.fixture
def site() -> Recorded:
    return Recorded()


async def analyse(
    site: Recorded, view: LiveView, since: float = 20, until: float = 200
) -> Analysis:
    return await Analyses(site.reader()).compute(view, site.replayer(view), at(since), at(until))


async def test_stays_count_whole_and_still_going(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=5, y=5)
    await site.at(10, "agv-1", "agv", x=15, y=5)  # into the press area, before the range
    await site.at(40, "agv-1", "agv", x=5, y=5)  # out: 30 s
    await site.at(100, "agv-1", "agv", x=15, y=5)  # in again, until the end
    await site.at(0, "fork-1", "forklift", x=5, y=5)
    await site.at(50, "fork-1", "forklift", x=15, y=5)  # not in the view
    result = await analyse(site, live_view(filters={"kinds": ["agv"]}))

    [zone] = result.zones
    assert (zone.zone, zone.name, zone.type) == ("press-area", "Press area", "danger")
    assert (zone.stays, zone.entities, zone.total) == (2, 1, 130)
    assert (zone.mean, zone.median, zone.longest) == (65, 65, 100)
    assert [(s.entity_id, s.entered, s.left, s.seconds) for s in result.stays] == [
        ("agv-1", at(10), at(40), 30),
        ("agv-1", at(100), None, 100),
    ]
    assert not result.truncated


async def test_a_restart_does_not_cut_a_stay(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=5, y=5)
    await site.at(30, "agv-1", "agv", x=15, y=5)
    site.zones = site.ingestor.zones = ZoneEngine([DANGER])  # a restart: zones forgotten
    await site.at(60, "agv-1", "agv", x=15.5, y=5)  # entered again, as the server sees it
    await site.at(90, "agv-1", "agv", x=5, y=5)  # left: since when, the server does not know
    result = await analyse(site, live_view())

    assert [(s.entered, s.left, s.seconds) for s in result.stays] == [(at(30), at(90), 60)]


async def test_roaming_pairs_and_ping_pongs(site: Recorded) -> None:
    def ap(name: str) -> dict[str, object]:
        return {"attributes": {"ap": name}}

    await site.at(0, "agv-1", "agv", x=5, y=5, **ap("AP-1"))
    await site.at(30, "agv-1", "agv", **ap("AP-2"))
    await site.at(45, "agv-1", "agv", **ap("AP-1"))  # back within 30 s: a ping-pong
    await site.at(150, "agv-1", "agv", **ap("AP-2"))  # much later: a roam
    await site.at(60, "agv-2", "agv", x=5, y=5, **ap("AP-2"))
    await site.at(70, "agv-2", "agv", **ap("AP-3"))
    await site.at(0, "p-1", "person", x=5, y=5, **ap("AP-1"))
    await site.at(80, "p-1", "person", **ap("AP-2"))  # people's phones are left out
    result = await analyse(site, live_view())

    assert [(p.a, p.b, p.roams, p.ping_pongs, p.entities) for p in result.roaming] == [
        ("AP-1", "AP-2", 3, 1, 1),
        ("AP-2", "AP-3", 1, 0, 1),
    ]
    assert result.ping_pong == 30


async def test_doors_opened_forced_stuck_and_how_long(site: Recorded) -> None:
    await site.at(0, "bay-1", "sectional_door", x=5, y=5)
    kinds: dict[str, Callable[..., DoorEvent]] = {
        "open": DoorOpened,
        "closed": DoorClosed,
        "forced": DoorForced,
        "fault": DoorFault,
    }
    for t, status in [
        (30, "open"),
        (60, "closed"),
        (70, "forced"),
        (80, "closed"),
        (90, "fault"),
        (150, "open"),  # open until the end
    ]:
        site.clock.now = at(t)
        event = kinds[status](
            ts=at(t), entity_id="bay-1", kind="sectional_door", status=status, previous=None
        )
        site.bus.publish(event)
        await site.settle()
    result = await analyse(site, live_view())

    [bay] = result.openings
    assert (bay.opening, bay.kind, bay.opened, bay.forced, bay.faults) == (
        "bay-1",
        "sectional_door",
        3,
        1,
        1,
    )
    assert (bay.open_seconds, bay.longest_open, bay.mean_open) == (90, 50, 30)


async def test_people_under_their_pseudonyms_and_ranges(site: Recorded) -> None:
    await site.at(0, "p-1", "person", x=5, y=5)
    await site.at(30, "p-1", "person", x=15, y=5)
    await site.at(60, "p-1", "person", x=5, y=5)
    anonymized = await analyse(site, live_view())
    hidden = await analyse(site, live_view("hidden"))

    [stay] = anonymized.stays
    assert stay.entity_id != "p-1"
    assert stay.seconds == 30
    assert hidden.stays == ()
    assert hidden.zones == ()
    analyses = Analyses(site.reader())
    view = live_view()
    with pytest.raises(AnalysisError, match="at most 24 hours"):
        await analyses.compute(view, site.replayer(view), at(0), at(25 * 3600))
    with pytest.raises(AnalysisError, match="ends before"):
        await analyses.compute(view, site.replayer(view), at(10), at(0))

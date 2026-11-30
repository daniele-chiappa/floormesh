"""Evacuations and their roll call (ADR-0028): present, arrived, missing, by place."""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
import shapely

from floormesh.alarms.evacuation import EvacuationService
from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import EvacuationEnded, EvacuationStarted
from floormesh.core.ingest import Ingestor
from floormesh.core.places import PlaceTree
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.mapping.navigation import Amenity
from floormesh.views.errors import ConflictError, NotFoundError
from tests.live.conftest import live_view
from tests.support import FakeClock, pos


def square(zone_id: str, x0: float, x1: float, **fields: Any) -> Zone:
    return Zone.model_validate(
        {"id": zone_id, "floor": "A1", "type": "area",
         "shape": ((x0, 0), (x1, 0), (x1, 20), (x0, 20)), **fields}
    )  # fmt: skip


ZONES = [
    square("assembly", 0, 20, level="department", name="Assembly"),
    square("paint", 20, 40, level="department", name="Paint shop"),
]


class Musters:
    """The yard's muster point, from x 50 to 60."""

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        return [Amenity("yard", "muster_point", "Yard", shapely.box(50, 0, 60, 20), (55, 10))]


class GroundMusters:
    """The yard's muster point on the ground floor (A1) only: none upstairs (A2)."""

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        return Musters().amenities(floor, kind) if floor == "A1" else []


class Site:
    def __init__(self, musters: object = None) -> None:
        self.clock = FakeClock()
        self.bus = EventBus()
        self.store = EntityStore()
        self.zones = ZoneEngine(ZONES)
        self.ingestor = Ingestor(store=self.store, bus=self.bus, zones=self.zones, clock=self.clock)
        self.tree = PlaceTree(ZONES)
        self.present: dict[str, str] = {}
        self.registry: dict[str, str] = {}
        """badge → name, as the registry of people has them (ADR-0041)."""
        self.since: dict[str, datetime] = {}
        self.checked_out: list[tuple[str, str | None]] = []
        self.service = EvacuationService(
            self.bus,
            self.store,
            musters or Musters(),  # type: ignore[arg-type]
            present=lambda: self.present,
            places_of=lambda entity_id: self.tree.holding(self.zones.membership(entity_id)),
            places=lambda: self.tree,
            names=self.registry.get,
            clocked_in=self.since.get,
            check_out=lambda badge, actor: self.checked_out.append((badge, actor)),
            clock=self.clock,
        )
        self.heard = self.bus.subscribe(EvacuationStarted, EvacuationEnded, name="test")

    def put(
        self, entity_id: str, x: float, kind: str = "person", floor: str = "A1", **attributes: Any
    ) -> None:
        self.ingestor.ingest(
            EntityPatch.model_validate(
                {"id": entity_id, "source": "sim", "kind": kind, "position": pos(x, 5, floor=floor),
                 "attributes": attributes}
            )
        )  # fmt: skip


@pytest.fixture
def site() -> Site:
    site = Site()
    site.put("TC-A", 1, kind="time_clock")  # the assembly's clock
    site.put("TC-P", 21, kind="time_clock")  # the paint shop's
    for n, (badge, clock, x) in enumerate(
        [("B-1", "TC-A", 5), ("B-2", "TC-A", 6), ("B-3", "TC-P", 25)], start=1
    ):
        site.present[badge] = clock
        site.put(f"op-{n}", x, badge=badge, name=f"Operator {n}")
    return site


def lines(status: Any) -> dict[str, tuple[int, int, int]]:
    return {line.place: (line.present, line.arrived, line.missing) for line in status.roll_call}


def test_the_roll_call_counts_who_reached_a_muster_point(site: Site) -> None:
    view = replace(live_view(), can_call_evacuation=True)
    assert not site.service.status(view_grant(view)).active
    site.service.start("Operator", note="drill")
    [started] = site.heard.drain()
    assert isinstance(started, EvacuationStarted)
    assert (started.present, started.note) == (3, "drill")
    with pytest.raises(ConflictError):
        site.service.start("Operator")
    status = site.service.status(view_grant(view))
    assert (status.active, status.can_call) == (True, True)
    assert lines(status) == {"all": (3, 0, 3), "assembly": (2, 0, 2), "paint": (1, 0, 1)}
    assert status.people is None  # counts only: this view does not show people as they are

    site.put("op-1", 55)  # at the muster point
    site.put("op-3", 52)
    site.service.step()
    site.put("op-1", 10)  # gone back in: arrived all the same
    site.service.step()
    assert lines(site.service.status(view_grant(view))) == {
        "all": (3, 2, 1),
        "assembly": (2, 1, 1),
        "paint": (1, 1, 0),
    }
    full = site.service.status(view_grant(replace(view, persons="full")))
    assert full.people is not None
    missing = [(p.badge, p.name, p.places) for p in full.people if not p.arrived]
    assert missing == [("B-2", "Operator 2", ("assembly",))]

    site.put("op-2", 58)
    site.service.end("Operator")
    [ended] = site.heard.drain()
    assert isinstance(ended, EvacuationEnded)
    assert (ended.arrived, ended.missing) == (3, 0)
    over = site.service.status(view_grant(view))
    assert not over.active
    assert over.ended_at is not None
    with pytest.raises(ConflictError):
        site.service.end("Operator")


def test_the_roll_call_names_people_by_the_registry_then_by_their_entities(site: Site) -> None:
    site.present["B-9"] = "TC-P"  # clocked in, but not tracked
    site.registry.update({"B-9": "Laura Villa", "B-1": "Giulia Rossi"})
    site.service.start("Operator")
    full = site.service.status(view_grant(replace(live_view(), persons="full")))
    assert full.people is not None
    assert {p.badge: p.name for p in full.people} == {
        "B-1": "Giulia Rossi",  # the registry's, rather than the entity's
        "B-2": "Operator 2",
        "B-3": "Operator 3",
        "B-9": "Laura Villa",
    }


def view_grant(view: Any) -> Any:
    from floormesh.live.access import Grant

    return Grant(view=view, revision=1, map_versions={})


def test_badges_of_a_time_clock_gone_are_not_called(site: Site) -> None:
    site.present["B-9"] = "TC-OLD"  # clocked in at a clock since taken off the maps
    site.service.start("Operator")
    [started] = site.heard.drain()
    assert isinstance(started, EvacuationStarted)
    assert started.present == 3


def test_a_person_counted_but_not_inside_is_checked_out_by_hand(site: Site) -> None:
    # Who runs the evacuation sees when each one clocked in, and takes out of the
    # roll call someone who clocked in yesterday and never out.
    site.since.update(
        {"B-1": site.clock() - timedelta(hours=1), "B-3": site.clock() - timedelta(days=1)}
    )
    view = replace(live_view(), can_call_evacuation=True, persons="full")
    with pytest.raises(ConflictError):
        site.service.check_out("B-3", "Coordinator")  # no evacuation under way
    site.service.start("Coordinator")
    people = site.service.status(view_grant(view)).people
    assert people is not None
    assert {p.badge: p.clocked_in_at for p in people} == {
        "B-1": site.since["B-1"],
        "B-2": None,  # the clock-in is not known
        "B-3": site.since["B-3"],
    }

    site.service.check_out("B-3", "Coordinator")

    assert site.checked_out == [("B-3", "Coordinator")]
    assert lines(site.service.status(view_grant(view))) == {
        "all": (2, 0, 2),
        "assembly": (2, 0, 2),
    }
    with pytest.raises(NotFoundError):
        site.service.check_out("B-3", "Coordinator")  # out already
    site.put("op-1", 55)  # at the muster point
    site.service.step()
    with pytest.raises(ConflictError):
        site.service.check_out("B-1", "Coordinator")  # arrived: inside the count for good


def test_people_come_down_to_the_muster_point_and_the_missing_are_found_by_floor() -> None:
    """ADR-0065: a muster point on another floor counts; the roll call says on which floor
    those missing were seen last, by name to who sees people as they are."""
    site = Site(GroundMusters())
    site.put("TC-A", 1, kind="time_clock")
    for badge, x, floor in (("B-1", 5, "A2"), ("B-2", 6, "A1"), ("B-3", 7, "A2")):
        site.present[badge] = "TC-A"
        site.put(f"op-{badge[-1]}", x, floor=floor, badge=badge, name=f"Operator {badge[-1]}")
    site.present["B-4"] = "TC-A"  # clocked in, not seen: no badge tracked
    both = replace(live_view(floors=frozenset({"A1", "A2"})), persons="full")
    site.service.start("Coordinator")

    site.put("op-3", 55, floor="A2")  # above the yard, upstairs: not there
    site.put("op-1", 55)  # came down, into the yard
    site.service.step()

    status = site.service.status(view_grant(both))
    assert lines(status)["all"] == (4, 1, 3)
    assert [(line.floor, line.missing) for line in status.missing_on] == [
        ("A1", 1), ("A2", 1), (None, 1),
    ]  # fmt: skip
    assert status.people is not None
    assert [(p.badge, p.arrived, p.floor) for p in status.people] == [
        ("B-1", True, "A1"),
        ("B-2", False, "A1"),
        ("B-3", False, "A2"),
        ("B-4", False, None),
    ]
    ground = site.service.status(view_grant(live_view()))  # A1 only, counts only
    assert [(line.floor, line.missing) for line in ground.missing_on] == [("A1", 1), (None, 2)]
    assert ground.people is None

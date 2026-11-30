from datetime import timedelta

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ZoneEntered, ZoneExited
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from tests.support import FakeClock, at, pos

# Two overlapping zones on A1 and one on B2. The danger zone has a hole.
DANGER = Zone(
    id="danger-1",
    floor="A1",
    type="danger",
    shape=((0, 0), (10, 0), (10, 10), (0, 10)),
    holes=(((4, 4), (6, 4), (6, 6), (4, 6)),),
)
PICKING = Zone(id="picking", floor="A1", type="picking", shape=((8, 0), (20, 0), (20, 10), (8, 10)))
UPSTAIRS = Zone(id="b2-dock", floor="B2", type="dock", shape=((0, 0), (10, 0), (10, 10), (0, 10)))


@pytest.fixture
def engine() -> ZoneEngine:
    return ZoneEngine([DANGER, PICKING, UPSTAIRS])


def ids(zones: tuple[Zone, ...]) -> list[str]:
    return [zone.id for zone in zones]


class TestLocate:
    @pytest.mark.parametrize(
        ("x", "y", "expected"),
        [
            (2, 2, {"danger-1"}),
            (9, 5, {"danger-1", "picking"}),
            (15, 5, {"picking"}),
            (30, 5, set()),
            (5, 5, set()),  # inside the hole
            (0, 5, {"danger-1"}),  # on the boundary counts as inside
            (4, 5, {"danger-1"}),  # on the hole's boundary is still in the zone
        ],
    )
    def test_membership(self, engine: ZoneEngine, x: float, y: float, expected: set[str]) -> None:
        assert engine.locate(pos(x, y)) == expected

    def test_floors_are_independent(self, engine: ZoneEngine) -> None:
        assert engine.locate(pos(2, 2, floor="B2")) == {"b2-dock"}
        assert engine.locate(pos(2, 2, floor="C3")) == set()

    def test_no_position_means_no_zone(self, engine: ZoneEngine) -> None:
        assert engine.locate(None) == set()


class TestTransitions:
    def test_entering_moving_between_and_leaving(self, engine: ZoneEngine) -> None:
        first = engine.update("agv-1", pos(30, 5))
        assert not first

        entered = engine.update("agv-1", pos(15, 5))
        assert ids(entered.entered) == ["picking"]
        assert entered.exited == ()

        overlap = engine.update("agv-1", pos(9, 5))
        assert ids(overlap.entered) == ["danger-1"]
        assert overlap.exited == ()

        crossing = engine.update("agv-1", pos(2, 2))
        assert crossing.entered == ()
        assert ids(crossing.exited) == ["picking"]

        assert not engine.update("agv-1", pos(3, 2))  # still in the same zone
        assert engine.membership("agv-1") == {"danger-1"}

    def test_changing_floor_leaves_and_enters(self, engine: ZoneEngine) -> None:
        engine.update("agv-1", pos(2, 2))

        transition = engine.update("agv-1", pos(2, 2, floor="B2"))

        assert ids(transition.exited) == ["danger-1"]
        assert ids(transition.entered) == ["b2-dock"]

    def test_losing_the_position_leaves_every_zone(self, engine: ZoneEngine) -> None:
        engine.update("agv-1", pos(9, 5))

        transition = engine.update("agv-1", None)

        assert ids(transition.exited) == ["danger-1", "picking"]
        assert engine.membership("agv-1") == set()

    def test_forget_returns_the_zones_left(self, engine: ZoneEngine) -> None:
        engine.update("agv-1", pos(9, 5))

        left = engine.forget("agv-1")
        assert ids(left.exited) == ["danger-1", "picking"]
        assert left.since == {"danger-1": at(0), "picking": at(0)}  # when the stays began
        assert engine.forget("agv-1").exited == ()


def seen(x: float, y: float, t: float):  # type: ignore[no-untyped-def]
    """A position measured and received at `at(t)`."""
    return pos(x, y, t=t)


class TestHysteresis:
    """An edge's jitter no longer enters and leaves a zone again and again."""

    def test_an_entity_inside_leaves_only_beyond_the_exit_margin(self) -> None:
        engine = ZoneEngine([PICKING.model_copy(update={"exit_margin": 0.5})])
        assert ids(engine.update("agv-1", seen(8.1, 5, 0)).entered) == ["picking"]

        # Jitter across the edge at x = 8: still inside while within half a metre.
        for t, x in enumerate((7.9, 8.05, 7.6, 7.8), start=1):
            assert not engine.update("agv-1", seen(x, 5, t))
        assert engine.membership("agv-1") == {"picking"}
        left = engine.update("agv-1", seen(7.4, 5, 5))
        assert ids(left.exited) == ["picking"]
        assert left.since == {"picking": at(0)}
        # Coming back: entering is at the edge itself, not within the margin.
        assert not engine.update("agv-1", seen(7.8, 5, 6))
        assert ids(engine.update("agv-1", seen(8.0, 5, 7)).entered) == ["picking"]

    def test_a_short_visit_is_no_visit(self) -> None:
        engine = ZoneEngine([PICKING.model_copy(update={"min_dwell": 3})])
        assert not engine.update("agv-1", seen(9, 5, 0))  # arriving
        assert not engine.update("agv-1", seen(9, 6, 2))
        assert not engine.update("agv-1", seen(30, 5, 2.5))  # gone before 3 s: no events
        assert engine.membership("agv-1") == set()

        assert not engine.update("agv-1", seen(9, 5, 10))
        entered = engine.update("agv-1", seen(9, 6, 13))  # stayed 3 s: entered when it came
        assert ids(entered.entered) == ["picking"]
        assert entered.since == {"picking": at(10)}
        assert engine.membership("agv-1") == {"picking"}

    def test_entries_are_confirmed_for_entities_that_stop_reporting(self) -> None:
        engine = ZoneEngine([PICKING.model_copy(update={"min_dwell": 3})])
        engine.update("cart-1", seen(9, 5, 0))  # then nothing: it stands there

        assert engine.confirm(at(2)) == {}
        due = engine.confirm(at(3))
        assert list(due) == ["cart-1"]
        assert ids(due["cart-1"].entered) == ["picking"]
        assert due["cart-1"].since == {"picking": at(0)}
        assert engine.membership("cart-1") == {"picking"}
        assert engine.confirm(at(10)) == {}

    def test_the_ingestor_publishes_when_stays_began_and_ended(self) -> None:
        clock = FakeClock()
        bus = EventBus()
        subscription = bus.subscribe(ZoneEntered, ZoneExited)
        zones = ZoneEngine([PICKING.model_copy(update={"min_dwell": 2})])
        ingestor = Ingestor(store=EntityStore(), bus=bus, zones=zones, clock=clock)

        def report(x: float, t: float) -> None:
            clock.now = at(t)
            patch = {"id": "p-1", "source": "sim", "kind": "person", "position": pos(x, 5, t=t)}
            ingestor.ingest(EntityPatch.model_validate(patch))

        report(9, 0)
        clock.now = at(2.5)
        assert ingestor.confirm_zones() == 1
        report(9.5, 3)
        report(30, 11)
        events = subscription.drain()

        assert [(e.type, e.ts) for e in events] == [
            ("zone.entered", at(0)),
            ("zone.exited", at(11)),
        ]
        exited = events[1]
        assert isinstance(exited, ZoneExited)
        assert exited.since == at(0)
        assert exited.ts - exited.since == timedelta(seconds=11)  # how long it stayed


class TestSetZones:
    def test_memberships_in_removed_zones_are_dropped_silently(self, engine: ZoneEngine) -> None:
        engine.update("agv-1", pos(9, 5))

        engine.set_zones([PICKING])

        assert engine.membership("agv-1") == {"picking"}
        assert ids(engine.zones) == ["picking"]
        assert not engine.update("agv-1", pos(9, 6))

    def test_duplicate_ids_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="duplicate zone id 'picking'"):
            ZoneEngine([PICKING, PICKING])

    def test_self_intersecting_outlines_are_rejected(self) -> None:
        bowtie = Zone(
            id="bowtie", floor="A1", type="danger", shape=((0, 0), (4, 4), (4, 0), (0, 4))
        )

        with pytest.raises(ValueError, match="invalid outline: Self-intersection"):
            ZoneEngine([bowtie])

    def test_zone_ref_carries_type_and_name(self) -> None:
        zone = Zone(
            id="z", floor="A1", type="danger", name="Press area", shape=((0, 0), (1, 0), (0, 1))
        )

        assert zone.ref().model_dump() == {"id": "z", "type": "danger", "name": "Press area"}

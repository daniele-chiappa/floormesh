"""Elevator cars (ADR-0064): placed in their shafts on the floor they are at, the landing
door of the floor they are level with opening with their doors."""

import math
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import DoorEvent, DoorOpened
from floormesh.core.history import HistoryPolicy, HistoryRecorder, InMemoryHistorySink
from floormesh.core.ingest import Ingestor
from floormesh.core.openings import OpeningSource
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.primitives import OpeningPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.openings.elevators import RIDING, RIDING_IN, ElevatorService, shafts_of
from floormesh.openings.service import OpeningService
from tests.mapping.test_verticals import (
    THREE,
    building,
    collection,
    line,
    manifest,
    polygon,
    shaft,
    three_floors,
)
from tests.support import FakeClock


def scenes(**properties: Any) -> list[FloorScene]:
    """The test building's three floors, an elevator from F0 to F2: its shaft 2 m square
    from (15, 8) to (17, 10), its landing doors on its south side."""
    site = SitePipeline().build(THREE, three_floors(shaft(to="F2", **properties)))
    return [floor.scene for floor in site.floors.values()]


def car_of(entity: Entity) -> dict[str, Any]:
    """What the server says of a car."""
    return cast(dict[str, Any], entity.attributes["car"])


class Site:
    def __init__(self, floors: list[FloorScene]) -> None:
        self.clock = FakeClock()
        self.bus = EventBus()
        self.store = EntityStore()
        self.elevators = ElevatorService(self.store)
        self.elevators.set_shafts(shafts_of(floors))
        self.ingestor = Ingestor(
            store=self.store, bus=self.bus, zones=ZoneEngine(), clock=self.clock,
            places=self.elevators.place,
        )  # fmt: skip
        self.events = self.bus.subscribe(DoorEvent, name="test")
        self.openings = OpeningService(
            self.ingestor, self.bus, clock=self.clock, elevators=self.elevators
        )
        self.openings.set_openings(
            p for scene in floors for p in scene.primitives if isinstance(p, OpeningPrimitive)
        )

    def car(self, floor: str = "F0", z: float = 0.0, **attributes: Any) -> Entity:
        patch = EntityPatch.model_validate(
            {
                "id": "car-1",
                "source": "sim",
                "kind": "elevator",
                "position": {"x": 0, "y": 0, "z": z, "floor": floor, "ts_source": self.clock()},
                "attributes": {"elevator": "lift", **attributes},
            }
        )
        self.clock.advance(0.5)
        result = self.ingestor.ingest(patch)
        assert result.entity is not None
        self.openings.step()
        return result.entity

    def doors(self) -> dict[str, str | None]:
        return {
            floor: entity.status
            for floor in ("F0", "F1", "F2")
            if (entity := self.store.get(f"lift:door:{floor}")) is not None
        }


def test_a_car_is_placed_on_the_floor_it_is_at_in_the_middle_of_its_shaft() -> None:
    site = Site(scenes())

    car = site.car("F0", 4.5)

    assert car.position is not None
    assert (car.position.floor, car.position.z) == ("F1", 1.0)  # 1 m above F1, at 3.5
    assert (car.position.x, car.position.y) == (16.0, 9.0)
    assert car.position.theta == pytest.approx(-math.pi / 2)  # facing out of its door
    # Inside its walls, 0.2 m thick, 5 cm from them.
    assert car_of(car) == {
        "size": [1.5, 1.5, 2.3], "plan": [1.5, 1.5], "door": 0.9, "leaf": 0.0, "level": None,
    }  # fmt: skip

    # Level with a floor: reported from any floor of its shaft, on the one it is at.
    up = site.car("F1", 3.5)
    assert up.position is not None
    assert up.position.floor == "F2"
    level = site.car("F2", -7, doors=0.5)
    assert level.position is not None
    assert (level.position.floor, level.position.z) == ("F0", 0)
    assert (car_of(level)["level"], car_of(level)["leaf"]) == ("F0", 0.225)
    # A centimetre short of F1 is level with F1, not 3.49 m above F0.
    near = site.car("F0", 3.49)
    assert near.position is not None
    assert (near.position.floor, near.position.z) == ("F1", -0.01)
    assert car_of(near)["level"] == "F1"


def test_a_floor_it_passes_by_is_none_of_its_own() -> None:
    site = Site(scenes(serves=["F0", "F2"]))

    car = site.car("F0", 3.5)

    assert car.position is not None
    assert (car.position.floor, car.position.z) == ("F0", 3.5)
    assert car_of(car)["level"] is None


def test_what_is_no_car_of_a_shaft_stays_as_it_is() -> None:
    site = Site(scenes())
    when = datetime(2026, 10, 25, tzinfo=UTC)
    position = {"x": 1, "y": 2, "z": 3, "floor": "F0", "ts_source": when}
    for kind, attributes in (("elevator", {"elevator": "nowhere"}), ("agv", {"elevator": "lift"})):
        patch = EntityPatch.model_validate(
            {"id": f"x-{kind}", "source": "sim", "kind": kind, "position": position,
             "attributes": attributes}
        )  # fmt: skip
        entity = site.ingestor.ingest(patch).entity
        assert entity is not None
        assert entity.position is not None
        assert (entity.position.x, entity.position.y, entity.position.z) == (1, 2, 3)
        assert "car" not in entity.attributes


def test_the_landing_door_of_the_floor_it_is_level_with_opens_with_its_doors() -> None:
    site = Site(scenes())
    assert site.doors() == {"F0": None, "F1": None, "F2": None}  # no car: nothing drives them

    site.car("F0", 3.5, doors=0)
    assert site.doors() == {"F0": "closed", "F1": "closed", "F2": "closed"}
    site.events.drain()

    site.car("F0", 3.5, doors=0.5)
    assert site.doors() == {"F0": "closed", "F1": "opening", "F2": "closed"}
    site.car("F0", 3.5, doors=1)
    site.car("F0", 3.5, doors=1)
    assert site.doors() == {"F0": "closed", "F1": "open", "F2": "closed"}
    door = site.store.get("lift:door:F1")
    assert door is not None
    assert door.attributes["openness"] == 1
    opened = [e.entity_id for e in site.events.drain() if isinstance(e, DoorOpened)]
    assert opened == ["lift:door:F1"]

    # Off it goes, its doors closed: between floors, every landing door is closed.
    site.car("F0", 3.5, doors=0)
    site.car("F0", 5, doors=0)
    site.car("F0", 5, doors=0)
    assert site.doors() == {"F0": "closed", "F1": "closed", "F2": "closed"}
    # Doors open between floors (a fault, or a test): no landing door opens.
    site.car("F0", 5, doors=1)
    assert site.doors() == {"F0": "closed", "F1": "closed", "F2": "closed"}


def test_a_car_gone_leaves_its_landing_doors_to_nothing() -> None:
    site = Site(scenes())
    site.car("F0", 0, doors=1)
    site.car("F0", 0, doors=1)
    assert site.doors()["F0"] == "open"

    site.ingestor.remove("car-1", source="sim")
    site.openings.step()

    assert site.doors() == {"F0": None, "F1": None, "F2": None}


def test_a_landing_door_with_devices_of_its_own_follows_them() -> None:
    contacts = (OpeningSource(entity="LIFT-CONTACT", role="contact"),)
    floors = [
        scene.model_copy(
            update={
                "primitives": tuple(
                    p.model_copy(update={"sources": contacts})
                    if isinstance(p, OpeningPrimitive) and p.floor == "F2"
                    else p
                    for p in scene.primitives
                )
            }
        )
        for scene in scenes()
    ]
    site = Site(floors)
    contact = EntityPatch.model_validate(
        {"id": "LIFT-CONTACT", "source": "sim", "kind": "contact",
         "attributes": {"contact": "open"}}
    )  # fmt: skip
    site.ingestor.ingest(contact)
    site.car("F0", 0, doors=0)

    assert site.doors() == {"F0": "closed", "F1": "closed", "F2": "open"}


def rider(site: Site, floor: str, x: float, y: float, z: float = 0.0, who: str = "agv-1") -> Entity:
    """Where a vehicle's source says it is: on a floor, `z` 0 unless it says."""
    position = {"x": x, "y": y, "z": z, "floor": floor, "ts_source": site.clock()}
    patch = EntityPatch.model_validate(
        {"id": who, "source": "fleet", "kind": "agv", "position": position}
    )
    site.clock.advance(0.5)
    result = site.ingestor.ingest(patch)
    assert result.entity is not None
    assert result.entity.position is not None
    return result.entity


def where(entity: Entity) -> tuple[str, float]:
    assert entity.position is not None
    return entity.position.floor, entity.position.z


class TestRiders:
    """Who rides a car (iteration 21, ADR-0068): its car at (16, 9), 1.5 m square."""

    def test_a_vehicle_rides_the_car_it_got_on_and_gets_off_where_it_goes(self) -> None:
        site = Site(scenes())
        site.car("F0", 0.0, doors=1)

        assert RIDING not in rider(site, "F0", 16, 7).attributes  # before the landing door
        aboard = rider(site, "F0", 16, 9)
        assert (aboard.attributes[RIDING], where(aboard)) == ("car-1", ("F0", 0))
        assert aboard.attributes[RIDING_IN] == "car"
        site.car("F0", 2.0)  # its doors closed, going up
        going = rider(site, "F0", 16.1, 9)  # its source still on F0's map
        assert going.position is not None
        assert (where(going), going.position.x) == (("F0", 2.0), 16.1)
        site.car("F0", 4.5)
        assert where(rider(site, "F0", 16.1, 9)) == ("F1", 1.0)  # past F1
        site.car("F0", 7.0, doors=1)  # level with F2, open
        there = rider(site, "F2", 16, 9)  # its source on F2's map now
        assert (there.attributes[RIDING], where(there)) == ("car-1", ("F2", 0))
        off = rider(site, "F2", 16, 6.5)
        assert RIDING not in off.attributes
        assert RIDING_IN not in off.attributes  # out: neither
        assert where(off) == ("F2", 0)

    async def test_the_history_keeps_the_ride(self) -> None:
        site = Site(scenes())
        kept = InMemoryHistorySink()
        site.ingestor.history = HistoryRecorder(
            kept, HistoryPolicy(min_distance=0.0), clock=site.clock
        )
        site.car("F0", 0.0)
        for z in (0.0, 2.0, 4.5, 7.0):
            site.car("F0", z)
            rider(site, "F0", 16, 9)  # its source never knew

        await site.ingestor.history.flush()

        rides = [(s.position.floor, s.position.z) for s in kept.samples if s.entity_id == "agv-1"]
        assert rides == [("F0", 0), ("F0", 2.0), ("F1", 1.0), ("F2", 0)]

    def test_no_one_gets_in_a_car_on_another_floor(self) -> None:
        site = Site(scenes())
        site.car("F0", 7.0)  # up at F2

        under = rider(site, "F0", 16, 9)  # where the car is on F0, were it there

        assert RIDING not in under.attributes
        assert where(under) == ("F0", 0)

    def test_one_whose_source_says_how_high_it_is_is_never_placed(self) -> None:
        # A simulated person takes elevators of its own (ADR-0065); so does a 3D tag. It is
        # only `riding` a car it is in at the car's height (step 8: a simulator's car).
        site = Site(scenes())
        site.car("F0", 0.0)
        rider(site, "F1", 5, 5, z=1.2, who="p-1")  # on the stairs, its source says

        inside = rider(site, "F0", 16, 9, who="p-1")
        site.car("F0", 2.0)
        left = rider(site, "F0", 16, 9, who="p-1")  # the car went: it did not take it
        along = rider(site, "F0", 16, 9, z=2.1, who="p-1")  # in it, as its source says
        above = rider(site, "F0", 16, 9, z=2.5, who="p-1")

        assert (inside.attributes.get(RIDING), where(inside)) == ("car-1", ("F0", 0))
        assert (RIDING in left.attributes, where(left)) == (False, ("F0", 0))
        assert (along.attributes.get(RIDING), where(along)) == ("car-1", ("F0", 2.1))
        assert RIDING not in above.attributes  # 50 cm above the car's floor: not in it

    def test_a_patch_that_does_not_say_where_it_is_leaves_it_where_it_was_placed(self) -> None:
        site = Site(scenes())
        site.car("F0", 0.0)
        rider(site, "F0", 16, 9)
        site.car("F0", 2.0)
        rider(site, "F0", 16, 9)

        patch = EntityPatch.model_validate(
            {"id": "agv-1", "source": "fleet", "attributes": {"battery": 50}}
        )
        stored = site.ingestor.ingest(patch).entity

        assert stored is not None
        assert (where(stored), stored.attributes[RIDING]) == (("F0", 2.0), "car-1")
        assert stored.attributes[RIDING_IN] == "car"
        assert where(rider(site, "F0", 16, 9)) == ("F0", 2.0)  # and it rides on

    def test_in_a_shaft_without_a_car_it_rides_the_shaft_from_map_to_map(self) -> None:
        site = Site(scenes())  # no car reported: a VDA 5050 fleet's lift, say

        aboard = rider(site, "F0", 16, 9)
        up = rider(site, "F2", 16, 9)  # on F2's map: clients take it up the shaft
        off = rider(site, "F2", 16, 6.5)

        assert (aboard.attributes[RIDING], where(aboard)) == ("lift", ("F0", 0))
        assert aboard.attributes[RIDING_IN] == "shaft"  # no car: its shaft
        assert (up.attributes[RIDING], where(up)) == ("lift", ("F2", 0))
        assert RIDING not in off.attributes


def on(found: tuple[str, float], floor: str, z: float) -> bool:
    """Whether one is on `floor`, about `z` above it."""
    return found[0] == floor and math.isclose(found[1], z, abs_tol=0.01)


class TestFlights:
    """Who is on stairs or a ramp (iteration 21): a ramp from L0 up 0.5 m to L1, 12 m long
    from (2, 6) to (14, 6), 1.5 m wide; L1's floor only east of it, from x 14."""

    @staticmethod
    def site() -> Site:
        ramp = line([[2, 6], [14, 6]], layer="ramps", generator="ramp", id="ramp", to="L1")
        east = polygon([[14, 0], [20, 0], [20, 12], [14, 12]], layer="floor", generator="floor",
                       id="east")  # fmt: skip
        built = SitePipeline().build(
            manifest(("L0", 0.0), ("L1", 0.5)),
            {"sketch/L0.geojson": collection(building("L0"), ramp),
             "sketch/L1.geojson": collection(east)},
        )  # fmt: skip
        return Site([floor.scene for floor in built.floors.values()])

    def test_one_on_a_ramp_is_as_high_as_it_is_there(self) -> None:
        site = self.site()

        assert on(where(rider(site, "L0", 8, 6)), "L0", 0.25)
        assert on(where(rider(site, "L0", 2, 6.5)), "L0", 0)
        assert where(rider(site, "L0", 8, 9)) == ("L0", 0)  # beside it
        assert RIDING not in rider(site, "L0", 8, 6).attributes

    def test_one_whose_map_is_still_the_floor_above_is_on_the_ramp_below_it(self) -> None:
        site = self.site()

        # A vehicle coming down, its map still L1's, past L1's floor: on the ramp.
        assert on(where(rider(site, "L1", 8, 6)), "L0", 0.25)
        assert on(where(rider(site, "L1", 13.9, 6)), "L0", 0.5)
        assert where(rider(site, "L1", 16, 6)) == ("L1", 0)  # on L1's own floor

    def test_one_whose_source_says_how_high_is_left_as_it_says(self) -> None:
        site = self.site()

        assert where(rider(site, "L0", 8, 6, z=0.3, who="person-1")) == ("L0", 0.3)
        assert where(rider(site, "L0", 9, 6, who="person-1")) == ("L0", 0)  # never placed

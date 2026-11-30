"""How people and vehicles get about a map (iteration 21, ADR-0066)."""

from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.editing.presets import all_presets
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.journeys import WALK
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.navigation import CLEARANCE
from floormesh.mapping.profiles import (
    BUILT_IN,
    capacity,
    fits,
    profiles,
    refusal,
    rides,
    takes_ramp,
    vehicles,
)
from floormesh.mapping.stairs import SLOPE_MAX
from tests.mapping.test_verticals import THREE, by_id, shaft, three_floors

AGV = Profile(id="agv", name="Tugger", width=0.8, length=1.2)
"""Margin 0.1 m a side: 1.0 by 1.4 m with it."""


def site(**said: Any) -> SiteManifest:
    return SiteManifest.model_validate({"site": "profiles", "floors": [{"id": "F0"}], **said})


class TestBuiltIn:
    def test_people_walk_as_journeys_always_had_them(self) -> None:
        person, wheelchair = BUILT_IN

        assert (person.id, wheelchair.id) == ("person", "wheelchair")
        for walker in BUILT_IN:
            assert walker.kind == "person"
            assert walker.pace == WALK
            assert walker.reach == CLEARANCE
            assert walker.margin == 0
            assert walker.goes_on == ("walkway", "amenity")
        assert person.takes_stairs
        assert person.steepest is None
        # `avoid: [stairs]`: no steps, and no ramp steeper than people in wheelchairs take.
        assert not wheelchair.takes_stairs
        assert wheelchair.steepest == SLOPE_MAX

    def test_the_editor_and_agents_have_them(self) -> None:
        assert all_presets().profiles == BUILT_IN

    def test_a_map_has_no_vehicles_unless_it_says(self) -> None:
        assert list(profiles()) == ["person", "wheelchair"]
        assert vehicles(None) == ()
        assert vehicles(site()) == ()


class TestAMapsOwn:
    def test_a_map_adds_its_vehicles_and_has_its_version_of_a_built_in(self) -> None:
        slow = {"id": "person", "kind": "person", "speed": 0.9}
        found = profiles(site(profiles=[AGV.model_dump(exclude_none=True), slow]))

        assert list(found) == ["person", "wheelchair", "agv"]
        assert found["person"].pace == 0.9
        assert vehicles(site(profiles=[AGV.model_dump(exclude_none=True)])) == (AGV,)

    def test_a_vehicle_has_the_defaults_of_vehicles(self) -> None:
        assert AGV.kind == "vehicle"
        assert AGV.pace == 1.0
        assert AGV.steepest == 0.05
        assert not AGV.takes_stairs
        assert AGV.margin == 0.1
        assert AGV.reach == pytest.approx(0.5)
        assert AGV.goes_on == ("agv",)

    def test_a_vehicle_says_its_own(self) -> None:
        robot = Profile(
            id="robot", width=0.6, length=0.7, speed=1.5, max_slope=0.03, clearance=0.05,
            lanes=("robot", "walkway"),
        )  # fmt: skip

        assert (robot.pace, robot.steepest, robot.margin) == (1.5, 0.03, 0.05)
        assert robot.reach == pytest.approx(0.35)
        assert robot.goes_on == ("robot", "walkway")

    @pytest.mark.parametrize(
        ("said", "message"),
        [
            ({"id": "cart"}, "needs its width and length"),
            ({"id": "cart", "width": 1}, "needs its width and length"),
            ({"id": "cart", "width": 1, "length": 2, "stairs": True}, "do not take stairs"),
            ({"id": "cart", "width": 1, "length": 2, "lanes": []}, "at least 1 item"),
            ({"id": "cart", "width": 1, "length": 2, "max_slope": 0}, "greater than 0"),
            ({"id": "guest", "kind": "person", "width": 0.6}, "width is for vehicles"),
            ({"id": "guest", "kind": "person", "lanes": ["walkway"]}, "lanes is for vehicles"),
        ],
    )
    def test_what_a_profile_cannot_say(self, said: dict[str, Any], message: str) -> None:
        with pytest.raises(ValidationError, match=message):
            Profile.model_validate(said)

    def test_two_profiles_of_one_id_are_refused(self) -> None:
        agv = AGV.model_dump(exclude_none=True)

        with pytest.raises(ValidationError, match="duplicate profile"):
            site(profiles=[agv, agv])


class TestBetweenFloors:
    @pytest.mark.parametrize(
        ("use", "person", "vehicle"),
        [
            ("both", True, True),
            ("people", True, False),
            ("goods", False, True),
            ("lift", True, True),  # unknown: both, as the build reads it
        ],
    )
    def test_who_rides_an_elevator(self, use: str, person: bool, vehicle: bool) -> None:
        assert rides(BUILT_IN[0], use) is person
        assert rides(BUILT_IN[1], use) is person
        assert rides(AGV, use) is vehicle

    @pytest.mark.parametrize(
        ("car", "door", "fit"),
        [
            ((1.4, 1.0), 1.0, True),  # just: 1.2 + 0.2 deep, 0.8 + 0.2 wide
            ((2.1, 1.1), None, True),  # no door to go through
            ((1.39, 1.0), 1.0, False),  # too short
            ((1.4, 0.99), 1.0, False),  # too narrow
            ((2.1, 1.6), 0.9, False),  # the door too narrow
        ],
    )
    def test_whether_a_vehicle_gets_into_a_car(
        self, car: tuple[float, float], door: float | None, fit: bool
    ) -> None:
        assert fits(AGV, car, door) is fit
        assert fits(BUILT_IN[0], car, door)  # people always do

    @pytest.mark.parametrize(
        ("slope", "width", "agv", "wheelchair"),
        [
            (0.04, 1.5, True, True),
            (0.05, 1.0, True, True),  # just: as steep, as wide with its margins
            (0.06, 1.5, False, True),
            (0.05, 0.99, False, True),
            (0.09, 1.5, False, False),
        ],
    )
    def test_who_takes_a_ramp(
        self, slope: float, width: float, agv: bool, wheelchair: bool
    ) -> None:
        assert takes_ramp(AGV, slope, width) is agv
        assert takes_ramp(BUILT_IN[1], slope, width) is wheelchair
        assert takes_ramp(BUILT_IN[0], 0.5, 0.6)  # who takes stairs takes any ramp

    @pytest.mark.parametrize(("area", "people"), [(2.25, 11), (1.0, 5), (1.54, 7), (0.05, 1)])
    def test_how_many_people_a_car_carries(self, area: float, people: int) -> None:
        assert capacity(area) == people


class TestElevators:
    def test_an_elevator_is_for_people_and_goods_unless_it_says(self) -> None:
        scene = SitePipeline().build(THREE, three_floors(shaft())).floors["F0"].scene

        lift = by_id(scene)["lift"].properties
        assert (lift["for"], lift["capacity"]) == ("both", 11)

    def test_its_voids_above_say_it_too(self) -> None:
        drawn = three_floors(shaft(to="F2", **{"for": "goods", "capacity": 3}))
        built = SitePipeline().build(THREE, drawn)

        for floor in ("F1", "F2"):
            void = by_id(built.floors[floor].scene)["lift"]
            assert void.kind == "void"
            assert (void.properties["for"], void.properties["capacity"]) == ("goods", 3)

    def test_what_an_elevator_says_and_a_car_without_walls(self) -> None:
        built = SitePipeline().build(THREE, three_floors(shaft(**{"for": "goods", "capacity": 4})))
        bare = SitePipeline().build(THREE, three_floors(shaft(walls=False)))

        lift = by_id(built.floors["F0"].scene)["lift"].properties
        assert (lift["for"], lift["capacity"]) == ("goods", 4)
        # 2 m square, 5 cm in from each side: 1.9 squared, 3.61 m², 18 people.
        assert by_id(bare.floors["F0"].scene)["lift"].properties["capacity"] == 18

    def test_what_an_elevator_cannot_say_is_warned_of(self) -> None:
        said = {"for": "cattle", "capacity": 2.5}
        built = SitePipeline().build(THREE, three_floors(shaft(**said)))

        lift = by_id(built.floors["F0"].scene)["lift"].properties
        assert (lift["for"], lift["capacity"]) == ("both", 11)
        assert built.warnings == [
            "F0: layer 'elevators': elevator lift: for 'cattle' ignored: people, goods or both",
            "F0: layer 'elevators': elevator lift: capacity 2.5 ignored: a whole number of people",
        ]
        assert [phrase_of(w) for w in built.floors["F0"].warnings] == [
            Phrase(
                key="warning.elevator.forIgnored",
                params={"elevator": "lift", "use": "cattle", "layer": "elevators"},
            ),
            Phrase(
                key="warning.elevator.capacityIgnored",
                params={"elevator": "lift", "capacity": 2.5, "layer": "elevators"},
            ),
        ]


class TestRefusals:
    """Step 11: why one does not take a stairs, a ramp or an elevator, as journeys say, for
    the editor's panels."""

    def test_stairs_and_ramps(self) -> None:
        person, wheelchair = BUILT_IN
        assert refusal(person, "stairs") is None
        assert refusal(wheelchair, "stairs") == "stairs"
        assert refusal(AGV, "stairs") == "stairs"
        assert refusal(wheelchair, "ramp", slope=SLOPE_MAX, width=1.0) is None
        assert refusal(wheelchair, "ramp", slope=0.1, width=1.0) == "steep"
        assert refusal(AGV, "ramp", slope=0.06, width=3.0) == "steep"  # 5 % at most
        assert refusal(AGV, "ramp", slope=0.04, width=0.9) == "narrow"  # 0.8 and its margins
        assert refusal(AGV, "ramp", slope=0.04, width=1.0) is None
        assert refusal(person, "ramp", slope=0.3, width=0.5) is None

    def test_elevators(self) -> None:
        person = BUILT_IN[0]
        roomy = [((1.6, 1.4), 1.2), ((1.4, 1.6), 1.2)]
        assert refusal(AGV, "elevator", use="people", cars=roomy) == "people"
        assert refusal(person, "elevator", use="goods", cars=roomy) == "goods"
        assert refusal(AGV, "elevator", use="both", cars=roomy) is None
        assert refusal(AGV, "elevator", cars=[((1.3, 1.4), 1.2)]) == "car"  # 1.2 m long
        assert refusal(AGV, "elevator", cars=[*roomy, ((1.6, 1.4), 0.9)]) == "door"
        assert refusal(person, "elevator", cars=[((0.5, 0.5), 0.3)]) is None
        assert refusal(AGV, "elevator", cars=[(None, None)]) is None  # its car not known

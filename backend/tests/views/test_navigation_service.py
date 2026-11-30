"""The navigation service's journeys (ADR-0065): to the nearest amenity of a kind, on any
floor or on some."""

import uuid

import pytest

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.journeys import ON_FOOT, FloorPoint, Journeys
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.scene import FloorScene
from floormesh.views.navigation import NavigationService, UnknownProfileError
from tests.mapping.test_journeys import floors, grids
from tests.mapping.test_verticals import THREE, polygon, shaft, stairs


def service(*ground: dict[str, object]) -> NavigationService:
    found = grids(THREE, floors(F0=[stairs(), shaft(to="F2"), *ground]))
    navigation = NavigationService()
    navigation._grids = {grid.floor: (None, grid) for grid in found}
    navigation._journeys = Journeys(found)
    return navigation


def test_the_nearest_muster_point_downstairs_and_never_by_elevator() -> None:
    yard = polygon(
        [[0.5, 9], [3, 9], [3, 11.5], [0.5, 11.5]],
        layer="zones", generator="zone", id="yard", type="amenity", amenity="muster_point",
    )  # fmt: skip
    navigation = service(yard)
    top = FloorPoint(floor="F2", x=18, y=2)
    desk = FloorPoint(floor="F1", x=18, y=2)

    found = navigation.nearest(desk, "muster_point", ON_FOOT)

    assert found is not None
    amenity, journey = found
    assert amenity.id == "yard"
    assert [leg.kind for leg in journey.legs] == ["walk", "stairs", "walk"]
    assert (journey.goal.x, journey.goal.y) == amenity.centre
    assert navigation.nearest(top, "muster_point", ON_FOOT) is None  # no stairs from F2
    by_lift = navigation.nearest(top, "muster_point")
    assert by_lift is not None
    assert [leg.kind for leg in by_lift[1].legs] == ["walk", "elevator", "walk"]
    assert navigation.nearest(desk, "muster_point", floors=["F1"]) is None
    assert navigation.nearest(desk, "toilet") is None


class Published:
    """A map service of one published map, `tower`: its floors' scenes and its manifest."""

    def __init__(self, files: dict[str, bytes], manifest: SiteManifest) -> None:
        self.built = SitePipeline().build(manifest, files)
        self.manifest = manifest
        self.version = uuid.uuid4()

    async def floor_maps(self) -> dict[str, str]:
        return {floor: "tower" for floor in self.built.floors}

    async def published_versions(self) -> dict[str, uuid.UUID | None]:
        return {"tower": self.version}

    async def published_manifests(self) -> dict[str, SiteManifest]:
        return {"tower": self.manifest}

    async def scene(self, principal: object, slug: str, floor: str) -> FloorScene:
        return self.built.floors[floor].scene


async def test_a_map_s_vehicles_have_their_grids_and_journeys_once_published() -> None:
    """ADR-0066: made with people's, kept while the map's version and the profile stay."""
    agv = {"id": "agv", "width": 0.8, "length": 1.2}
    site = THREE.model_copy(update={"profiles": (Profile.model_validate(agv),)})
    maps = Published(floors(F0=[stairs(), shaft(to="F1", door_width=1.2)]), site)
    navigation = NavigationService(maps)  # type: ignore[arg-type]

    await navigation.refresh()
    fleet = navigation._fleets[("tower", "agv")]
    await navigation.refresh()  # nothing changed

    assert navigation._fleets[("tower", "agv")] is fleet
    vehicle = navigation.profile("F0", "agv")
    grid = navigation.grid("F0", vehicle)
    assert grid is not None
    assert grid.profile == "agv"
    assert navigation.grid("F0") is not grid  # people's
    up = navigation.journey(FloorPoint(floor="F0", x=10, y=6), FloorPoint(floor="F1", x=10, y=6),
                            profile="agv")  # fmt: skip
    assert up is not None
    assert [leg.kind for leg in up.legs] == ["walk", "elevator", "walk"]
    assert navigation.serves({"F0", "F1"}, "agv")
    assert navigation.route("F0", (10, 6), (18, 2), "agv") is not None
    assert navigation.profile("F0", "wheelchair").id == "wheelchair"
    with pytest.raises(UnknownProfileError, match="no profile 'forklift' on map 'tower'"):
        navigation.profile("F0", "forklift")
    assert not navigation.serves({"F0"}, "forklift")

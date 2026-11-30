"""Walking routes through the API (ADR-0028): a floor's walkable area, and routes; journeys
between floors (ADR-0065)."""

import json
import math
from pathlib import Path
from typing import Any

from floormesh.mapping.journeys import FloorPoint
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


async def test_routes_on_the_published_floors(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("viewer")
        info = await api.get("/api/views/logistics-agv/floors/A1/navigation")
        route = await api.get("/api/views/logistics-agv/floors/A1/route?from=3,3&to=57,27")
        nowhere = await api.get("/api/views/logistics-agv/floors/A1/route?from=3,3&to=300,300")
        bad = await api.get("/api/views/logistics-agv/floors/A1/route?from=here&to=57,27")
        other = await api.get("/api/views/logistics-agv/floors/Z9/navigation")
        on_map = await api.get("/api/maps/demo-plant/floors/A1/route?from=3,3&to=57,27")
        draft = await api.get("/api/maps/demo-plant/floors/A1/navigation?version=draft")
        sim = runtime.connectors._context.navigation  # what connectors get
        walked = sim.path("A1", (3, 3), (57, 27)) if sim is not None else None
        a, b = FloorPoint(floor="A1", x=3, y=3), FloorPoint(floor="A1", x=57, y=27)
        journey = sim.journey(a, b) if sim is not None else None

    assert info.status_code == 200, info.text
    body = info.json()
    assert (body["floor"], body["walkways"], body["islands"], body["cell"]) == ("A1", [], 1, 0.25)
    assert route.status_code == 200, route.text
    found = route.json()
    assert found["points"][0] == [3, 3]
    assert found["points"][-1] == [57, 27]
    assert found["length"] >= math.dist((3, 3), (57, 27))
    assert (nowhere.status_code, bad.status_code, other.status_code) == (404, 422, 404)
    assert on_map.json() == found
    assert draft.status_code == 403  # a viewer may not see the draft
    assert walked is not None
    assert walked[0] == (3, 3)
    assert journey is not None
    assert [leg.kind for leg in journey.legs] == ["walk"]
    assert journey.legs[0].points == tuple(walked)


async def test_routes_on_a_scene_not_published_yet(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        scene = (await api.get("/api/maps/demo-plant/floors/A1/scene.json")).json()
        tried = await api.post(
            "/api/mapping/route", {"scene": scene, "start": [3, 3], "goal": [57, 27]}
        )
        blocked = await api.post(
            "/api/mapping/route", {"scene": scene, "start": [3, 3], "goal": [300, 300]}
        )

    assert tried.status_code == 200, tried.text
    body = tried.json()
    assert body["navigation"]["islands"] == 1
    assert body["route"]["points"][0] == [3, 3]
    assert blocked.json()["route"] is None


def _feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def _sketch(*features: dict[str, Any]) -> str:
    ground = {"type": "Polygon", "coordinates": [[[0, 0], [20, 0], [20, 12], [0, 12], [0, 0]]]}
    floor = _feature(ground, layer="floor", generator="floor", id="ground")
    return json.dumps({"type": "FeatureCollection", "features": [floor, *features]})


async def tower(api: Api, **manifest_said: Any) -> None:
    """Three floors 3.5 m apart: stairs from T0 to T1, an elevator from T0 to T2 (as
    `test_verticals.py`'s), its doors 1.2 m wide. T2 has no way out on foot: a warning, the
    map publishes."""
    assert (await api.post("/api/maps", {"slug": "tower", "title": "Tower"})).status_code == 201
    floors = {"floors": [{"id": f"T{n}", "elevation": 3.5 * n} for n in range(3)], **manifest_said}
    manifest = await api.send(
        "PUT", "/api/maps/tower/draft/manifest", json.dumps(floors), "application/json"
    )
    assert manifest.status_code == 200, manifest.text
    stairs = _feature(
        {"type": "LineString", "coordinates": [[2, 2], [7.32, 2]]},
        layer="stairs", generator="stairs", id="st1",
    )  # fmt: skip
    shaft = {"type": "Polygon", "coordinates": [[[15, 8], [17, 8], [17, 10], [15, 10], [15, 8]]]}
    lift = _feature(
        shaft, layer="elevators", generator="elevator", id="lift", to="T2", door_width=1.2
    )
    for floor, drawn in (("T0", (stairs, lift)), ("T1", ()), ("T2", ())):
        put = await api.send(
            "PUT", f"/api/maps/tower/draft/floors/{floor}/sketch", _sketch(*drawn),
            "application/json",
        )  # fmt: skip
        assert put.status_code == 200, put.text


async def test_journeys_between_floors(api: Api) -> None:
    await api.as_user("editor")
    await tower(api)
    on_draft = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&version=draft")
    await api.as_user("viewer")
    draft = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&version=draft")
    await api.as_user("editor")
    assert (await api.post("/api/maps/tower/publish")).status_code == 200
    await api.as_user("viewer")
    down = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11")
    no_steps = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&avoid=stairs")
    neither = await api.get(
        "/api/maps/tower/route?from=T1:18,2&to=T0:1,11&avoid=stairs&avoid=elevators"
    )
    same_floor = await api.get("/api/maps/tower/route?from=T0:18,2&to=T0:1,11")
    bad = await api.get("/api/maps/tower/route?from=18,2&to=T0:1,11")
    elsewhere = await api.get("/api/maps/tower/route?from=A1:3,3&to=T0:1,11")
    await api.as_user("editor")
    no_draft = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&version=draft")

    assert on_draft.status_code == 200, on_draft.text
    assert down.status_code == 200, down.text
    found = down.json()
    assert [(leg["kind"], leg["floor"]) for leg in found["legs"]] == [
        ("walk", "T1"), ("stairs", "T1"), ("walk", "T0"),
    ]  # fmt: skip
    assert found["legs"][1] | {"points": None} == {
        "kind": "stairs", "vertical": "st1", "floor": "T1", "to": "T0", "points": None,
        "z": [0, 0, -3.5, -3.5], "length": 5.92, "seconds": 9.9, "capacity": None,
    }  # fmt: skip
    assert (found["start"], found["goal"]) == (
        {"floor": "T1", "x": 18, "y": 2},
        {"floor": "T0", "x": 1, "y": 11},
    )
    assert on_draft.json() == found
    assert [leg["kind"] for leg in no_steps.json()["legs"]] == ["walk", "elevator", "walk"]
    assert no_steps.json()["legs"][1]["capacity"] > 0  # the map's, for simulated cars
    assert [leg["kind"] for leg in same_floor.json()["legs"]] == ["walk"]
    assert (neither.status_code, bad.status_code, elsewhere.status_code) == (404, 422, 404)
    assert "no floor 'A1' here" in elsewhere.text
    assert draft.status_code == 403  # a viewer may not see the draft
    assert no_draft.status_code == 404  # published: there is none


async def test_journeys_and_routes_of_a_profile(api: Api) -> None:
    """A map's AGV (ADR-0066): up by the elevator it fits, never the stairs; people in a
    wheelchair as avoiding stairs; a profile the map does not have, told."""
    await api.as_user("editor")
    await tower(api, profiles=[{"id": "agv", "width": 0.8, "length": 1.2}])
    on_draft = await api.get(
        "/api/maps/tower/route?from=T0:10,6&to=T1:10,6&version=draft&profile=agv"
    )
    assert (await api.post("/api/maps/tower/publish")).status_code == 200
    await api.as_user("viewer")
    up = await api.get("/api/maps/tower/route?from=T0:10,6&to=T1:10,6&profile=agv")
    rolled = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&profile=wheelchair")
    avoided = await api.get("/api/maps/tower/route?from=T1:18,2&to=T0:1,11&avoid=stairs")
    forklift = await api.get("/api/maps/tower/route?from=T0:10,6&to=T1:10,6&profile=forklift")
    across = await api.get("/api/maps/tower/floors/T0/route?from=10,6&to=18,2&profile=agv")
    nobody = await api.get("/api/maps/tower/floors/T0/route?from=10,6&to=18,2&profile=nobody")

    for answer in (on_draft, up, rolled, avoided, across):
        assert answer.status_code == 200, answer.text
    assert [(leg["kind"], leg["floor"]) for leg in up.json()["legs"]] == [
        ("walk", "T0"), ("elevator", "T0"), ("walk", "T1"),
    ]  # fmt: skip
    assert up.json()["profile"] == "agv"
    assert on_draft.json() == up.json()
    assert rolled.json() | {"profile": "person"} == avoided.json()
    assert rolled.json()["profile"] == "wheelchair"
    assert forklift.status_code == nobody.status_code == 404
    assert "no profile 'forklift' on map 'tower': its profiles are person, wheelchair, agv" in (
        forklift.text
    )
    assert across.json()["points"][0] == [10, 6]


async def test_who_takes_a_floor_s_stairs_and_elevator(api: Api) -> None:
    """Step 11: the editor's panels, for every profile of the map: the stairs drawn on T0
    for people on foot, the elevator for whoever fits its car (seen from each landing)."""
    await api.as_user("editor")
    trucks = {"id": "truck", "width": 1.0, "length": 2.5}
    await tower(api, profiles=[{"id": "agv", "width": 0.8, "length": 1.2}, trucks])
    draft = await api.get("/api/maps/tower/floors/T0/navigation?version=draft")
    above = await api.get("/api/maps/tower/floors/T1/navigation?version=draft")
    assert (await api.post("/api/maps/tower/publish")).status_code == 200
    published = await api.get("/api/maps/tower/floors/T0/navigation")

    assert draft.status_code == 200, draft.text
    verticals = {v["id"]: v for v in draft.json()["verticals"]}

    def takes(vertical: str) -> dict[str, str | None]:
        return {t["profile"]: t["refused"] for t in verticals[vertical]["takes"]}

    assert takes("st1") == {
        "agv": "stairs", "person": None, "truck": "stairs", "wheelchair": "stairs",
    }  # fmt: skip
    assert takes("lift") == {"agv": None, "person": None, "truck": "car", "wheelchair": None}
    assert verticals["lift"]["use"] == "both"
    assert verticals["lift"]["capacity"] > 1
    assert verticals["st1"]["width"] > 0
    assert above.json()["verticals"] == []  # drawn on T0
    assert published.json()["verticals"] == draft.json()["verticals"]


async def test_journeys_on_a_view_s_floors(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("viewer")
        walk = await api.get("/api/views/logistics-agv/route?from=A1:3,3&to=A1:57,27")
        route = await api.get("/api/views/logistics-agv/floors/A1/route?from=3,3&to=57,27")
        other = await api.get("/api/views/logistics-agv/route?from=Z9:3,3&to=A1:57,27")

    assert walk.status_code == 200, walk.text
    [leg] = walk.json()["legs"]
    assert leg["points"] == route.json()["points"]  # a journey on one floor is its route
    assert other.status_code == 404

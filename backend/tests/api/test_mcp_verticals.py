"""Stairs, ramps and elevators an agent draws (ADR-0064; iteration 20, criterion 10):
`make_stairs` works their line out, `edit_features` draws a shaft and refuses what the build
would ignore, `convert_drawing` makes them of a plan's outlines, the checks tell floors left
apart, and `route` goes between the floors."""

import json
from pathlib import Path
from typing import Any

from ezdxf import units
from ezdxf.filemanagement import new as new_drawing
from mcp_types import TextResourceContents

from tests.api.conftest import Api, AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_maps import call
from tests.api.test_navigation_api import _sketch, tower
from tests.api.test_tokens import new_token

SHAFT = {"type": "Polygon", "coordinates": [[[15, 8], [17, 8], [17, 10], [15, 10], [15, 8]]]}


async def storeys(api: Api) -> None:
    """Three floors 3.5 m apart, a floor of 20 by 12 m on each, nothing joining them."""
    made = await api.post("/api/maps", {"slug": "storeys", "title": "Storeys"})
    assert made.status_code == 201, made.text
    floors = {"floors": [{"id": f"S{n}", "elevation": 3.5 * n} for n in range(3)]}
    manifest = await api.send(
        "PUT", "/api/maps/storeys/draft/manifest", json.dumps(floors), "application/json"
    )
    assert manifest.status_code == 200, manifest.text
    for floor in ("S0", "S1", "S2"):
        put = await api.send(
            "PUT", f"/api/maps/storeys/draft/floors/{floor}/sketch", _sketch(), "application/json"
        )
        assert put.status_code == 200, put.text


async def test_an_agent_makes_stairs_and_an_elevator_then_goes_between_floors(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await api.as_user("admin")
        await storeys(api)
        secret = (await new_token(api, access="write", includes_all=True))["secret"]
        async with agent(api, secret) as client:
            lift = await call(
                client, "edit_features", map="storeys", floor="S0", check=False,
                add=[{"geometry": SHAFT, "preset": "elevators", "id": "lift",
                      "properties": {"to": "S2"}}],
            )  # fmt: skip
            apart = await call(client, "check_draft", map="storeys")
            straight = await call(
                client, "make_stairs", map="storeys", floor="S0", start=[2, 2], direction=0,
                check=False,
            )  # fmt: skip
            turned = await call(
                client, "make_stairs", map="storeys", floor="S1", start=[3, 5], toward=[3, 9],
                shape="U", turn="right", id="st-u",
            )  # fmt: skip
            joined = await call(client, "check_draft", map="storeys")
        await api.as_user("admin")
        assert (await api.post("/api/maps/storeys/publish")).status_code == 200
        async with agent(api, secret) as client:
            down = await call(
                client, "route", map="storeys", floor="S2", start=[18, 2], goal=[18, 11],
                to_floor="S0", avoid=["elevators"],
            )  # fmt: skip
            lifted = await call(
                client, "route", map="storeys", floor="S2", start=[18, 2], goal=[18, 11],
                to_floor="S0", avoid=["stairs"],
            )  # fmt: skip

    assert lift["added"] == ["lift"]
    # By elevator only, before the stairs: no way out on foot from the floors above.
    assert {(i["code"], i["floor"]) for i in apart["issues"]} >= {
        ("floor-no-way-out", "S1"), ("floor-no-way-out", "S2"),
    }  # fmt: skip
    assert straight["line"] == [[2, 2], [7.32, 2]]
    assert (straight["to"], straight["risers"], straight["riser"], straight["going"]) == (
        "S1", 20, 0.175, 0.28,
    )  # fmt: skip
    assert straight["edit"]["added"] == [straight["id"]]
    assert (turned["id"], turned["to"], turned["risers"], len(turned["line"])) == (
        "st-u", "S2", 20, 4,
    )  # fmt: skip
    assert turned["edit"]["check"] is not None  # the floor checked after the change
    assert not [i for i in joined["issues"] if i["code"].startswith("floor-")]
    assert [(leg["kind"], leg["floor"]) for leg in down["legs"] if leg["kind"] != "walk"] == [
        ("stairs", "S2"), ("stairs", "S1"),
    ]  # fmt: skip
    assert [leg["kind"] for leg in lifted["legs"]] == ["walk", "elevator", "walk"]


async def test_values_the_build_would_ignore_are_refused(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.as_user("admin")
        await storeys(api)
        secret = (await new_token(api, access="write", includes_all=True))["secret"]
        async with agent(api, secret) as client:

            async def refused(tool: str, **arguments: Any) -> str:
                result = await client.call_tool(tool, {"map": "storeys", **arguments})
                assert result.is_error
                return text(result)

            line = {"type": "LineString", "coordinates": [[2, 2], [7.32, 2]]}

            def drawn(preset: str, geometry: Any = line, **properties: Any) -> Any:
                return [{"geometry": geometry, "preset": preset, "properties": properties}]

            said = [
                await refused("edit_features", floor="S0", add=drawn("stairs", to="S9")),
                await refused("edit_features", floor="S2", add=drawn("stairs")),
                await refused("edit_features", floor="S0", add=drawn("stairs", side="middle")),
                await refused("edit_features", floor="S0", add=drawn("stairs", width=0)),
                await refused("edit_features", floor="S0", add=drawn("stairs", riser_max=0.5)),
                await refused("edit_features", floor="S0", add=drawn("ramps", max_slope=-1)),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, serves="S0, S9")
                ),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, to="S1", serves="S0")
                ),
                await refused("edit_features", floor="S0", add=drawn("elevators", SHAFT, door=4)),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, doors="S7:1")
                ),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, walls="x")
                ),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, **{"for": "cattle"})
                ),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, capacity=2.5)
                ),
                await refused(
                    "edit_features", floor="S0", add=drawn("elevators", SHAFT, capacity=0)
                ),
                await refused("make_stairs", floor="S0", start=[2, 2]),
                await refused("make_stairs", floor="S2", start=[2, 2], direction=0),
            ]
            sketch = await client.read_resource("floormesh://maps/storeys/draft/floors/S0/sketch")

    for words, message in zip(
        [
            "'S9' is not a floor above S0 (S1, S2)",
            "there is no floor above S2 to reach",
            "side must be axis, left, right",
            "width must be metres over 0",
            "riser_max must be 0.05 to 0.30 m",
            "max_slope must be a rise per metre",
            "cannot serve S9: it joins S0, S1",  # up to the next floor: no `to`
            "must serve two floors at least, of S0, S1",
            "door must be a side, 0 to 3, or none",
            "doors names 'S7', a floor it does not serve",
            "walls must be true or false",
            "for must be people, goods, both",
            "capacity must be a whole number of people, 1 or more",
            "capacity must be a whole number of people, 1 or more",
            "give either `toward` or `direction`",
            "there is no floor above S2 to reach",
        ],
        said,
        strict=True,
    ):
        assert words in message, message
    read = sketch.contents[0]
    assert isinstance(read, TextResourceContents)
    features = json.loads(read.text)["sketch"]["features"]
    assert [f["properties"]["generator"] for f in features] == ["floor"]  # nothing written


async def test_an_agent_sees_a_map_s_profiles_and_routes_a_vehicle(
    running_app: AppFactory,
) -> None:
    """Iteration 21, step 12: `describe_map` lists who gets about the map, `route` takes
    one of them."""
    async with running_app() as api:
        await api.as_user("admin")
        await tower(api, profiles=[{"id": "agv", "name": "Tugger", "width": 0.8, "length": 1.2}])
        assert (await api.post("/api/maps/tower/publish")).status_code == 200
        secret = (await new_token(api, access="write", includes_all=True))["secret"]
        async with agent(api, secret) as client:
            described = await call(client, "describe_map", map="tower")
            drafted = await call(client, "describe_map", map="tower", version="draft")
            way = {"map": "tower", "floor": "T0", "start": [10, 6], "goal": [10, 6]}
            driven = await call(client, "route", **way, to_floor="T1", profile="agv")
            unknown = await client.call_tool("route", way | {"profile": "forklift"})

    profiles = {p["id"]: p for p in described["profiles"]}
    assert list(profiles) == ["person", "wheelchair", "agv"]
    assert profiles["agv"] == {
        "id": "agv", "name": "Tugger", "kind": "vehicle", "speed": 1.0, "max_slope": 0.05,
        "stairs": False, "width": 0.8, "length": 1.2, "clearance": 0.1, "goes_on": ["agv"],
    }  # fmt: skip
    assert (profiles["wheelchair"]["stairs"], profiles["person"]["max_slope"]) == (False, None)
    assert drafted["profiles"] == described["profiles"]
    assert [(leg["kind"], leg["floor"]) for leg in driven["legs"]] == [
        ("walk", "T0"), ("elevator", "T0"), ("walk", "T1"),
    ]  # fmt: skip
    assert driven["profile"] == "agv"
    assert unknown.is_error
    assert "no profile 'forklift' on map 'tower'" in text(unknown)


STAIRWELL = """
site: stairwell
floors:
  - id: P0
    elevation: 0
    sources:
      - file: maps/plan.dxf
        units: mm
  - id: P1
    elevation: 3.5
layer_rules:
  - { match: ".*", generator: passthrough }
"""


def stairwell(path: Path) -> Path:
    """A plan in mm: a stairwell 5.5 by 2.6 m, a shaft of 2 by 2 m, an L-shaped outline."""
    doc = new_drawing("R2010")
    doc.units = units.MM
    msp = doc.modelspace()
    for layer, points in (
        ("A-STAIR", [(2000, 1000), (7500, 1000), (7500, 3600), (2000, 3600)]),
        ("A-LIFT", [(15000, 8000), (17000, 8000), (17000, 10000), (15000, 10000)]),
        ("A-L", [(9000, 1000), (13000, 1000), (13000, 2200), (10200, 2200), (10200, 5000),
                 (9000, 5000)]),
    ):  # fmt: skip
        msp.add_lwpolyline(points, close=True, dxfattribs={"layer": layer})
    doc.saveas(path)
    return path


async def test_stairs_and_a_shaft_converted_from_a_plan_s_outlines(
    running_app: AppFactory, tmp_path: Path
) -> None:
    async with running_app() as api:
        await api.as_user("admin")
        assert (
            await api.post("/api/maps", {"slug": "stairwell", "title": "Stairwell"})
        ).status_code == 201
        plan = stairwell(tmp_path / "plan.dxf").read_bytes()
        upload = await api.put_bytes(
            "/api/maps/stairwell/draft/files/maps/plan.dxf", plan, "application/dxf"
        )
        assert upload.status_code == 200, upload.text
        saved = await api.send(
            "PUT", "/api/maps/stairwell/draft/manifest", STAIRWELL, "application/yaml"
        )
        assert saved.status_code == 200, saved.text
        put = await api.send(
            "PUT", "/api/maps/stairwell/draft/floors/P1/sketch", _sketch(), "application/json"
        )
        assert put.status_code == 200, put.text
        secret = (await new_token(api, access="write", includes_all=True))["secret"]
        async with agent(api, secret) as client:
            stairs = await call(
                client, "convert_drawing", map="stairwell", floor="P0", to="stairs",
                layer="A-STAIR", shape="U", foot=[7.4, 3.5], check=False,
            )  # fmt: skip
            lift = await call(
                client, "convert_drawing", map="stairwell", floor="P0", to="elevator",
                layer="A-LIFT", to_floor="P1",
            )  # fmt: skip
            not_a_rectangle = await client.call_tool(
                "convert_drawing",
                {"map": "stairwell", "floor": "P0", "to": "stairs", "layer": "A-L"},
            )
            nowhere = await client.call_tool(
                "convert_drawing",
                {"map": "stairwell", "floor": "P0", "to": "ramp", "layer": "A-L",
                 "to_floor": "P0"},
            )  # fmt: skip
            read = await client.read_resource("floormesh://maps/stairwell/draft/floors/P0/sketch")
            checked = await call(client, "check_draft", map="stairwell")

    assert (len(stairs["added"]), len(lift["added"])) == (1, 1)
    assert (not_a_rectangle.is_error, nowhere.is_error) == (True, True)
    assert "its outline is no rectangle: stairs fill one (90% of it at least)" in text(
        not_a_rectangle
    )
    assert "'P0' is not a floor above P0 (P1)" in text(nowhere)
    contents = read.contents[0]
    assert isinstance(contents, TextResourceContents)
    drawn = {f["properties"]["id"]: f for f in json.loads(contents.text)["sketch"]["features"]}
    flights = drawn[stairs["added"][0]]
    # From the corner nearest the foot: up the flight on that side, a landing, back down.
    assert flights["geometry"]["coordinates"] == [
        [7.5, 2.975], [2.625, 2.975], [2.625, 1.625], [7.5, 1.625],
    ]  # fmt: skip
    assert (flights["properties"]["generator"], flights["properties"]["width"]) == ("stairs", 1.25)
    shaft = drawn[lift["added"][0]]
    assert (shaft["properties"]["generator"], shaft["properties"]["to"]) == ("elevator", "P1")
    assert not [i for i in checked["issues"] if i["code"].startswith("floor-")]

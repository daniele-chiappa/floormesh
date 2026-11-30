"""The MCP tools that change a draft, on the demo's CAD plan traced as in iteration 15's
e2e (iteration 16, criteria 2, 7 and 8)."""

import asyncio
import json
from pathlib import Path
from typing import Any

from ezdxf import units
from ezdxf.filemanagement import new as new_drawing
from sqlalchemy import select

from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import DEMO, new_token
from tests.api.test_ws_api import runtime_of

PLAN = DEMO / "cad" / "maps" / "c1-plan.dxf"

TRACED = """
site: trace
floors:
  - id: C1
    sources:
      - file: maps/c1-plan.dxf
        units: mm
        skip_hidden: true
        layers: { exclude: ["(?i)^a-anno", "(?i)^a-dims$"] }
        blocks:
          - { match: "(?i)^rack-", action: footprint }
          - { match: "(?i)^forklift$", action: drop }
        crop: [[-5000, -5000], [135000, 45000]]
layer_rules:
  - { match: ".*", generator: passthrough }
"""


async def traced(api: Api, plan: Path = PLAN) -> str:
    """The demo's plan in a map of its own, drawn as it is: what an agent traces over."""
    await api.as_user("admin")
    made = await api.post("/api/maps", {"slug": "trace", "title": "Trace"})
    assert made.status_code == 201, made.text
    data = await asyncio.to_thread(plan.read_bytes)
    upload = await api.put_bytes(
        "/api/maps/trace/draft/files/maps/c1-plan.dxf", data, "application/dxf"
    )
    assert upload.status_code == 200, upload.text
    saved = await api.send("PUT", "/api/maps/trace/draft/manifest", TRACED, "application/yaml")
    assert saved.status_code == 200, saved.text
    await api.logout()
    return str(made.json()["id"])


async def edits(api: Api) -> list[AuditEntry]:
    sessions = runtime_of(api).sessions
    assert sessions is not None
    async with sessions() as session:
        found = await session.scalars(select(AuditEntry).where(AuditEntry.action == "map.edit"))
        return list(found)


async def sketch(client: Any) -> list[dict[str, Any]]:
    read = await client.read_resource("floormesh://maps/trace/draft/floors/C1/sketch")
    features: list[dict[str, Any]] = json.loads(read.contents[0].text)["sketch"]["features"]
    return features


def corner(feature: dict[str, Any]) -> list[float]:
    ring = feature["geometry"]["coordinates"][0]
    return [min(p[0] for p in ring), min(p[1] for p in ring)]


async def test_an_agent_converts_the_racks_and_repeats_one(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            before = (await call(client, "describe_map", map="trace", version="draft"))["etag"]
            number, revision = (int(part) for part in before.split("."))

            # One call: the 160 footprints become racks, their originals hidden (criterion 7).
            done = await call(client, "convert_drawing", map="trace", to="rack", layer="RACKS")
            assert len(done["added"]) == len(done["hidden"]) == 160
            assert done["etag"] == f"{number}.{revision + 1}"  # one revision for them all
            assert done["check"]["errors"] == 0
            (entry,) = await edits(api)  # one entry in the audit log, the agent's (criterion 2)
            assert entry.details["added"] == 160
            assert (entry.details["via"], entry.details["tool"]) == ("mcp", "convert_drawing")
            again = await client.call_tool(
                "convert_drawing", {"map": "trace", "to": "rack", "layer": "RACKS"}
            )
            assert again.is_error
            assert "hidden ones (converted already)" in text(again)

            # The rack of the first row at its west end, repeated 1 x 12 at 2.8 m, as in i15.
            here = await call(client, "elements_at", map="trace", version="draft", x=9.35, y=12.4)
            (rack,) = [e["id"] for e in here["inside"] if e["kind"] == "rack"]
            series = await call(
                client, "arrange", map="trace", how="series", ids=[rack], columns=12,
                column_step=2.8, angle=0, expect=done["etag"], check=False,
            )  # fmt: skip
            assert len(series["added"]) == 11
            features = {f["properties"]["id"]: f for f in await sketch(client)}
            corners = sorted(corner(features[i]) for i in series["added"])
            assert corners == [[round(8 + 2.8 * (k + 1), 6), 12] for k in range(11)]
            assert all(i.startswith("rack") for i in series["added"])
            assert set(series["added"]).isdisjoint(done["added"])


async def test_features_drawn_changed_and_taken_away(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            square = {"type": "Polygon", "coordinates": [[[2, 2], [6, 2], [6, 6], [2, 6], [2, 2]]]}
            drawn = await call(
                client, "edit_features", map="trace",
                add=[{"geometry": square, "preset": "zone:storage",
                      "properties": {"name": "Spare parts"}}],
            )  # fmt: skip
            (zone,) = drawn["added"]
            assert zone == "zone-storage-2"  # zone-storage-1 is the demo plant's
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == zone]
            assert feature["properties"] == {
                "id": zone, "layer": "zone:storage", "generator": "zone", "type": "storage",
                "name": "Spare parts", "rotation": 0.0, "scale": 1.0,  # SketchProperties'
            }  # fmt: skip

            changed = await call(
                client, "edit_features", map="trace",
                change=[{"id": zone, "preset": "floor"}], expect=drawn["etag"],
            )  # fmt: skip
            assert changed["changed"] == [zone]
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == zone]
            assert feature["properties"] == {
                "id": zone, "layer": "floor", "generator": "floor", "name": "Spare parts",
                "rotation": 0.0, "scale": 1.0,
            }  # fmt: skip

            line = {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}
            wrong = await client.call_tool(
                "edit_features", {"map": "trace", "add": [{"geometry": line, "preset": "floor"}]}
            )
            assert wrong.is_error
            assert "cannot be drawn as floor" in text(wrong)

            # A stale ETag writes nothing, and says the draft's (criterion 8).
            stale = await client.call_tool(
                "edit_features", {"map": "trace", "remove": [zone], "expect": drawn["etag"]}
            )
            assert stale.is_error
            assert f"it is {changed['etag']} now" in text(stale)
            assert zone in {f["properties"]["id"] for f in await sketch(client)}

            gone = await call(client, "edit_features", map="trace", remove=[zone])
            assert gone["removed"] == [zone]


async def test_an_area_filled_and_kept_as_a_zone(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            looked = await call(client, "fill_area", map="trace", x=100.0, y=20.0)
            assert looked["kept"] is None
            assert looked["area"] > 1000  # hall B, inside its walls
            kept = await call(
                client, "fill_area", map="trace", x=100.0, y=20.0, keep_as="zone:office",
                name="Assembly",
            )  # fmt: skip
            assert kept["kept"]["added"] == ["zone-office-1"]


async def test_a_read_token_changes_nothing(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        reader = await new_token(api, resources=[{"type": "map", "id": trace}])
        async with agent(api, reader["secret"]) as client:
            refused = await client.call_tool(
                "convert_drawing", {"map": "trace", "to": "rack", "layer": "RACKS"}
            )
            assert refused.is_error
            assert "needs more access" in text(refused)
        assert not await edits(api)


async def test_new_zones_take_ids_no_published_map_has(running_app: AppFactory) -> None:
    # Found by a real agent (iteration 16, step 15): `zone-storage-1` of a new zone was the
    # demo plant's, and the draft's check refused it.
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            square = {"type": "Polygon", "coordinates": [[[2, 2], [6, 2], [6, 6], [2, 6], [2, 2]]]}
            drawn = await call(
                client, "edit_features", map="trace",
                add=[{"geometry": square, "preset": "zone:storage"},
                     {"geometry": square, "preset": "zone:loading"}],
            )  # fmt: skip
            storage, loading = drawn["added"]
            assert storage != "zone-storage-1"  # the demo plant's
            assert loading == "zone-loading-2"  # zone-loading-1 is the demo CAD halls'
            assert drawn["check"]["errors"] == 0
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == loading]
            assert (feature["properties"]["layer"], feature["properties"]["type"]) == (
                "zone:loading",
                "loading",
            )


async def test_a_source_is_described_to_the_model(running_app: AppFactory) -> None:
    async with running_app() as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    schema = tools["estimate_source"].input_schema
    source = schema["$defs"]["SourceSpec"]["properties"]
    assert {"layers", "blocks", "crop", "skip_hidden"} <= set(source)
    assert "include" in schema["$defs"]["LayerFilter"]["properties"]


async def test_a_building_drawn_by_its_walls_has_its_rooms(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            square = [[0, 0], [10, 0], [10, 6], [0, 6], [0, 0]]
            await call(
                client, "edit_features", map="trace",
                add=[
                    {"geometry": {"type": "Polygon", "coordinates": [square]},
                     "preset": "buildings", "id": "b1", "properties": {"number": "1"}},
                    {"geometry": {"type": "Polygon", "coordinates": [square]}, "preset": "walls",
                     "id": "outer",
                     "properties": {"building": "b1", "thickness": 0.3, "side": "inside"}},
                    {"geometry": {"type": "LineString", "coordinates": [[5, 0], [5, 6]]},
                     "preset": "walls", "properties": {"building": "b1", "thickness": 0.1}},
                    {"geometry": {"type": "LineString", "coordinates": [[0, 3], [5, 3]]},
                     "preset": "room-separations"},
                ],
            )  # fmt: skip

            done = await call(client, "building_rooms", map="trace", building="b1")
            assert sorted(done["added"]) == ["room-1-01", "room-1-02", "room-1-03"]
            assert done["changed"] == ["b1"]
            rooms = [f for f in await sketch(client) if f["properties"].get("type") == "room"]
            assert sorted(f["properties"]["number"] for f in rooms) == ["1.01", "1.02", "1.03"]
            assert {f["properties"]["layer"] for f in rooms} == {"rooms"}

            again = await call(client, "building_rooms", map="trace", building="b1")
            assert (again["added"], again["removed"]) == ([], [])  # the same rooms, kept

            await call(client, "edit_features", map="trace", remove=["outer"])
            opened = await client.call_tool("building_rooms", {"map": "trace", "building": "b1"})
            assert opened.is_error
            assert "close no ring" in text(opened)


async def test_a_building_moved_as_one_with_what_stands_in_it(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:

            def box(x0: float, y0: float, x1: float, y1: float) -> dict[str, Any]:
                ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
                return {"type": "Polygon", "coordinates": [ring]}

            await call(
                client, "edit_features", map="trace",
                add=[
                    {"geometry": box(0, 0, 10, 6), "preset": "buildings", "id": "b1",
                     "properties": {"number": "1"}},
                    {"geometry": box(0, 0, 10, 6), "preset": "walls", "id": "outer",
                     "properties": {"building": "b1", "side": "inside"}},
                    {"geometry": box(2, 2, 4.7, 3.1), "preset": "racks", "id": "inside"},
                    {"geometry": box(8, 4, 14, 5), "preset": "zone:agv", "id": "across"},
                ],
            )  # fmt: skip

            done = await call(client, "move_building", map="trace", building="b1", dx=20, turn=90)
            assert sorted(done["changed"]) == ["b1", "inside", "outer"]
            features = {f["properties"]["id"]: f for f in await sketch(client)}
            assert corner(features["b1"]) == [22, -2]  # turned about (5, 3), then moved
            assert corner(features["inside"]) == [24.9, 0]  # to the nanometre, no 1e-17
            assert corner(features["across"]) == [8, 4]  # across the outline: it stays

            idle = await client.call_tool("move_building", {"map": "trace", "building": "b1"})
            assert idle.is_error
            assert "nothing to move" in text(idle)
            none = await client.call_tool(
                "move_building", {"map": "trace", "building": "inside", "dx": 1}
            )
            assert none.is_error
            assert "no building 'inside'" in text(none)


async def test_rooms_united_into_a_zone_of_a_use(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:

            def box(x0: float, x1: float) -> dict[str, Any]:
                ring = [[x0, 0], [x1, 0], [x1, 5], [x0, 5], [x0, 0]]
                return {"type": "Polygon", "coordinates": [ring]}

            await call(
                client, "edit_features", map="trace",
                add=[{"geometry": box(0, 4), "preset": "zone:room", "id": "r1"},
                     {"geometry": box(4.1, 8), "preset": "zone:room", "id": "r2"}],
            )  # fmt: skip

            done = await call(
                client, "zone_from_union", map="trace", ids=["r1", "r2"], use="robot", name="Cell"
            )
            (zone,) = done["added"]
            assert zone == "zone-robot-1"
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == zone]
            assert (feature["properties"]["type"], feature["properties"]["name"]) == (
                "robot",
                "Cell",
            )
            assert corner(feature) == [0, 0]

            wrong = await client.call_tool(
                "zone_from_union", {"map": "trace", "ids": ["r1", "nowhere"], "use": "agv"}
            )
            assert wrong.is_error
            assert "not in the sketch: nowhere" in text(wrong)


async def test_doors_stay_on_their_walls_and_go_with_them(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            line = {"type": "LineString", "coordinates": [[0, 0], [10, 0]]}
            door = {"type": "LineString", "coordinates": [[3, 0], [3.9, 0]]}
            await call(
                client, "edit_features", map="trace",
                add=[{"geometry": line, "preset": "walls", "id": "w"},
                     {"geometry": door, "preset": "doors", "id": "d", "properties": {"wall": "w"}}],
            )  # fmt: skip

            moved = {"type": "LineString", "coordinates": [[0, 5], [10, 5]]}
            done = await call(
                client, "edit_features", map="trace", change=[{"id": "w", "geometry": moved}]
            )
            assert sorted(done["changed"]) == ["d", "w"]
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == "d"]
            assert feature["geometry"]["coordinates"] == [[3, 5], [3.9, 5]]

            gone = await call(client, "edit_features", map="trace", remove=["w"])
            assert sorted(gone["removed"]) == ["d", "w"]


async def test_heights_flags_and_ceilings_the_build_would_ignore_are_refused(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            bent = {"type": "LineString", "coordinates": [[0, 0], [10, 0], [10, 6]]}
            square = {"type": "Polygon", "coordinates": [[[1, 1], [5, 1], [5, 5], [1, 5], [1, 1]]]}
            await call(
                client, "edit_features", map="trace", check=False,
                add=[{"geometry": bent, "preset": "walls", "id": "w",
                      "properties": {"heights": [None, 4.5], "always_low": True}},
                     {"geometry": square, "preset": "zone:room", "id": "r",
                      "properties": {"ceiling": 2.7}}],
            )  # fmt: skip

            async def refused(**arguments: Any) -> str:
                result = await client.call_tool("edit_features", {"map": "trace", **arguments})
                assert result.is_error
                return text(result)

            longer = {"type": "LineString", "coordinates": [[0, 0], [10, 0], [10, 6], [0, 6]]}
            # Its points changed, its heights not: one a segment no longer.
            assert "w: heights must be one a segment (3 now)" in await refused(
                change=[{"id": "w", "geometry": longer}]
            )
            assert "heights must be" in await refused(
                change=[{"id": "w", "properties": {"heights": [0, None]}}]
            )
            assert "w: keep_whole must be true or false" in await refused(
                change=[{"id": "w", "properties": {"keep_whole": "maybe"}}]
            )
            assert "only a room (zone:room) has a false ceiling" in await refused(
                add=[{"geometry": square, "preset": "zone:storage", "properties": {"ceiling": 3}}]
            )
            assert "r: ceiling must be metres above the room's floor" in await refused(
                change=[{"id": "r", "properties": {"ceiling": -1}}]
            )
            (wall,) = [f for f in await sketch(client) if f["properties"]["id"] == "w"]
            assert wall["geometry"] == bent  # nothing written

            done = await call(
                client, "edit_features", map="trace", check=False,
                change=[{"id": "w", "geometry": longer,
                         "properties": {"heights": [None, 4.5, None], "keep_whole": "no"}}],
            )  # fmt: skip
            assert done["changed"] == ["w"]


def double_lined(path: Path) -> Path:
    """A plan of one building, its walls drawn as their faces in mm (two rectangles 300 apart),
    and a line on its own."""
    doc = new_drawing("R2010")
    doc.units = units.MM
    msp = doc.modelspace()
    msp.add_lwpolyline(
        [(0, 0), (10000, 0), (10000, 6000), (0, 6000)], close=True, dxfattribs={"layer": "A-WALL"}
    )
    msp.add_lwpolyline(
        [(300, 300), (9700, 300), (9700, 5700), (300, 5700)],
        close=True,
        dxfattribs={"layer": "A-WALL"},
    )
    msp.add_line((20000, 0), (20000, 8000), dxfattribs={"layer": "A-WALL"})  # fmt: skip
    doc.saveas(path)
    return path


async def test_a_building_traced_from_a_plan_s_double_lines(
    running_app: AppFactory, tmp_path: Path
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        trace = await traced(api, double_lined(tmp_path / "plan.dxf"))
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": trace}])
        async with agent(api, writer["secret"]) as client:
            done = await call(
                client, "convert_drawing", map="trace", to="double-wall", layer="A-WALL"
            )
            assert len(done["added"]) == 4  # the four walls round it
            assert [s["reason"] for s in done["skipped"]] == [
                "no line 0.05 to 0.6 m from it to pair with"
            ]
            walls = {
                f["properties"]["id"]: f
                for f in await sketch(client)
                if f["properties"]["id"] in done["added"]
            }
            assert {w["properties"]["thickness"] for w in walls.values()} == {0.3}
            assert all(w["properties"]["join"] is True for w in walls.values())

            made = await call(client, "make_building", map="trace", walls=sorted(walls))
            assert made["added"] == ["building-1"]
            (building,) = [f for f in await sketch(client) if f["properties"]["id"] == "building-1"]
            assert building["properties"]["number"] == "1"
            assert "name" not in building["properties"]  # people's screens name it
            assert corner(building) == [0, 0]  # out to the walls' outer faces

            again = await client.call_tool(
                "make_building", {"map": "trace", "walls": sorted(walls)}
            )
            assert again.is_error
            assert "a building\u2019s already" in text(again)

            # A partition from face to face, the building's rooms, and their union.
            await call(
                client, "edit_features", map="trace",
                add=[{"geometry": {"type": "LineString", "coordinates": [[5, 0.15], [5, 5.85]]},
                      "preset": "walls", "id": "partition",
                      "properties": {"building": "building-1", "thickness": 0.1, "join": True}}],
            )  # fmt: skip
            rooms = await call(client, "building_rooms", map="trace", building="building-1")
            assert sorted(rooms["added"]) == ["room-1-01", "room-1-02"]
            united = await call(
                client, "zone_from_union", map="trace", ids=rooms["added"], use="agv", name="Route"
            )
            (zone,) = united["added"]  # the partition bridged: one zone
            (feature,) = [f for f in await sketch(client) if f["properties"]["id"] == zone]
            assert feature["properties"]["type"] == "agv"
            assert corner(feature) == [0.3, 0.3]  # the walls' inner faces

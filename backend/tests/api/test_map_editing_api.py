"""Editing a draft: ETags, sketches, suppressed elements and single-floor previews (ADR-0016)."""

import asyncio
import json
import time
from typing import Any

from tests.api.conftest import Api
from tests.api.test_maps_api import SVG, make_map

SQUARE = [[[30, 20], [40, 20], [40, 30], [30, 30], [30, 20]]]


def sketch(*features: dict[str, Any]) -> str:
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


def zone(zone_id: str, zone_type: str = "picking") -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": SQUARE},
        "properties": {"layer": f"zone:{zone_type}", "generator": "zone", "id": zone_id},
    }


def wall() -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[0, 0], [100, 0]]},
        "properties": {"layer": "walls", "generator": "wall", "id": "south-wall", "height": 4},
    }


async def put_sketch(api: Api, text: str, etag: str | None = None, floor: str = "B1") -> Any:
    headers = {"if-match": f'"{etag}"'} if etag else {}
    return await api.send(
        "PUT", f"/api/maps/hall/draft/floors/{floor}/sketch", text, "application/json", **headers
    )


async def test_every_draft_change_moves_the_etag_and_stale_ones_are_refused(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    draft = await api.get("/api/maps/hall/draft")
    etag = draft.json()["etag"]
    assert draft.headers["etag"] == f'"{etag}"'

    saved = await put_sketch(api, sketch(zone("z1")), etag)
    assert saved.status_code == 200, saved.text
    assert saved.json()["etag"] != etag
    assert saved.headers["etag"] == f'"{saved.json()["etag"]}"'

    stale = await put_sketch(api, sketch(), etag)  # someone else saved in between
    assert stale.status_code == 412
    assert "reload" in stale.json()["detail"]
    manifest = await api.send(
        "PUT",
        "/api/maps/hall/draft/manifest",
        json.dumps({"floors": [{"id": "B1"}]}),
        "application/json",
        **{"if-match": f'"{etag}"'},
    )
    assert manifest.status_code == 412
    # Without If-Match, the last write wins (scripts, the command line).
    assert (await put_sketch(api, sketch(zone("z2")))).status_code == 200


async def test_two_editors_saving_at_once_do_not_both_win(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    etag = (await api.get("/api/maps/hall/draft")).json()["etag"]

    first, second = await asyncio.gather(
        put_sketch(api, sketch(zone("a")), etag), put_sketch(api, sketch(zone("b")), etag)
    )

    assert sorted([first.status_code, second.status_code]) == [200, 412]


async def test_two_editors_opening_the_next_draft_at_once_get_one(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    assert (await api.post("/api/maps/hall/publish")).status_code == 200

    got = await asyncio.gather(*(api.get("/api/maps/hall/draft") for _ in range(5)))

    assert [r.status_code for r in got] == [200] * 5, [r.text for r in got]
    assert len({r.json()["etag"] for r in got}) == 1


async def test_a_sketch_becomes_a_source_of_its_floor(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")

    empty = await api.get("/api/maps/hall/draft/floors/B1/sketch")
    assert empty.status_code == 200
    assert empty.json() == {"type": "FeatureCollection", "features": []}

    saved = await put_sketch(api, sketch(zone("loading-bay"), wall()))
    assert saved.status_code == 200, saved.text
    [floor] = saved.json()["manifest"]["floors"]
    assert [s["file"] for s in floor["sources"]] == ["maps/hall.svg", "sketch/B1.geojson"]
    assert "sketch/B1.geojson" in [f["path"] for f in saved.json()["files"]]
    again = await put_sketch(api, sketch(zone("loading-bay")))
    assert len(again.json()["manifest"]["floors"][0]["sources"]) == 2  # added once

    stored = await api.get("/api/maps/hall/draft/floors/B1/sketch")
    assert [f["properties"]["id"] for f in stored.json()["features"]] == ["loading-bay"]

    build = await api.post("/api/maps/hall/draft/build")
    assert build.json()["floors"][0]["zones"] == ["hot-press", "loading-bay"]


async def test_invalid_sketches_and_unknown_floors_are_refused(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    open_ring = zone("z")
    open_ring["geometry"]["coordinates"] = [[[0, 0], [1, 0], [1, 1], [0, 1]]]

    invalid = await put_sketch(api, sketch(open_ring))
    assert invalid.status_code == 422
    assert "feature 1: geometry.Polygon.coordinates" in invalid.json()["detail"]
    assert (await put_sketch(api, "{not json")).status_code == 422
    assert (await put_sketch(api, sketch(), floor="Z9")).status_code == 404
    assert (await api.get("/api/maps/hall/draft/floors/Z9/sketch")).status_code == 404


async def test_drafts_stay_with_editors(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await api.patch("/api/maps/hall", {"visibility": "workspace"})

    await api.as_user("viewer")
    assert (await api.get("/api/maps/hall")).status_code == 200  # readable
    assert (await api.get("/api/maps/hall/draft/floors/B1/sketch")).status_code == 403
    assert (await put_sketch(api, sketch(zone("z")))).status_code == 403
    assert (await api.post("/api/maps/hall/draft/floors/B1/build")).status_code == 403


async def test_suppressed_elements_leave_the_scene(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    draft = (await api.get("/api/maps/hall/draft")).json()
    manifest = draft["manifest"]
    manifest["floors"][0]["suppress"] = ["hot-press", "gone"]
    saved = await api.send(
        "PUT", "/api/maps/hall/draft/manifest", json.dumps(manifest), "application/json"
    )
    assert saved.status_code == 200, saved.text

    [floor] = (await api.post("/api/maps/hall/draft/build")).json()["floors"]

    assert floor["zones"] == []
    assert "suppressed id(s) not found: gone" in floor["warnings"]


async def test_one_floor_is_built_for_the_preview_quickly(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await put_sketch(api, sketch(zone("loading-bay"), wall()))

    started = time.perf_counter()
    preview = await api.post("/api/maps/hall/draft/floors/B1/build")
    elapsed = time.perf_counter() - started

    assert preview.status_code == 200, preview.text
    report, scene = preview.json()["report"], preview.json()["scene"]
    assert report["zones"] == ["hot-press", "loading-bay"]
    assert report["primitives"] == {"floor": 1, "wall": 1, "zone": 2}
    assert {p["id"] for p in scene["primitives"]} >= {"loading-bay", "south-wall"}
    assert elapsed < 1.0
    # A preview stores nothing: the draft was never built.
    assert (await api.get("/api/maps/hall/draft")).json()["version"]["source_hash"] is None


async def test_a_floor_s_preview_is_cut_by_the_stairs_drawn_below_it(api: Api) -> None:
    await api.as_user("editor")
    assert (await api.post("/api/maps", {"slug": "hall", "title": "Hall"})).status_code == 201
    floors = {"floors": [{"id": "B1"}, {"id": "B2", "elevation": 4}]}
    manifest = await api.send(
        "PUT", "/api/maps/hall/draft/manifest", json.dumps(floors), "application/json"
    )
    assert manifest.status_code == 200, manifest.text
    stairs = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[32, 25], [38, 25]]},
        "properties": {"layer": "stairs", "generator": "stairs", "id": "st1"},
    }
    floor = {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": SQUARE},
        "properties": {"layer": "floor", "generator": "floor", "id": "upper"},
    }
    assert (await put_sketch(api, sketch(stairs), floor="B1")).status_code == 200
    assert (await put_sketch(api, sketch(floor), floor="B2")).status_code == 200

    preview = await api.post("/api/maps/hall/draft/floors/B2/build")

    assert preview.status_code == 200, preview.text
    primitives = {p["id"]: p for p in preview.json()["scene"]["primitives"]}
    assert len(primitives["upper"]["holes"]) == 1
    assert (primitives["st1"]["kind"], primitives["st1"]["properties"]["from"]) == ("void", "B1")


async def test_editors_list_generators_and_try_layer_rules(api: Api) -> None:
    await api.as_user("viewer")
    generators = await api.get("/api/mapping/generators")
    assert generators.status_code == 200
    assert "zone" in [g["name"] for g in generators.json()]

    tried = await api.post(
        "/api/mapping/layer-rules/test",
        {"rules": [{"match": r"^zone:(?P<type>\w+)$", "generator": "zone"}], "layers": ["zone:x"]},
    )
    assert tried.status_code == 200
    assert tried.json()["layers"][0]["params"] == {"type": "x"}


async def test_builds_count_the_shapes_of_each_layer(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await put_sketch(api, sketch(zone("z1")))

    report = (await api.post("/api/maps/hall/draft/floors/B1/build")).json()["report"]

    assert report["layers"] == {"floor": 1, "sketch": 1, "zone:danger": 1, "zone:picking": 1}


async def test_views_losing_zones_the_draft_no_longer_has_are_told(api: Api) -> None:
    await api.create_outsider("hall-editor")  # and signed in as admin
    await make_map(api, "hall", zone="hot-press")
    assert (await api.post("/api/maps/hall/publish")).status_code == 200
    press = {
        "id": "press", "title": "Press", "maps": ["hall"],
        "filters": {"zones": ["hot-press"]}, "visibility": "workspace",
    }  # fmt: skip
    assert (await api.post("/api/views", press)).status_code == 201
    audit = {**press, "id": "audit", "title": "Audit", "visibility": "private"}
    assert (await api.post("/api/views", audit)).status_code == 201
    # Who edits the map reads the views shared with the workspace, not the private one.
    hall = (await api.get("/api/maps/hall")).json()["id"]
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    team = (await api.post("/api/teams", {"name": "Hall", "access": "write"})).json()
    await api.put(f"/api/teams/{team['id']}/members/{users['hall-editor']['id']}")
    await api.put(f"/api/teams/{team['id']}/resources/map/{hall}")
    await api.as_user("hall-editor", "outsider-pass")
    assert [v["slug"] for v in (await api.get("/api/views")).json()] == ["press"]
    # The same area, under another id: the zone the views show is gone.
    upload = await api.put_bytes(
        "/api/maps/hall/draft/files/maps/hall.svg", SVG % b"hot-press-2", "image/svg+xml"
    )
    assert upload.status_code == 200, upload.text

    check = (await api.post("/api/maps/hall/draft/check")).json()

    gone = [i for i in check["issues"] if i["code"] == "view-zone-gone"]
    assert [(i["severity"], i["ids"]) for i in gone] == [
        ("warning", ["hot-press-2"]),
        ("warning", []),
    ]
    assert gone[0]["message"] == (
        "view 'Press' (press) shows what is in zone 'hot-press', which the draft no longer "
        "has: 'hot-press-2' covers most of it now"
    )
    assert gone[0]["phrase"] == {
        "key": "check.viewZoneGone.replaced",
        "params": {
            "title": "Press",
            "view": "press",
            "zone": "hot-press",
            "instead": "hot-press-2",
        },
    }
    assert gone[1]["message"].startswith("1 view you cannot read")
    assert gone[1]["phrase"] == {"key": "check.viewZoneGone.unreadOne", "params": {"n": 1}}
    assert check["ok"] is True  # warnings: publishing goes on if a person says so


async def test_checks_before_publishing_are_anchored_to_ids(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "first", floor="B1", zone="shared-zone")
    assert (await api.post("/api/maps/first/publish")).status_code == 200
    await make_map(api, "hall", floor="B1", zone="shared-zone")
    fixture = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [500, 500]},
        "properties": {"layer": "fixtures", "generator": "fixture", "widget": "x", "id": "far"},
    }
    await put_sketch(api, sketch(fixture))

    check = await api.post("/api/maps/hall/draft/check")

    assert check.status_code == 200
    body = check.json()
    assert body["ok"] is False
    by_code = {i["code"]: i for i in body["issues"]}
    assert by_code["floor-taken"]["severity"] == "error"
    assert by_code["zone-taken"]["ids"] == ["shared-zone"]
    assert by_code["zone-taken"]["phrase"] == {
        "key": "check.zoneTaken",
        "params": {"zone": "shared-zone", "map": "first"},
    }
    assert by_code["outside-floor"]["ids"] == ["far"]
    skipped = [i for i in body["issues"] if i["code"] == "build-warning"]
    assert {i["layer"] for i in skipped} >= {"sketch", "fixtures"}
    # Publishing refuses the same clash.
    assert (await api.post("/api/maps/hall/publish")).status_code == 409


async def test_location_codes_given_twice_stop_publishing(api: Api) -> None:
    def rack(rack_id: str, y: float, aisle: str) -> dict[str, Any]:
        return {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[0, y], [5.4, y]]},
            "properties": {
                "layer": "racks",
                "generator": "rack",
                "id": rack_id,
                "type": "pallet",
                "code_pattern": "{aisle}-{column}",
                "aisle": aisle,
            },
        }

    await api.as_user("editor")
    await make_map(api, "hall")
    await put_sketch(api, sketch(rack("left", 2, "01"), rack("right", 5, "01")))

    body = (await api.post("/api/maps/hall/draft/check")).json()
    taken = [i for i in body["issues"] if i["code"] == "code-taken"]

    assert body["ok"] is False
    assert [(i["ids"], i["severity"]) for i in taken] == [
        (["left", "right"], "error"),
        (["left", "right"], "error"),
    ]
    assert taken[0]["message"].startswith("location code '01-1' is given to 2 slots")
    assert taken[0]["phrase"] == {
        "key": "check.codeTaken.slots",
        "params": {"code": "01-1", "n": 2, "slots": "left, right"},
    }
    assert (await api.post("/api/maps/hall/publish")).status_code == 409

    await put_sketch(api, sketch(rack("left", 2, "01"), rack("right", 5, "02")))
    assert (await api.post("/api/maps/hall/publish")).status_code == 200


async def test_the_preview_says_what_each_drawing_made(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await put_sketch(api, sketch(zone("loading-bay")))

    preview = (await api.post("/api/maps/hall/draft/floors/B1/build")).json()

    # The floor's only drawing: every primitive but the sketch's is its own.
    [source] = preview["sources"]
    assert source["file"] == "maps/hall.svg"
    assert source["ids"] is None
    assert source["primitives"] == len(preview["scene"]["primitives"]) - 1

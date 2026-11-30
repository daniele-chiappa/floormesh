"""A floor's sketch and what its drawings hide, changed at once; the draft thrown away
(iteration 16, step 9)."""

from typing import Any

from sqlalchemy import select

from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api
from tests.api.test_maps_api import make_map
from tests.api.test_ws_api import runtime_of


def rack(id: str, x: float) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[x, 30], [x + 2.7, 30], [x + 2.7, 31.1], [x, 31.1], [x, 30]]],
        },
        "properties": {"id": id, "layer": "racks", "generator": "rack", "levels": 1},
    }


async def edit(api: Api, body: dict[str, Any], etag: str | None = None) -> Any:
    headers = {"If-Match": f'"{etag}"'} if etag else {}
    return await api.client.post(
        "/api/maps/hall/draft/floors/B1/edit",
        json=body,
        headers={"X-FloorMesh-Request": "1", **headers},
    )


async def entries(api: Api, action: str) -> list[AuditEntry]:
    sessions = runtime_of(api).sessions
    assert sessions is not None
    async with sessions() as session:
        return list(await session.scalars(select(AuditEntry).where(AuditEntry.action == action)))


async def test_features_and_hidden_elements_change_in_one_revision(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    etag = (await api.get("/api/maps/hall/draft")).json()["etag"]
    number, revision = (int(part) for part in etag.split("."))

    done = await edit(
        api, {"upsert": [rack("rack-1", 10), rack("rack-2", 13)], "hide": ["z-1"]}, etag
    )
    assert done.status_code == 200, done.text
    edited = done.json()
    assert edited["draft"]["etag"] == f"{number}.{revision + 1}"  # one revision for all of it
    assert done.headers["etag"] == f'"{number}.{revision + 1}"'
    assert (edited["added"], edited["changed"], edited["removed"]) == (["rack-1", "rack-2"], [], [])
    assert (edited["hidden"], edited["shown"]) == (["z-1"], [])
    floor = edited["draft"]["manifest"]["floors"][0]
    assert floor["suppress"] == ["z-1"]
    assert "sketch/B1.geojson" in [source["file"] for source in floor["sources"]]
    (entry,) = await entries(api, "map.edit")
    assert entry.details == {
        "floor": "B1", "added": 2, "changed": 0, "removed": 0, "hidden": 1, "shown": 0
    }  # fmt: skip
    files = [e.details["path"] for e in await entries(api, "map.file_put")]
    assert "sketch/B1.geojson" not in files  # one entry, not one for the file too

    moved = rack("rack-1", 20)
    again = await edit(api, {"upsert": [moved], "remove": ["rack-2"], "show": ["z-1"]})
    assert again.status_code == 200, again.text
    assert (again.json()["changed"], again.json()["removed"]) == (["rack-1"], ["rack-2"])
    assert again.json()["shown"] == ["z-1"]
    sketch = (await api.get("/api/maps/hall/draft/floors/B1/sketch")).json()
    assert [f["properties"]["id"] for f in sketch["features"]] == ["rack-1"]
    assert sketch["features"][0]["geometry"]["coordinates"][0][0] == [20, 30]


async def test_the_editor_saves_its_whole_sketch_and_hides_at_once(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    whole = {"type": "FeatureCollection", "features": [rack("z-1", 10)]}
    done = await edit(api, {"sketch": whole, "hide": ["z-1"]})
    assert done.status_code == 200, done.text
    assert (done.json()["added"], done.json()["hidden"]) == (["z-1"], ["z-1"])


async def test_a_stale_etag_or_a_wrong_edit_writes_nothing(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    etag = (await api.get("/api/maps/hall/draft")).json()["etag"]
    assert (await edit(api, {"upsert": [rack("rack-1", 10)]})).status_code == 200

    stale = await edit(api, {"upsert": [rack("rack-9", 30)], "hide": ["z-1"]}, etag)
    assert stale.status_code == 412
    unknown = await edit(api, {"remove": ["nowhere"]})
    assert unknown.status_code == 404
    assert "nowhere" in unknown.json()["detail"]
    both = await edit(api, {"upsert": [rack("rack-1", 10)], "remove": ["rack-1"]})
    assert both.status_code == 422
    no_id = rack("x", 0)
    del no_id["properties"]["id"]
    assert (await edit(api, {"upsert": [no_id]})).status_code == 422
    sketch = (await api.get("/api/maps/hall/draft/floors/B1/sketch")).json()
    assert [f["properties"]["id"] for f in sketch["features"]] == ["rack-1"]
    floor = (await api.get("/api/maps/hall/draft")).json()["manifest"]["floors"][0]
    assert floor.get("suppress", []) == []


async def test_a_draft_thrown_away_starts_again_from_the_published_map(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    never = await api.delete("/api/maps/hall/draft")
    assert never.status_code == 409  # never published: the draft is all it has
    assert (await api.post("/api/maps/hall/publish")).status_code == 200
    draft = (await api.get("/api/maps/hall/draft")).json()
    assert (await edit(api, {"upsert": [rack("rack-1", 10)], "hide": ["z-1"]})).status_code == 200
    old = (await api.get("/api/maps/hall/draft")).json()["etag"]

    discarded = await api.delete("/api/maps/hall/draft")
    assert discarded.status_code == 200, discarded.text
    fresh = discarded.json()
    assert fresh["version"]["number"] == draft["version"]["number"]
    assert fresh["etag"] != old  # an editor still holding the old one is refused
    assert fresh["manifest"]["floors"][0].get("suppress", []) == []
    assert "sketch/B1.geojson" not in {f["path"] for f in fresh["files"]}
    assert (await edit(api, {"hide": ["z-1"]}, old)).status_code == 412
    assert len(await entries(api, "map.draft_discard")) == 1

    await api.as_user("viewer")
    assert (await api.delete("/api/maps/hall/draft")).status_code in (403, 404)


async def test_the_map_s_wall_types_are_saved_with_an_edit(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    partition = {"id": "partition-8", "name": "Partition 8 cm", "thickness": 0.08,
                 "height": 2.6, "color": "#E0DDD5"}  # fmt: skip

    done = await edit(api, {"wall_types": [partition]})
    assert done.status_code == 200, done.text
    assert done.json()["draft"]["manifest"]["wall_types"] == [
        {**partition, "color": "#e0ddd5", "to_storey": False, "side": "centre",
         "keep_whole": False, "always_low": False, "finish": None, "opacity": None}
    ]  # fmt: skip
    twice = await edit(api, {"wall_types": [partition, partition]})
    assert twice.status_code == 422
    assert "duplicate wall type" in twice.text
    kept = await edit(api, {"upsert": [rack("rack-1", 10)]})  # no types said: kept
    assert [t["id"] for t in kept.json()["draft"]["manifest"]["wall_types"]] == ["partition-8"]


def walled(id: str, coordinates: list[list[Any]], **properties: Any) -> dict[str, Any]:
    closed = coordinates[0] == coordinates[-1]
    geometry = {"type": "Polygon", "coordinates": [coordinates]} if closed else {
        "type": "LineString", "coordinates": coordinates,
    }  # fmt: skip
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {"id": id, "layer": "walls", "generator": "wall", "building": "b1",
                       **properties},
    }  # fmt: skip


async def test_a_building_s_rooms_are_worked_out_from_the_walls_the_editor_has(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "north", floor="N1", zone="room-2-01")
    assert (await api.post("/api/maps/north/publish")).status_code == 200
    await make_map(api, "hall")
    await edit(api, {"wall_types": [{"id": "thin", "name": "Thin", "thickness": 0.1}]})
    square = [[0, 0], [10, 0], [10, 6], [0, 6], [0, 0]]
    features = [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [square]},
         "properties": {"id": "b1", "layer": "buildings", "generator": "building",
                        "number": "2"}},
        walled("outer", square, thickness=0.3, side="inside"),
        walled("inner", [[5, 0], [5, 6]], type="thin"),  # the map's own kind of wall
    ]  # fmt: skip

    def rooms(body: dict[str, Any]) -> Any:
        return api.client.post(
            "/api/maps/hall/draft/floors/B1/rooms", json=body, headers={"X-FloorMesh-Request": "1"}
        )

    done = await rooms({"building": "b1", "features": features})
    assert done.status_code == 200, done.text
    found = done.json()
    assert found["closed"] is True
    assert [r["properties"]["number"] for r in found["rooms"]] == ["2.01", "2.02"]
    ids = [r["properties"]["id"] for r in found["rooms"]]
    assert ids == ["room-2-01-2", "room-2-02"]  # not the zone the published map has
    xs = sorted(x for r in found["rooms"] for x, _ in r["geometry"]["coordinates"][0])
    assert (xs[0], xs[-1]) == (0.3, 9.7)
    assert {x for x in xs if 4 < x < 6} == {4.95, 5.05}  # the partition 10 cm thick, its type's

    unknown = await rooms({"building": "nowhere", "features": features})
    assert unknown.status_code == 422
    assert "no building 'nowhere'" in unknown.text
    await api.as_user("viewer")
    assert (await rooms({"building": "b1", "features": features})).status_code in (403, 404)


async def test_areas_are_united_into_zones_of_a_use_nothing_written(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")

    def room(id: str, x0: float, x1: float) -> dict[str, Any]:
        ring = [[x0, 0], [x1, 0], [x1, 5], [x0, 5], [x0, 0]]
        properties = {"id": id, "layer": "rooms", "generator": "zone", "type": "room"}
        geometry = {"type": "Polygon", "coordinates": [ring]}
        return {"type": "Feature", "geometry": geometry, "properties": properties}

    def union(body: dict[str, Any]) -> Any:
        return api.client.post(
            "/api/maps/hall/draft/floors/B1/union", json=body, headers={"X-FloorMesh-Request": "1"}
        )

    before = (await api.get("/api/maps/hall/draft")).json()["etag"]
    done = await union({"features": [room("a", 0, 4), room("b", 4.2, 8)], "use": "AGV",
                        "name": "AGV"})  # fmt: skip
    assert done.status_code == 200, done.text
    (zone,) = done.json()["zones"]
    assert zone["properties"] | {"id": None} == {
        "layer": "zone:agv",
        "generator": "zone",
        "type": "agv",
        "name": "AGV",
        "id": None,
        "widget": None,
        "rotation": 0.0,
        "scale": 1.0,
    }  # fmt: skip: no id yet, the editor gives it one
    apart = await union(
        {"features": [room("a", 0, 4), room("b", 4.2, 8)], "use": "agv", "gap": 0.1}
    )
    assert len(apart.json()["zones"]) == 2
    assert (await api.get("/api/maps/hall/draft")).json()["etag"] == before  # nothing written

    line = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            "properties": {"id": "w", "layer": "walls", "generator": "wall"}}  # fmt: skip
    wrong = await union({"features": [line], "use": "agv"})
    assert wrong.status_code == 422
    assert "w is no area" in wrong.text
    await api.as_user("viewer")
    assert (await union({"features": [room("a", 0, 4)], "use": "agv"})).status_code in (403, 404)

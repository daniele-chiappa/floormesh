"""Floors added and taken away on a map's page (`POST /api/maps/{slug}/draft/floors`), the
views showing a map (`GET /api/maps/{slug}/views`), and the check before publishing that
names the views a floor taken away leaves."""

import json
from typing import Any

from httpx import Response

from tests.api.conftest import Api
from tests.api.test_maps_api import make_map


async def edit_floors(api: Api, slug: str, body: dict[str, Any], etag: str = "") -> Response:
    headers = {"if-match": etag} if etag else {}
    return await api.send(
        "POST", f"/api/maps/{slug}/draft/floors", json.dumps(body), "application/json", **headers
    )


async def floors_of(api: Api, slug: str) -> list[tuple[str, float]]:
    manifest = (await api.get(f"/api/maps/{slug}/draft")).json()["manifest"]
    return [(f["id"], f["elevation"]) for f in manifest["floors"]]


async def test_a_floor_goes_above_the_top_one_in_one_revision(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    before = await api.get("/api/maps/hall/draft")
    etag = before.headers["etag"]

    added = await edit_floors(api, "hall", {"add": [{"id": "hall-1", "name": "First floor"}]}, etag)

    assert added.status_code == 200, added.text
    assert added.json()["added"] == ["hall-1"]
    assert added.headers["etag"] == f'"{added.json()["draft"]["etag"]}"'
    assert await floors_of(api, "hall") == [("B1", 0.0), ("hall-1", 3.0)]
    # The same ETag again: someone changed the draft meanwhile.
    stale = await edit_floors(api, "hall", {"add": [{"id": "hall-2"}]}, etag)
    assert stale.status_code == 412
    taken = await edit_floors(api, "hall", {"add": [{"id": "B1"}]})
    assert taken.status_code == 422
    assert "has floor(s) B1 already" in taken.json()["detail"]


async def test_a_floor_with_drawings_goes_only_when_forced_its_sketch_with_it(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    sketch = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [9, 0], [9, 9], [0, 0]]]},
                "properties": {"layer": "floor", "generator": "floor", "id": "f1-floor"},
            }
        ],
    }
    await edit_floors(api, "hall", {"add": [{"id": "F1"}]})
    assert (await api.put("/api/maps/hall/draft/floors/F1/sketch", sketch)).status_code == 200

    refused = await edit_floors(api, "hall", {"remove": ["F1"]})
    assert refused.status_code == 422
    assert "`force: true`" in refused.json()["detail"]

    gone = await edit_floors(api, "hall", {"remove": ["F1"], "force": True})

    assert gone.status_code == 200, gone.text
    assert gone.json()["lost"] == ["floor F1: its sketch, 1 feature(s)"]
    files = [f["path"] for f in gone.json()["draft"]["files"]]
    assert "sketch/F1.geojson" not in files
    last = await edit_floors(api, "hall", {"remove": ["B1"], "force": True})
    assert last.status_code == 422  # a map keeps a floor at least
    assert await floors_of(api, "hall") == [("B1", 0.0)]


async def test_the_views_on_a_map_and_the_floors_they_would_lose(api: Api) -> None:
    await api.create_outsider("hall-editor")  # and signed in as admin
    await make_map(api, "hall")
    await edit_floors(api, "hall", {"add": [{"id": "F1", "name": "First"}]})
    assert (await api.post("/api/maps/hall/publish")).status_code == 200
    listed = {
        "id": "upstairs", "title": "Upstairs", "maps": ["hall"], "floors": ["F1"],
        "visibility": "workspace",
    }  # fmt: skip
    every = {"id": "all", "title": "All floors", "maps": ["hall"], "visibility": "workspace"}
    private = {**every, "id": "mine", "title": "Mine", "visibility": "private"}
    for view in (listed, every, private):
        assert (await api.post("/api/views", view)).status_code == 201, view
    # Who edits the map reads the views shared with the workspace, not the private one.
    hall = (await api.get("/api/maps/hall")).json()["id"]
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    team = (await api.post("/api/teams", {"name": "Hall", "access": "write"})).json()
    await api.put(f"/api/teams/{team['id']}/members/{users['hall-editor']['id']}")
    await api.put(f"/api/teams/{team['id']}/resources/map/{hall}")
    await api.as_user("hall-editor", "outsider-pass")

    shown = (await api.get("/api/maps/hall/views")).json()
    assert shown == {
        "views": [
            {"view": "all", "title": "All floors", "floors": []},
            {"view": "upstairs", "title": "Upstairs", "floors": ["F1"]},
        ],
        "others": 1,
    }
    await edit_floors(api, "hall", {"remove": ["F1"]})

    check = (await api.post("/api/maps/hall/draft/check")).json()

    gone = [i for i in check["issues"] if i["code"] == "view-floor-gone"]
    assert [(i["severity"], i["floor"]) for i in gone] == [
        ("warning", "F1"),
        ("warning", "F1"),
        ("warning", None),
    ]
    assert gone[0]["message"] == (
        "view 'All floors' (all) shows floor 'F1', which the draft no longer has"
    )
    assert gone[0]["phrase"] == {
        "key": "check.viewFloorGone.notListed",
        "params": {"title": "All floors", "view": "all", "floor": "F1"},
    }
    assert gone[1]["message"].endswith(": take it out of the floors the view lists")
    assert gone[1]["phrase"]["key"] == "check.viewFloorGone.listed"
    assert gone[2]["message"].startswith("1 view you cannot read")
    assert check["ok"] is True  # publishing stays free


async def test_who_cannot_read_a_map_does_not_learn_its_views(api: Api) -> None:
    await api.create_outsider()  # and signed in as admin
    await make_map(api, "hall")  # private
    await api.as_user("outsider", "outsider-pass")
    assert (await api.get("/api/maps/hall/views")).status_code == 404

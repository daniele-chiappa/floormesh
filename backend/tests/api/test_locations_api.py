"""Storage locations of published maps (ADR-0040): read by whoever reads the map."""

import json
import uuid
from typing import Any
from urllib.parse import quote

import pytest

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.events import LocationStates
from floormesh.core.locations import LocationStateEntry
from floormesh.core.types import utc_now
from floormesh.views.location_states import LocationStateService
from tests.api.conftest import Api
from tests.api.test_maps_api import make_map
from tests.api.test_tokens import as_token, new_token
from tests.api.test_ws_api import runtime_of


async def test_a_published_map_s_locations_are_read_by_its_readers(api: Api) -> None:
    await api.create_outsider()
    await api.as_user("editor")
    await make_map(api, "hall")
    sketch = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[30, 21], [35.4, 21]]},
                "properties": {
                    "layer": "racks",
                    "generator": "rack",
                    "id": "A",
                    "type": "pallet",
                    "levels": 2,
                    "code_pattern": "A/{column:02}-{level}",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [38, 28]},
                "properties": {
                    "layer": "locations",
                    "generator": "location",
                    "id": "dock",
                    "code": "DOCK 1",
                },
            },
        ],
    }
    saved = await api.send(
        "PUT", "/api/maps/hall/draft/floors/B1/sketch", json.dumps(sketch), "application/json"
    )
    assert saved.status_code == 200, saved.text
    assert (await api.get("/api/maps/hall/locations")).json()["total"] == 0  # not published
    assert (await api.post("/api/maps/hall/publish")).status_code == 200

    listed = (await api.get("/api/maps/hall/locations")).json()
    assert [loc["code"] for loc in listed["locations"]] == [
        "A/01-1",
        "A/01-2",
        "A/02-1",
        "A/02-2",
        "DOCK 1",
    ]
    found = (
        await api.get("/api/maps/hall/locations", params={"prefix": "a/02", "limit": 1})
    ).json()
    assert ([loc["code"] for loc in found["locations"]], found["total"]) == (["A/02-1"], 2)
    one = await api.get(f"/api/maps/hall/locations/{quote('A/02-2', safe='')}")
    assert one.status_code == 200
    assert {k: one.json()[k] for k in ("floor", "source", "bay", "level")} == {
        "floor": "B1",
        "source": "A",
        "bay": 2,
        "level": 2,
    }
    assert (await api.get("/api/maps/hall/locations/A%2F09-1")).status_code == 404

    await api.as_user("outsider", "outsider-pass")  # the map is private
    assert (await api.get("/api/maps/hall/locations")).status_code == 404
    assert (await api.get("/api/maps/hall/locations/DOCK%201")).status_code == 404


async def published_hall(api: Api) -> str:
    """As the editor: the map `hall`, published with a rack of four codes; its id."""
    await api.as_user("editor")
    await make_map(api, "hall")
    rack = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[30, 21], [35.4, 21]]},
        "properties": {
            "layer": "racks",
            "generator": "rack",
            "id": "A",
            "type": "pallet",
            "levels": 2,
            "code_pattern": "A-{column}{level}",
        },
    }
    sketch = json.dumps({"type": "FeatureCollection", "features": [rack]})
    await api.send("PUT", "/api/maps/hall/draft/floors/B1/sketch", sketch, "application/json")
    assert (await api.post("/api/maps/hall/publish")).status_code == 200
    return str((await api.get("/api/maps/hall")).json()["id"])


async def test_a_warehouse_system_writes_the_state_of_locations(api: Api) -> None:
    map_id = await published_hall(api)
    assert (
        await api.put("/api/maps/hall/location-states/A-11", {"occupancy": "full"})
    ).status_code == 403
    created = await new_token(
        api, permissions=["locations:write"], resources=[{"type": "map", "id": map_id}]
    )
    secret, account = created["secret"], created["token"]["account"]["username"]

    async def write(method: str, url: str, body: Any) -> Any:
        answer = await as_token(api, secret, method, f"/api/maps/hall/{url}", json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    batch = [
        {
            "code": "A-11",
            "occupancy": "full",
            "items": [{"article": "SKU-7", "qty": 12, "unit": "pc"}],
        },
        {"code": "A-12", "occupancy": "empty", "at": "2026-10-03T08:00:00Z"},
        {"code": "Z-99", "occupancy": "full"},
    ]
    told = runtime_of(api).bus.subscribe(LocationStates, name="told")
    assert await write("POST", "location-states", {"states": batch}) == {
        "changed": 2,
        "stale": [],
        "unknown": ["Z-99"],
    }
    states = (await as_token(api, secret, "GET", "/api/maps/hall/location-states")).json()
    assert [(s["code"], s["occupancy"], s["source"]) for s in states] == [
        ("A-11", "full", f"api:{account}"),
        ("A-12", "empty", f"api:{account}"),
    ]
    assert states[0]["items"] == [
        {"article": "SKU-7", "description": None, "qty": 12.0, "unit": "pc", "lot": None}
    ]
    assert states[1]["updated_at"] == "2026-10-03T08:00:00Z"

    # Saying the same again changes nothing; an older write is dropped.
    again = await write("POST", "location-states", {"states": batch[:1]})
    older = {"occupancy": "full", "at": "2026-10-03T07:00:00Z"}
    assert (again["changed"], (await write("PUT", "location-states/A-12", older))["stale"]) == (
        0,
        ["A-12"],
    )
    assert (await write("PUT", "location-states/A-21", {"occupancy": "blocked"}))["changed"] == 1
    unknown = await as_token(api, secret, "PUT", "/api/maps/hall/location-states/Z-1", json={})
    assert unknown.status_code == 404
    cleared = await as_token(api, secret, "DELETE", "/api/maps/hall/location-states/A-21")
    assert cleared.status_code == 204
    # Who wrote them, for outbound connectors not to send it back there (ADR-0042).
    events = told.drain()
    assert len(events) == 3
    assert {e.origin() for e in events} == {f"api:{account}"}

    await api.as_user("viewer")  # reads the map: reads the states, writes none
    one = await api.get(f"/api/maps/hall/location-states/{quote('A-11')}")
    assert (one.status_code, one.json()["occupancy"]) == (200, "full")
    assert (await api.get("/api/maps/hall/location-states/A-21")).status_code == 404
    assert (await api.delete("/api/maps/hall/location-states/A-11")).status_code == 403
    await api.create_outsider()
    await api.as_user("outsider", "outsider-pass")
    assert (await api.get("/api/maps/hall/location-states")).status_code == 404


def location_states_of(api: Api) -> LocationStateService:
    service = runtime_of(api).location_states
    assert service is not None
    return service


async def test_connectors_hand_states_over_and_they_are_written_in_order(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    await published_hall(api)
    service = location_states_of(api)

    full = LocationStateEntry(code="A-11", occupancy="full")
    assert service.submit("hall", [full, LocationStateEntry(code="A-12")], "wms") is None
    assert service.submit_clear("hall", "A-12", "wms") is None
    unknown = [LocationStateEntry(code=f"Z-{n}") for n in range(5)]
    later = LocationStateEntry(code="A-21", occupancy="partial")
    assert service.submit("hall", [later, *unknown], "wms") == (
        "not locations of the published map 'hall': Z-0, Z-1, Z-2 and 2 more"
    )
    assert service.submit_clear("hall", "Z-0", "wms") is not None
    monkeypatch.setattr("floormesh.views.location_states.MAX_PENDING", 3)
    assert service.submit("hall", [full], "wms") == (
        "1 state(s) dropped: too many waiting to be written"
    )
    await service.flush()

    states = (await api.get("/api/maps/hall/location-states")).json()
    assert [(s["code"], s["occupancy"], s["source"]) for s in states] == [
        ("A-11", "full", "wms"),
        ("A-21", "partial", "wms"),
    ]
    assert service.submit("nowhere", [full], "wms") is not None  # no such map


async def test_a_sample_message_shows_the_location_states_it_would_write(api: Api) -> None:
    await published_hall(api)
    definition = {
        "id": "wms",
        "type": "mqtt-generic",
        "config": {
            "subscriptions": [
                {
                    "topic": "wms/{code}",
                    "remove_on_empty": True,
                    "location": {"map": "hall", "code": "{code}", "occupancy": "$.state"},
                }
            ]
        },
    }

    async def trial(topic: str, payload: str) -> Any:
        body = {"definition": definition, "topic": topic, "payload": payload}
        answer = await api.post("/api/connectors/instances/try-mapping", body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    known = await trial("wms/A-11", '{"state": "full"}')
    assert known["locations"] == [
        {"map": "hall", "code": "A-11", "occupancy": "full", "items": [], "attributes": {}}
    ]
    assert (known["patches"], known["notes"], known["clears"]) == ([], [], None)
    unknown = await trial("wms/Z-1", '{"state": "full"}')
    assert unknown["notes"] == [
        "Z-1 is not a location of the published map hall: it would be dropped"
    ]
    assert (await trial("wms/A-11", ""))["clears"] == {"map": "hall", "code": "A-11"}


async def test_a_view_s_viewers_and_visitors_search_it(api: Api) -> None:
    map_id = await published_hall(api)
    await location_states_of(api).apply(
        "hall",
        uuid.UUID(map_id),
        [
            LocationStateEntry(code="A-11", items=({"article": "SKU-7", "qty": 2},)),  # type: ignore[arg-type]
            LocationStateEntry(code="A-22", items=({"article": "SKU-70"},)),  # type: ignore[arg-type]
        ],
        "wms",
    )
    now = utc_now()
    runtime_of(api).ingestor.ingest(
        EntityPatch(
            id="agv-a1",
            source="fleet",
            kind="agv",
            position=Position(x=31, y=22, floor="B1", ts_source=now, ts_received=now),
        )
    )
    view = {
        "id": "stock",
        "title": "Stock",
        "maps": ["hall"],
        "locations": True,
        "search": {"locations": True, "articles": {}},
        "visibility": "public",  # to be shared
    }
    assert (await api.post("/api/views", view)).status_code == 201

    async def search(url: str, q: str) -> list[tuple[str, str]]:
        answer = await api.get(url, params={"q": q})
        assert answer.status_code == 200, answer.text
        return [(hit["provider"], hit["label"]) for hit in answer.json()["hits"]]

    assert await search("/api/views/stock/search", "a-2") == [
        ("locations", "A-21"),
        ("locations", "A-22"),
    ]
    assert await search("/api/views/stock/search", "sku-7") == [
        ("articles", "SKU-7"),
        ("articles", "SKU-70"),
    ]
    assert await search("/api/views/stock/search", "AGV-A") == [("entities", "agv-a1")]
    too_long = await api.get("/api/views/stock/search", params={"q": "x" * 65})
    assert too_long.status_code == 422

    token = (await api.post("/api/views/stock/shares", {})).json()["token"]
    plain = {"id": "plain", "title": "Plain", "maps": ["hall"]}
    assert (await api.post("/api/views", plain)).status_code == 201
    assert await search("/api/views/plain/search", "a-2") == []  # entities only, by default
    await api.logout()
    opened = (await api.post(f"/api/share/{token}", {})).json()
    assert (opened["locations"], opened["search"]["locations"]) == (True, True)
    assert await search(f"/api/share/{token}/search", "a-11") == [("locations", "A-11")]
    assert len(await search(f"/api/share/{token}/search", "sku")) == 2
    assert (await api.get("/api/views/stock/search", params={"q": "a"})).status_code == 401


async def test_a_batch_of_the_most_states_is_written_at_once(api: Api) -> None:
    """5,000 states, 7 arguments each: more than one statement takes (step 17's bench)."""
    await api.as_user("editor")
    await make_map(api, "big")
    rack = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[10, 10], [77.5, 10]]},
        "properties": {
            "layer": "racks",
            "generator": "rack",
            "id": "R",
            "type": "shelving",
            "bay_width": 2.7,
            "slots_per_bay": 10,
            "double_sided": True,
            "level_heights": " ".join(["0.4"] * 10),
            "code_pattern": "{bay:02}-{level:02}-{slot:02}{side:A}",
        },
    }
    sketch = {"type": "FeatureCollection", "features": [rack]}
    saved = await api.send(
        "PUT", "/api/maps/big/draft/floors/B1/sketch", json.dumps(sketch), "application/json"
    )
    assert saved.status_code == 200, saved.text
    assert (await api.post("/api/maps/big/publish")).status_code == 200
    assert (await api.get("/api/maps/big/locations?limit=1")).json()["total"] == 5000
    created = await new_token(api, includes_all=True, permissions=["locations:write"])
    codes = [
        f"{bay:02}-{level:02}-{slot:02}{side}"
        for bay in range(1, 26)
        for level in range(1, 11)
        for slot in range(1, 11)
        for side in "AB"
    ]
    batch = [{"code": code, "occupancy": "full"} for code in codes]
    written = await as_token(
        api, created["secret"], "POST", "/api/maps/big/location-states", json={"states": batch}
    )
    assert written.status_code == 200, written.text
    assert written.json() == {"changed": 5000, "stale": [], "unknown": []}

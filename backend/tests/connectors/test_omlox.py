"""omlox hubs (ADR-0046): locations, trackables, frames, fences, the hub's API."""

import asyncio
import json
import math
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from websockets.asyncio.server import ServerConnection, serve

from floormesh.connectors import omlox
from floormesh.connectors.definitions import check_definition
from floormesh.connectors.mapping import MappingError
from floormesh.connectors.omlox import (
    Georeference,
    OmloxConfig,
    OmloxConnector,
    OmloxLocation,
    OmloxTrackable,
    location_to_patches,
    site_point,
)
from floormesh.connectors.registry import ConnectorRegistry
from tests.connectors.support import make_context
from tests.support import FakeClock

CONFIG = OmloxConfig(hub_url="https://hub.example.com", floors={"0": "A1"})
TRACKABLE = "b2f8a1e0-0000-4000-8000-000000000001"
GEO = Georeference(latitude=45.0, longitude=9.0, at=(10.0, 20.0))
NORTH_A_DEGREE = 111_131.779
EAST_A_DEGREE = 78_846.81
"""A degree at 45°, along the meridian and along the parallel, metres: from the WGS 84
series (111132.954 - 559.822 cos 2φ + 1.175 cos 4φ; 111412.84 cos φ - 93.5 cos 3φ +
0.118 cos 5φ), not from the code under test."""


def location(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "position": {"type": "Point", "coordinates": [12.5, 4.0, 1.2]},
        "source": "zone-uwb-1",
        "provider_type": "uwb",
        "provider_id": "77:4f:34:69:27:40",
        "trackables": [TRACKABLE],
        "timestamp_generated": "2026-09-26T12:00:00Z",
        "crs": "local",
        "floor": 0,
        "accuracy": 0.3,
    }
    return {**data, **changes}


def patches(config: OmloxConfig = CONFIG, **changes: Any) -> list[Any]:
    return location_to_patches(OmloxLocation.model_validate(location(**changes)), config, "omlox")


def test_one_patch_per_trackable() -> None:
    [patch] = patches()

    assert patch.id == f"trackable:{TRACKABLE}"
    assert patch.position is not None
    assert (patch.position.x, patch.position.y, patch.position.z) == (12.5, 4.0, 1.2)
    assert patch.position.floor == "A1"
    assert patch.attributes == {
        "provider_type": "uwb",
        "provider_id": "77:4f:34:69:27:40",
        "accuracy": 0.3,
    }


def test_providers_without_trackables_become_entities_too() -> None:
    [patch] = patches(trackables=[], position={"coordinates": [1, 2]})

    assert patch.id == "provider:77:4f:34:69:27:40"
    assert patch.position is not None
    assert patch.position.z == 0.0


def test_trackables_name_their_entities_and_may_choose_their_kind() -> None:
    known = {
        TRACKABLE: OmloxTrackable(id=TRACKABLE, name="Forklift 7", properties={"kind": "forklift"})
    }
    [patch] = location_to_patches(OmloxLocation.model_validate(location()), CONFIG, "o", known)
    odd = {TRACKABLE: OmloxTrackable(id=TRACKABLE, properties={"kind": "Not A Kind!"})}
    [plain] = location_to_patches(OmloxLocation.model_validate(location()), CONFIG, "o", odd)

    assert (patch.kind, (patch.attributes or {}).get("name")) == ("forklift", "Forklift 7")
    assert plain.kind == "tag"


def test_wgs84_points_land_on_the_site_by_its_georeference() -> None:
    assert site_point(9.0, 45.0, GEO) == pytest.approx((10.0, 20.0))
    north = site_point(9.0, 45.001, GEO)
    east = site_point(9.001, 45.0, GEO)
    assert north == pytest.approx((10.0, 20.0 + NORTH_A_DEGREE / 1000), abs=0.01)
    assert east == pytest.approx((10.0 + EAST_A_DEGREE / 1000, 20.0), abs=0.01)
    # A kilometre away as well, where a sphere's radius put points metres off.
    assert site_point(9.0, 45.01, GEO)[1] == pytest.approx(20.0 + NORTH_A_DEGREE / 100, abs=0.01)
    assert site_point(9.01, 45.0, GEO)[0] == pytest.approx(10.0 + EAST_A_DEGREE / 100, abs=0.01)
    # A site whose x axis points north: north is along x, east is towards -y.
    turned = GEO.model_copy(update={"bearing": 0.0})
    assert site_point(9.0, 45.001, turned) == pytest.approx(
        (10.0 + NORTH_A_DEGREE / 1000, 20.0), abs=0.01
    )
    assert site_point(9.001, 45.0, turned)[1] < 20.0


def test_a_geographic_location_with_its_course() -> None:
    config = CONFIG.model_copy(update={"georeference": GEO})
    [patch] = patches(
        config, crs="EPSG:4326", position={"coordinates": [9.0, 45.001, 30.0]}, course=0
    )

    assert patch.position is not None
    assert (patch.position.x, patch.position.y) == pytest.approx(
        (10.0, 20.0 + NORTH_A_DEGREE / 1000), abs=0.01
    )
    assert patch.position.z == 0.0  # a height above the ellipsoid is not one above the floor
    assert patch.position.theta == pytest.approx(math.pi / 2)  # heading north: along +y


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"crs": "EPSG:4326"}, "needs the instance's georeference"),
        ({"crs": "EPSG:3857"}, "not supported"),
        ({"floor": 3}, "no FloorMesh floor"),
        ({"timestamp_generated": None}, "timestamp"),
    ],
)
def test_what_cannot_be_placed_is_refused(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(MappingError, match=message):
        patches(**changes)


def test_the_hub_url_is_http() -> None:
    assert OmloxConfig(hub_url="https://hub.example.com/").socket_url == (
        "wss://hub.example.com/v2/ws/socket"
    )
    with pytest.raises(ValueError, match="http"):
        OmloxConfig(hub_url="hub.example.com")


class Hub:
    """An omlox hub on a local port: its WebSocket API, and its REST API by `rest`."""

    def __init__(self) -> None:
        self.connections = 0
        self.subscriptions: list[dict[str, Any]] = []
        self.sockets: list[ServerConnection] = []
        self.answer: dict[str, Any] | None = None
        """Sent instead of `subscribed`, when set (an error)."""
        self.requests: list[httpx.Request] = []

    async def handler(self, socket: ServerConnection) -> None:
        self.connections += 1
        self.sockets.append(socket)
        async for raw in socket:
            message = json.loads(raw)
            self.subscriptions.append(message)
            reply = self.answer or {
                "event": "subscribed",
                "topic": message["topic"],
                "subscription_id": len(self.subscriptions),
            }
            await socket.send(json.dumps(reply))

    async def send(self, topic: str, payload: list[dict[str, Any]]) -> None:
        message = {"event": "message", "topic": topic, "subscription_id": 1, "payload": payload}
        await self.sockets[-1].send(json.dumps(message))

    def rest(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        trackable = {"id": TRACKABLE, "name": "Forklift 7", "properties": {"kind": "forklift"}}
        return httpx.Response(200, json=[trackable])


async def wait_for(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition was not met in time")


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Hub:
    hub = Hub()
    transport = httpx.MockTransport(hub.rest)
    monkeypatch.setattr(
        omlox, "http_client", lambda timeout: httpx.AsyncClient(transport=transport)
    )
    return hub


async def test_locations_and_fences_from_the_hub(hub: Hub, clock: FakeClock) -> None:
    async with serve(hub.handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = OmloxConfig(
            hub_url=f"http://127.0.0.1:{port}",
            token=SecretStr("t0ken"),
            floors={"0": "A1"},
            fences=True,
        )
        connector = OmloxConnector("hub", config, make_context(clock), type_name="omlox")
        store = connector.context.ingestor.store
        entity_id = f"trackable:{TRACKABLE}"
        await connector.start()
        try:
            await wait_for(lambda: len(hub.subscriptions) == 2)
            # A fence entered before the first location: told with it.
            await hub.send("fence_events", [{"fence_id": "dock", "event_type": "region_entry",
                                             "trackable_id": TRACKABLE}])  # fmt: skip
            await hub.send("location_updates", [location()])
            await wait_for(lambda: store.get(entity_id) is not None)
            first = store.get(entity_id)
            await hub.send("fence_events", [{"fence_id": "dock", "event_type": "region_exit",
                                             "trackables": [TRACKABLE]}])  # fmt: skip
            await wait_for(lambda: store.get(entity_id).attributes.get("omlox_fences") == [])  # type: ignore[union-attr]
            await hub.send("location_updates", [location(crs="EPSG:3857")])
            await wait_for(lambda: connector.health.snapshot().rejected_total == 1)
            health = connector.health.snapshot()
        finally:
            await connector.stop()

    assert first is not None
    assert (first.kind, first.attributes["name"]) == ("forklift", "Forklift 7")
    assert first.attributes["omlox_fences"] == ["dock"]
    assert first.position is not None
    assert (first.position.x, first.position.y, first.position.floor) == (12.5, 4.0, "A1")
    assert [(s["topic"], s["params"]) for s in hub.subscriptions] == [
        ("location_updates", {"access_token": "t0ken"}),
        ("fence_events", {"access_token": "t0ken"}),
    ]
    assert hub.requests[0].url.path == "/v2/trackables"
    assert hub.requests[0].headers["authorization"] == "Bearer t0ken"
    assert health.state == "connected"
    assert "not supported" in (health.last_error or "")


async def test_a_refusal_or_a_dropped_connection_starts_it_again(
    hub: Hub, clock: FakeClock
) -> None:
    hub.answer = {"event": "error", "code": 10004, "description": "invalid token"}
    async with serve(hub.handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = OmloxConfig(hub_url=f"http://127.0.0.1:{port}", default_floor="A1")
        connector = OmloxConnector("hub", config, make_context(clock), type_name="omlox")
        connector.restart_delay = 0.01
        await connector.start()
        try:
            await wait_for(lambda: hub.connections >= 2)
            refused = connector.health.snapshot()
            hub.answer = None
            connections = hub.connections
            await wait_for(lambda: connector.health.snapshot().state == "connected")
            await hub.sockets[-1].close()  # the hub goes away
            await wait_for(lambda: hub.connections > connections + 1)
        finally:
            await connector.stop()

    assert refused.state == "error"
    assert "invalid token (10004)" in (refused.last_error or "")


async def test_a_connection_test_reads_the_trackables(hub: Hub) -> None:
    said = await OmloxConnector.probe(CONFIG)
    assert said == "https://hub.example.com: 1 trackable(s)"


def test_its_token_is_a_reference() -> None:
    registry = ConnectorRegistry.discover()
    config = {"hub_url": "https://hub.example.com", "default_floor": "A1"}
    assert check_definition("omlox", config | {"token": "env:OMLOX_TOKEN"}, registry,
                            {"OMLOX_TOKEN": "x"}) == []  # fmt: skip
    [problem] = check_definition("omlox", config | {"token": "t0ken"}, registry, {})
    assert problem.startswith("token is a secret: write where to read it")

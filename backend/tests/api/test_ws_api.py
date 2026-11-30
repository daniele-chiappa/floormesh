"""`/ws` end to end: sessions, share links, filters and privacy, closing (criterion 8)."""

import asyncio
import json
from itertools import count
from pathlib import Path
from typing import Any

import shapely

from floormesh.core.entity import EntityPatch
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory
from tests.api.wsclient import WsClient
from tests.support import pos

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
SOURCE = "secret-source-7"
_ticks = count(1)


def runtime_of(api: Api) -> Runtime:
    runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    return runtime


def ws(api: Api, *, signed_in: bool = True, **options: Any) -> WsClient:
    cookies = {}
    if signed_in and (token := api.client.cookies.get("floormesh_session")):
        cookies["floormesh_session"] = token
    return WsClient(api.client._transport.app, cookies=cookies, **options)  # type: ignore[attr-defined]


def put(api: Api, entity_id: str, kind: str, x: float, y: float, **fields: Any) -> None:
    floor = fields.pop("floor", "A1")
    patch = {
        "id": entity_id,
        "source": SOURCE,
        "kind": kind,
        "position": pos(x, y, t=next(_ticks), floor=floor),
        **fields,
    }
    runtime_of(api).ingestor.ingest(EntityPatch.model_validate(patch))


def inside(api: Api, zone_id: str) -> tuple[float, float]:
    zone = next(z for z in runtime_of(api).zones.zones if z.id == zone_id)
    point = shapely.Polygon(zone.shape).representative_point()
    return point.x, point.y


def outside_zones(api: Api) -> tuple[float, float]:
    zones = runtime_of(api).zones
    for x in range(1, 60):
        for y in range(1, 30):
            if not zones.locate(pos(x, y)):
                return float(x), float(y)
    raise AssertionError("no point outside every zone")


async def share(api: Api, view: str = "wallboard", **options: object) -> str:
    await api.as_user("admin")
    response = await api.post(f"/api/views/{view}/shares", options)
    assert response.status_code == 201, response.text
    token: str = response.json()["token"]
    return token


async def refused(client: WsClient, message: dict[str, Any]) -> tuple[str, int | None]:
    """Subscribe, expecting an error and a close."""
    await client.send(message)
    [error] = await client.until_closed()
    assert error["type"] == "error"
    return error["code"], client.close_code


def ids(message: dict[str, Any]) -> set[str]:
    return {entity["id"] for entity in message.get("entities", [])}


async def collect(client: WsClient, seconds: float = 0.5) -> list[dict[str, Any]]:
    messages = []
    try:
        async with asyncio.timeout(seconds):
            while True:
                messages.append(await client.receive())
    except TimeoutError:
        return messages


# --- signed-in subscribers ------------------------------------------------------------------


async def test_signed_in_users_watch_the_views_they_can_read(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        put(api, "agv-01", "agv", 5, 5, tags=["line-3"], status="moving")
        put(api, "agv-02", "agv", 6, 5, tags=["line-1"])
        put(api, "fork-01", "forklift", 7, 5, tags=["line-3"])
        put(api, "badge-1", "person", 8, 5)
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            snapshot = await client.receive()
            put(api, "agv-01", "agv", 9, 5)
            put(api, "agv-02", "agv", 9, 6)
            delta = await client.receive()

    assert snapshot["type"] == "snapshot"
    assert snapshot["view"] == {
        "view": "logistics-agv",
        "title": "Logistics \u2013 AGV fleet",
        "maps": ["demo-plant"],
        "floors": ["A1"],
        "elevations": {"A1": 0.0},
        "persons": "hidden",
        "can_move": False,
        "can_edit_links": False,
        "can_operate": False,
        "can_acknowledge_alarms": False,
        "can_shelve_alarms": False,
        "can_assign": False,
    }
    assert ids(snapshot) == {"agv-01", "fork-01"}
    assert (delta["type"], ids(delta)) == ("delta", {"agv-01"})


async def test_a_subscription_may_name_a_few_entities(running_app: AppFactory) -> None:
    """A light component of an intranet page watches one vehicle of a view (ADR-0035)."""
    async with running_app(demo_site_dir=DEMO) as api:
        put(api, "agv-01", "agv", 5, 5, tags=["line-3"])
        put(api, "agv-02", "agv", 6, 5, tags=["line-3"])
        await api.as_user("viewer")
        async with ws(api) as client:
            subscribe = {"type": "subscribe", "view": "logistics-agv", "entities": ["agv-02"]}
            await client.send(subscribe)
            snapshot = await client.receive()
            put(api, "agv-01", "agv", 9, 5, tags=["line-3"])
            put(api, "agv-02", "agv", 9, 6, tags=["line-3"])
            delta = await client.receive()

    assert ids(snapshot) == {"agv-02"}
    assert (delta["type"], ids(delta)) == ("delta", {"agv-02"})


async def test_cables_carry_their_name_and_attributes(running_app: AppFactory) -> None:
    """For the window a click on a cable opens: its name, attributes, ports at both ends."""
    widgets = DEMO.parents[1] / "widgets"
    async with running_app(demo_site_dir=DEMO, widgets_dir=widgets) as api:
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "network"})
            snapshot = await client.receive()

    cables = {link["id"]: link for link in snapshot["links"] if link["origin"] == "link"}
    fibre = cables["fibre-cab-a-cab-b"]
    assert (fibre["name"], fibre["attributes"]) == ("Backbone A-B", {"strands": 12, "type": "OM4"})
    assert (fibre["a"]["port"], fibre["b"]["port"]) == ("xe-0/0/1", "xe-0/0/1")
    assert (cables["sw-a1-ap-01"]["name"], cables["sw-a1-ap-01"]["attributes"]) == (None, {})


async def test_subscribing_needs_a_session_or_a_share_link(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api, ws(api, signed_in=False) as client:
        outcome = await refused(client, {"type": "subscribe", "view": "logistics-agv"})

    assert outcome == ("unauthenticated", 4401)


async def test_views_you_cannot_read_do_not_exist(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        created = await api.post(
            "/api/views", {"id": "secret-view", "title": "Secret", "maps": ["demo-plant"]}
        )
        assert created.status_code == 201, created.text
        await api.create_outsider()
        await api.as_user("outsider", "outsider-pass")
        async with ws(api) as hidden, ws(api) as unknown:
            private = await refused(hidden, {"type": "subscribe", "view": "secret-view"})
            missing = await refused(unknown, {"type": "subscribe", "view": "no-such-view"})

    assert private == missing == ("not_found", 4404)


async def test_foreign_pages_cannot_use_the_session(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        token = await share(api)
        subscribe = {"type": "subscribe", "view": "logistics-agv"}
        async with ws(api, origin="http://evil.example") as foreign:
            outcome = await refused(foreign, subscribe)
        async with ws(api, origin="http://test") as same_origin:
            await same_origin.send(subscribe)
            allowed = await same_origin.receive()
        async with ws(api, origin="http://evil.example", signed_in=False) as embedded:
            await embedded.send({"type": "subscribe", "share": token})
            shared = await embedded.receive()  # a share token is not an ambient credential

    assert outcome == ("forbidden_origin", 4403)
    assert allowed["type"] == shared["type"] == "snapshot"


async def test_a_bearer_token_works_from_any_origin(running_app: AppFactory) -> None:
    """Only the session cookie is an ambient credential (ADR-0035)."""
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        created = await api.post(
            "/api/tokens", {"name": "Display", "access": "read", "includes_all": True}
        )
        secret = created.json()["secret"]
        await api.logout()
        app = api.client._transport.app  # type: ignore[attr-defined]
        bearer = {"authorization": f"Bearer {secret}"}
        async with WsClient(app, headers=bearer, origin="http://elsewhere.example") as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            assert (await client.receive())["type"] == "snapshot"


async def test_people_in_full_only_for_holders_of_persons_full(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        put(api, "badge-1", "person", 8, 5, attributes={"name": "Ada"})
        await api.as_user("admin")
        created = await api.post(
            "/api/views",
            {
                "id": "people-full",
                "title": "People",
                "maps": ["demo-plant"],
                "privacy": {"persons": "full"},
                "visibility": "workspace",
            },
        )
        view_id = created.json()["id"]
        users = {u["username"]: u for u in (await api.get("/api/users")).json()}
        team = (
            await api.post(
                "/api/teams", {"name": "Safety", "access": "read", "permissions": ["persons:full"]}
            )
        ).json()
        await api.put(f"/api/teams/{team['id']}/members/{users['viewer']['id']}")
        await api.put(f"/api/teams/{team['id']}/resources/view/{view_id}")
        subscribe = {"type": "subscribe", "view": "people-full"}
        async with ws(api) as admin:
            await admin.send(subscribe)
            as_admin = await admin.receive()
        await api.as_user("viewer")
        async with ws(api) as safety:
            await safety.send(subscribe)
            as_safety = await safety.receive()

    def people(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        return [e for e in snapshot["entities"] if e["kind"] == "person"]

    assert as_admin["view"]["persons"] == "anonymized"  # never implicit, not even for admins
    [anonymous] = people(as_admin)
    assert anonymous["id"] != "badge-1"
    assert anonymous["attributes"] == {}
    assert as_safety["view"]["persons"] == "full"
    [ada] = people(as_safety)
    assert (ada["id"], ada["attributes"]) == ("badge-1", {"name": "Ada"})


# --- share links (criterion 8) ---------------------------------------------------------------


async def test_share_links_stream_only_what_the_view_shows(running_app: AppFactory) -> None:
    """The wallboard shows vehicles and sensors of A1, and people only as head counts."""
    async with running_app(demo_site_dir=DEMO) as api:
        danger = inside(api, "press-area")
        put(api, "agv-01", "agv", 5, 5, attributes={"battery": 80})
        put(api, "temp-01", "sensor", 6, 5, attributes={"temperature": 21.5})
        put(api, "fork-01", "forklift", 7, 5)  # not one of the view's kinds
        put(api, "agv-b1", "agv", 5, 5, floor="B1")  # not one of the view's floors
        put(api, "badge-1", "person", *danger, attributes={"name": "Ada Lovelace"})
        token = await share(api)
        await api.logout()

        async with ws(api, signed_in=False) as client:
            await client.send({"type": "subscribe", "share": token})
            snapshot = await client.receive()
            put(api, "fork-01", "forklift", 8, 5)
            put(api, "agv-b1", "agv", 6, 5, floor="B1")
            put(api, "badge-1", "person", *outside_zones(api))  # leaves the press area
            put(api, "agv-01", "agv", 6, 6)
            later = await collect(client)

    everything = json.dumps([snapshot, *later])
    assert ids(snapshot) == {"agv-01", "temp-01"}
    assert snapshot["view"]["persons"] == "aggregated"
    # One person in the press area is too few to be told: the floor counts them.
    assert snapshot["persons"] == [{"floor": "A1", "zone": None, "count": 1}]
    assert set().union(*(ids(m) for m in later)) == {"agv-01"}
    assert [m["persons"] for m in later if m.get("persons")] == []
    assert not [m for m in later if m["type"] in ("event", "removed")]
    for leak in ("fork-01", "agv-b1", "badge-1", "Ada", SOURCE, "filters", "person-"):
        assert leak not in everything, leak


async def test_protected_links_need_their_password(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        token = await share(api, password="wall-screen-pass")
        await api.logout()
        async with ws(api) as bare, ws(api) as wrong, ws(api) as right:
            without = await refused(bare, {"type": "subscribe", "share": token})
            mistaken = await refused(
                wrong, {"type": "subscribe", "share": token, "password": "guess"}
            )
            await right.send({"type": "subscribe", "share": token, "password": "wall-screen-pass"})
            opened = await right.receive()

    assert without == mistaken == ("password_required", 4401)
    assert opened["type"] == "snapshot"


async def test_revoking_a_link_closes_its_connections(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        token = await share(api)
        [link] = (await api.get("/api/views/wallboard/shares")).json()
        async with ws(api, signed_in=False) as client:
            await client.send({"type": "subscribe", "share": token})
            await client.receive()

            revoked = await api.delete(f"/api/views/wallboard/shares/{link['id']}")
            messages = await client.until_closed()
        async with ws(api, signed_in=False) as again:
            retry = await refused(again, {"type": "subscribe", "share": token})

    assert revoked.status_code == 204
    assert messages[-1] == {
        "type": "error",
        "code": "access_ended",
        "message": "the share link was revoked",
    }
    assert client.close_code == 4410
    assert retry == ("not_found", 4404)


async def test_a_view_that_stops_being_public_closes_its_links(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        token = await share(api)
        view = (await api.get("/api/views/wallboard")).json()
        async with ws(api, signed_in=False) as client:
            await client.send({"type": "subscribe", "share": token})
            await client.receive()

            changed = await api.put(
                "/api/views/wallboard", {**view["spec"], "visibility": "workspace"}
            )
            messages = await client.until_closed()

    assert changed.status_code == 200, changed.text
    assert messages[-1]["code"] == "access_ended"
    assert client.close_code == 4410


async def test_connections_per_share_link_are_limited(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, ws_max_connections_per_share=1) as api:
        token = await share(api)
        async with ws(api, signed_in=False) as first, ws(api, signed_in=False) as second:
            await first.send({"type": "subscribe", "share": token})
            await first.receive()
            outcome = await refused(second, {"type": "subscribe", "share": token})

    assert outcome == ("too_many_connections", 4429)


# --- when access changes -------------------------------------------------------------------------


async def test_editing_a_view_asks_its_subscribers_to_subscribe_again(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            await api.sign_in_as("admin")
            view = (await api.get("/api/views/logistics-agv")).json()
            await api.put("/api/views/logistics-agv", {**view["spec"], "title": "AGVs"})
            messages = await client.until_closed()

    assert messages[-1]["code"] == "view_changed"
    assert client.close_code == 4409


async def test_publishing_a_map_of_the_view_asks_to_subscribe_again(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            assert (await api.get("/api/maps/demo-plant/draft")).status_code == 200
            published = await api.post("/api/maps/demo-plant/publish")
            messages = await client.until_closed()

    assert published.status_code == 200, published.text
    assert messages[-1]["code"] == "view_changed"


async def test_signing_out_ends_the_subscription(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, ws_revalidate_interval=0.1) as api:
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            await api.logout()
            messages = await client.until_closed()

    assert messages[-1] == {"type": "error", "code": "access_ended", "message": "the session ended"}
    assert client.close_code == 4410


async def test_the_socket_closes_cleanly_when_the_client_leaves(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            assert len(runtime_of(api).live.sessions) == 1
        for _ in range(50):
            if not runtime_of(api).live.sessions:
                break
            await asyncio.sleep(0.01)

        assert runtime_of(api).live.sessions == frozenset()

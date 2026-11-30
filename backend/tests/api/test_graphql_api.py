"""`/graphql`: the same access checks, filters and privacy as REST and the WebSocket."""

import json
from datetime import timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from floormesh.core.entity import EntityPatch
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
SOURCE = "secret-source-9"
_moves = count(1)


def runtime_of(api: Api) -> Runtime:
    runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    return runtime


def put(api: Api, entity_id: str, kind: str, x: float, y: float, **fields: Any) -> None:
    ts = utc_now() - timedelta(minutes=5) + timedelta(seconds=next(_moves))
    position = {"x": x, "y": y, "floor": fields.pop("floor", "A1"), "ts_source": ts}
    patch = {"id": entity_id, "source": SOURCE, "kind": kind, "position": position, **fields}
    runtime_of(api).ingestor.ingest(EntityPatch.model_validate(patch))


async def gql(api: Api, query: str, **variables: Any) -> dict[str, Any]:
    response = await api.post("/graphql", {"query": query, "variables": variables})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def codes(body: dict[str, Any]) -> list[str]:
    return [e.get("extensions", {}).get("code", e["message"]) for e in body.get("errors", [])]


async def share(api: Api, view: str = "wallboard", **options: object) -> str:
    await api.as_user("admin")
    response = await api.post(f"/api/views/{view}/shares", options)
    assert response.status_code == 201, response.text
    token: str = response.json()["token"]
    return token


LIVE = """live { floors persons personCounts { floor zone count }
  entities { id kind status attributes tags widget position { x floor } } }"""


async def test_anonymous_callers_see_public_configuration_only(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        public = await gql(
            api, "{ me { username } authConfig { loginField } widgets { id parts } }"
        )
        private = await gql(api, "{ maps { slug } }")
        connectors = await gql(api, "{ connectors { id } }")

    assert public["data"]["me"] is None
    assert public["data"]["authConfig"] == {"loginField": "username"}
    assert "generic" in {w["id"] for w in public["data"]["widgets"]}
    assert codes(private) == codes(connectors) == ["UNAUTHENTICATED"]


async def test_maps_and_views_follow_read_access(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        await api.post(
            "/api/views", {"id": "secret-view", "title": "Secret", "maps": ["demo-plant"]}
        )
        await api.create_outsider()
        await api.as_user("outsider", "outsider-pass")
        body = await gql(
            api,
            """{ me { username } maps { slug published { number floors } }
                 map(slug: "demo-plant") { title scene(floor: "A1") nope: scene(floor: "Z9") }
                 views { slug } secret: view(slug: "secret-view") { slug }
                 unknown: view(slug: "no-such-view") { slug } }""",
        )

    data = body["data"]
    assert "errors" not in body
    assert data["me"] == {"username": "outsider"}
    assert data["maps"] == [
        {"slug": "demo-cad", "published": {"number": 1, "floors": ["C1"]}},
        {"slug": "demo-offices", "published": {"number": 1, "floors": ["O0", "O1", "OS"]}},
        {"slug": "demo-plant", "published": {"number": 1, "floors": ["A1"]}},
        {"slug": "demo-production", "published": {"number": 1, "floors": ["P1"]}},
        {"slug": "demo-warehouse", "published": {"number": 1, "floors": ["W1"]}},
    ]
    assert data["map"]["scene"]["site"] == "demo-plant"
    assert data["map"]["nope"] is None
    assert "secret-view" not in {v["slug"] for v in data["views"]}
    assert data["secret"] is None
    assert data["unknown"] is None  # unreadable and unknown look the same


async def test_live_entities_use_the_views_filters(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        put(api, "agv-01", "agv", 5, 5, tags=["line-3"], status="moving")
        put(api, "agv-02", "agv", 6, 5, tags=["line-1"])
        put(api, "fork-01", "forklift", 7, 5, tags=["line-3"])
        put(api, "badge-1", "person", 8, 5, attributes={"name": "Ada"})
        await api.as_user("viewer")
        body = await gql(api, f'{{ view(slug: "logistics-agv") {{ slug {LIVE} }} }}')

    live = body["data"]["view"]["live"]
    assert (live["floors"], live["persons"]) == (["A1"], "hidden")
    assert {e["id"] for e in live["entities"]} == {"agv-01", "fork-01"}
    assert live["personCounts"] is None
    assert live["entities"][0]["widget"]["widget"] == "generic"  # no sample widgets here


async def test_share_links_get_only_what_the_view_shows(running_app: AppFactory) -> None:
    """Criterion 8 over GraphQL: no entity, attribute or person outside the view."""
    async with running_app(demo_site_dir=DEMO) as api:
        put(api, "agv-01", "agv", 5, 5, attributes={"battery": 80})
        put(api, "fork-01", "forklift", 7, 5)
        put(api, "agv-b1", "agv", 5, 5, floor="B1")
        put(api, "badge-1", "person", 8, 5, attributes={"name": "Ada Lovelace"})
        await runtime_of(api).history.flush()
        token = await share(api)
        await api.logout()
        since = (utc_now() - timedelta(hours=1)).isoformat()
        history = """query($token: String!, $since: DateTime!) {
                       share(token: $token) { replay history(since: $since) {
                         truncated trails { entityId kind points { x floor } } } } }"""
        refused = await gql(api, history, token=token, since=since)
        body = await gql(
            api,
            f"query($token: String!) {{ share(token: $token) {{ title floors embed {LIVE} }} }}",
            token=token,
        )
        # The past only through links of views that say so (ADR-0023).
        await api.as_user("admin")
        view = (await api.get("/api/views/wallboard")).json()
        updated = await api.put("/api/views/wallboard", {**view["spec"], "replay": True})
        assert updated.status_code == 200, updated.text
        await api.logout()
        replayed = await gql(api, history, token=token, since=since)

    assert codes(refused) == ["FORBIDDEN"]
    assert replayed["data"]["share"]["replay"] is True
    body["data"]["share"]["history"] = replayed["data"]["share"]["history"]

    shared = body["data"]["share"]
    assert (shared["title"], shared["floors"], shared["embed"]) == (
        "Plant wallboard",
        ["A1"],
        False,
    )
    assert {e["id"] for e in shared["live"]["entities"]} == {"agv-01"}
    assert shared["live"]["persons"] == "aggregated"
    assert {"floor": "A1", "zone": None, "count": 1} in shared["live"]["personCounts"]
    assert [t["entityId"] for t in shared["history"]["trails"]] == ["agv-01"]
    everything = json.dumps(body)
    for leak in ("fork-01", "agv-b1", "badge-1", "Ada", SOURCE, "filters", "person-"):
        assert leak not in everything, leak


async def test_share_link_errors(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        token = await share(api, password="wall-pass")
        await api.logout()
        query = "query($t: String!, $p: String) { share(token: $t, password: $p) { title } }"
        missing = await gql(api, query, t=token)
        wrong = await gql(api, query, t=token, p="guess")
        right = await gql(api, query, t=token, p="wall-pass")
        unknown = await gql(api, query, t="nope")

    assert codes(missing) == codes(wrong) == ["PASSWORD_REQUIRED"]
    assert right["data"]["share"] == {"title": "Plant wallboard"}
    assert codes(unknown) == ["NOT_FOUND"]


async def test_history_of_a_view(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        for x in (5, 6, 7):
            put(api, "agv-01", "agv", x, 5, tags=["line-3"])
        await runtime_of(api).history.flush()
        await api.as_user("viewer")
        query = """query($since: DateTime!, $until: DateTime) {
                     view(slug: "logistics-agv") {
                       history(since: $since, until: $until, entityIds: ["agv-01"]) {
                         truncated trails { entityId points { x } } } } }"""
        recent = await gql(api, query, since=(utc_now() - timedelta(hours=1)).isoformat())
        too_long = await gql(
            api,
            query,
            since=(utc_now() - timedelta(days=3)).isoformat(),
            until=utc_now().isoformat(),
        )

    [trail] = recent["data"]["view"]["history"]["trails"]
    assert trail["entityId"] == "agv-01"
    assert [p["x"] for p in trail["points"]] == [5, 6, 7]
    assert codes(too_long) == ["BAD_USER_INPUT"]


async def test_requests_need_the_csrf_header_and_post(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        no_header = await api.client.post("/graphql", json={"query": "{ me { username } }"})
        by_get = await api.client.get("/graphql", params={"query": "{ me { username } }"})
        explorer = await api.client.get("/graphql", headers={"accept": "text/html"})

    assert no_header.status_code == 403
    assert by_get.status_code in (400, 405)
    assert explorer.status_code == 200
    assert "graphiql" in explorer.text.lower()


async def test_query_size_is_limited(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        deep = await gql(
            api, "{ views { live { entities { position { x } } } } a: me { username } }"
        )
        aliases = " ".join(f"a{i}: me {{ username }}" for i in range(20))
        many = await gql(api, f"{{ {aliases} }}")
        nested = "{ me " + "{ username " * 12 + "}" * 13
        too_deep = await gql(api, nested)

    assert codes(deep) == ["UNAUTHENTICATED"]  # depth 5 is fine
    assert any("aliases" in c.lower() for c in codes(many))
    assert codes(too_deep)  # invalid or too deep: refused either way


async def test_internal_errors_are_masked(
    running_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:

        def broken() -> list[Any]:
            raise RuntimeError("database password is hunter2")

        monkeypatch.setattr(runtime_of(api).connectors, "health", broken)
        await api.as_user("viewer")
        body = await gql(api, "{ connectors { id } }")
        syntax = await gql(api, "{ connectors { ")

    assert [e["message"] for e in body["errors"]] == ["Unexpected error."]
    assert "hunter2" not in json.dumps(body)
    assert "Syntax Error" in syntax["errors"][0]["message"]  # client mistakes stay readable

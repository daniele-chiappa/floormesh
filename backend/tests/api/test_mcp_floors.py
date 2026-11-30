"""Floors through MCP, from an empty map; the map renamed and rolled back, a drawing taken
away (ADR-0071, iteration 23 step 9)."""

from typing import Any

from tests.api.conftest import Api, AppFactory
from tests.api.test_agent_tokens import add_zone, delegated, two_maps
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import new_token


async def refused(api: Api, secret: str, tool: str, **arguments: Any) -> str:
    async with agent(api, secret) as client:
        result = await client.call_tool(tool, arguments)
    assert result.is_error
    return text(result)


async def test_an_empty_map_gets_its_floors(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        await api.as_user("editor")
        assert (await api.post("/api/maps", {"slug": "empty", "title": "Empty"})).status_code == 201
        secret = await delegated(api, "editor", "empty")
        async with agent(api, secret) as client:
            made = await call(
                client, "edit_floors", map="empty", add=[{"id": "G", "name": "Ground"}]
            )
            assert [(f["id"], f["elevation"]) for f in made["floors"]] == [("G", 0.0)]
            more = await call(
                client, "edit_floors", map="empty", expect=made["etag"],
                add=[{"id": "F1", "height": 4.5}, {"id": "F2"}],
                change=[{"id": "G", "height": 4.0}],
            )  # fmt: skip
        assert [(f["id"], f["elevation"]) for f in more["floors"]] == [
            ("G", 0.0), ("F1", 4.0), ("F2", 8.5),
        ]  # fmt: skip
        assert (more["added"], more["changed"]) == (["F1", "F2"], ["G"])
        await api.as_user("editor")
        manifest = (await api.get("/api/maps/empty/draft")).json()["manifest"]
        assert manifest["title"] == "Empty"
        assert [f.get("height") for f in manifest["floors"]] == [4.0, 4.5, None]

        stale = await refused(api, secret, "edit_floors", map="empty", expect=made["etag"],
                              add=[{"id": "F3"}])  # fmt: skip
        assert f"the draft changed since {made['etag']}" in stale
        assert "has floor(s) G already" in await refused(
            api, secret, "edit_floors", map="empty", add=[{"id": "G"}]
        )
        assert "no floor(s) X9" in await refused(
            api, secret, "edit_floors", map="empty", remove=["X9"]
        )


async def test_a_floor_with_something_drawn_goes_only_when_forced(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        assert not (await add_zone(api, secret)).is_error  # the hall's B1 has a sketch now
        async with agent(api, secret) as client:
            await call(client, "edit_floors", map="hall", add=[{"id": "B2"}])
        message = await refused(api, secret, "edit_floors", map="hall", remove=["B1"])
        assert "floor B1 draws maps/hall.svg, sketch/B1.geojson" in message
        assert "`force: true`" in message
        async with agent(api, secret) as client:
            gone = await call(client, "edit_floors", map="hall", remove=["B1"], force=True)
        assert gone["removed"] == ["B1"]
        assert gone["lost"] == [
            "floor B1: its sketch, 1 feature(s)", "floor B1: the source maps/hall.svg",
        ]  # fmt: skip
        await api.as_user("editor")
        files = [f["path"] for f in (await api.get("/api/maps/hall/draft")).json()["files"]]
        assert "sketch/B1.geojson" not in files  # with its floor, in the same revision
        assert "maps/hall.svg" in files  # the drawing stays
        last = await refused(api, secret, "edit_floors", map="hall", remove=["B2"])
        assert "invalid site manifest" in last  # a map keeps a floor at least


async def test_a_drawing_goes_once_no_floor_draws_it(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        assert "draw maps/hall.svg" in await refused(
            api, secret, "delete_file", map="hall", file="maps/hall.svg"
        )
        async with agent(api, secret) as client:
            await call(
                client, "edit_floors", map="hall",
                change=[{"id": "B1", "drop_sources": ["maps/hall.svg"]}],
            )  # fmt: skip
            deleted = await call(client, "delete_file", map="hall", file="maps/hall.svg")
        assert deleted["path"] == "maps/hall.svg"
        await api.as_user("editor")
        files = [f["path"] for f in (await api.get("/api/maps/hall/draft")).json()["files"]]
        assert "maps/hall.svg" not in files


async def test_the_map_renamed_and_rolled_back_as_publishing_goes(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        async with agent(api, secret) as client:
            renamed = await call(client, "update_map", map="hall", title="Hall A")
            assert renamed == {"map": "hall", "title": "Hall A"}
            first = await call(client, "publish_draft", map="hall", accept_warnings=True)
        assert not (await add_zone(api, secret)).is_error
        async with agent(api, secret) as client:
            second = await call(client, "publish_draft", map="hall", accept_warnings=True)
            assert second["number"] > first["number"]
            back = await call(client, "rollback_map", map="hall", version=first["number"])
        assert back == {"map": "hall", "number": first["number"]}
        await api.as_user("editor")
        assert (await api.get("/api/maps/hall")).json()["title"] == "Hall A"

        # An API token's agent rolls back only where the instance lets agents publish.
        hall = (await api.get("/api/maps/hall")).json()["id"]
        token = await new_token(api, access="write", resources=[{"type": "map", "id": hall}])
        message = await refused(api, token["secret"], "rollback_map", map="hall", version=1)
        assert "rolling a map back through MCP is off" in message


async def test_the_editor_s_agent_rolls_back_only_if_it_may_publish(
    running_app: AppFactory,
) -> None:
    async with running_app(agent_publish=False) as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        message = await refused(api, secret, "rollback_map", map="hall", version=1)
        assert "rolling a map back by the agent is off" in message

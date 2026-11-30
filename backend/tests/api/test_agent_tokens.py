"""The agent's delegated tokens (ADR-0071, ADR-0072): the person's access, on one map, or
reading one view and its maps; on `/mcp` only."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from floormesh.agent.tokens import LIFETIME
from floormesh.core.types import utc_now
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_maps_api import make_map
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import DEMO, bearer
from tests.api.test_ws_api import put, runtime_of

ZONE = {"type": "Polygon", "coordinates": [[[0, 0], [4, 0], [4, 3], [0, 3], [0, 0]]]}


async def user_id(api: Api, username: str) -> uuid.UUID:
    await api.as_user(username)
    me = await api.get("/api/auth/me")
    await api.logout()
    return uuid.UUID(me.json()["id"])


async def map_id(api: Api, slug: str) -> uuid.UUID:
    await api.as_user("admin")
    found = await api.get(f"/api/maps/{slug}")
    await api.logout()
    return uuid.UUID(found.json()["id"])


async def delegated(
    api: Api, username: str, slug: str, conversation: uuid.UUID | None = None, **kw: Any
) -> str:
    agents = runtime_of(api).auth.agents  # type: ignore[union-attr]
    assert agents is not None
    return await agents.issue(
        user_id=await user_id(api, username),
        map_id=await map_id(api, slug),
        conversation_id=conversation or uuid.uuid4(),
        **kw,
    )


async def maps_seen(api: Api, secret: str) -> list[tuple[str, str]]:
    async with agent(api, secret) as client:
        result = await client.call_tool("list_maps", {})
    assert not result.is_error, text(result)
    return [(m["slug"], m["access"]) for m in result.structured_content["maps"]]


async def add_zone(api: Api, secret: str) -> Any:
    async with agent(api, secret) as client:
        return await client.call_tool(
            "edit_features",
            {"map": "hall", "floor": "B1", "add": [{"geometry": ZONE, "preset": "zone:office"}]},
        )


async def two_maps(api: Api) -> None:
    """The editor's hall (its admin, as its maker) and the administrator's office, which
    the Editors team may also write."""
    await api.as_user("editor")
    await make_map(api, "hall")
    await api.as_user("admin")
    assert (await api.post("/api/maps", {"slug": "office", "title": "Office"})).status_code == 201
    await api.logout()


async def test_the_agent_acts_as_the_person_on_its_map_alone(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        conversation = uuid.uuid4()
        secret = await delegated(api, "editor", "hall", conversation)
        assert secret.startswith("fma_")
        # The editor is the hall's admin and may write the office: the agent writes the
        # hall alone, and never manages it.
        assert await maps_seen(api, secret) == [("hall", "write")]
        async with agent(api, secret) as client:
            office = await client.call_tool("describe_map", {"map": "office"})
        assert office.is_error

        added = await add_zone(api, secret)
        assert not added.is_error, text(added)
        sessions = runtime_of(api).sessions
        assert sessions is not None
        async with sessions() as session:
            (entry,) = await session.scalars(
                select(AuditEntry).where(AuditEntry.action == "map.edit")
            )
        assert entry.actor_id == await user_id(api, "editor")  # the person, through the agent
        assert entry.details["via"] == "agent"
        assert entry.details["tool"] == "edit_features"
        assert entry.details["conversation"] == str(conversation)


async def test_the_agent_s_token_counts_on_mcp_only(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        for url in ("/api/auth/me", "/api/maps", "/api/maps/hall"):
            refused = await api.client.get(url, headers=bearer(secret))
            assert refused.status_code == 401, url
        made = await api.client.post(
            "/api/maps",
            json={"slug": "sneaky", "title": "Sneaky"},
            headers=bearer(secret) | {"X-FloorMesh-Request": "1"},
        )
        assert made.status_code == 401


async def test_a_reader_s_agent_reads_and_writes_nothing(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        secret = await delegated(api, "viewer", "hall")
        assert await maps_seen(api, secret) == [("hall", "read")]
        refused = await add_zone(api, secret)
        assert refused.is_error
        assert "needs more access" in text(refused) or "may not" in text(refused)


async def test_the_token_ends_with_its_conversation_and_with_the_person_s_access(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await two_maps(api)
        agents = runtime_of(api).auth.agents  # type: ignore[union-attr]
        assert agents is not None

        conversation = uuid.uuid4()
        secret = await delegated(api, "editor", "hall", conversation)
        assert await agents.principal(secret) is not None
        assert await agents.revoke(conversation) == 1
        assert await agents.principal(secret) is None
        refused = await api.client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=bearer(secret)
        )
        assert refused.status_code == 401
        assert "conversation ended" in refused.json()["error"]["message"]

        # Never longer than its lifetime, whatever is asked.
        long = await delegated(api, "editor", "hall", lifetime=LIFETIME * 10)
        agents._clock = lambda: utc_now() + LIFETIME + timedelta(seconds=1)
        assert await agents.principal(long) is None
        agents._clock = utc_now

        # A person deactivated loses the agent at its next call.
        kept = await delegated(api, "editor", "hall")
        assert await agents.principal(kept) is not None
        await api.as_user("admin")
        editor = await user_id(api, "editor")
        await api.as_user("admin")
        assert (await api.patch(f"/api/users/{editor}", {"is_active": False})).status_code == 200
        await api.logout()
        assert await agents.principal(kept) is None


@pytest.mark.parametrize("allowed", [True, False])
async def test_the_agent_publishes_as_the_person_may_unless_the_instance_says_not(
    running_app: AppFactory, allowed: bool
) -> None:
    async with running_app(agent_publish=allowed) as api:
        await two_maps(api)
        secret = await delegated(api, "editor", "hall")
        async with agent(api, secret) as client:
            published = await client.call_tool(
                "publish_draft", {"map": "hall", "accept_warnings": True}
            )
        if allowed:
            assert not published.is_error, text(published)
        else:
            assert published.is_error
            assert "publishing by the agent is off" in text(published)


async def ids_of(api: Api) -> dict[str, uuid.UUID]:
    """The users' ids, by username."""
    await api.as_user("admin")
    users = (await api.get("/api/users")).json()
    await api.logout()
    return {u["username"]: uuid.UUID(u["id"]) for u in users}


async def on_view(api: Api, username: str, slug: str) -> str:
    """A delegated token of a conversation in the view `slug`."""
    await api.as_user("admin")
    view = uuid.UUID((await api.get(f"/api/views/{slug}")).json()["id"])
    await api.logout()
    agents = runtime_of(api).auth.agents  # type: ignore[union-attr]
    assert agents is not None
    return await agents.issue(
        user_id=(await ids_of(api))[username], view_id=view, conversation_id=uuid.uuid4()
    )


async def test_the_agent_in_a_view_reads_that_view_and_its_maps(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = await on_view(api, "admin", "network")
        async with agent(api, secret) as client:
            # The administrator may do anything: the agent reads this view, and its map.
            views = (await call(client, "list_views"))["views"]
            assert [(v["slug"], v["access"]) for v in views] == [("network", "read")]
            assert (await call(client, "view_now", view="network", limit=1))["total"] > 0
            other = await client.call_tool("view_now", {"view": "logistics-agv"})
            assert other.is_error
            maps = (await call(client, "list_maps"))["maps"]
            assert [(m["slug"], m["access"]) for m in maps] == [("demo-plant", "read")]
            edited = await client.call_tool(
                "edit_features",
                {"map": "demo-plant", "floor": "A1", "add": [{"geometry": ZONE}]},
            )
            assert edited.is_error
        for url in ("/api/auth/me", "/api/views/network", "/api/maps/demo-plant"):
            refused = await api.client.get(url, headers=bearer(secret))
            assert refused.status_code == 401, url


async def test_the_agent_in_a_view_never_sees_people_by_name(running_app: AppFactory) -> None:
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
        assert created.status_code == 201, created.text
        team = (
            await api.post(
                "/api/teams", {"name": "Safety", "access": "read", "permissions": ["persons:full"]}
            )
        ).json()
        viewer = (await ids_of(api))["viewer"]
        await api.as_user("admin")
        await api.put(f"/api/teams/{team['id']}/members/{viewer}")
        await api.put(f"/api/teams/{team['id']}/resources/view/{created.json()['id']}")
        # The viewer sees Ada by name; the agent they talk with, as anyone else does.
        secret = await on_view(api, "viewer", "people-full")
        async with agent(api, secret) as client:
            now = await call(client, "view_now", view="people-full", kinds=["person"])
    assert now["persons"] == "anonymized"
    [someone] = now["entities"]
    assert someone["id"] != "badge-1"
    assert "Ada" not in str(now)


async def test_the_agent_in_a_view_is_no_one_s_where_the_person_may_not_look(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.create_outsider()
        await api.as_user("admin")
        created = await api.post(
            "/api/views", {"id": "private", "title": "Private", "maps": ["demo-plant"]}
        )
        assert created.status_code == 201, created.text
        agents = runtime_of(api).auth.agents  # type: ignore[union-attr]
        assert agents is not None
        assert await agents.principal(await on_view(api, "outsider", "private")) is None
        with pytest.raises(ValueError, match="one of the two"):
            await agents.issue(user_id=uuid.uuid4(), conversation_id=uuid.uuid4())

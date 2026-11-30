"""The agent in a live view (ADR-0072): a view's WebSocket, its person's conversations there,
read only, with what the view shows told to the agent.

The service is the gateway tests' fake (`FakeService`).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from floormesh.agent.protocol import AgentTurnEnded, ServiceSay
from tests.api.conftest import Api, AppFactory
from tests.api.test_agent_api import (
    SECRET,
    FakeService,
    eventually,
    gateway,
    opened,
    refusal,
    say,
    until,
)
from tests.api.test_agent_api import editor as map_editor
from tests.api.test_agent_tokens import two_maps
from tests.api.test_mcp_api import agent as mcp_agent
from tests.api.test_mcp_api import text
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import DEMO, new_token
from tests.api.test_ws_api import ws
from tests.api.wsclient import WsClient

CONTEXT = {
    "floor": "A1",
    "selected": "sw-core-01",
    "windows": ["sw-core-01", "ap-03"],
    "view_box": {"min_x": 0, "min_y": 0, "max_x": 60, "max_y": 30},
    "time_zone": "Europe/Rome",
}


@asynccontextmanager
async def view_agent_on(
    running_app: AppFactory, **settings: Any
) -> AsyncIterator[tuple[Api, FakeService]]:
    """The demo site with the agent on, its service the fake, and the viewer signed in: they
    may read the demo's workspace views, and edit no map."""
    on = {"agent_url": "http://agent:8100", "agent_secret": SECRET}
    async with running_app(demo_site_dir=DEMO, **(on | settings)) as api:
        fake = FakeService()
        gateway(api).service = fake
        await api.as_user("viewer")
        yield api, fake


def in_view(api: Api, slug: str = "network", **options: Any) -> WsClient:
    return ws(api, path=f"/api/views/{slug}/agent", **options)


async def test_anyone_who_reads_the_view_asks_its_agent(running_app: AppFactory) -> None:
    async with view_agent_on(running_app) as (api, fake):
        async with in_view(api) as client:
            conversation = await opened(client)
            assert (conversation["view"], conversation["map"]) == ("network", None)
            assert conversation["undoable"] is None
            await say(client, "Which switch is down?", context=CONTEXT)
            events = await until(client, "turn_ended")
        assert [e["type"] for e in events][:2] == ["turn_started", "text"]

        start = fake.link.start
        assert "live view" in start.system_prompt
        assert "(`network`)" in start.system_prompt
        assert "You change nothing" in start.system_prompt
        assert "shows no people" in start.system_prompt  # the network view hides them
        assert "`demo-plant`" in start.system_prompt
        [told] = [m for m in fake.link.sent if isinstance(m, ServiceSay)]
        assert told.text.startswith("Which switch is down?\n\n<view>\n- Now: ")
        assert "Europe/Rome." in told.text
        assert "- Its popup is open: `sw-core-01`." in told.text
        assert "- In windows: `sw-core-01`, `ap-03`." in told.text
        assert "- In view: x 0 to 60 m, y 0 to 30 m." in told.text

        # Its token reads the view, as the viewer may, and nothing else.
        async with mcp_agent(api, start.mcp_token) as agent:
            views = (await call(agent, "list_views"))["views"]
        assert [v["slug"] for v in views] == ["network"]

        status = (await api.get("/api/views/network/agent")).json()
        assert status["enabled"] is True
        [mine] = status["conversations"]
        assert (mine["id"], mine["turns"], mine["title"]) == (
            conversation["id"],
            1,
            "Which switch is down?",
        )


async def test_a_view_says_no_undo_and_no_drawings(running_app: AppFactory) -> None:
    async with view_agent_on(running_app) as (api, _):
        async with in_view(api) as client:
            await opened(client)
            await client.send({"type": "undo", "v": 1})
            assert await refusal(client) == ("bad_request", 4400)
        async with in_view(api) as client:
            await opened(client)
            await say(client, "Look.", attachments=[{"path": "drawings/a.dxf"}])
            assert await refusal(client) == ("bad_request", 4400)


async def test_the_agent_is_off_where_the_view_or_the_instance_says(
    running_app: AppFactory,
) -> None:
    async with view_agent_on(running_app) as (api, _):
        await api.as_user("admin")
        made = await api.post(
            "/api/views",
            {
                "id": "quiet",
                "title": "Quiet",
                "maps": ["demo-plant"],
                "agent": False,
                "visibility": "workspace",
            },
        )
        assert made.status_code == 201, made.text
        await api.as_user("viewer")
        status = (await api.get("/api/views/quiet/agent")).json()
        assert status == {"enabled": False, "limits": None, "conversations": [], "actions": False}
        async with in_view(api, "quiet") as client:
            assert await refusal(client) == ("agent_unavailable", 4503)
    async with view_agent_on(running_app, agent_views=False) as (api, _):
        assert (await api.get("/api/views/network/agent")).json()["enabled"] is False
        async with in_view(api) as client:
            assert await refusal(client) == ("agent_unavailable", 4503)
        # The map editor's agent is still there.
        await two_maps(api)
        await api.as_user("editor")
        assert (await api.get("/api/maps/hall/agent")).json()["enabled"] is True


async def test_only_people_who_may_read_the_view(running_app: AppFactory) -> None:
    async with view_agent_on(running_app) as (api, _):
        async with in_view(api, signed_in=False) as client:
            assert await refusal(client) == ("unauthenticated", 4401)
        async with in_view(api, origin="https://elsewhere.example") as client:
            assert await refusal(client) == ("forbidden_origin", 4403)
        await api.as_user("admin")
        made = await api.post(
            "/api/views", {"id": "private", "title": "Private", "maps": ["demo-plant"]}
        )
        assert made.status_code == 201, made.text
        await api.create_outsider()  # in no team: the workspace's views only
        await api.as_user("outsider", "outsider-pass")
        assert (await api.get("/api/views/private/agent")).status_code == 404
        async with in_view(api, "private") as client:
            assert await refusal(client) == ("not_found", 4404)


async def test_a_view_s_turn_locks_no_draft_and_its_conversations_stay_apart(
    running_app: AppFactory,
) -> None:
    async with view_agent_on(running_app, agent_max_conversations=4) as (api, fake):
        await two_maps(api)
        fake.reply = None  # turns run until the test ends them
        await api.as_user("editor")
        async with in_view(api) as viewing, map_editor(api) as editing:
            await opened(viewing)
            await say(viewing, "What is offline?")
            await until(viewing, "turn_started")
            # Their own map editor's agent is the editor's other conversation: the view's,
            # at work, keeps its session; the map's waits for it.
            await opened(editing)
            await say(editing, "Trace the walls.")
            [busy] = await editing.until_closed()
            assert busy["code"] == "too_many_conversations"
        await api.as_user("viewer")
        async with in_view(api) as viewing:
            await opened(viewing)
            await say(viewing, "And now?")
            await until(viewing, "turn_started")
            await eventually(lambda: len(fake.links) == 2)
        theirs = (await api.get("/api/views/network/agent")).json()["conversations"]
        assert len(theirs) == 1
        await api.as_user("editor")
        assert len((await api.get("/api/views/network/agent")).json()["conversations"]) == 1
        assert (await api.get("/api/maps/hall/agent")).json()["conversations"][0]["turns"] == 0


async def test_the_agent_shows_what_it_speaks_of_on_the_asker_s_map(
    running_app: AppFactory,
) -> None:
    async with view_agent_on(running_app) as (api, fake):
        fake.reply = None  # the turn runs until the test ends it
        async with in_view(api) as client:
            conversation = await opened(client)
            await say(client, "Where are the switches?")
            await until(client, "turn_started")
            async with mcp_agent(api, fake.link.start.mcp_token) as agent:
                now = await call(agent, "view_now", view="network", limit=2)
                first, second = (e["id"] for e in now["entities"])
                shown = await call(
                    agent, "show_on_view", view="network", entities=[first, "nope"],
                    note="the core switch",
                )  # fmt: skip
                [told] = await until(client, "show")
                await call(agent, "show_on_view", view="network", entities=[second])
                [again] = await until(client, "show")
                nothing = await agent.call_tool(
                    "show_on_view", {"view": "network", "entities": ["nope"]}
                )
                fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
                await until(client, "turn_ended")
                late = await agent.call_tool(
                    "show_on_view", {"view": "network", "entities": [first]}
                )
            reopened = await opened(client, conversation["id"])

    assert shown["not_in_view"] == ["nope"]
    assert shown["shown"]["entities"] == [first]
    assert shown["shown"]["floor"] == "A1"
    assert (told["turn"], told["shown"]["note"]) == (1, "the core switch")
    assert again["shown"]["entities"] == [second]  # in place of the first
    assert nothing.is_error
    assert "nothing to show" in text(nothing)
    assert late.is_error
    assert "no turn is under way" in text(late)
    [turn] = reopened["turns"]
    assert turn["shown"]["entities"] == [second]  # what it showed last, for Show again


async def test_only_the_agent_in_a_view_shows_things(running_app: AppFactory) -> None:
    async with view_agent_on(running_app) as (api, _):
        secret = (await new_token(api, includes_all=True))["secret"]
        async with mcp_agent(api, secret) as agent:
            refused = await agent.call_tool(
                "show_on_view", {"view": "network", "entities": ["SW-A1"]}
            )
    assert refused.is_error
    assert "only FloorMesh's agent in a live view" in text(refused)

"""The agent proposes actions in a live view through MCP (ADR-0073): `view_actions`,
`propose_action` and `find_people`, for FloorMesh's agent in a view only, where actions are
on; the person answers from the conversation's pages (`decide`). The service is the
gateway tests' fake."""

import asyncio
import uuid
from pathlib import Path
from typing import Any

from floormesh.agent.protocol import AgentTurnEnded
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory
from tests.api.test_agent_api import opened, refusal, say, until
from tests.api.test_agent_view_api import in_view, view_agent_on
from tests.api.test_mcp_api import agent as mcp_agent
from tests.api.test_mcp_api import text
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import new_token
from tests.api.wsclient import WsClient

PLANT = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "workspace"}
WIDGETS = Path(__file__).resolve().parents[3] / "examples" / "widgets"
"""The demo's widgets: the cart's actions (`loaded`, `note`)."""


def runtime_of(api: Api) -> Runtime:
    return api.client._transport.app.state.runtime  # type: ignore[attr-defined,no-any-return]


async def decide(client: WsClient, told: dict[str, Any], *, yes: bool) -> None:
    await client.send({"type": "decide", "v": 1, "proposal": told["proposal"]["id"], "yes": yes})


def proposing(agent: Any, action: str = "loaded") -> "asyncio.Task[Any]":
    """The agent proposes one of the cart's actions, and waits for the answer."""
    return asyncio.create_task(
        agent.call_tool(
            "propose_action",
            {
                "view": "plant",
                "action": {"kind": "entity_action", "entity": "cart-01", "action": action},
            },
        )
    )


async def both(client: WsClient, *kinds: str) -> list[dict[str, Any]]:
    """What the page gets until each of `kinds` came, in whichever order."""
    received: list[dict[str, Any]] = []
    while not all(any(m["type"] == kind for m in received) for kind in kinds):
        received.append(await client.receive())
    return received


async def as_operator_in_plant(api: Api) -> None:
    await api.as_user("editor")
    assert (await api.post("/api/views", PLANT)).status_code == 201
    await api.as_user("operator")


async def test_the_agent_proposes_what_the_person_may_do_and_it_is_done_on_their_yes(
    running_app: AppFactory,
) -> None:
    async with view_agent_on(running_app, widgets_dir=WIDGETS) as (api, fake):
        await as_operator_in_plant(api)
        fake.reply = None  # the turn runs until the test ends it
        runtime = runtime_of(api)
        status = (await api.get("/api/views/plant/agent")).json()
        async with in_view(api, "plant") as client:
            conversation = await opened(client)
            await say(client, "Mark the cart as loaded")
            await until(client, "turn_started")
            async with mcp_agent(api, fake.link.start.mcp_token) as agent:
                actions = await call(agent, "view_actions", view="plant", entity="cart-01")
                asked = asyncio.create_task(
                    agent.call_tool(
                        "propose_action",
                        {
                            "view": "plant",
                            "action": {
                                "kind": "entity_action",
                                "entity": "cart-01",
                                "action": "loaded",
                            },
                            "why": "You asked for it.",
                        },
                    )
                )
                [waiting] = await until(client, "proposal")
                await decide(client, waiting, yes=True)
                [done] = await until(client, "proposal")
                result = await asked
                wrong = await agent.call_tool(
                    "propose_action",
                    {"view": "plant",
                     "action": {"kind": "entity_action", "entity": "cart-01", "action": "fly"}},
                )  # fmt: skip
                people = await agent.call_tool("find_people", {"view": "plant", "query": "Ro"})
                fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
                await until(client, "turn_ended")
            reopened = await opened(client, conversation["id"])
        cart = runtime.store.get("cart-01")

    assert (status["enabled"], status["actions"]) == (True, True)  # the page shows the card
    assert actions["on"] is True
    assert "entities:operate" in actions["may"]
    offered = {a["id"]: a for a in actions["entity"]["actions"]}
    assert set(offered) == {"loaded", "note"}
    assert offered["note"]["fields"][0]["id"] == "note"
    proposal = waiting["proposal"]
    assert (waiting["turn"], proposal["status"]) == (1, "waiting")
    assert proposal["text"] == "Loaded on cart-01"
    assert proposal["why"] == "You asked for it."
    assert proposal["shown"]["entities"] == ["cart-01"]
    assert done["proposal"]["status"] == "done"
    assert not result.is_error
    outcome: dict[str, Any] = result.structured_content or {}
    assert (outcome["status"], outcome["did"], outcome["outcome"]) == (
        "done",
        "Loaded on cart-01",
        "done",
    )
    assert cart is not None
    assert cart.attributes["load"] == "full"
    assert wrong.is_error
    assert "has no action 'fly'" in text(wrong)
    assert people.is_error
    assert "assignments:edit" in text(people)
    [turn] = reopened["turns"]
    assert [p["status"] for p in turn["proposals"]] == ["done"]


async def test_the_first_answer_counts_from_any_of_the_person_s_pages(
    running_app: AppFactory,
) -> None:
    async with view_agent_on(running_app, widgets_dir=WIDGETS) as (api, fake):
        await as_operator_in_plant(api)
        fake.reply = None
        runtime = runtime_of(api)
        async with in_view(api, "plant") as first, in_view(api, "plant") as second:
            conversation = await opened(first)
            await say(first, "Mark the cart as loaded")
            await until(first, "turn_started")
            async with mcp_agent(api, fake.link.start.mcp_token) as agent:
                asked = proposing(agent)
                [waiting] = await until(first, "proposal")
                # A page that opens the conversation now sees it waiting.
                shown = await opened(second, conversation["id"])
                await decide(second, waiting, yes=False)
                [declined_first] = await until(first, "proposal")
                [declined_second] = await until(second, "proposal")
                await decide(first, waiting, yes=True)  # too late
                [back] = await until(first, "proposal")
                no = await asked

                # Stop while it waits: stopped, carried out never; the turn ends.
                asked = proposing(agent)
                [again] = await until(first, "proposal")
                await first.send({"type": "stop", "v": 1})
                told = await both(first, "turn_ended", "proposal")
                stopped = await asked
        cart = runtime.store.get("cart-01")
        # After the turn, and on a page opened later: from the turn's record.
        async with in_view(api, "plant") as later:
            await opened(later, conversation["id"])
            await decide(later, again, yes=True)
            [kept] = await until(later, "proposal")
            await decide(later, {"proposal": {"id": str(uuid.uuid4())}}, yes=True)
            code, close = await refusal(later)

    [turn] = shown["turns"]
    assert [(p["id"], p["status"]) for p in turn["proposals"]] == [
        (waiting["proposal"]["id"], "waiting")
    ]
    assert declined_first["proposal"]["status"] == "declined"
    assert declined_second == declined_first
    assert back["proposal"] == declined_first["proposal"]  # as it is: nothing carried out
    assert (no.structured_content or {})["status"] == "declined"
    assert [m["proposal"]["status"] for m in told if m["type"] == "proposal"] == ["stopped"]
    assert (stopped.structured_content or {})["status"] == "stopped"
    assert cart is not None
    assert cart.attributes.get("load") != "full"
    assert (kept["turn"], kept["proposal"]["id"], kept["proposal"]["status"]) == (
        1,
        again["proposal"]["id"],
        "stopped",
    )
    assert (code, close) == ("bad_request", 4400)


async def test_where_actions_are_off_the_agent_only_reads(running_app: AppFactory) -> None:
    async with view_agent_on(running_app, widgets_dir=WIDGETS, agent_actions=False) as (api, fake):
        await as_operator_in_plant(api)
        fake.reply = None
        status = (await api.get("/api/views/plant/agent")).json()
        async with in_view(api, "plant") as client:
            await opened(client)
            await say(client, "Mark the cart as loaded")
            await until(client, "turn_started")
            system = fake.link.start.system_prompt
            async with mcp_agent(api, fake.link.start.mcp_token) as agent:
                actions = await call(agent, "view_actions", view="plant")
                refused = await agent.call_tool(
                    "propose_action",
                    {"view": "plant",
                     "action": {"kind": "entity_action", "entity": "cart-01", "action": "loaded"}},
                )  # fmt: skip
                fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
                await until(client, "turn_ended")
    assert (status["enabled"], status["actions"]) == (True, False)
    assert actions["on"] is False
    assert refused.is_error
    assert "actions are off in this view" in text(refused)
    assert "You change nothing: no map" in system
    assert "propose_action" not in system


async def test_only_the_agent_in_a_view_proposes(running_app: AppFactory) -> None:
    async with view_agent_on(running_app) as (api, _):
        secret = (await new_token(api, includes_all=True))["secret"]
        async with mcp_agent(api, secret) as agent:
            refused = await agent.call_tool(
                "propose_action",
                {"view": "network",
                 "action": {"kind": "alarm", "alarm": str(uuid.uuid4()), "do": "silence"}},
            )  # fmt: skip
            nothing = await agent.call_tool("view_actions", {"view": "network"})
    assert refused.is_error
    assert "only FloorMesh's agent in a live view proposes" in text(refused)
    assert nothing.is_error

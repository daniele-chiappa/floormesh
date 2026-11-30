"""The agent's gateway (ADR-0071): an editor's WebSocket, its person's conversations, the
turns passed on to the agent service and told back, limits and sessions.

The service is a fake in the test's process (`FakeService`): what it is sent is kept, and
it answers each message as `reply` says, or as the test makes it.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from floormesh.agent import gateway as gateway_module
from floormesh.agent.gateway import PUBLISHED, AgentGateway
from floormesh.agent.protocol import (
    AgentServiceEvent,
    AgentText,
    AgentTool,
    AgentToolResult,
    AgentTurnEnded,
    ServiceEnd,
    ServiceReady,
    ServiceSay,
    ServiceStart,
    ServiceStop,
    TurnStatus,
)
from floormesh.agent.service import AgentUnavailableError, ToService, conversations_url
from floormesh.agent.store import RESTARTED
from floormesh.core.types import utc_now
from floormesh.storage.tables import AuditEntry, ConversationTurn
from tests.api.conftest import Api, AppFactory
from tests.api.test_agent_tokens import add_zone, maps_seen, two_maps
from tests.api.test_mcp_api import agent as mcp_agent
from tests.api.test_mcp_api import text
from tests.api.test_ws_api import runtime_of, ws
from tests.api.wsclient import WsClient

SECRET = "agent-secret-for-the-tests"


def reply(say: ServiceSay) -> list[AgentServiceEvent]:
    n = say.turn
    return [
        AgentText(turn=n, delta="Looking "),
        AgentText(turn=n, delta="at the maps."),
        AgentTool(turn=n, call=f"c{n}", name="list_maps", summary=""),
        AgentToolResult(turn=n, call=f"c{n}", ok=True, summary="2 maps"),
        AgentTurnEnded(turn=n, status="done", cost_usd=0.25),
    ]


class FakeLink:
    def __init__(self, service: "FakeService", start: ServiceStart) -> None:
        self.service = service
        self.start = start
        self.sent: list[ToService] = []
        self.closed = False
        self.turn = 0
        self._events: asyncio.Queue[AgentServiceEvent | None] = asyncio.Queue()

    def emit(self, *events: AgentServiceEvent) -> None:
        for event in events:
            self._events.put_nowait(event)

    def drop(self) -> None:
        """The service goes away."""
        self._events.put_nowait(None)

    async def send(self, message: ToService) -> None:
        if self.closed:
            return
        self.sent.append(message)
        if isinstance(message, ServiceSay):
            self.turn = message.turn
            if self.service.reply is not None:
                self.emit(*self.service.reply(message))
        elif isinstance(message, ServiceStop) and self.service.stops:
            self.emit(AgentTurnEnded(turn=self.turn, status="stopped", cost_usd=0.01))

    async def events(self) -> AsyncIterator[AgentServiceEvent]:
        while (event := await self._events.get()) is not None:
            yield event

    async def close(self) -> None:
        self.closed = True
        self._events.put_nowait(None)


class FakeService:
    def __init__(self) -> None:
        self.links: list[FakeLink] = []
        self.tools: tuple[str, ...] = ("mcp__floormesh__list_maps", "mcp__floormesh__edit_features")
        self.down: str | None = None
        self.reply: Callable[[ServiceSay], Sequence[AgentServiceEvent]] | None = reply
        self.stops = True

    @property
    def link(self) -> FakeLink:
        return self.links[-1]

    async def open(self, start: ServiceStart) -> tuple[ServiceReady, FakeLink]:
        if self.down is not None:
            raise AgentUnavailableError(self.down)
        link = FakeLink(self, start)
        self.links.append(link)
        session = start.resume or f"s-{len(self.links)}"
        return ServiceReady(session_id=session, tools=self.tools, model="fake"), link


def gateway(api: Api) -> AgentGateway:
    found = runtime_of(api).agent
    assert found is not None
    return found


@asynccontextmanager
async def agent_on(
    running_app: AppFactory, **settings: Any
) -> AsyncIterator[tuple[Api, FakeService]]:
    """The app with the agent on, its service the fake; the editor's hall and the
    administrator's office (`two_maps`), and the editor signed in."""
    on = {"agent_url": "http://agent:8100", "agent_secret": SECRET}
    async with running_app(**(on | settings)) as api:
        fake = FakeService()
        gateway(api).service = fake
        await two_maps(api)
        await api.as_user("editor")
        yield api, fake


def editor(api: Api, slug: str = "hall", **options: Any) -> WsClient:
    return ws(api, path=f"/api/maps/{slug}/agent", **options)


async def until(client: WsClient, kind: str) -> list[dict[str, Any]]:
    received = []
    while True:
        message = await client.receive()
        received.append(message)
        if message["type"] == kind:
            return received


async def opened(client: WsClient, conversation: str | None = None) -> dict[str, Any]:
    await client.send({"type": "open", "v": 1, "conversation": conversation})
    message = await client.receive()
    assert message["type"] == "conversation", message
    return message


async def say(client: WsClient, text: str = "Trace the walls.", **fields: Any) -> None:
    await client.send({"type": "say", "v": 1, "text": text, **fields})


async def refusal(client: WsClient) -> tuple[str, int | None]:
    [error] = await client.until_closed()
    assert error["type"] == "error"
    return error["code"], client.close_code


async def eventually(check: Callable[[], bool], seconds: float = 2.0) -> None:
    async with asyncio.timeout(seconds):
        while not check():  # noqa: ASYNC110 - the app's state, seen from outside
            await asyncio.sleep(0.01)


async def latest_status(api: Api, slug: str = "hall") -> str:
    conversations = (await api.get(f"/api/maps/{slug}/agent")).json()["conversations"]
    status: str = conversations[0]["status"]
    return status


async def settled(api: Api, slug: str = "hall") -> None:
    """Until the person's latest conversation on the map has no turn under way."""
    async with asyncio.timeout(2.0):
        while await latest_status(api, slug) != "idle":  # noqa: ASYNC110 - as above
            await asyncio.sleep(0.02)


async def token_valid(api: Api, secret: str) -> bool:
    agents = runtime_of(api).auth.agents  # type: ignore[union-attr]
    assert agents is not None
    return await agents.principal(secret) is not None


# --- tests ---------------------------------------------------------------------------------------


def test_the_service_is_reached_on_its_conversations_path() -> None:
    assert conversations_url("http://agent:8100") == "ws://agent:8100/conversations"
    assert (
        conversations_url("https://agents.example/fm/") == "wss://agents.example/fm/conversations"
    )


async def test_without_its_service_the_agent_is_off(running_app: AppFactory) -> None:
    async with running_app() as api:
        await two_maps(api)
        await api.as_user("editor")
        status = await api.get("/api/maps/hall/agent")
        assert status.status_code == 200, status.text
        assert status.json() == {
            "enabled": False, "limits": None, "conversations": [], "actions": False
        }  # fmt: skip
        async with editor(api) as client:
            assert await refusal(client) == ("agent_unavailable", 4503)
        assert (await api.get("/api/auth/me")).json()["agent"] is False


async def test_the_session_says_the_agent_is_on(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, _):
        assert (await api.get("/api/auth/me")).json()["agent"] is True


async def test_only_people_who_may_edit_the_map_talk_with_its_agent(
    running_app: AppFactory,
) -> None:
    async with agent_on(running_app) as (api, _):
        async with editor(api, signed_in=False) as client:
            assert await refusal(client) == ("unauthenticated", 4401)
        async with editor(api, origin="https://elsewhere.example") as client:
            assert await refusal(client) == ("forbidden_origin", 4403)
        async with editor(api, "nowhere") as client:
            assert await refusal(client) == ("not_found", 4404)
        await api.as_user("viewer")
        assert (await api.get("/api/maps/hall/agent")).status_code == 403
        async with editor(api) as client:
            assert await refusal(client) == ("forbidden", 4403)


async def test_a_turn_is_told_as_it_goes_and_kept(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake):
        async with editor(api) as client:
            conversation = await opened(client)
            assert conversation["status"] == "idle"
            assert conversation["turns"] == []
            assert conversation["limits"] == {
                "model": "claude-opus-5-5", "max_turns": 40, "max_budget_usd": 5.0,
            }  # fmt: skip
            assert fake.links == []  # no session before the first message

            await say(
                client,
                "Racks here.",
                context={"floor": "B1", "selection": [{"id": "z1", "kind": "zone"}], "selected": 3},
                attachments=[
                    {"path": "maps/hall.svg", "floor": "B1"},
                    {"path": "drawings/gone.dxf"},
                ],
            )
            told = await until(client, "turn_ended")
            assert told[0]["said"] == "Racks here."
            assert [m["type"] for m in told] == [
                "turn_started", "text", "text", "tool", "tool_result", "turn_ended",
            ]  # fmt: skip
            assert told[-1] == {
                "type": "turn_ended", "v": 1, "turn": 1, "status": "done", "cost_usd": 0.25,
                "message": None, "undoable": False,
            }  # fmt: skip

            start = fake.link.start
            assert start.conversation == uuid.UUID(conversation["id"])
            assert start.resume is None
            assert (start.model, start.effort, start.max_turns, start.max_budget_usd) == (
                "claude-opus-5-5", "medium", 40, 5.0,
            )  # fmt: skip
            assert start.mcp_url == "http://backend:8000/mcp"
            assert "`hall`" in start.system_prompt
            assert "`B1`" in start.system_prompt
            said = fake.link.sent[0]
            assert isinstance(said, ServiceSay)
            assert said.text.startswith("Racks here.\n\n<editor>\n")
            assert "- Selected: zone `z1`, of 3 in all." in said.text
            assert (
                "- Uploaded with this message: `maps/hall.svg`, dropped on floor `B1`." in said.text
            )
            assert "`drawings/gone.dxf` was to come with this message" in said.text
            # The token acts as the editor, on the hall alone.
            assert await maps_seen(api, start.mcp_token) == [("hall", "write")]

        async with editor(api) as again:
            shown = await opened(again, conversation["id"])
            assert shown["cost_usd"] == 0.25
            [turn] = shown["turns"]
            assert (turn["said"], turn["reply"], turn["status"], turn["cost_usd"]) == (
                "Racks here.", "Looking at the maps.", "done", 0.25,
            )  # fmt: skip
            assert turn["tools"] == [
                {"call": "c1", "name": "list_maps", "summary": "", "ok": True, "result": "2 maps"}
            ]
        listed = (await api.get("/api/maps/hall/agent")).json()
        assert listed["enabled"]
        [summary] = listed["conversations"]
        assert (summary["id"], summary["title"], summary["turns"], summary["status"]) == (
            conversation["id"], "Racks here.", 1, "idle",
        )  # fmt: skip


async def test_the_draft_s_editors_know_whose_agent_is_at_work(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake):
        me = (await api.get("/api/auth/me")).json()["id"]
        async with ws(api) as follower, editor(api) as client:
            await follower.send({"type": "subscribe", "map": "hall"})
            assert (await follower.receive())["agent"] is None
            await opened(client)
            fake.reply = None
            await say(client)
            await client.receive()
            told = await follower.receive()
            assert (told["change"], told["via"], told["by"]) == ("agent", "agent", "Editor")
            assert told["agent"] == {"user": me, "by": "Editor"}
            assert told["etag"] == (await api.get("/api/maps/hall/draft")).json()["etag"]

            async with ws(api) as late:  # following from now on
                await late.send({"type": "subscribe", "map": "hall"})
                now = await late.receive()
                assert (now["change"], now["agent"]["by"]) == ("current", "Editor")

            fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
            await until(client, "turn_ended")
            told = await follower.receive()
            assert (told["change"], told["agent"], told["by"]) == ("agent", None, "Editor")


async def test_one_turn_at_a_time_on_a_map_s_draft(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake), editor(api) as client:
        fake.reply = None  # the test says when the turn ends
        await opened(client)
        await say(client)
        assert (await client.receive())["type"] == "turn_started"
        await say(client, "And more.")
        busy = await client.receive()
        assert (busy["code"], busy["message"]) == ("busy", "a turn is under way")

        await api.sign_in_as("admin")
        async with editor(api) as other:
            await opened(other)
            await say(other)
            refused = await other.receive()
            assert refused["code"] == "busy"
            assert "an agent is at work on this map's draft" in refused["message"]

            fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
            assert (await until(client, "turn_ended"))[-1]["status"] == "done"
            await say(other)
            assert (await other.receive())["type"] == "turn_started"


async def test_stop_ends_the_turn_and_a_turn_that_will_not_stop_loses_its_session(
    running_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gateway_module, "STOP_GRACE", 0.1)
    async with agent_on(running_app) as (api, fake), editor(api) as client:
        fake.reply = None
        await opened(client)
        await say(client)
        await client.receive()
        await client.send({"type": "stop", "v": 1})
        ended = (await until(client, "turn_ended"))[-1]
        assert (ended["status"], ended["cost_usd"]) == ("stopped", 0.01)
        assert isinstance(fake.link.sent[-1], ServiceStop)

        fake.stops = False  # a service that does not stop
        await say(client)
        await client.receive()
        await client.send({"type": "stop", "v": 1})
        ended = (await until(client, "turn_ended"))[-1]
        assert (ended["status"], ended["message"]) == (
            "stopped", "the agent did not stop in time: its session closed",
        )  # fmt: skip
        assert fake.link.closed
        assert not await token_valid(api, fake.link.start.mcp_token)


async def test_a_turn_goes_on_without_its_editor_whose_session_ends_later(
    running_app: AppFactory,
) -> None:
    async with agent_on(running_app, agent_idle=timedelta(milliseconds=200)) as (api, fake):
        fake.reply = None
        async with editor(api) as client:
            conversation = (await opened(client))["id"]
            await say(client)
            await client.receive()
        # The editor closed; the agent goes on.
        fake.link.emit(
            AgentText(turn=1, delta="Done."), AgentTurnEnded(turn=1, status="done", cost_usd=0.2)
        )
        await settled(api)
        async with editor(api) as client:
            [turn] = (await opened(client, conversation))["turns"]
            assert (turn["reply"], turn["status"]) == ("Done.", "done")
            assert not fake.link.closed  # an editor shows it
        first = fake.link
        await eventually(lambda: first.closed)
        assert isinstance(first.sent[-1], ServiceEnd)
        assert not await token_valid(api, first.start.mcp_token)

        fake.reply = reply
        async with editor(api) as client:
            await opened(client, conversation)
            await say(client, "Go on.")
            assert (await until(client, "turn_ended"))[-1]["turn"] == 2
        assert fake.link is not first
        assert fake.link.start.resume == "s-1"  # the session goes on
        assert await token_valid(api, fake.link.start.mcp_token)


async def test_a_conversation_stops_at_its_budget(running_app: AppFactory) -> None:
    async with (
        agent_on(running_app, agent_max_budget_usd=0.3) as (api, fake),
        editor(api) as client,
    ):
        await opened(client)
        for turn in (1, 2):
            await say(client)
            assert (await until(client, "turn_ended"))[-1]["turn"] == turn
        assert fake.link.start.max_budget_usd == 0.3
        await say(client)
        spent = await client.receive()
        assert spent["code"] == "limit"
        assert "spent its budget ($0.30)" in spent["message"]
        await client.send({"type": "undo", "v": 1})  # the connection is still open
        assert (await client.receive())["code"] == "not_undoable"


async def test_sessions_are_few_and_the_idlest_goes_first(running_app: AppFactory) -> None:
    async with (
        agent_on(running_app, agent_max_conversations=1) as (api, fake),
        editor(api) as hall,
    ):
        await opened(hall)
        await say(hall)
        await until(hall, "turn_ended")
        hall_link = fake.link

        # Another person needs the one session: the idle one is let go.
        await api.sign_in_as("admin")
        fake.reply = None
        async with editor(api, "office") as office:
            await opened(office)
            await say(office)
            assert (await office.receive())["type"] == "turn_started"
            assert hall_link.closed
            assert isinstance(hall_link.sent[-1], ServiceEnd)

            # Now it is at work: nothing to let go.
            await say(hall, "More.")
            assert await refusal(hall) == ("too_many_conversations", 4429)


async def test_a_person_has_one_session_at_a_time(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake):
        async with editor(api) as hall, editor(api, "office") as office:
            await opened(hall)
            await opened(office)
            fake.reply = None
            await say(hall)
            await hall.receive()
            await say(office)
            code, _ = await refusal(office)
            assert code == "too_many_conversations"

            fake.link.emit(AgentTurnEnded(turn=1, status="done", cost_usd=0.1))
            await until(hall, "turn_ended")
            hall_link = fake.link
        fake.reply = reply
        async with editor(api, "office") as office:
            await opened(office)
            await say(office)
            await until(office, "turn_ended")
        assert hall_link.closed  # let go for the office's


async def test_a_new_conversation_ends_the_last(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake):
        async with editor(api) as client:
            first = await opened(client)
            await say(client)
            await until(client, "turn_ended")
            second = await opened(client, None)
            assert second["id"] != first["id"]
            assert fake.link.closed  # the first's session went with it
            ended = await opened(client, first["id"])
            assert ended["status"] == "ended"
            assert len(ended["turns"]) == 1
            await say(client)
            assert await refusal(client) == ("bad_request", 4400)
        listed = (await api.get("/api/maps/hall/agent")).json()["conversations"]
        assert sorted(c["status"] for c in listed) == ["ended", "idle"]


async def test_conversations_are_their_person_s_alone(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, _):
        async with editor(api) as client:
            conversation = (await opened(client))["id"]
        await api.sign_in_as("admin")
        async with editor(api) as client:
            await client.send({"type": "open", "v": 1, "conversation": conversation})
            assert await refusal(client) == ("not_found", 4404)
        assert (await api.get("/api/maps/hall/agent")).json()["conversations"] == []


async def test_the_service_s_failures_are_said(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake):
        fake.down = "the agent service cannot be reached"
        async with editor(api) as client:
            await opened(client)
            await say(client)
            assert await refusal(client) == ("agent_unavailable", 4503)

        fake.down = None
        fake.tools = ("mcp__floormesh__list_maps", "Bash")
        async with editor(api) as client:
            await opened(client)
            await say(client)
            [error] = await client.until_closed()
            assert error["message"] == "the agent has tools it must not: Bash"
        assert fake.link.closed
        assert not await token_valid(api, fake.link.start.mcp_token)

        fake.tools = ("mcp__floormesh__list_maps",)
        fake.reply = None
        async with editor(api) as client:
            conversation = (await opened(client))["id"]
            await say(client)
            await client.receive()
            dropped = fake.link
            dropped.drop()  # the service goes away
            ended = (await until(client, "turn_ended"))[-1]
            assert (ended["status"], ended["message"]) == (
                "error", "the agent's session closed: say it again to go on",
            )  # fmt: skip
            assert not await token_valid(api, dropped.start.mcp_token)
            fake.reply = reply
            await say(client)
            assert (await until(client, "turn_ended"))[-1]["status"] == "done"
        assert fake.link is not dropped
        assert fake.link.start.conversation == uuid.UUID(conversation)
        assert fake.link.start.resume == f"s-{fake.links.index(dropped) + 1}"


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"type": "say", "v": 1, "text": "hi"}, "bad_request"),  # open first
        ({"type": "open", "v": 2}, "unsupported_protocol"),
        ({"type": "dance", "v": 1}, "bad_request"),
        ({"type": "say", "v": 1, "text": " "}, "bad_request"),
    ],
)
async def test_a_message_of_no_protocol_closes_the_connection(
    running_app: AppFactory, message: dict[str, Any], code: str
) -> None:
    async with agent_on(running_app) as (api, _), editor(api) as client:
        await client.send(message)
        assert await refusal(client) == (code, 4400)


async def test_a_restart_ends_the_turns_under_way(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, _):
        store = gateway(api).store
        await api.as_user("editor")
        me = uuid.UUID((await api.get("/api/auth/me")).json()["id"])
        hall = uuid.UUID((await api.get("/api/maps/hall")).json()["id"])
        row = await store.create(me, map_id=hall)
        await store.start_turn(row.id, 1, "Trace.")
        assert len(await store.recover()) == 1
        [turn] = await store.turns(row.id)
        assert turn.status == "error"
        again = await store.get(row.id)
        assert again is not None
        assert again.status == "idle"
        assert RESTARTED == "the server restarted during this turn"


async def test_conversations_are_forgotten_after_a_while(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, _), editor(api) as client:
        await opened(client)
        store = gateway(api).store
        assert await store.forget(utc_now() - timedelta(days=1)) == 0
        assert await store.forget(utc_now() + timedelta(seconds=1)) == 1
        assert (await api.get("/api/maps/hall/agent")).json()["conversations"] == []


# --- Undo -------------------------------------------------------------------------------------


async def draft_files(api: Api, slug: str = "hall") -> tuple[str, list[tuple[str, str]]]:
    draft = (await api.get(f"/api/maps/{slug}/draft")).json()
    return draft["etag"], sorted((f["path"], f["sha256"]) for f in draft["files"])


async def held_turn(client: WsClient, fake: FakeService) -> str:
    """Start a turn the test ends: the delegated token the agent has."""
    fake.reply = None
    await say(client)
    assert (await client.receive())["type"] == "turn_started"
    return fake.link.start.mcp_token


async def end_turn(
    client: WsClient, fake: FakeService, status: TurnStatus = "done"
) -> dict[str, Any]:
    fake.link.emit(AgentTurnEnded(turn=fake.link.turn, status=status, cost_usd=0.1))
    return (await until(client, "turn_ended"))[-1]


async def test_undo_puts_the_draft_back_as_it_was_before_the_last_turn(
    running_app: AppFactory,
) -> None:
    async with agent_on(running_app) as (api, fake):
        before = await draft_files(api)
        async with editor(api) as client:
            conversation = (await opened(client))["id"]
            token = await held_turn(client, fake)
            added = await add_zone(api, token)
            assert not added.is_error, text(added)
            ended = await end_turn(client, fake)
            assert ended["undoable"]
            assert (await draft_files(api))[1] != before[1]

            await client.send({"type": "undo", "v": 1})
            undone = await client.receive()
            assert undone["type"] == "undone"
            assert undone["turn"] == 1
            etag, files = await draft_files(api)
            assert (undone["etag"], files) == (etag, before[1])
            assert etag != before[0]  # a revision of its own

            await client.send({"type": "undo", "v": 1})
            again = await client.receive()
            assert (again["code"], again["message"]) == (
                "not_undoable", "the last turn is taken back already",
            )  # fmt: skip
        async with editor(api) as client:
            shown = await opened(client, conversation)
            assert shown["undoable"] is None
            assert shown["turns"][0]["undone"]

        async with runtime_of(api).sessions() as session:  # type: ignore[misc]
            entry = await session.scalar(
                select(AuditEntry)
                .where(AuditEntry.action == "map.restore")
                .order_by(AuditEntry.at.desc())
            )
        assert entry is not None
        assert entry.details["undid"] == f"{conversation}#1"
        assert "via" not in entry.details  # the person's, from the editor


async def test_undo_never_loses_what_came_after_the_turn(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake), editor(api) as client:
        conversation = (await opened(client))["id"]
        token = await held_turn(client, fake)
        await add_zone(api, token)
        assert (await end_turn(client, fake))["undoable"]
        shown = await opened(client, conversation)
        assert shown["undoable"] == 1

        # The person changes the draft by hand.
        moved = await api.put_bytes(
            "/api/maps/hall/draft/files/notes/later.txt", b"after the turn", "text/plain"
        )
        assert moved.status_code == 200, moved.text
        assert (await opened(client, conversation))["undoable"] is None
        await client.send({"type": "undo", "v": 1})
        refused = await client.receive()
        assert (refused["code"], refused["message"]) == (
            "not_undoable", "the draft changed after the turn: Undo would lose those changes",
        )  # fmt: skip


async def test_a_turn_that_published_or_changed_nothing_is_not_undone(
    running_app: AppFactory,
) -> None:
    async with agent_on(running_app) as (api, fake), editor(api) as client:
        await opened(client)
        token = await held_turn(client, fake)
        ended = await end_turn(client, fake)
        assert not ended["undoable"]
        await client.send({"type": "undo", "v": 1})
        assert (await client.receive())["message"] == "the last turn changed nothing"

        token = await held_turn(client, fake)
        async with mcp_agent(api, token) as agent_client:
            published = await agent_client.call_tool(
                "publish_draft", {"map": "hall", "accept_warnings": True}
            )
        assert not published.is_error, text(published)
        assert not (await end_turn(client, fake))["undoable"]
        await client.send({"type": "undo", "v": 1})
        refused = await client.receive()
        assert (refused["code"], refused["message"]) == ("not_undoable", PUBLISHED)


async def test_a_turn_a_restart_ended_may_still_be_undone(running_app: AppFactory) -> None:
    async with agent_on(running_app) as (api, fake), editor(api) as client:
        before = await draft_files(api)
        conversation = (await opened(client))["id"]
        token = await held_turn(client, fake)
        await add_zone(api, token)
        # As if the server had stopped there: the turn is left under way.
        async with runtime_of(api).sessions.begin() as session:  # type: ignore[union-attr]
            await session.execute(
                update(ConversationTurn)
                .where(ConversationTurn.conversation_id == uuid.UUID(conversation))
                .values(status=None)
            )
        held = gateway(api)._conversations.pop(uuid.UUID(conversation))
        held.turn = None
        await gateway(api).recover()
        shown = await opened(client, conversation)
        assert shown["turns"][0]["status"] == "error"
        assert shown["undoable"] == 1
        await client.send({"type": "undo", "v": 1})
        assert (await client.receive())["type"] == "undone"
        assert (await draft_files(api))[1] == before[1]

"""The service's WebSocket: the backend's secret, a conversation's turns, Stop, capacity."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from floormesh_agent.app import create_app
from floormesh_agent.protocol import Start, Text, TurnEnded
from floormesh_agent.scripted import Script, ScriptedSession
from floormesh_agent.sessions import UnexpectedToolsError
from floormesh_agent.settings import Settings

SECRET = "agent-secret"
SCRIPT = Script.model_validate(
    {
        "turns": [
            {
                "steps": [
                    {"say": "First the floor."},
                    {"call": "edit_features", "arguments": {"map": "hall", "floor": "B1"}},
                ]
            },
            {"steps": [{"say": "Waiting."}, {"wait_for_stop": True}]},
        ]
    }
)


class Fake:
    """FloorMesh's MCP server, as the scripted session sees it."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def tools(self) -> Sequence[str]:
        return ["list_maps", "edit_features"]

    async def call(self, name: str, arguments: Mapping[str, Any]) -> tuple[bool, Any]:
        self.calls.append((name, dict(arguments)))
        if name == "list_maps":
            return False, [{"type": "text", "text": '{"maps": [{"slug": "hall-7"}]}'}]
        if name == "list_views":
            return False, [{"type": "text", "text": '{"views": [{"slug": "logistics"}]}'}]
        return False, [{"type": "text", "text": '{"added": ["z1"], "etag": "1.2"}'}]


def start_message(conversation: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        "type": "start",
        "v": 1,
        "conversation": str(conversation or uuid.uuid4()),
        "system_prompt": "You work on a map's draft.",
        "mcp_url": "http://backend:8000/mcp",
        "mcp_token": "fma_secret",
        "model": "claude-opus-5-5",
        "max_turns": 40,
        "max_budget_usd": 5.0,
    }


@pytest.fixture
def fake() -> Fake:
    return Fake()


@pytest.fixture
def client(fake: Fake, tmp_path: Path) -> TestClient:
    def session(start: Start) -> ScriptedSession:
        return ScriptedSession(start, SCRIPT, tools=fake.tools, call=fake.call)

    settings = Settings(secret=SECRET, sessions=1, home=tmp_path)
    return TestClient(create_app(settings, session))


def until(socket: Any, kind: str) -> list[dict[str, Any]]:
    received = []
    while True:
        message = socket.receive_json()
        received.append(message)
        if message["type"] == kind:
            return received


def test_only_the_backend_opens_a_conversation(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect("/conversations"):
        pass
    assert refused.value.code == 4401
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/conversations", headers={"Authorization": "Bearer wrong"}
        ) as socket,
    ):
        socket.receive_json()
    assert client.get("/health").json() == {"ok": True, "mode": "claude", "open": 0, "max": 1}


def test_a_conversation_plays_its_turns_and_stops(client: TestClient, fake: Fake) -> None:
    headers = {"Authorization": f"Bearer {SECRET}"}
    with client.websocket_connect("/conversations", headers=headers) as socket:
        socket.send_json(start_message())
        ready = socket.receive_json()
        assert ready["type"] == "ready"
        assert ready["tools"] == ["mcp__floormesh__list_maps", "mcp__floormesh__edit_features"]

        socket.send_json({"type": "say", "v": 1, "turn": 1, "text": "Draw the floor."})
        first = until(socket, "turn_ended")
        assert "".join(m["delta"] for m in first if m["type"] == "text") == "First the floor. "
        tool = next(m for m in first if m["type"] == "tool")
        assert (tool["name"], tool["summary"]) == ("edit_features", "map hall, floor B1")
        result = next(m for m in first if m["type"] == "tool_result")
        assert (result["call"], result["ok"], result["summary"]) == (
            tool["call"],
            True,
            "1 added, draft 1.2",
        )
        assert first[-1]["status"] == "done"
        assert fake.calls == [("edit_features", {"map": "hall", "floor": "B1"})]

        socket.send_json({"type": "say", "v": 1, "turn": 2, "text": "And wait."})
        assert socket.receive_json()["type"] == "text"
        socket.send_json({"type": "say", "v": 1, "turn": 3, "text": "Again?"})
        busy = until(socket, "error")
        assert busy[-1]["code"] == "busy"
        socket.send_json({"type": "stop", "v": 1})
        assert until(socket, "turn_ended")[-1]["status"] == "stopped"

        socket.send_json({"type": "say", "v": 1, "turn": 3, "text": "More?"})
        third = until(socket, "turn_ended")[-1]
        assert (third["status"], third["message"]) == ("error", "the script has no turn 3")
        socket.send_json({"type": "end", "v": 1})


def test_more_conversations_than_the_service_holds_are_refused(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {SECRET}"}
    with client.websocket_connect("/conversations", headers=headers) as first:
        first.send_json(start_message())
        assert first.receive_json()["type"] == "ready"
        with client.websocket_connect("/conversations", headers=headers) as second:
            second.send_json(start_message())
            refused = second.receive_json()
            assert refused == {
                "type": "error",
                "v": 1,
                "code": "too_many_conversations",
                "message": "the agent has as many as it may",
            }
        assert client.get("/health").json()["open"] == 1


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"type": "say", "v": 1, "turn": 1, "text": "hi"}, "bad_request"),  # no start first
        ({"type": "start", "v": 2}, "unsupported_protocol"),
        ({"type": "dance", "v": 1}, "bad_request"),
    ],
)
def test_a_wrong_first_message_closes_the_conversation(
    client: TestClient, message: dict[str, Any], code: str
) -> None:
    headers = {"Authorization": f"Bearer {SECRET}"}
    with client.websocket_connect("/conversations", headers=headers) as socket:
        socket.send_json(message)
        assert socket.receive_json()["code"] == code
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()


async def test_a_script_s_pause_ends_early_when_stopped() -> None:
    script = Script.model_validate({"turns": [{"steps": [{"pause": 30}, {"say": "late"}]}]})
    fake = Fake()
    session = ScriptedSession(
        Start.model_validate(start_message()), script, tools=fake.tools, call=fake.call
    )
    await session.open()

    async def played() -> list[Any]:
        return [event async for event in session.turn(1, "go")]

    task = asyncio.create_task(played())
    await asyncio.sleep(0.05)
    await session.stop()
    events = await asyncio.wait_for(task, 2)
    assert [e.type for e in events] == ["turn_ended"]
    assert events[-1].status == "stopped"


async def test_a_label_picks_the_turn_and_map_and_view_are_the_conversation_s() -> None:
    script = Script.model_validate({
        "turns": [
            {"when": "[racks]", "steps": [
                {"say": "Racks on {map}."},
                {"call": "edit_features", "arguments": {"map": "{map}", "add": [{"id": "r"}]}},
            ]},
            {"when": "[view]", "steps": [
                {"say": "In {view}, on {map}."},
                {"call": "show_on_view", "arguments": {"view": "{view}", "entities": ["a"]}},
            ]},
            {"steps": [{"say": "first"}]},
            {"steps": [{"say": "second"}]},
        ]
    })  # fmt: skip
    fake = Fake()
    session = ScriptedSession(
        Start.model_validate(start_message()), script, tools=fake.tools, call=fake.call
    )
    await session.open()

    async def said(turn: int, text: str) -> str:
        events = [event async for event in session.turn(turn, text)]
        assert events[-1].type == "turn_ended", events
        return "".join(e.delta for e in events if isinstance(e, Text)).strip()

    assert await said(1, "Hello") == "first"
    assert await said(2, "Some [racks] please") == "Racks on hall-7."
    assert await said(3, "[racks] again") == "Racks on hall-7."  # a label plays again
    assert await said(4, "Thanks") == "second"
    assert await said(5, "[view] where?") == "In logistics, on hall-7."
    assert fake.calls == [
        ("list_maps", {}),  # once, for the conversation
        ("edit_features", {"map": "hall-7", "add": [{"id": "r"}]}),
        ("edit_features", {"map": "hall-7", "add": [{"id": "r"}]}),
        ("list_views", {}),  # once too
        ("show_on_view", {"view": "logistics", "entities": ["a"]}),
    ]
    (ended,) = [event async for event in session.turn(6, "More?")]
    assert isinstance(ended, TurnEnded)
    assert (ended.status, ended.message) == ("error", "the script has no turn 6")


def test_the_acceptance_suite_s_script_loads() -> None:
    script = Script.load(Path(__file__).parents[2] / "frontend/e2e/fixtures/agent.yaml")
    assert all(t.when for t in script.turns)


class Grown(ScriptedSession):
    """A session whose agent turns out to have more tools at a turn's start."""

    async def turn(self, turn: int, text: str) -> AsyncIterator[Any]:
        raise UnexpectedToolsError("the agent has tools it must not: Bash")
        yield  # an async generator


def test_a_session_that_gains_tools_is_not_run(fake: Fake, tmp_path: Path) -> None:
    def session(start: Start) -> ScriptedSession:
        return Grown(start, SCRIPT, tools=fake.tools, call=fake.call)

    settings = Settings(secret=SECRET, sessions=1, home=tmp_path)
    client = TestClient(create_app(settings, session))
    with client.websocket_connect(
        "/conversations", headers={"Authorization": f"Bearer {SECRET}"}
    ) as socket:
        socket.send_json(start_message())
        assert socket.receive_json()["type"] == "ready"
        socket.send_json({"type": "say", "v": 1, "turn": 1, "text": "Draw."})
        ended = socket.receive_json()
        assert (ended["type"], ended["status"]) == ("turn_ended", "error")
        refused = socket.receive_json()
        assert (refused["code"], refused["message"]) == (
            "agent_unavailable",
            "the agent has tools it must not: Bash",
        )
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()
    assert fake.calls == []
    assert client.get("/health").json()["open"] == 0


def test_a_session_that_cannot_be_made_is_said_and_frees_its_place(tmp_path: Path) -> None:
    def session(start: Start) -> ScriptedSession:
        raise OSError("read-only file system")

    settings = Settings(secret=SECRET, sessions=1, home=tmp_path)
    client = TestClient(create_app(settings, session))
    with client.websocket_connect(
        "/conversations", headers={"Authorization": f"Bearer {SECRET}"}
    ) as socket:
        socket.send_json(start_message())
        refused = socket.receive_json()
        assert (refused["code"], refused["message"]) == (
            "agent_unavailable",
            "the agent could not start: read-only file system",
        )
    assert client.get("/health").json()["open"] == 0

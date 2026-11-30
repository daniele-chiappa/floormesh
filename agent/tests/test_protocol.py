"""The service's copies of the protocol keep to the contract (contracts/agent-protocol.md)."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from floormesh_agent.protocol import (
    End,
    Error,
    Incoming,
    Ready,
    Say,
    Start,
    Stop,
    Text,
    Tool,
    ToolResult,
    TurnEnded,
)

BUNDLE = Path(__file__).parents[2] / "contracts" / "floormesh.schema.json"


def validator(name: str) -> Draft202012Validator:
    bundle = json.loads(BUNDLE.read_text(encoding="utf-8"))
    return Draft202012Validator({"$defs": bundle["$defs"], "$ref": f"#/$defs/{name}"})


START: dict[str, Any] = {
    "type": "start",
    "v": 1,
    "conversation": str(uuid.uuid4()),
    "resume": None,
    "system_prompt": "You work on a map's draft.",
    "mcp_url": "http://backend:8000/mcp",
    "mcp_token": "fma_secret",
    "model": "claude-opus-5-5",
    "effort": "medium",
    "max_turns": 40,
    "max_budget_usd": 5.0,
}


@pytest.mark.parametrize(
    "message",
    [
        START,
        {"type": "say", "v": 1, "turn": 1, "text": "Trace the walls."},
        {"type": "stop", "v": 1},
        {"type": "end", "v": 1},
    ],
)
def test_what_the_backend_sends_is_read_as_the_contract_says(message: dict[str, Any]) -> None:
    validator("AgentFromBackend").validate(message)
    read = Incoming.model_validate(message).root
    assert read.model_dump(mode="json") == message


@pytest.mark.parametrize(
    "event",
    [
        Ready(session_id="s-1", tools=("mcp__floormesh__list_maps",), model="claude-opus-5-5"),
        Text(turn=1, delta="Tracing."),
        Tool(turn=1, call="toolu_1", name="convert_drawing", summary="map hall, to wall"),
        ToolResult(turn=1, call="toolu_1", ok=True, summary="42 added, draft 1.3"),
        TurnEnded(turn=1, status="done", cost_usd=0.12),
        TurnEnded(turn=2, status="max_budget", cost_usd=None, message="spent"),
        Error(code="busy", message="a turn is under way"),
    ],
)
def test_what_the_service_sends_keeps_to_the_contract(event: Any) -> None:
    validator("AgentFromService").validate(json.loads(event.model_dump_json()))


def name(ref: dict[str, str]) -> str:
    """A model's name in the bundle, as either mode of its schema."""
    return ref["$ref"].rsplit("/", 1)[1].removesuffix("-Input")


def test_every_message_of_the_contract_has_its_copy_here() -> None:
    bundle = json.loads(BUNDLE.read_text(encoding="utf-8"))["$defs"]
    sent = {name(ref) for ref in bundle["AgentServiceEvent"]["oneOf"]}
    told = {name(ref) for ref in bundle["AgentBackendMessage"]["oneOf"]}
    assert sent == {
        "ServiceReady",
        "AgentText",
        "AgentTool",
        "AgentToolResult",
        "AgentTurnEnded",
        "AgentError",
    }
    assert told == {"ServiceStart", "ServiceSay", "ServiceStop", "ServiceEnd"}
    assert {m.model_fields["type"].default for m in (Start, Say, Stop, End)} == {
        bundle[f"{told_name}"]["properties"]["type"]["const"] for told_name in told
    }

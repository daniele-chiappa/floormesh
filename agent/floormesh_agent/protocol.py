"""The service's half of the agent protocol, version 1 (contracts/agent-protocol.md).

The backend's models (`floormesh.agent.protocol`) are the contract's source; these are the
service's own copies, which its tests check against the contract's JSON Schema
(`contracts/floormesh.schema.json`), so that the service needs none of the backend's
packages.
"""

import uuid
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    PositiveInt,
    RootModel,
    StringConstraints,
)

type Version = Literal[1]
type TurnStatus = Literal["done", "stopped", "max_turns", "max_budget", "error"]
type Effort = Literal["low", "medium", "high", "xhigh", "max"]
type ErrorCode = Literal[
    "bad_request",
    "unsupported_protocol",
    "too_many_conversations",
    "agent_unavailable",
    "limit",
    "busy",
]

MAX_SUMMARY = 300
Summary = Annotated[str, StringConstraints(max_length=MAX_SUMMARY)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- from the backend ------------------------------------------------------------------------


class Start(Message):
    type: Literal["start"] = "start"
    v: Version = 1
    conversation: uuid.UUID
    resume: Name | None = None
    system_prompt: Annotated[str, StringConstraints(min_length=1, max_length=50_000)]
    mcp_url: Annotated[str, StringConstraints(min_length=1, max_length=2_048)]
    mcp_token: Annotated[str, StringConstraints(min_length=1, max_length=4_096)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    effort: Effort = "medium"
    max_turns: PositiveInt
    max_budget_usd: PositiveFloat


class Say(Message):
    type: Literal["say"] = "say"
    v: Version = 1
    turn: PositiveInt
    text: Annotated[str, StringConstraints(min_length=1, max_length=80_000)]


class Stop(Message):
    type: Literal["stop"] = "stop"
    v: Version = 1


class End(Message):
    type: Literal["end"] = "end"
    v: Version = 1


type FromBackend = Annotated[Start | Say | Stop | End, Field(discriminator="type")]


class Incoming(RootModel[FromBackend]):
    """Any message the backend sends."""


# --- to the backend --------------------------------------------------------------------------


class Ready(Message):
    type: Literal["ready"] = "ready"
    v: Version = 1
    session_id: Name
    tools: tuple[Name, ...]
    model: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class Text(Message):
    type: Literal["text"] = "text"
    v: Version = 1
    turn: PositiveInt
    delta: str


class Tool(Message):
    type: Literal["tool"] = "tool"
    v: Version = 1
    turn: PositiveInt
    call: Name
    name: Name
    summary: Summary


class ToolResult(Message):
    type: Literal["tool_result"] = "tool_result"
    v: Version = 1
    turn: PositiveInt
    call: Name
    ok: bool
    summary: Summary


class TurnEnded(Message):
    type: Literal["turn_ended"] = "turn_ended"
    v: Version = 1
    turn: PositiveInt
    status: TurnStatus
    cost_usd: NonNegativeFloat | None = None
    message: Annotated[str, StringConstraints(max_length=1_000)] | None = None
    undoable: bool = False


class Error(Message):
    type: Literal["error"] = "error"
    v: Version = 1
    code: ErrorCode
    message: str


type Event = Text | Tool | ToolResult | TurnEnded
"""What the agent does in a turn."""

type Outgoing = Ready | Event | Error

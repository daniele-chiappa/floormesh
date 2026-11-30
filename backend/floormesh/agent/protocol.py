"""The agent's protocols, version 1 (ADR-0071, ADR-0072, contracts/agent-protocol.md).

Three conversations, in the same words:

- a map's editor and the backend, on the WebSocket `/api/maps/{slug}/agent`: the editor
  opens a conversation, says something, stops a turn or undoes it (`AgentFromEditor`); the
  backend answers with the conversation and with what the agent does (`AgentToEditor`);
- a live view and the backend, on `/api/views/{slug}/agent`: the same, with what the view
  shows as context and no Undo (`AgentFromView`); the agent may show things on the
  person's map (`AgentToView`, `show`), and propose an action that the backend carries out
  once the person says yes (`proposal`, `decide`; ADR-0073);
- the backend and the `agent` service, one WebSocket a conversation: the backend starts
  it, passes on what is said and stops it (`AgentFromBackend`); the service tells what the
  agent does (`AgentFromService`).

The service translates the Claude Agent SDK's messages into these events, so that neither
the backend nor the browser depends on the SDK's types. A tool call is told by its name
and a summary, never with its whole arguments or result.
"""

import re
import uuid
from datetime import timedelta
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveFloat,
    PositiveInt,
    RootModel,
    StringConstraints,
    model_validator,
)

from floormesh.alarms.lifecycle import Note
from floormesh.core.model import ContractModel
from floormesh.core.phrases import Phrase
from floormesh.core.shifts import known_time_zone
from floormesh.core.types import Duration, EntityId, FloorId, Identifier, UtcDatetime
from floormesh.live.embed import EmbedLocation, EmbedPlace
from floormesh.people.assignments import AssignmentTarget, Day
from floormesh.views.models import Slug

type Version = Literal[1]

MAX_SAID: Final = 20_000
"""Longest message a person says, in characters."""

MAX_SELECTION: Final = 200
"""Selected elements an editor tells at most: more are told as a count."""

MAX_ATTACHMENTS: Final = 10
"""Drawings one message carries at most."""

MAX_WINDOWS: Final = 20
"""Entities a view's open windows name in a message's context, at most."""

MAX_SHOWN: Final = 50
"""Entities (and places) the agent shows on the map at once, at most."""

MAX_SHOWN_LOCATIONS: Final = 500
"""Storage locations it rings at once, at most, as the embedding protocol's highlight."""

MAX_SUMMARY: Final = 300
"""Longest summary of a tool call or of its result, in characters."""

MAX_ACTION_FIELDS: Final = 32
"""Fields a widget's action proposed by the agent carries at most."""

MAX_SHELVED: Final = timedelta(days=1)
"""Longest an alarm stays shelved, as the Alarms panel allows."""

MAX_EDITOR_MESSAGE: Final = 65_536
"""Longest message an editor sends, in characters: a `say` with its whole context fits."""

_PATH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")


def _relative_path(value: str) -> str:
    if not _PATH.match(value) or any(part in {".", ".."} for part in value.split("/")):
        raise ValueError("a path within the map's files: segments of letters, digits, . _ -")
    return value


DraftPath = Annotated[str, StringConstraints(max_length=255), AfterValidator(_relative_path)]
"""A file of the map's draft, relative to the site (`drawings/plan.dxf`)."""

Summary = Annotated[str, StringConstraints(max_length=MAX_SUMMARY)]

ToolName = Annotated[str, StringConstraints(min_length=1, max_length=128)]
"""A tool of FloorMesh's MCP server, as the agent calls it (`convert_drawing`)."""

CallId = Annotated[str, StringConstraints(min_length=1, max_length=128)]
"""A tool call, as the agent names it: what tells its result."""

TurnNumber = PositiveInt
"""The turns of a conversation, from 1."""

type TurnStatus = Literal["done", "stopped", "max_turns", "max_budget", "error"]
"""How a turn ended: answered; stopped by the person; out of turns or of budget; failed."""

type Effort = Literal["low", "medium", "high", "xhigh", "max"]


# --- what the editor tells of itself -----------------------------------------------------------


class ViewBox(ContractModel):
    """The part of the floor the editor shows, in the site's metres."""

    min_x: float
    min_y: float
    max_x: float
    max_y: float

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_x >= self.max_x or self.min_y >= self.max_y:
            raise ValueError("a box's minimum is below its maximum")
        return self


class SelectedElement(ContractModel):
    """An element selected in the editor."""

    id: Identifier
    kind: Annotated[str, StringConstraints(max_length=64)] | None = None
    """What it is, as the editor names it (`wall`, `rack`, `zone`), if it knows."""


class EditorContext(ContractModel):
    """What the person has in front of them when they say something: "these racks", "here"."""

    floor: FloorId | None = None
    """The floor shown."""

    selection: Annotated[tuple[SelectedElement, ...], Field(max_length=MAX_SELECTION)] = ()
    selected: int = Field(default=0, ge=0)
    """How many elements are selected, those beyond `selection` included."""

    view_box: ViewBox | None = None


class ViewContext(ContractModel):
    """What the person watches in a live view when they say something: "this AGV", "here"."""

    floor: FloorId | None = None
    """The floor shown."""

    selected: EntityId | None = None
    """The entity whose popup is open, if any."""

    windows: Annotated[tuple[EntityId, ...], Field(max_length=MAX_WINDOWS)] = ()
    """Entities in the windows kept open."""

    view_box: ViewBox | None = None
    """The part of the floor in view, in the site's metres; `null` in 3D."""

    replay_at: UtcDatetime | None = None
    """The instant a replay shows; `null` live. The agent's tools read now."""

    time_zone: (
        Annotated[str, StringConstraints(max_length=64), AfterValidator(known_time_zone)] | None
    ) = None
    """The browser's time zone (`Europe/Rome`): the agent tells times as the view shows
    them."""


class Attachment(ContractModel):
    """A drawing the editor uploaded to the draft with the message, for the agent to use."""

    path: DraftPath
    floor: FloorId | None = None
    """The floor it was dropped on, if any."""


# --- from the editor ---------------------------------------------------------------------------


class AgentOpen(ContractModel):
    """Open a conversation on this map: one of the person's, or a new one (`null`)."""

    type: Literal["open"] = "open"
    v: Version = 1
    conversation: uuid.UUID | None = None


class AgentSay(ContractModel):
    """Say something to the agent: a turn starts, once the editor has saved its changes."""

    type: Literal["say"] = "say"
    v: Version = 1
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SAID)
    ]
    context: EditorContext | None = None
    attachments: Annotated[tuple[Attachment, ...], Field(max_length=MAX_ATTACHMENTS)] = ()


class AgentStop(ContractModel):
    """Stop the turn under way."""

    type: Literal["stop"] = "stop"
    v: Version = 1


class AgentUndo(ContractModel):
    """Put the draft back as it was before the last turn."""

    type: Literal["undo"] = "undo"
    v: Version = 1


type AgentEditorMessage = Annotated[
    AgentOpen | AgentSay | AgentStop | AgentUndo,
    Field(discriminator="type"),
]


class AgentFromEditor(RootModel[AgentEditorMessage]):
    """Any message an editor sends on `/api/maps/{slug}/agent`, told apart by `type`."""


# --- from a live view ---------------------------------------------------------------------------


class AgentViewSay(ContractModel):
    """Say something to the agent in a live view (ADR-0072): a turn starts."""

    type: Literal["say"] = "say"
    v: Version = 1
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SAID)
    ]
    context: ViewContext | None = None


class AgentDecide(ContractModel):
    """The person's answer to what the agent proposed (ADR-0073): yes carries it out, as
    proposed; no leaves everything as it is. Too late (decided already, expired), the
    backend sends the proposal back as it is."""

    type: Literal["decide"] = "decide"
    v: Version = 1
    proposal: uuid.UUID
    yes: bool


type AgentViewMessage = Annotated[
    AgentOpen | AgentViewSay | AgentStop | AgentDecide,
    Field(discriminator="type"),
]


class AgentFromView(RootModel[AgentViewMessage]):
    """Any message a live view sends on `/api/views/{slug}/agent`: no Undo, nothing to undo."""


# --- what the agent does (from the backend to the editor, and from the service) ------------------


class AgentToolRecord(ContractModel):
    """A tool call of a turn, as the chat shows it."""

    call: CallId
    name: ToolName
    summary: Summary
    """What it was asked, in a line (`floor O0, 42 lines to walls`)."""

    ok: bool | None = None
    """`null` while it runs."""

    result: Summary | None = None
    """What came of it, in a line, or why it failed."""


class ShownOnMap(ContractModel):
    """What the agent shows on the map of the person it talks with (`show_on_view`, ADR-0072):
    entities and places highlighted, storage locations ringed, all framed once."""

    floor: FloorId | None = None
    """The floor they are on; the map goes to it."""

    entities: Annotated[tuple[EntityId, ...], Field(max_length=MAX_SHOWN)] = ()
    places: Annotated[tuple[EmbedPlace, ...], Field(max_length=MAX_SHOWN)] = ()
    """Zones, as places."""

    locations: Annotated[tuple[EmbedLocation, ...], Field(max_length=MAX_SHOWN_LOCATIONS)] = ()
    note: Summary | None = None
    """A line the map shows by them."""

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not (self.entities or self.places or self.locations):
            raise ValueError("show entities, places or storage locations")
        return self


# --- what the agent proposes in a live view (ADR-0073) ------------------------------------------


PersonRef = Annotated[str, StringConstraints(pattern=r"^who-[0-9a-f]{16}$")]
"""A person of the registry as the agent knows them, in one conversation (ADR-0073)."""


class AlarmProposal(ContractModel):
    """Take an alarm in charge (with a note), silence its sirens, shelve it for a while or
    take it back from the shelf: what the Alarms panel does."""

    kind: Literal["alarm"] = "alarm"
    alarm: uuid.UUID
    do: Literal["acknowledge", "silence", "shelve", "unshelve"]
    note: Note | None = None
    duration: Duration | None = None
    """How long it stays shelved: `shelve` only, a day at most."""

    @model_validator(mode="after")
    def _duration(self) -> Self:
        if (self.do == "shelve") != (self.duration is not None):
            raise ValueError("a duration to shelve for, and only to shelve")
        if self.duration is not None and not timedelta(0) < self.duration <= MAX_SHELVED:
            raise ValueError("shelved for more than nothing, and a day at most")
        return self


class EntityActionProposal(ContractModel):
    """One of the actions an entity's widget declares (a bench's start, a vehicle's stop, a
    siren's test), with its fields."""

    kind: Literal["entity_action"] = "entity_action"
    entity: EntityId
    action: Identifier
    fields: Annotated[dict[str, JsonValue], Field(max_length=MAX_ACTION_FIELDS)] = Field(
        default_factory=dict
    )


class StopReasonProposal(ContractModel):
    """A stop's reason, for a stop that has none (OEE)."""

    kind: Literal["stop_reason"] = "stop_reason"
    entity: EntityId
    stop: uuid.UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class AssignmentProposal(ContractModel):
    """Someone assigned to an entity or a place of the view, for a shift on a day or from
    `start` (until `end`, or further notice); or an assignment ended."""

    kind: Literal["assignment"] = "assignment"
    do: Literal["assign", "end"]
    person: PersonRef | None = None
    """Who, as the agent knows them: a reference, never a name (ADR-0072)."""

    target: AssignmentTarget | None = None
    shift: Identifier | None = None
    date: Day | None = None
    start: UtcDatetime | None = None
    end: UtcDatetime | None = None
    assignment: uuid.UUID | None = None
    """The one to end."""

    @model_validator(mode="after")
    def _either(self) -> Self:
        if self.do == "end":
            if self.assignment is None or self.person or self.target:
                raise ValueError("to end, the assignment only")
        elif self.assignment is not None or self.person is None or self.target is None:
            raise ValueError("to assign, a person and a target")
        return self


type ProposedAction = Annotated[
    AlarmProposal | EntityActionProposal | StopReasonProposal | AssignmentProposal,
    Field(discriminator="kind"),
]

type ProposalStatus = Literal["waiting", "done", "refused", "declined", "stopped", "expired"]
"""Waiting for the person; carried out; refused when carried out (the reason in
`outcome`); the person said no; the turn was stopped; nobody answered in time."""


class AgentProposal(ContractModel):
    """An action the agent proposes in a live view, waiting for the person's yes (ADR-0073).
    `text` says what it does, written by FloorMesh from `action`; `why` is the agent's.
    `phrase` and `outcome_phrase` say `text` and a done `outcome` as keys and values, for the
    page to write them in the person's language (ADR-0074)."""

    id: uuid.UUID
    action: ProposedAction
    text: Summary
    phrase: Phrase | None = None
    why: Summary | None = None
    shown: ShownOnMap | None = None
    """What it acts on, as the map shows it."""

    status: ProposalStatus = "waiting"
    until: UtcDatetime
    """When it stops waiting."""

    outcome: Summary | None = None
    """What came of it, or why it was refused."""
    outcome_phrase: Phrase | None = None

    at: UtcDatetime


class AgentTurnRecord(ContractModel):
    """A turn of the conversation, as the chat shows it again."""

    turn: TurnNumber
    said: str
    reply: str
    """The agent's text, its parts joined."""

    tools: tuple[AgentToolRecord, ...] = ()
    status: TurnStatus | None = None
    """`null` while it runs."""

    cost_usd: NonNegativeFloat | None = None
    """What the turn cost, as the agent estimates it: not a bill."""

    undone: bool = False
    """Undo took it back."""

    shown: ShownOnMap | None = None
    """What the turn last showed on the map, in a live view: «Show again» shows it."""

    proposals: tuple[AgentProposal, ...] = ()
    """What the agent proposed in the turn, in a live view, each with its end."""

    at: UtcDatetime


class AgentLimits(ContractModel):
    """What a conversation may spend, from the instance's settings."""

    model: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    max_turns: PositiveInt
    """Tool calls and answers a message may take."""

    max_budget_usd: PositiveFloat
    """What the whole conversation may cost, as the agent estimates it."""


type ConversationStatus = Literal["idle", "working", "ended"]
"""Waiting for a message; in a turn; replaced by a newer conversation, to read only."""


class AgentConversationSummary(ContractModel):
    """One of a person's conversations on a map, as their list shows it."""

    id: uuid.UUID
    status: ConversationStatus
    title: str
    """What it began with, cut short (empty before its first message)."""

    turns: int = Field(ge=0)
    cost_usd: NonNegativeFloat
    created_at: UtcDatetime
    updated_at: UtcDatetime
    """Its last message."""


class AgentStatus(ContractModel):
    """`GET /api/maps/{slug}/agent`: whether the agent is on, its limits, and the person's
    conversations on the map, the latest first (for people who may edit it)."""

    enabled: bool
    limits: AgentLimits | None = None
    conversations: tuple[AgentConversationSummary, ...] = ()
    actions: bool = False
    """In a live view: whether the agent proposes actions there (ADR-0073)."""


class AgentConversation(ContractModel):
    """The conversation opened, with what it said so far."""

    type: Literal["conversation"] = "conversation"
    v: Version = 1
    id: uuid.UUID
    map: Slug | None = None
    """The map, in its editor."""

    view: Slug | None = None
    """The view, in a live view (ADR-0072): one of the two."""

    status: ConversationStatus
    turns: tuple[AgentTurnRecord, ...] = ()
    cost_usd: NonNegativeFloat = 0
    limits: AgentLimits
    undoable: TurnNumber | None = None
    """The turn Undo would take back, if any; never in a view."""

    @model_validator(mode="after")
    def _on_one(self) -> Self:
        if (self.map is None) == (self.view is None):
            raise ValueError("a conversation is on a map or on a view, one of the two")
        return self


class AgentTurnStarted(ContractModel):
    """A turn started: the editor stays read-only until it ends."""

    type: Literal["turn_started"] = "turn_started"
    v: Version = 1
    turn: TurnNumber
    at: UtcDatetime
    said: str = ""
    """What the person said: every editor showing the conversation shows it."""


class AgentText(ContractModel):
    """A piece of the agent's text, as it writes it."""

    type: Literal["text"] = "text"
    v: Version = 1
    turn: TurnNumber
    delta: str


class AgentTool(ContractModel):
    """The agent calls a tool."""

    type: Literal["tool"] = "tool"
    v: Version = 1
    turn: TurnNumber
    call: CallId
    name: ToolName
    summary: Summary


class AgentToolResult(ContractModel):
    """A tool call's result."""

    type: Literal["tool_result"] = "tool_result"
    v: Version = 1
    turn: TurnNumber
    call: CallId
    ok: bool
    summary: Summary


class AgentTurnEnded(ContractModel):
    """A turn ended."""

    type: Literal["turn_ended"] = "turn_ended"
    v: Version = 1
    turn: TurnNumber
    status: TurnStatus
    cost_usd: NonNegativeFloat | None = None
    """What the turn cost, as the agent estimates it."""

    message: Annotated[str, StringConstraints(max_length=1_000)] | None = None
    """Why it ended so, when not `done`."""

    undoable: bool = False
    """Undo takes it back (set by the backend)."""


class AgentShow(ContractModel):
    """The agent shows something on the person's map, in a live view: until the next
    message, the note's close button, or the page closing."""

    type: Literal["show"] = "show"
    v: Version = 1
    turn: TurnNumber
    shown: ShownOnMap


class AgentProposed(ContractModel):
    """What the agent proposes, in a live view, and at each change its status: the page
    shows it by its id, with yes and no while it waits."""

    type: Literal["proposal"] = "proposal"
    v: Version = 1
    turn: TurnNumber
    proposal: AgentProposal


class AgentUndone(ContractModel):
    """The draft is back as it was before the turn."""

    type: Literal["undone"] = "undone"
    v: Version = 1
    turn: TurnNumber
    etag: str
    """The draft's now."""


type AgentErrorCode = Literal[
    "bad_request",
    "unsupported_protocol",
    "unauthenticated",
    "forbidden_origin",
    "forbidden",
    "not_found",
    "busy",
    "too_many_conversations",
    "limit",
    "not_undoable",
    "agent_unavailable",
    "shutdown",
]


class AgentError(ContractModel):
    """Something could not be done. `busy`, `limit` and `not_undoable` leave the connection
    open; the others close it."""

    type: Literal["error"] = "error"
    v: Version = 1
    code: AgentErrorCode
    message: str


type AgentEditorEvent = Annotated[
    AgentConversation
    | AgentTurnStarted
    | AgentText
    | AgentTool
    | AgentToolResult
    | AgentTurnEnded
    | AgentUndone
    | AgentError,
    Field(discriminator="type"),
]


class AgentToEditor(RootModel[AgentEditorEvent]):
    """Any message the backend sends to an editor on `/api/maps/{slug}/agent`."""


type AgentViewEvent = Annotated[
    AgentConversation
    | AgentTurnStarted
    | AgentText
    | AgentTool
    | AgentToolResult
    | AgentTurnEnded
    | AgentShow
    | AgentProposed
    | AgentError,
    Field(discriminator="type"),
]


class AgentToView(RootModel[AgentViewEvent]):
    """Any message the backend sends to a live view on `/api/views/{slug}/agent`."""


# --- between the backend and the agent service ----------------------------------------------------


class ServiceStart(ContractModel):
    """Start a conversation, or resume one after the service restarted (`resume`)."""

    type: Literal["start"] = "start"
    v: Version = 1
    conversation: uuid.UUID
    resume: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None
    """The SDK's session to resume, as `ready` gave it."""

    system_prompt: Annotated[str, StringConstraints(min_length=1, max_length=50_000)]
    mcp_url: Annotated[str, StringConstraints(min_length=1, max_length=2_048)]
    """FloorMesh's MCP server, as the service reaches it."""

    mcp_token: Annotated[str, StringConstraints(min_length=1, max_length=4_096)]
    """The conversation's delegated token: the person's access on this map only, or read
    on this view and its maps. In a view it never acts: what the agent proposes, the backend
    carries out as the person, once they say yes (ADR-0073)."""

    model: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    effort: Effort = "medium"
    max_turns: PositiveInt
    max_budget_usd: PositiveFloat


class ServiceSay(ContractModel):
    """What the person said, with the editor's context and attachments written out."""

    type: Literal["say"] = "say"
    v: Version = 1
    turn: TurnNumber
    text: Annotated[str, StringConstraints(min_length=1, max_length=4 * MAX_SAID)]


class ServiceStop(ContractModel):
    """Stop the turn under way: it ends `stopped`."""

    type: Literal["stop"] = "stop"
    v: Version = 1


class ServiceEnd(ContractModel):
    """The conversation is over: the service lets its session go."""

    type: Literal["end"] = "end"
    v: Version = 1


type AgentBackendMessage = Annotated[
    ServiceStart | ServiceSay | ServiceStop | ServiceEnd,
    Field(discriminator="type"),
]


class AgentFromBackend(RootModel[AgentBackendMessage]):
    """Any message the backend sends to the agent service, told apart by `type`."""


class ServiceReady(ContractModel):
    """The conversation's session is open, with the tools the agent has."""

    type: Literal["ready"] = "ready"
    v: Version = 1
    session_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    tools: tuple[ToolName, ...]
    """Every tool the agent may call: FloorMesh's MCP server's, and nothing else."""

    model: Annotated[str, StringConstraints(min_length=1, max_length=64)]


type AgentServiceEvent = Annotated[
    ServiceReady | AgentText | AgentTool | AgentToolResult | AgentTurnEnded | AgentError,
    Field(discriminator="type"),
]


class AgentFromService(RootModel[AgentServiceEvent]):
    """Any message the agent service sends to the backend, told apart by `type`."""

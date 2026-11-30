"""WebSocket protocol v1: the messages exchanged on `/ws` (`contracts/ws-protocol.md`).

The client sends one `subscribe`. The server answers with a `snapshot`, then
sends `delta`, `removed` and `event` messages at every tick with changes. Any
problem is reported with an `error` and the connection is closed with the code
of that error.
"""

import uuid
from enum import IntEnum
from typing import Annotated, Final, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    RootModel,
    StringConstraints,
    model_validator,
)

from floormesh.alarms.models import AlarmOccurrence
from floormesh.core.entity import EntityAlarm, EntityPresence, Position
from floormesh.core.events import ZoneRef
from floormesh.core.geometry import Vec3
from floormesh.core.links import LinkOrigin, LinkSegment, LinkStatus, Port
from floormesh.core.locations import LocationCode, LocationState
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, FloorId, Identifier, Kind, Status, Tag, UtcDatetime
from floormesh.views.models import PersonsPrivacy, Slug
from floormesh.widgets.models import ResolvedLinkWidget, ResolvedWidget

PROTOCOL_VERSION: Final = 1

MAX_CLIENT_MESSAGE: Final = 16_384
"""Longest client message accepted, in characters: a `subscribe` with its longest list of
entities fits."""

MAX_SUBSCRIBED_ENTITIES: Final = 100
"""Most entities a `subscribe` may name: a client that shows more takes the whole view."""


# --- client → server ---------------------------------------------------------------------


class WsSubscribe(ContractModel):
    """Start watching a view: by slug with the session cookie, or through a share link; or
    follow a map's draft, for its editors."""

    type: Literal["subscribe"] = "subscribe"
    protocol: int = PROTOCOL_VERSION
    view: Slug | None = None
    """Slug of the view, for signed-in users (the session cookie authenticates)."""

    share: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None
    """Token of a share link, for anonymous visitors."""

    password: Annotated[str, StringConstraints(min_length=1, max_length=1024)] | None = None
    """Password of a protected share link."""

    map: Slug | None = None
    """Slug of a map whose draft to follow (write access): a `draft` message each time it
    changes, whoever changes it (iteration 16)."""

    entities: Annotated[list[EntityId], Field(max_length=MAX_SUBSCRIBED_ENTITIES)] | None = None
    """Only these of the view's entities, for a client that shows a few: their ids as the
    view shows them (anonymized people by their pseudonym). `[]`: none, only what the view
    is and its alarms. Such a subscription gets no head counts."""

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if sum(target is not None for target in (self.view, self.share, self.map)) != 1:
            raise ValueError("give a view, a share or a map")
        if self.map is not None and self.entities is not None:
            raise ValueError("entities go with a view")
        if self.password is not None and self.share is None:
            raise ValueError("password goes with share")
        return self


# --- server → client ---------------------------------------------------------------------


class LiveEntity(ContractModel):
    """An entity as a subscriber sees it: filtered, privacy applied, look resolved."""

    id: EntityId
    """The entity's id, or its pseudonym in this view for anonymized people."""

    kind: Kind
    position: Position
    status: Status | None
    attributes: dict[str, JsonValue]
    tags: tuple[Tag, ...]
    widget: ResolvedWidget
    manual: bool = False
    """Placed by people (ADR-0017): those with `entities:move` may also lock, edit and
    delete it."""

    parent: EntityId | None = None
    """The entity it is inside (a switch in its cabinet, ADR-0021). Without a position of
    its own, it has its container's: clients list it with its container."""

    metrics: dict[str, float | None] = Field(default_factory=dict)
    """Derived by the server over time, as the widget says (ADR-0026)."""

    alarm: EntityAlarm | None = None
    """Its open alarms (ADR-0027), as its widget reads them."""

    presence: EntityPresence | None = None
    """Whether it is heard from as its widget expects (ADR-0037): offline since when, and
    whether it should be heard from now."""

    values: dict[str, JsonValue] = Field(default_factory=dict)
    """A card's values, worked out by the server from its sources (ADR-0038)."""


class LiveLinkEnd(ContractModel):
    """One end of a link as a subscriber sees it: the entity under the id this
    session knows, and where the link attaches to it."""

    id: EntityId
    port: Port | None = None
    anchor: Vec3
    """Where the link starts, in site metres (`z` above the floor): the entity's
    position, or its parent's (a switch in its cabinet)."""

    floor: FloorId


class LiveLink(ContractModel):
    """A line between two entities the subscriber can both see (ADR-0021)."""

    id: Identifier
    """A cable's id, or `<relation>:<entity>:<other>` for a derived relation."""

    origin: LinkOrigin
    """`link`: a physical cable, stored; `relation`: derived from live attributes."""

    kind: Kind
    """The cable's kind, or the relation's id (`ap`, `ap_candidates`)."""

    status: LinkStatus | None = None
    a: LiveLinkEnd
    b: LiveLinkEnd
    segments: tuple[LinkSegment, ...]
    """The route, floor by floor; clients move its first and last points with the
    ends, between messages."""

    length: NonNegativeFloat
    """Metres along the route, in 3D."""

    widget: ResolvedLinkWidget
    """How to draw it, decided by the server (link widgets, ADR-0021)."""

    name: str | None = None
    """A cable's name, as it was given (its label on the patch panel, say)."""

    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """A cable's attributes; none for a relation."""


class PersonCount(ContractModel):
    """People on a floor or in a zone, for views that aggregate them."""

    floor: FloorId
    zone: Identifier | None
    """`null`: the whole floor."""

    count: int


class LiveEvent(ContractModel):
    """A zone transition of an entity the subscriber can see (or just saw)."""

    name: Literal["zone.entered", "zone.exited"]
    ts: UtcDatetime
    entity_id: EntityId
    zone: ZoneRef


class WsView(ContractModel):
    """What the subscription covers, as the server enforces it."""

    view: Slug
    title: str
    maps: tuple[Slug, ...]
    floors: tuple[FloorId, ...]
    """Floors whose entities are sent: the view's, among those its maps publish."""

    elevations: dict[FloorId, float] = Field(default_factory=dict)
    """Each of those floors' elevation, metres, as its map says: which is above which, for
    a route that goes from one to another (ADR-0067)."""

    persons: PersonsPrivacy
    """How people are shown to this subscriber (`full` falls back to `anonymized`
    without the right to see people)."""

    can_move: bool = False
    """This subscriber may place and move entities by hand in the view (`entities:move`)."""

    can_edit_links: bool = False
    """This subscriber may create, route and remove the view's cables (`links:edit`)."""

    can_operate: bool = False
    """This subscriber may run the actions widgets offer (`entities:operate`, ADR-0025)."""

    can_acknowledge_alarms: bool = False
    """This subscriber may acknowledge, comment on, assign and silence the view's alarms
    (`alarms:ack`, ADR-0027)."""

    can_shelve_alarms: bool = False
    """This subscriber may shelve the view's alarms (`alarms:shelve`)."""

    can_assign: bool = False
    """This subscriber may assign people to what the view shows (`assignments:edit`,
    ADR-0041)."""


class LiveLocationState(LocationState):
    """A storage location's state as views get it: with its map, since a code is unique
    within a map only (ADR-0040)."""

    map: Slug


class LocationRef(ContractModel):
    map: Slug
    code: LocationCode


class WsSnapshot(ContractModel):
    """Everything visible now. It replaces what the client knows, and may come again."""

    type: Literal["snapshot"] = "snapshot"
    protocol: int = PROTOCOL_VERSION
    seq: int
    view: WsView
    entities: tuple[LiveEntity, ...]
    persons: tuple[PersonCount, ...] | None
    """Head counts, only when the view aggregates people."""

    links: tuple[LiveLink, ...] = ()
    """Links whose two ends this snapshot shows (added in v1: older clients ignore it)."""

    alarms: tuple[AlarmOccurrence, ...] = ()
    """The open alarms the view shows (ADR-0027; never to share links)."""

    locations: tuple[LiveLocationState, ...] = ()
    """The state of the storage locations on the view's floors, when its spec shows
    locations (ADR-0040)."""


class WsDelta(ContractModel):
    """Entities that appeared or changed since the previous message, complete."""

    type: Literal["delta"] = "delta"
    seq: int
    entities: tuple[LiveEntity, ...]
    persons: tuple[PersonCount, ...] | None = None
    """All head counts again, when they changed."""

    links: tuple[LiveLink, ...] = ()
    """Links that appeared or changed, complete."""


class WsRemoved(ContractModel):
    """Entities that are no longer visible: removed, or out of the view's filters."""

    type: Literal["removed"] = "removed"
    seq: int
    ids: tuple[EntityId, ...]
    links: tuple[Identifier, ...] = ()
    """Links no longer shown: removed, or one of their ends is no longer visible."""


class WsEvent(ContractModel):
    type: Literal["event"] = "event"
    seq: int
    event: LiveEvent


class WsAlarms(ContractModel):
    """Alarms that appeared or changed, complete, and those no longer shown: closed, or
    their subject is no longer in the view (ADR-0027)."""

    type: Literal["alarms"] = "alarms"
    seq: int
    alarms: tuple[AlarmOccurrence, ...] = ()
    gone: tuple[uuid.UUID, ...] = ()


class WsLocations(ContractModel):
    """Storage locations whose state changed, complete, and those whose state was
    cleared (ADR-0040): only to views that show locations."""

    type: Literal["locations"] = "locations"
    seq: int
    states: tuple[LiveLocationState, ...] = ()
    cleared: tuple[LocationRef, ...] = ()


class WsWidgets(ContractModel):
    """The widgets changed (one was published, rolled back or deleted): reload them
    (`GET /api/widgets`). A `snapshot` with every entity's new look follows."""

    type: Literal["widgets"] = "widgets"
    seq: int
    checksum: str
    """Identifies the new set of widgets."""


MAX_ELEMENTS: Final = 500
"""Ids a `draft` message names at most: more are counted."""


class WsDraftElements(ContractModel):
    """What a revision of a floor touched, for its editors to show (ADR-0071)."""

    floor: FloorId
    added: tuple[Identifier, ...] = ()
    changed: tuple[Identifier, ...] = ()
    removed: tuple[Identifier, ...] = ()
    """The sketch's features: new, changed, taken away."""

    shown: tuple[str, ...] = ()
    hidden: tuple[str, ...] = ()
    """The drawings' elements shown again, or hidden, by their ids in the floor's scene."""

    more: int = Field(default=0, ge=0)
    """Ids left out, beyond `MAX_ELEMENTS` in all."""


class WsDraftAgent(ContractModel):
    """Someone's agent at work on the draft: editors leave it alone meanwhile (ADR-0071)."""

    user: uuid.UUID
    by: str
    """The person the agent works for."""


class WsDraft(ContractModel):
    """The followed map's draft changed: an editor with nothing to save loads it again, one
    with changes keeps them and is told."""

    type: Literal["draft"] = "draft"
    map: Slug
    change: Literal["current", "edited", "discarded", "published", "agent"]
    """`current`: the first message, the draft as it is when following starts; `agent`: an
    agent's turn began or ended on it (`agent`), and the draft is unchanged."""

    etag: str | None
    """The draft's now; `null` once published (a new draft starts on the next edit)."""

    by: str | None
    """Who changed it: a person's name, or an API token's."""

    via: str | None
    """`mcp`: an agent, through the MCP server; `agent`: the editor's agent, for `by`
    (ADR-0071)."""

    at: UtcDatetime
    elements: WsDraftElements | None = None
    """What an edit of a floor touched (`edited`)."""

    agent: WsDraftAgent | None = None
    """Whose agent is at work on the draft now, if any's."""


type WsErrorCode = Literal[
    "bad_request",
    "unsupported_protocol",
    "unauthenticated",
    "password_required",
    "forbidden_origin",
    "not_found",
    "timeout",
    "view_changed",
    "access_ended",
    "too_many_connections",
    "rate_limited",
    "unavailable",
    "server_busy",
    "shutdown",
]


class WsError(ContractModel):
    """Why the server is closing the connection; the close code says the same."""

    type: Literal["error"] = "error"
    code: WsErrorCode
    message: str


type WsServerMessage = Annotated[
    WsSnapshot
    | WsDelta
    | WsRemoved
    | WsEvent
    | WsAlarms
    | WsLocations
    | WsWidgets
    | WsDraft
    | WsError,
    Field(discriminator="type"),
]


class WsMessage(RootModel[WsServerMessage]):
    """Any message the server sends, told apart by `type`."""


class CloseCode(IntEnum):
    """WebSocket close codes: 4xxx mirror the HTTP status of the same meaning."""

    SHUTDOWN = 1001
    BAD_REQUEST = 4400
    UNAUTHORIZED = 4401
    FORBIDDEN = 4403
    NOT_FOUND = 4404
    TIMEOUT = 4408
    VIEW_CHANGED = 4409
    """Subscribe again: the view (or one of its maps) changed."""

    ACCESS_ENDED = 4410
    """Do not retry: the share link is gone, or the session or the access ended."""

    TOO_MANY = 4429
    UNAVAILABLE = 4503


CLOSE_CODES: Final[dict[str, CloseCode]] = {
    "bad_request": CloseCode.BAD_REQUEST,
    "unsupported_protocol": CloseCode.BAD_REQUEST,
    "unauthenticated": CloseCode.UNAUTHORIZED,
    "password_required": CloseCode.UNAUTHORIZED,
    "forbidden_origin": CloseCode.FORBIDDEN,
    "not_found": CloseCode.NOT_FOUND,
    "timeout": CloseCode.TIMEOUT,
    "view_changed": CloseCode.VIEW_CHANGED,
    "access_ended": CloseCode.ACCESS_ENDED,
    "too_many_connections": CloseCode.TOO_MANY,
    "rate_limited": CloseCode.TOO_MANY,
    "unavailable": CloseCode.UNAVAILABLE,
    "server_busy": CloseCode.UNAVAILABLE,
    "shutdown": CloseCode.SHUTDOWN,
}

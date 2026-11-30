"""The embedding protocol, version 1 (ADR-0035, contracts/embed-protocol.md): what a host
page and a FloorMesh view framed in it say to each other over `postMessage`.

Contracts only: the server never sees these messages. Their schemas and TypeScript types
are generated for the web client and for hosts, like the WebSocket protocol's.
"""

from datetime import datetime
from typing import Annotated, Final, Literal, Self

from pydantic import Field, RootModel, StringConstraints, model_validator

from floormesh.alarms.models import AlarmOccurrence
from floormesh.core.locations import LocationCode
from floormesh.core.model import ContractModel
from floormesh.core.types import Color, FloorId, Identifier
from floormesh.live.search import MAX_QUERY, SearchResults

type Version = Literal[1]
type EmbedTool = Literal["alarms", "places", "rollcall", "search"]

MAX_HIGHLIGHTED: Final = 500
"""Storage locations one highlight rings at most."""

SearchText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY)
]

# --- from the host -------------------------------------------------------------------------


class EmbedToken(ContractModel):
    """Sign in, or renew the session, with the person's access token (ADR-0034)."""

    type: Literal["floormesh:token"] = "floormesh:token"
    v: Version = 1
    token: str


class EmbedSession(ContractModel):
    """The host page signed in to FloorMesh in this browser, with the person's token, and
    keeps that session renewed (the components' one exchange, ADR-0070): the view uses it,
    the session's cookie on the same site, instead of exchanging the token again."""

    type: Literal["floormesh:session"] = "floormesh:session"
    v: Version = 1


class EmbedSelect(ContractModel):
    """Select an entity and centre the map on it (`null`: none)."""

    type: Literal["floormesh:select"] = "floormesh:select"
    v: Version = 1
    entity: str | None
    open: bool = True
    """Also open its popup, when its widget has one."""


class EmbedFollow(ContractModel):
    """Keep the map centred on an entity as it moves (`null`: stop)."""

    type: Literal["floormesh:follow"] = "floormesh:follow"
    v: Version = 1
    entity: str | None


class EmbedPlace(ContractModel):
    id: str
    """A place's (a zone's) id."""

    floor: str


class EmbedLocation(ContractModel):
    """A storage location (ADR-0040), by its code; its map and floor when known."""

    code: LocationCode
    map: Identifier | None = None
    floor: FloorId | None = None
    """Without it, the map finds the floor that has the code."""


class EmbedHighlight(ContractModel):
    """Draw the eye to an entity (a ring around it for a while, in a colour if given), to a
    place (the map frames it), or to storage locations (their cells ringed, those of the
    first one's floor, until the next click or highlight): one of the three."""

    type: Literal["floormesh:highlight"] = "floormesh:highlight"
    v: Version = 1
    entity: str | None = None
    place: EmbedPlace | None = None
    locations: Annotated[tuple[EmbedLocation, ...], Field(max_length=MAX_HIGHLIGHTED)] | None = None
    duration_ms: Annotated[int, Field(ge=0, le=600_000)] = 5_000
    """How long the ring stays around the entity."""
    color: Color | None = None
    """The ring's colour (`#rrggbb`); by default the selection's."""

    @model_validator(mode="after")
    def _one_subject(self) -> Self:
        subjects = [self.entity, self.place, self.locations or None]
        if sum(subject is not None for subject in subjects) != 1:
            raise ValueError("highlight an `entity`, a `place` or `locations`, one of the three")
        return self


class EmbedSearch(ContractModel):
    """Search the view as its Search panel does (ADR-0040): the answer comes back as
    `floormesh:search-results`. With `show`, the map shows what it found: the location
    whose code is the query, else the locations found, else those of the first article,
    else the first entity."""

    type: Literal["floormesh:search"] = "floormesh:search"
    v: Version = 1
    query: SearchText
    show: bool = True


class EmbedFit(ContractModel):
    """Show the whole floor."""

    type: Literal["floormesh:fit"] = "floormesh:fit"
    v: Version = 1


class EmbedWalls(ContractModel):
    """Draw the walls in 3D whole, cut down where the camera looks into a building, or all
    down (iteration 19); refused (`locked`) when the view keeps its own."""

    type: Literal["floormesh:walls"] = "floormesh:walls"
    v: Version = 1
    mode: Literal["high", "cut", "low"]


class EmbedOpenWindow(ContractModel):
    """Open a tool panel, or an entity's window with one of its templates: one of the two."""

    type: Literal["floormesh:open-window"] = "floormesh:open-window"
    v: Version = 1
    tool: EmbedTool | None = None
    entity: str | None = None
    template: str = "popup"

    @model_validator(mode="after")
    def _one_subject(self) -> Self:
        if (self.tool is None) == (self.entity is None):
            raise ValueError("open a `tool` or an `entity`, one of the two")
        return self


type EmbedHostMessage = Annotated[
    EmbedToken
    | EmbedSession
    | EmbedSelect
    | EmbedFollow
    | EmbedHighlight
    | EmbedFit
    | EmbedOpenWindow
    | EmbedSearch
    | EmbedWalls,
    Field(discriminator="type"),
]


class EmbedFromHost(RootModel[EmbedHostMessage]):
    """Any message a host page sends to the framed view, told apart by `type`."""


# --- from the view -------------------------------------------------------------------------


class EmbedAuthRequired(ContractModel):
    """There is no session: send a token."""

    type: Literal["floormesh:auth-required"] = "floormesh:auth-required"
    v: Version = 1


class EmbedTokenExpiring(ContractModel):
    """The session from the last token ends soon: send a newer one."""

    type: Literal["floormesh:token-expiring"] = "floormesh:token-expiring"
    v: Version = 1
    expires_at: datetime


class EmbedReady(ContractModel):
    """The view is open."""

    type: Literal["floormesh:ready"] = "floormesh:ready"
    v: Version = 1
    view: str


class EmbedPick(ContractModel):
    """The person clicked the map: an entity, a link, or nothing."""

    type: Literal["floormesh:pick"] = "floormesh:pick"
    v: Version = 1
    entity: str | None
    link: str | None


class EmbedSelection(ContractModel):
    """The entity selected now (its window open), or none."""

    type: Literal["floormesh:selection"] = "floormesh:selection"
    v: Version = 1
    entity: str | None


class EmbedAlarm(ContractModel):
    """An alarm of the view was raised, or raised again."""

    type: Literal["floormesh:alarm"] = "floormesh:alarm"
    v: Version = 1
    alarm: AlarmOccurrence


class EmbedSearchResults(ContractModel):
    """What a `floormesh:search` found."""

    type: Literal["floormesh:search-results"] = "floormesh:search-results"
    v: Version = 1
    results: SearchResults


class EmbedError(ContractModel):
    """Something failed: `token_refused`, `not_signed_in` (no session reached the view after
    `floormesh:session`: FloorMesh is on another site), `bad_message`, `not_found`,
    `search_failed`, `locked` (the view keeps its walls as they are)."""

    type: Literal["floormesh:error"] = "floormesh:error"
    v: Version = 1
    code: str
    message: str


type EmbedViewMessage = Annotated[
    EmbedAuthRequired
    | EmbedTokenExpiring
    | EmbedReady
    | EmbedPick
    | EmbedSelection
    | EmbedAlarm
    | EmbedSearchResults
    | EmbedError,
    Field(discriminator="type"),
]


class EmbedFromView(RootModel[EmbedViewMessage]):
    """Any message the framed view sends to its host, told apart by `type`."""

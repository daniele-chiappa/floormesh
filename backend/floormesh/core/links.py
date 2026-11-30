"""Links between entities (ADR-0021): physical cables, and how they are routed.

A cable is stored as its intent: the two ends, the waypoints people put and a
route policy. The server computes its geometry from them and computes it again
when an end moves. Relations derived from live attributes (an AGV and its
access point) are links too, never stored: see `floormesh.live`.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, NonNegativeFloat, StringConstraints, model_validator

from floormesh.core.geometry import Vec3
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, FloorId, Identifier, Kind, Tag, WidgetId

MAX_WAYPOINTS = 200

Port = Annotated[str, StringConstraints(min_length=1, max_length=64)]
"""A port of the entity at an end (`ge-0/0/12`, `uplink`): free text, whose state the
entity's `attributes.ports` may hold."""

type LinkStatus = Literal["planned", "installed", "faulty", "retired"]
type LinkOrigin = Literal["link", "relation"]


class LinkEndpoint(ContractModel):
    """One end of a link: an entity (and a port of it)."""

    entity: EntityId | None = None
    fixture: Identifier | None = None
    """Reserved: a fixture of the map, by its id."""

    port: Port | None = None

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.entity is None) == (self.fixture is None):
            raise ValueError("give either entity or fixture")
        if self.fixture is not None:
            raise ValueError("fixtures as link ends are not supported yet")
        return self


class Waypoint(ContractModel):
    """A point the route goes through, in site metres (`z` above the floor)."""

    at: Vec3
    floor: FloorId | None = None
    """`null`: the floor of the previous point."""

    leg: Literal["inherit", "straight", "auto"] = "inherit"
    """How the route reaches this point: as the policy says, in a straight line, or
    routed along trays and walls."""

    tray: Identifier | None = None
    """A straight leg to this point runs in this tray (a route frozen as built)."""


class RoutePolicy(ContractModel):
    mode: Literal["straight", "auto"] = "straight"
    """`straight`: through the waypoints; `auto`: along trays and walls between them."""

    prefer: Literal["trays", "walls", "any"] = "trays"
    """What automatic routes run along first."""

    orthogonal: bool = False
    """Automatic routes turn only at right angles."""

    clearance: NonNegativeFloat = 0.1
    """Metres automatic routes keep from walls, racks and columns."""

    waypoints: tuple[Waypoint, ...] = Field(default=(), max_length=MAX_WAYPOINTS)
    pinned: bool = False
    """The route was frozen into waypoints (as built): nothing is routed any more."""


class LinkSpec(ContractModel):
    """A physical link between two entities, as people describe it."""

    id: Identifier
    a: LinkEndpoint
    b: LinkEndpoint
    """Cables have no direction: `a` and `b` are just the two ends."""

    kind: Kind = "cable"
    """What it is (`ethernet`, `fiber`...): view filters and widgets match on it."""

    status: LinkStatus = "installed"
    route: RoutePolicy = RoutePolicy()
    widget: WidgetId | None = None
    """The link widget that draws it; `null`: the first whose match fits."""

    name: Annotated[str, StringConstraints(max_length=200)] | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    tags: tuple[Tag, ...] = ()

    @model_validator(mode="after")
    def _two_ends(self) -> Self:
        if self.a == self.b:
            raise ValueError("a link joins two different ends")
        return self


class LinkSegment(ContractModel):
    """A part of a link's route on one floor."""

    floor: FloorId
    points: Annotated[tuple[Vec3, ...], Field(min_length=2)]
    """Site metres, `z` above the floor."""

    tray: Identifier | None = None
    """The cable tray this part runs in: clients show it only while the link, or one of
    its ends, is selected; otherwise the tray hides it."""

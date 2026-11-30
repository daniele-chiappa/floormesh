"""Renderer-neutral scene primitives (spec §8, ADR-0001).

Generators turn 2D source geometry into these primitives; every client only
has to know how to draw them. Coordinates are meters in the site frame, with
heights relative to the floor elevation (ADR-0002).
"""

from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveFloat,
    field_validator,
    model_validator,
)

from floormesh.core.geometry import Ring, Vec2, Vec3, normalize_angle
from floormesh.core.model import ContractModel
from floormesh.core.openings import OpeningSource
from floormesh.core.types import AssetRef, Color, FloorId, Identifier, Kind, LayerName, Tag

Pattern = Literal["grass"]
"""A texture drawn over a fill: `grass` for a lawn (ADR-0062)."""


class Style(ContractModel):
    """Visual hints for 2D rendering. Clients may map them to their own look."""

    fill: Color | None = None
    stroke: Color | None = None
    stroke_width: NonNegativeFloat | None = None
    """Stroke width in meters."""

    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    pattern: Pattern | None = None
    """A texture over the fill, in its colour: `grass` for a lawn."""


class PrimitiveBase(ContractModel):
    id: Identifier
    """Unique within the floor scene."""

    floor: FloorId
    layer: LayerName
    """Source layer the primitive comes from."""

    kind: Kind
    """Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`."""

    tags: tuple[Tag, ...] = ()
    properties: dict[str, JsonValue] = Field(default_factory=dict)
    """Semantic data, e.g. the zone type captured by a layer rule or rack levels."""

    style: Style = Style()
    draw_order: int = 0
    """Stacking order in 2D: higher values are drawn on top."""


class PolygonPrimitive(PrimitiveBase):
    """Flat filled area, e.g. a floor or a zone."""

    type: Literal["polygon"] = "polygon"
    shape: Ring
    holes: tuple[Ring, ...] = ()


class ExtrusionPrimitive(PrimitiveBase):
    """Outline extruded upwards, e.g. a wall or a rack. Drawn as a filled footprint in 2D."""

    type: Literal["extrusion"] = "extrusion"
    shape: Ring
    holes: tuple[Ring, ...] = ()
    base_z: float = 0.0
    """Bottom of the extrusion, meters above the floor elevation."""

    height: PositiveFloat
    """Meters."""


class PolylinePrimitive(PrimitiveBase):
    """Line strip, e.g. an unclassified CAD line or a path."""

    type: Literal["polyline"] = "polyline"
    points: Annotated[tuple[Vec2, ...], Field(min_length=2)]
    width: NonNegativeFloat = 0.0
    """Line width in meters; `0` means a hairline."""

    closed: bool = False


class Transform(ContractModel):
    """Placement of a referenced model: translate, then rotate about `+z`, then scale."""

    translation: Vec3 = (0.0, 0.0, 0.0)
    theta: float = 0.0
    """Yaw in radians, counter-clockwise from `+x`, in `(-pi, pi]`."""

    scale: Vec3 = (1.0, 1.0, 1.0)

    @field_validator("theta")
    @classmethod
    def _normalize_theta(cls, theta: float) -> float:
        return normalize_angle(theta)

    @field_validator("scale")
    @classmethod
    def _positive_scale(cls, scale: Vec3) -> Vec3:
        if min(scale) <= 0:
            raise ValueError("scale factors must be positive")
        return scale


class InstancesPrimitive(PrimitiveBase):
    """The same referenced model placed many times, e.g. rack uprights."""

    type: Literal["instances"] = "instances"
    ref: AssetRef
    transforms: Annotated[tuple[Transform, ...], Field(min_length=1)]


class ModelPrimitive(PrimitiveBase):
    """A single referenced model."""

    type: Literal["model"] = "model"
    ref: AssetRef
    transform: Transform = Transform()


type OpeningMotion = Literal["swing", "slide", "roll", "tilt", "fold", "pocket"]
"""How its leaves move: swing on hinges, slide along the wall, roll up, tilt in, fold like an
accordion (towards the hinge, or from the middle with two leaves), or slide into the wall
(ADR-0062)."""


class OpeningPrimitive(PrimitiveBase):
    """A door, a gate, a sectional door or a window (ADR-0022): the hole it makes in the
    walls it stands in (the builder cuts them), and the leaves that close it. `kind` says
    which (`door`, `gate`, `sectional_door`, `window`); its live state comes from the entity
    of the same id (source `map`).

    Seen from its front, the opening runs `width` along `theta` from its left jamb to its
    right one: its front is on the right of that direction (the normal `theta - 90°`), and
    swinging leaves open towards it.
    """

    type: Literal["opening"] = "opening"
    center: Vec2
    theta: float = 0.0
    """Radians, counter-clockwise from `+x`: the direction along its width."""

    width: PositiveFloat
    depth: PositiveFloat = 0.6
    """How deep it cuts across the walls it stands in, in metres (more than they are thick)."""

    sill: NonNegativeFloat = 0.0
    """Height of its bottom above the floor (a window's sill; 0 for doors and gates)."""

    head: PositiveFloat
    """Height of its top above the floor; the wall above it stays, as a lintel."""

    motion: OpeningMotion = "swing"
    leaves: Annotated[int, Field(ge=1, le=2)] = 1
    hinge: Literal["left", "right"] = "left"
    """Where a single leaf's hinges are, seen from the front."""

    leaf: PositiveFloat = 0.05
    """Thickness of its leaves, in metres."""

    panels: Annotated[int, Field(ge=1, le=30)] = 1
    """A leaf's panels: a folding door's (that fold), a sectional door's sections."""

    columns: Annotated[int, Field(ge=1, le=20)] = 1
    rows: Annotated[int, Field(ge=1, le=20)] = 1
    """A window's panes: columns across it, rows up it."""

    sources: tuple[OpeningSource, ...] = ()
    """The devices its live state comes from, by role: an opening contact, an actuator,
    what commands it (ADR-0022)."""

    timeout: PositiveFloat = 30.0
    """Seconds a command has to be carried out before the opening is at fault."""

    @field_validator("theta")
    @classmethod
    def _normalize_theta(cls, theta: float) -> float:
        return normalize_angle(theta)

    @model_validator(mode="after")
    def _above_its_sill(self) -> Self:
        if self.head <= self.sill:
            raise ValueError("an opening's head must be above its sill")
        return self


type Primitive = Annotated[
    PolygonPrimitive
    | ExtrusionPrimitive
    | PolylinePrimitive
    | InstancesPrimitive
    | ModelPrimitive
    | OpeningPrimitive,
    Field(discriminator="type"),
]

"""Doors, gates, sectional doors and windows (ADR-0022): openings in the walls.

An opening is drawn as a line from one jamb to the other (seen from its front,
left to right), or as a point with a `width` and a `rotation` (degrees): a
door block of a CAD drawing, a point placed in an editor. Each becomes an
`opening` primitive; the scene builder then cuts the walls it stands in
(`cut_walls`), leaving a lintel above it and a sill below a window.

A shape's own `width`, `height`, `sill`, `leaves`, `hinge`, `motion`, `panels`,
`columns`, `rows`, `depth` and `timeout` win over the rule's. A folding door (`motion:
fold`) folds its panels towards its hinge, or from its middle with two leaves; a pocket door
(`pocket`) slides into its wall (ADR-0062). A window's `columns` and `rows` are its panes.
Its `sources` link the devices its live state comes from: a list of `{entity, role}`, or
text such as `contact:GATE-CONTACT, actuator:GATE-PISTON, command:GATE-RX`.
"""

import math
from collections.abc import Sequence
from typing import ClassVar, Final, Literal

import shapely
from pydantic import Field, NonNegativeFloat, PositiveFloat, ValidationError

from floormesh.core.openings import OpeningSource
from floormesh.core.types import Color
from floormesh.mapping.generators import (
    GeneratorContext,
    GeneratorParams,
    number,
    outline,
    polygons,
    ring,
)
from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    OpeningMotion,
    OpeningPrimitive,
    Primitive,
    Style,
)
from floormesh.mapping.shapes import Shape

OPENING_ORDER: Final = 32
"""Above walls (30) in 2D: a door's symbol is drawn over the gap it leaves."""

HOSTED: Final = frozenset({"door", "sectional_door", "window"})
"""Openings that belong in a wall (a gate may stand alone, in a fence or in the open)."""


class OpeningParams(GeneratorParams):
    width: PositiveFloat = 0.9
    """For points; a line's own length otherwise."""

    height: PositiveFloat = 2.1
    """Of the opening itself (from its sill)."""

    sill: NonNegativeFloat = 0.0
    depth: PositiveFloat = 0.6
    """How deep it cuts across its wall (more than the wall is thick)."""

    leaves: int = Field(default=1, ge=1, le=2)
    hinge: Literal["left", "right"] = "left"
    motion: OpeningMotion = "swing"
    leaf: PositiveFloat = 0.05
    """Thickness of the leaves."""

    panels: int | None = Field(default=None, ge=1, le=30)
    """A leaf's panels: a folding door's (4 when it does not say), a sectional door's."""

    columns: int = Field(default=1, ge=1, le=20)
    rows: int = Field(default=1, ge=1, le=20)
    """A window's panes."""

    timeout: PositiveFloat = 30.0
    """Seconds a command has to be carried out."""

    color: Color = "#b08d57"
    """Of the leaves."""

    frame: Color = "#5d6773"


class DoorParams(OpeningParams):
    pass


class GateParams(OpeningParams):
    width: PositiveFloat = 4.0
    height: PositiveFloat = 1.8
    motion: OpeningMotion = "slide"
    leaf: PositiveFloat = 0.06
    color: Color = "#5d6773"


class SectionalDoorParams(OpeningParams):
    width: PositiveFloat = 4.0
    height: PositiveFloat = 4.0
    motion: OpeningMotion = "roll"
    leaf: PositiveFloat = 0.04
    panels: int | None = Field(default=5, ge=1, le=30)
    color: Color = "#8a939e"


class WindowParams(OpeningParams):
    width: PositiveFloat = 1.2
    height: PositiveFloat = 1.2
    sill: NonNegativeFloat = 1.0
    leaves: int = Field(default=2, ge=1, le=2)
    leaf: PositiveFloat = 0.04
    color: Color = "#9ec5e8"


def _sources(value: object, context: GeneratorContext) -> tuple[OpeningSource, ...]:
    """Devices by role, from a list of `{entity, role}` or text `role:entity, ...`."""
    if value is None:
        return ()
    if isinstance(value, str):
        items: list[object] = []
        for part in value.split(","):
            role, _, entity = part.strip().partition(":")
            items.append({"role": role.strip(), "entity": entity.strip()})
    elif isinstance(value, list):
        items = list(value)
    else:
        context.warn(WARNINGS.say("warning.opening.sourcesNotList"))
        return ()
    sources = []
    for item in items:
        try:
            sources.append(OpeningSource.model_validate(item))
        except ValidationError:
            context.warn(WARNINGS.say("warning.opening.sourceSkipped", source=item))
    return tuple(sources)


_CLOSED_SHAPE: Final = {
    "door": "warning.door.closedShape",
    "gate": "warning.gate.closedShape",
    "sectional_door": "warning.sectionalDoor.closedShape",
    "window": "warning.window.closedShape",
}
"""The phrase of a closed shape skipped, by the kind of opening."""

MOTIONS: Final[tuple[OpeningMotion, ...]] = ("swing", "slide", "roll", "tilt", "fold", "pocket")


def _choice[T: str](value: object, allowed: tuple[T, ...], default: T) -> T:
    return next((a for a in allowed if a == value), default)


class _OpeningGenerator:
    kind: ClassVar[str]
    params_model: ClassVar[type[OpeningParams]]

    def generate(
        self, shapes: Sequence[Shape], params: OpeningParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            own = shape.properties
            if shape.kind == "line":
                coords = list(shape.geometry.coords)
                (x0, y0), (x1, y1) = coords[0][:2], coords[-1][:2]
                width = math.hypot(x1 - x0, y1 - y0)
                if width < 0.05:
                    context.warn(WARNINGS.say("warning.opening.short"))
                    continue
                theta = math.atan2(y1 - y0, x1 - x0)
                center = ((x0 + x1) / 2, (y0 + y1) / 2)
            elif shape.kind == "point":
                width = number(own.get("width"), params.width)
                theta = math.radians(number(own.get("rotation"), 0.0))
                point = shape.geometry
                if not isinstance(point, shapely.Point):
                    continue
                center = (point.x, point.y)
            else:
                closed = _CLOSED_SHAPE.get(self.kind)
                context.warn(
                    WARNINGS.say(closed)
                    if closed
                    else f"{self.kind} openings are lines or points: a closed shape was skipped"
                )
                continue
            sill = max(0.0, number(own.get("sill"), params.sill))
            height = number(own.get("height"), params.height)
            leaves = int(number(own.get("leaves"), params.leaves))
            motion = _choice(own.get("motion"), MOTIONS, params.motion)
            panels = int(number(own.get("panels"), params.panels or (4 if motion == "fold" else 1)))
            columns = int(number(own.get("columns"), params.columns))
            rows = int(number(own.get("rows"), params.rows))
            result.append(
                OpeningPrimitive(
                    id=context.new_id(own.get("id")),
                    floor=context.floor,
                    layer=context.layer,
                    kind=self.kind,
                    center=(round(center[0], 3) + 0.0, round(center[1], 3) + 0.0),
                    theta=theta,
                    width=round(max(width, 0.05), 3),
                    depth=number(own.get("depth"), params.depth),
                    sill=sill,
                    head=sill + max(height, 0.05),
                    motion=motion,
                    leaves=min(2, max(1, leaves)),
                    hinge=_choice(own.get("hinge"), ("left", "right"), params.hinge),
                    leaf=params.leaf,
                    panels=min(30, max(1, panels)),
                    columns=min(20, max(1, columns)),
                    rows=min(20, max(1, rows)),
                    sources=_sources(own.get("sources"), context),
                    timeout=max(1.0, number(own.get("timeout"), params.timeout)),
                    style=Style(fill=params.color, stroke=params.frame),
                    draw_order=OPENING_ORDER,
                )
            )
        return result


class DoorGenerator(_OpeningGenerator):
    """Doors: a hinged leaf (or two) in a wall, 0.9 m wide and 2.1 m high by default."""

    kind: ClassVar[str] = "door"
    params_model: ClassVar = DoorParams


class GateGenerator(_OpeningGenerator):
    """Gates: sliding (or swinging) leaves 4 m wide by default, in a fence or on their own."""

    kind: ClassVar[str] = "gate"
    params_model: ClassVar = GateParams


class SectionalDoorGenerator(_OpeningGenerator):
    """Sectional or rolling doors: panels that roll up, 4 by 4 m by default."""

    kind: ClassVar[str] = "sectional_door"
    params_model: ClassVar = SectionalDoorParams


class WindowGenerator(_OpeningGenerator):
    """Windows: two leaves of 1.2 by 1.2 m on a 1 m sill by default."""

    kind: ClassVar[str] = "window"
    params_model: ClassVar = WindowParams


def footprint(opening: OpeningPrimitive) -> shapely.Polygon:
    """The area an opening cuts out of the walls: `width` along it, `depth` across."""
    cos, sin = math.cos(opening.theta), math.sin(opening.theta)
    half_w, half_d = opening.width / 2, opening.depth / 2
    x, y = opening.center
    corners = [
        (x + a * half_w * cos - b * half_d * sin, y + a * half_w * sin + b * half_d * cos)
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    return shapely.Polygon(corners)


MIN_CUT: Final = 1e-4
"""Square metres of overlap below which an opening does not cut a wall."""

_CARRIED: Final = ("building", "type", "keep_whole", "always_low", "finish", "finish_on")
"""What a lintel or a sill says of its wall, to be drawn and cut down as it is
(iteration 19)."""


def _covered(opening: OpeningPrimitive, pieces: Sequence[shapely.Polygon]) -> float:
    """How much of an opening's width these pieces of wall span, along the opening."""
    cos, sin = math.cos(opening.theta), math.sin(opening.theta)
    half = opening.width / 2
    spans = []
    for piece in pieces:
        along = [
            (x - opening.center[0]) * cos + (y - opening.center[1]) * sin
            for x, y in piece.exterior.coords
        ]
        low, high = max(min(along), -half), min(max(along), half)
        if high > low:
            spans.append((low, high))
    covered, reach = 0.0, -half
    for low, high in sorted(spans):
        if high > reach:
            covered += high - max(low, reach)
            reach = high
    return covered


def cut_walls(primitives: Sequence[Primitive]) -> list[Primitive]:
    """The primitives with the walls cut by the openings: each wall piece beside an opening
    keeps the wall's id (the others get `:2`, `:3`...), and above an opening a lintel
    (`<opening>:lintel`), below a window a sill (`<opening>:sill`), as volumes of their own.
    Each opening says which walls it cuts and how much of its width they span
    (`properties.walls`, `properties.covered`), for the checks."""
    openings = [p for p in primitives if isinstance(p, OpeningPrimitive)]
    if not openings:
        return list(primitives)
    cuts = {o.id: footprint(o) for o in openings}
    hosted: set[str] = set()
    walls_of: dict[str, list[str]] = {o.id: [] for o in openings}
    cut_of: dict[str, list[shapely.Polygon]] = {o.id: [] for o in openings}
    counts: dict[tuple[str, str], int] = {}
    result: list[Primitive] = []
    extra: list[Primitive] = []
    for primitive in primitives:
        if not (isinstance(primitive, ExtrusionPrimitive) and primitive.kind == "wall"):
            result.append(primitive)
            continue
        wall = shapely.Polygon(primitive.shape, primitive.holes)
        crossing = [o for o in openings if wall.intersection(cuts[o.id]).area > MIN_CUT]
        if not crossing:
            result.append(primitive)
            continue
        remaining = wall.difference(shapely.union_all([cuts[o.id] for o in crossing]))
        for index, piece in enumerate(sorted(polygons(remaining), key=lambda g: -g.area)):
            shell, holes = outline(piece)
            result.append(
                primitive.model_copy(
                    update={
                        "id": primitive.id if index == 0 else f"{primitive.id}:{index + 1}",
                        "shape": shell,
                        "holes": holes,
                    }
                )
            )
        top = primitive.base_z + primitive.height
        for opening in crossing:
            hosted.add(opening.id)
            inside = wall.intersection(cuts[opening.id])
            walls_of[opening.id].append(primitive.id)
            cut_of[opening.id].extend(polygons(inside))
            parts = [
                ("lintel", max(opening.head, primitive.base_z), top),
                ("sill", primitive.base_z, min(opening.sill, top)),
            ]
            for name, bottom, upper in parts:
                if upper - bottom < 0.01:
                    continue
                for piece in polygons(inside):
                    count = counts[opening.id, name] = counts.get((opening.id, name), 0) + 1
                    extra.append(
                        ExtrusionPrimitive(
                            id=f"{opening.id}:{name}" + (f":{count}" if count > 1 else ""),
                            floor=primitive.floor,
                            layer=primitive.layer,
                            kind=name,
                            shape=ring(piece.exterior.coords),
                            base_z=bottom,
                            height=upper - bottom,
                            properties={
                                "opening": opening.id,
                                "wall": primitive.id,
                                **{
                                    key: primitive.properties[key]
                                    for key in _CARRIED
                                    if key in primitive.properties
                                },
                            },
                            style=primitive.style,
                            draw_order=primitive.draw_order,
                        )
                    )
    described = {
        o.id: o.model_copy(
            update={
                "properties": {
                    **o.properties,
                    "walls": walls_of[o.id],
                    "covered": round(_covered(o, cut_of[o.id]), 3),
                }
            }
        )
        for o in openings
    }
    result = [described.get(p.id, p) if isinstance(p, OpeningPrimitive) else p for p in result]
    return result + extra

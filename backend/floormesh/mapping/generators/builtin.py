"""Built-in generators: floor, building, wall, rack, tray, location, zone, fixture,
passthrough, ignore."""

import itertools
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Final, Literal, Self

import shapely
from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveFloat,
    PositiveInt,
    ValidationError,
    field_validator,
)
from shapely import affinity
from shapely.geometry.base import BaseGeometry

from floormesh.core.phrases import Said
from floormesh.core.types import WIDGET_ID_PATTERN, Color, Kind, WidgetId
from floormesh.mapping.generators import (
    GeneratorContext,
    GeneratorParams,
    number,
    outline,
    outlines,
    polygons,
    rings,
)
from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.labels import label_point
from floormesh.mapping.manifest import WallType
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    ModelPrimitive,
    Pattern,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
    Style,
    Transform,
)
from floormesh.mapping.racks import (
    BAY_WIDTHS,
    MAX_BAYS,
    MAX_CODE,
    MAX_LEVELS,
    MAX_SLOTS,
    CodeSettings,
    Numbering,
    PatternError,
    RackStructure,
    RackType,
    Run,
    bays_of,
    level_bottoms,
    location_codes,
    parse_positions,
    run_of_polygon,
    run_of_segment,
)
from floormesh.mapping.shapes import Shape
from floormesh.mapping.walls import LineSide, WallLine, curved, curved_values, resolve
from floormesh.mapping.walls import Run as WallRun

# Stacking order in 2D, bottom to top.
FLOOR_ORDER: Final = 0
LINE_ORDER: Final = 5
ZONE_ORDER: Final = 10
LOCATION_ORDER: Final = 12
RACK_ORDER: Final = 20
WALL_ORDER: Final = 30
TRAY_ORDER: Final = 35
FIXTURE_ORDER: Final = 40

ZONE_COLORS: Final = {
    "danger": "#e24b4a",
    "walkway": "#8fb996",
    "amenity": "#b58fd1",
    "picking": "#2f9e6e",
    "charging": "#3b7dd8",
    "storage": "#b8860b",
    "office": "#8a63d2",
    "agv": "#f08c00",
    "robot": "#1098ad",
    # A building's rooms (ADR-0062): an outline only, under the zones of use.
    "room": "#5c6370",
}
DEFAULT_ZONE_COLOR: Final = "#8a8f98"

FLOOR_USES: Final[dict[str, tuple[str, Pattern | None]]] = {
    # A building's areas outside its walls (ADR-0062), drawn freely as floors.
    "lawn": ("#8db86b", "grass"),
    "courtyard": ("#d8d3c6", None),
    "yard": ("#c4c3be", None),
    "dock": ("#cbc3b2", None),
    "parking": ("#b9bab6", None),
}
"""The colour and the pattern of a floor of each `use`; another use is drawn as a floor."""

_KIND: Final = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
"""A shape's own `kind`, as `Kind` allows it."""


def _polygons_and_lines(shapes: Sequence[Shape]) -> tuple[list[Shape], list[Shape]]:
    return [s for s in shapes if s.kind == "polygon"], [s for s in shapes if s.kind == "line"]


class FloorParams(GeneratorParams):
    color: Color = "#e8e6e1"


class FloorGenerator:
    """Floor outlines, drawn below everything else.

    A floor's `use` says what it is for, and how it is drawn when it is a building's area
    outside its walls (ADR-0062): a `lawn` in green with grass on it, a `courtyard`, a
    `yard`, a `dock`, a `parking`; its own `color` wins. With `building`, it is that
    building's and goes with it.
    """

    params_model: ClassVar = FloorParams

    def generate(
        self, shapes: Sequence[Shape], params: FloorParams, context: GeneratorContext
    ) -> list[Primitive]:
        areas, lines = _polygons_and_lines(shapes)
        if lines:
            context.warn(WARNINGS.say("warning.floor.openLines", n=len(lines)))
        result: list[Primitive] = []
        for shape in areas:
            use = str(shape.properties.get("use") or "").strip().lower()
            color, pattern = FLOOR_USES.get(use, (params.color, None))
            own = shape.properties.get("color")
            if own not in (None, ""):
                try:
                    color = FloorParams(color=own).color
                except ValidationError:
                    context.warn(WARNINGS.say("warning.floor.colorInvalid", given=own, color=color))
            belongs = {
                key: str(value)
                for key in ("name", "building")
                if (value := shape.properties.get(key)) not in (None, "")
            }
            if not use and "building" not in belongs:
                belongs.pop("name", None)  # a plain floor keeps no name, as before ADR-0062
            for polygon in polygons(shape.geometry):
                shell, holes = outline(polygon)
                result.append(
                    PolygonPrimitive(
                        id=context.new_id(shape.properties.get("id")),
                        floor=context.floor,
                        layer=context.layer,
                        kind="floor",
                        shape=shell,
                        holes=holes,
                        properties={**({"use": use} if use else {}), **belongs},
                        style=Style(fill=color, pattern=pattern),
                        draw_order=FLOOR_ORDER,
                    )
                )
        return result


def room_label(properties: Mapping[str, object]) -> str | None:
    """A room's label (ADR-0062): its number and name, `1.02 Offices`; either alone."""
    parts = [
        str(properties[key]) for key in ("number", "name") if properties.get(key) not in (None, "")
    ]
    return " ".join(parts) or None


def area_label_at(polygon: shapely.Polygon) -> list[JsonValue]:
    """Where an area's label goes: the point furthest inside it (`floormesh.mapping.labels`)."""
    rings = [polygon.exterior.coords, *(ring.coords for ring in polygon.interiors)]
    x, y = label_point([[(x, y) for x, y, *_ in ring] for ring in rings])
    return [x, y]


class BuildingParams(GeneratorParams):
    color: Color = "#e8e6e1"


class BuildingGenerator:
    """Buildings: the floor a building's walls close, with its `name` and `number` (ADR-0062).

    Drawn as a floor; its walls, rooms and openings name it in `building`. A building is a
    floor's: the same id on another floor is another building."""

    params_model: ClassVar = BuildingParams

    def generate(
        self, shapes: Sequence[Shape], params: BuildingParams, context: GeneratorContext
    ) -> list[Primitive]:
        areas, lines = _polygons_and_lines(shapes)
        if lines:
            context.warn(WARNINGS.say("warning.building.openLines", n=len(lines)))
        result: list[Primitive] = []
        for shape in areas:
            name = shape.properties.get("name")
            building_number = shape.properties.get("number")
            for polygon in polygons(shape.geometry):
                shell, holes = outline(polygon)
                building = context.new_id(shape.properties.get("id"))
                result.append(
                    PolygonPrimitive(
                        id=building,
                        floor=context.floor,
                        layer=context.layer,
                        kind="floor",
                        shape=shell,
                        holes=holes,
                        properties={
                            "building": building,
                            **({"name": str(name)} if name else {}),
                            **({"number": str(building_number)} if building_number else {}),
                        },
                        style=Style(fill=params.color),
                        draw_order=FLOOR_ORDER,
                    )
                )
        return result


type WallSide = Literal["axis", "left", "right", "inside", "outside"]
"""Where a wall stands on its line (ADR-0062): its `axis` on it, or a face, the wall to the
`left` or the `right` of the line's direction; on an outline, `inside` (its outer face on
the line) or `outside` (its inner face on it)."""

_LINE_SIDES: Final = ("axis", "left", "right")
_OUTLINE_SIDES: Final = ("axis", "inside", "outside")


class WallParams(GeneratorParams):
    height: PositiveFloat = 3.0
    thickness: PositiveFloat = 0.2
    mode: Literal["outline", "solid"] = "outline"
    """`outline`: closed shapes are wall centre lines, like lines. `solid`: closed
    shapes are the walls' footprints."""

    side: WallSide = "axis"
    """Where the wall stands on its line; a face kept on it whatever the thickness."""

    to_storey: bool = False
    """Up to the floor above (`FloorSpec.height`, or the gap to the next floor up), from
    its base: `height` is used where the manifest does not tell."""

    kind: Kind = "wall"
    """The volumes' kind: `column` for pillars. Openings cut only `wall`s; the
    checks before publishing take `column`s for walls."""

    color: Color = "#3a4049"


@dataclass(frozen=True, slots=True)
class _Wall:
    """A wall shape as built: its own properties over its rule's."""

    height: float
    thickness: float
    base_z: float
    mode: str
    kind: str
    side: str
    label: str
    unreached: bool
    """Up to the floor above, which the manifest does not tell: its own height kept."""

    misplaced: str | None
    """A side the shape cannot have (on its axis instead)."""

    bulges: tuple[float, ...] | None = None
    """Its segments' arcs (ADR-0062): DXF bulges, one a segment."""

    misbulged: bool = False
    """`bulges` not one number a segment: drawn straight."""

    heights: tuple[float | None, ...] | None = None
    """Its segments' own heights (iteration 19), one a segment; `None` for its height."""

    misheighted: bool = False
    """`heights` not one a segment, each none or metres: its height all along."""

    color: str | None = None
    """Its type's (ADR-0062), over the rule's."""

    opacity: float | None = None
    """Its type's: glass lets what is behind it show."""

    shown: dict[str, JsonValue] = field(default_factory=dict)
    """What its volumes say of it and its type: `type`, `keep_whole`, `always_low`, `finish`
    and `finish_on`."""

    both_ways: bool = False
    """Never cut down and always low, both said by the wall itself: never cut down."""

    unknown: str | None = None
    """A `type` neither built in nor the map's."""

    @classmethod
    def of(
        cls,
        shape: Shape,
        params: WallParams,
        storey_height: float | None,
        layer: str,
        types: Mapping[str, WallType] | None = None,
    ) -> Self:
        own = shape.properties
        named = own.get("type")
        kind_of = (types or {}).get(str(named)) if named else None
        # Its own values, else its type's, else the rule's.
        height = number(
            own.get("height"), kind_of.height if kind_of and kind_of.height else params.height
        )
        base_z = max(0.0, number(own.get("base_z"), 0.0))
        mode = own.get("mode") if own.get("mode") in ("outline", "solid") else params.mode
        kind = own.get("kind")
        to_storey = flag(own.get("to_storey"))
        default_reach = kind_of.to_storey if kind_of else params.to_storey
        reaching = to_storey if to_storey is not None else default_reach
        if reaching and storey_height is not None and storey_height > base_z:
            height = storey_height - base_z
        side = own.get("side", params.side)
        bulges, misbulged = _bulges(shape, own.get("bulges"))
        heights, misheighted = _segment_heights(shape, own.get("heights"))
        misplaced = None
        if not (shape.kind == "polygon" and mode == "solid"):
            outlined = isinstance(shape.geometry, shapely.Polygon)
            if side not in (_OUTLINE_SIDES if outlined else _LINE_SIDES):
                misplaced, side = str(side), "axis"
        shown: dict[str, JsonValue] = {}
        keep_whole, always_low, both_ways = _cut_flags(own, kind_of)
        if kind_of:
            shown["type"] = kind_of.id
        if keep_whole:
            shown["keep_whole"] = True
        if always_low:
            shown["always_low"] = True
        if kind_of and kind_of.finish:
            finish_on = own.get("finish_on")
            shown["finish"] = kind_of.finish
            shown["finish_on"] = finish_on if finish_on in ("left", "right") else "both"
        return cls(
            height=height,
            thickness=number(
                own.get("thickness"), kind_of.thickness if kind_of else params.thickness
            ),
            base_z=base_z,
            mode=str(mode),
            kind=kind if isinstance(kind, str) and _KIND.match(kind) else params.kind,
            side=str(side),
            label=str(own.get("id") or layer),
            unreached=bool(reaching) and storey_height is None,
            misplaced=misplaced,
            bulges=bulges,
            misbulged=misbulged,
            heights=heights,
            misheighted=misheighted,
            color=kind_of.color if kind_of else None,
            opacity=kind_of.opacity if kind_of else None,
            shown=shown,
            both_ways=both_ways,
            unknown=str(named) if named and not kind_of else None,
        )

    def warn(self, shape: Shape, context: GeneratorContext) -> None:
        if self.unreached:
            context.warn(
                WARNINGS.say("warning.wall.storeyUnknown", wall=self.label, height=self.height)
            )
        if self.both_ways:
            context.warn(WARNINGS.say("warning.wall.cutFlagsBoth", wall=self.label))
        if self.misplaced is not None:
            on = "Outline" if isinstance(shape.geometry, shapely.Polygon) else "Line"
            context.warn(
                WARNINGS.say(f"warning.wall.sideOn{on}", wall=self.label, side=self.misplaced)
            )
        if self.misbulged:
            context.warn(WARNINGS.say("warning.wall.bulgesIgnored", wall=self.label))
        if self.misheighted:
            context.warn(
                WARNINGS.say("warning.wall.heightsIgnored", wall=self.label, height=self.height)
            )
        if self.unknown is not None:
            context.warn(
                WARNINGS.say("warning.wall.typeUnknown", wall=self.label, type=self.unknown)
            )

    def geometry(self, shape: Shape) -> BaseGeometry:
        """The shape, its arcs drawn as chords."""
        geometry = shape.geometry
        if not self.bulges:
            return geometry
        if isinstance(geometry, shapely.Polygon):
            points = [(x, y) for x, y, *_ in geometry.exterior.coords[:-1]]
            return shapely.Polygon(curved(points, self.bulges, closed=True))
        if isinstance(geometry, shapely.LineString):
            points = [(x, y) for x, y, *_ in geometry.coords]
            return shapely.LineString(curved(points, self.bulges, closed=False))
        return geometry

    def tops(self, shape: Shape) -> tuple[float, ...] | None:
        """Each segment's top above the floor, for each chord of its arcs (as `geometry`
        draws them), when its segments say their own heights; `None` otherwise."""
        if not self.heights:
            return None
        geometry = shape.geometry
        if isinstance(geometry, shapely.Polygon):
            points, closed = [(x, y) for x, y, *_ in geometry.exterior.coords[:-1]], True
        else:
            points, closed = [(x, y) for x, y, *_ in geometry.coords], False
        each = [self.base_z + (self.height if h is None else h) for h in self.heights]
        return tuple(curved_values(each, points, self.bulges, closed))


def _bulges(shape: Shape, value: object) -> tuple[tuple[float, ...] | None, bool]:
    """A wall's `bulges`, one a segment of its line (of its outline, the closing one too);
    `(None, True)` when given otherwise."""
    if value is None or value == []:
        return None, False
    geometry = shape.geometry
    if isinstance(geometry, shapely.Polygon):
        segments = len(geometry.exterior.coords) - 1
    elif isinstance(geometry, shapely.LineString):
        segments = len(geometry.coords) - 1
    else:
        return None, True
    if not isinstance(value, list | tuple) or len(value) != segments:
        return None, True
    try:
        bulges = tuple(float(b) for b in value)
    except (TypeError, ValueError):
        return None, True
    if not all(math.isfinite(b) for b in bulges):
        return None, True
    return (bulges if any(bulges) else None), False


def _segment_heights(shape: Shape, value: object) -> tuple[tuple[float | None, ...] | None, bool]:
    """A wall's `heights`, one a segment as its `bulges`, each `None` (its height) or metres
    above its base; `(None, True)` when given otherwise."""
    if value is None or value == []:
        return None, False
    geometry = shape.geometry
    if isinstance(geometry, shapely.Polygon):
        segments = len(geometry.exterior.coords) - 1
    elif isinstance(geometry, shapely.LineString):
        segments = len(geometry.coords) - 1
    else:
        return None, True
    return segment_heights(value, segments)


def segment_heights(value: object, segments: int) -> tuple[tuple[float | None, ...] | None, bool]:
    """`heights` for a line of `segments` segments: `(None, True)` unless it is one a
    segment, each `None` or metres above 0."""
    if value is None or value == []:
        return None, False
    if not isinstance(value, list | tuple) or len(value) != segments:
        return None, True
    heights: list[float | None] = []
    for h in value:
        if h is None:
            heights.append(None)
        elif isinstance(h, int | float) and not isinstance(h, bool) and math.isfinite(h) and h > 0:
            heights.append(float(h))
        else:
            return None, True
    return (tuple(heights) if any(h is not None for h in heights) else None), False


def joins(shape: Shape) -> bool:
    """Whether a shape is a wall drawn to meet the walls it touches (ADR-0062): one of a
    building, or marked `join` (a fence, a wall of no building)."""
    own = shape.properties
    return (
        own.get("generator") == "wall"
        and shape.kind != "point"
        and own.get("mode") != "solid"
        and (bool(own.get("building")) or flag(own.get("join")) is True)
    )


def joined_walls(
    shapes: Sequence[Shape],
    params_of: Callable[[str], WallParams],
    storey_height: float | None,
    types: Mapping[str, WallType] | None = None,
    overlaps: bool = True,
) -> dict[int, list[WallRun]]:
    """The runs of a floor's walls that meet (`joins`), by shape (`id(shape)`), joined to
    one another whatever their layers (`floormesh.mapping.walls`)."""
    lines: list[WallLine] = []
    shape_of: dict[str, int] = {}
    for shape in shapes:
        if not joins(shape):
            continue
        params = params_of(shape.layer)
        wall = _Wall.of(shape, params, storey_height, shape.layer, types)
        if wall.mode == "solid" and shape.kind == "polygon":
            continue
        line = _line(shape, wall, str(len(lines)))
        if line is None:
            continue
        lines.append(line)
        shape_of[line.key] = id(shape)
    return {shape_of[key]: runs for key, runs in resolve(lines, overlaps).items()}


def _line(shape: Shape, wall: _Wall, key: str) -> WallLine | None:
    """A wall shape's line to join, its arcs drawn as chords; `None` for a point."""
    geometry = wall.geometry(shape)
    if isinstance(geometry, shapely.Polygon):
        points = tuple((x, y) for x, y, *_ in geometry.exterior.coords[:-1])
        inside = "left" if geometry.exterior.is_ccw else "right"
        outside = "right" if inside == "left" else "left"
        side = {"inside": inside, "outside": outside}.get(wall.side, "axis")
        closed = True
    elif isinstance(geometry, shapely.LineString):
        points = tuple((x, y) for x, y, *_ in geometry.coords)
        side, closed = wall.side, False
    else:
        return None
    line_side: LineSide = side if side in ("left", "right") else "axis"  # type: ignore[assignment]
    top = wall.base_z + wall.height
    return WallLine(key, points, wall.thickness, line_side, closed, top, wall.tops(shape))


class WallGenerator:
    """Walls: lines thickened to `thickness` on their `side`, extruded to `height` from `base_z`.

    `to_storey` raises them up to the floor above instead (ADR-0062). A shape's own
    `height`, `thickness`, `base_z` (a wall on a mezzanine), `mode`, `side`, `to_storey`
    and `kind` win over the rule's; its `keep_whole` and `always_low` over its type's. Walls
    that meet (`joins`) are built as the runs the floor's network gives them
    (`GeneratorContext.joined`): a volume a run, the first with the wall's id, the next ones
    `<id>:r2`, `<id>:r3`... Its segments may say their own `heights` (iteration 19): each
    run is as high as its segment, and a wall that meets no other is built as its runs too.
    """

    params_model: ClassVar = WallParams

    def generate(
        self, shapes: Sequence[Shape], params: WallParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            if shape.kind == "point":
                continue
            wall = _Wall.of(shape, params, context.storey_height, context.layer, context.wall_types)
            wall.warn(shape, context)
            runs = context.joined.get(id(shape))
            solid = shape.kind == "polygon" and wall.mode == "solid"
            if runs is None and wall.heights and not solid:
                # Segments of their own heights: its runs, joined to one another only.
                line = _line(shape, wall, "own")
                runs = resolve([line])["own"] if line else None
            if runs is not None:
                result += self._runs(shape, wall, runs, params, context)
                continue
            if solid:
                footprint = shape.geometry
            else:
                footprint = _wall_footprint(wall.geometry(shape), wall.thickness, wall.side)
            for polygon in polygons(footprint):
                result.append(
                    self._volume(
                        polygon,
                        context.new_id(shape.properties.get("id")),
                        wall,
                        params,
                        context,
                        {},
                    )
                )
        return result

    def _runs(
        self,
        shape: Shape,
        wall: _Wall,
        runs: Sequence[WallRun],
        params: WallParams,
        context: GeneratorContext,
    ) -> list[Primitive]:
        parts = [(run, part) for run in runs for part in run.parts]
        if not parts:
            context.warn(WARNINGS.say("warning.wall.nothingLeft", wall=wall.label))
            return []
        building = shape.properties.get("building")
        first = context.new_id(shape.properties.get("id"))
        # What of its line other walls drawn on it took whole: the checks say so (ADR-0062).
        drawn = wall.geometry(shape)
        length = drawn.exterior.length if isinstance(drawn, shapely.Polygon) else drawn.length
        hidden = max(0.0, length - sum(math.dist(r.start, r.end) for r in runs if r.parts))
        volumes: list[Primitive] = []
        for n, (run, part) in enumerate(parts):
            line = [[_mm(run.start[0]), _mm(run.start[1])], [_mm(run.end[0]), _mm(run.end[1])]]
            extra: dict[str, JsonValue] = {
                "wall": first,
                "line": line,  # type: ignore[dict-item]
                **({"building": str(building)} if building else {}),
                **({"hidden": round(hidden, 3)} if n == 0 and round(hidden, 3) > 0 else {}),
            }
            given = first if n == 0 else context.new_id(f"{first}:r{n + 1}")
            height = round(run.top - wall.base_z, 9)  # its segment's, to the nanometre
            volumes.append(self._volume(part, given, wall, params, context, extra, height))
        return volumes

    @staticmethod
    def _volume(
        polygon: shapely.Polygon,
        given: str,
        wall: _Wall,
        params: WallParams,
        context: GeneratorContext,
        extra: dict[str, JsonValue],
        height: float | None = None,
    ) -> ExtrusionPrimitive:
        """A volume of the wall, `height` high (its segment's), else the wall's height."""
        shell, holes = outline(polygon)
        return ExtrusionPrimitive(
            id=given,
            floor=context.floor,
            layer=context.layer,
            kind=wall.kind,
            shape=shell,
            holes=holes,
            base_z=wall.base_z,
            height=wall.height if height is None else height,
            properties={
                "thickness": wall.thickness,
                **({"side": wall.side} if wall.side != "axis" else {}),
                **wall.shown,
                **extra,
            },
            style=Style(
                fill=wall.color or params.color,
                opacity=wall.opacity if wall.opacity is not None else 1.0,
            ),
            draw_order=WALL_ORDER,
        )


def _mm(value: float) -> float:
    return round(value, 3) + 0.0


def wall_body(
    shape: Shape, types: Mapping[str, WallType] | None = None, params: WallParams | None = None
) -> BaseGeometry | None:
    """A wall shape's footprint on its own, its corners not joined: its values over its
    type's over its rule's `params` (ADR-0062). `None` for a point."""
    if shape.kind == "point":
        return None
    wall = _Wall.of(shape, params or WallParams(), None, shape.layer, types)
    if shape.kind == "polygon" and wall.mode == "solid":
        return shape.geometry
    return _wall_footprint(wall.geometry(shape), wall.thickness, wall.side)


class SeparationParams(GeneratorParams):
    color: Color = "#8a8f98"
    width: NonNegativeFloat = 0.02


class SeparationGenerator:
    """Room separations (ADR-0062): lines that part a building's rooms where no wall does,
    an open space's areas. Drawn as a thin line; the rooms are worked out with them."""

    params_model: ClassVar = SeparationParams

    def generate(
        self, shapes: Sequence[Shape], params: SeparationParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            if not isinstance(shape.geometry, shapely.LineString):
                continue
            points = tuple((x, y) for x, y, *_ in shape.geometry.coords)
            result.append(
                PolylinePrimitive(
                    id=context.new_id(shape.properties.get("id")),
                    floor=context.floor,
                    layer=context.layer,
                    kind="separation",
                    points=points,
                    width=params.width,
                    style=Style(stroke=params.color),
                    draw_order=ZONE_ORDER,
                )
            )
        return result


def _wall_footprint(geometry: BaseGeometry, thickness: float, side: str) -> BaseGeometry:
    """A wall's footprint on its line: centred on it, or with a face on it."""
    if isinstance(geometry, shapely.Polygon):
        area = shapely.Polygon(geometry.exterior)
        if side == "inside":
            return area.difference(area.buffer(-thickness, join_style="mitre"))
        if side == "outside":
            return area.buffer(thickness, join_style="mitre").difference(area)
        geometry = geometry.exterior
    elif side in ("left", "right"):
        return geometry.buffer(
            thickness if side == "left" else -thickness,
            single_sided=True,
            cap_style="flat",
            join_style="mitre",
        )
    return geometry.buffer(thickness / 2, cap_style="flat", join_style="mitre")


class TrayParams(GeneratorParams):
    width: PositiveFloat = 0.3
    height: PositiveFloat = 0.1
    """How deep the tray is."""

    base_z: NonNegativeFloat = 3.0
    """Metres above the floor: trays often run about a metre under the ceiling."""

    color: Color = "#9a6b2f"


class TrayGenerator:
    """Cable trays (ADR-0021): centre lines, `width` wide and `height` deep, hung at `base_z`.

    Cables prefer to run in them. Each becomes a volume of kind `tray` that keeps
    its centre line in `properties.path`, which routing follows. A shape's own
    `width`, `height` and `base_z` win over the rule's; closed shapes are loops.
    """

    params_model: ClassVar = TrayParams

    def generate(
        self, shapes: Sequence[Shape], params: TrayParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        skipped = 0
        for shape in shapes:
            if shape.kind == "point":
                skipped += 1
                continue
            width = number(shape.properties.get("width"), params.width)
            height = number(shape.properties.get("height"), params.height)
            base_z = max(0.0, number(shape.properties.get("base_z"), params.base_z))
            geometry = shape.geometry
            centre = geometry.exterior if isinstance(geometry, shapely.Polygon) else geometry
            if not isinstance(centre, shapely.LineString | shapely.LinearRing):
                skipped += 1
                continue
            path: list[JsonValue] = [[round(x, 3), round(y, 3)] for x, y in centre.coords]
            footprint = centre.buffer(width / 2, cap_style="flat", join_style="mitre")
            tray_id = context.new_id(shape.properties.get("id"))
            for index, polygon in enumerate(polygons(footprint)):
                shell, holes = outline(polygon)
                result.append(
                    ExtrusionPrimitive(
                        id=tray_id if index == 0 else context.new_id(None),
                        floor=context.floor,
                        layer=context.layer,
                        kind="tray",
                        shape=shell,
                        holes=holes,
                        base_z=base_z,
                        height=height,
                        properties={"width": width, "path": path},
                        style=Style(fill=params.color, stroke=params.color, opacity=0.6),
                        draw_order=TRAY_ORDER,
                    )
                )
        if skipped:
            context.warn(WARNINGS.say("warning.tray.points", n=skipped))
        return result


class RackParams(GeneratorParams):
    levels: PositiveInt = 1
    level_height: PositiveFloat = 1.5
    depth: PositiveFloat = 1.1
    """Used to thicken racks drawn as centre lines (both sides, for a double-sided one)."""

    color: Color = "#8d99a6"

    # Any of these makes the racks structured (ADR-0040): straight runs of bays.
    type: RackType | None = None
    """`pallet` (beams; the default once structured) or `shelving` (shelves)."""

    bay_width: PositiveFloat | None = None
    """Defaults by type: 2.7 m for pallet racks, 1 m for shelving."""

    slots_per_bay: PositiveInt | None = Field(default=None, le=MAX_SLOTS)
    level_heights: tuple[PositiveFloat, ...] | None = Field(
        default=None, min_length=1, max_length=MAX_LEVELS
    )
    """One height per level, from the bottom, instead of `levels` times `level_height`."""

    double_sided: bool | None = None
    """Two sides back to back, each half the depth."""

    # Location codes of structured racks (ADR-0040).
    code_pattern: str | None = Field(default=None, max_length=200)
    """Text and parts: `{aisle}`, `{rack}`, `{column}` (or `{bay}`), `{level}`, `{slot}`,
    `{side}`; `:02` pads a part with zeros, `:A` turns it into letters, and `?` leaves it out
    when there is only one of it (`{slot?}`). None: no codes."""

    aisle: str | None = Field(default=None, max_length=MAX_CODE)
    aisle_b: str | None = Field(default=None, max_length=MAX_CODE)
    """The aisle the second side of a double-sided rack faces; the first side's otherwise."""

    numbering: Numbering = "forward"
    first_column: int = 1
    column_step: PositiveInt = 1
    first_level: int = 1
    first_slot: int = 1


_TRUE: Final = {"true", "yes", "1", "on"}
_FALSE: Final = {"false", "no", "0", "off"}


def _cut_flags(own: Mapping[str, object], kind_of: WallType | None) -> tuple[bool, bool, bool]:
    """Whether a wall is never cut down and whether it is always low when a view looks into
    a building (iteration 19): its own word, else its type's. When both hold, the one the
    wall itself says wins; said both by the wall, never cut down (the third value says so)."""
    keep_own, low_own = flag(own.get("keep_whole")), flag(own.get("always_low"))
    keep = keep_own if keep_own is not None else bool(kind_of and kind_of.keep_whole)
    low = low_own if low_own is not None else bool(kind_of and kind_of.always_low)
    if not (keep and low):
        return keep, low, False
    if low_own and keep_own is None:
        return False, True, False
    return True, False, bool(keep_own and low_own)


def flag(value: object) -> bool | None:
    """A yes or no: a boolean, or words such as `yes`, `off`; `None` for anything else."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower() if value is not None else ""
    return True if text in _TRUE else False if text in _FALSE else None


def _heights(value: object) -> tuple[float, ...] | None:
    """Level heights from a list, or a string like `1.5, 1.2 1.2` (an SVG attribute)."""
    items = re.split(r"[\s,;]+", value.strip()) if isinstance(value, str) else value
    if not isinstance(items, list | tuple):
        return None
    try:
        heights = tuple(float(item) for item in items if item != "")
    except (TypeError, ValueError):
        return None
    if not 1 <= len(heights) <= MAX_LEVELS or any(not h > 0 for h in heights):
        return None
    return heights


def _named(own: Mapping[str, object]) -> str | None:
    """A shape's id as its warnings name it; `None` without one (not one that is empty)."""
    return str(own["id"]) if "id" in own else None


def _of_rack(rack: str | None, what: str, **values: object) -> Said:
    """What the build says of a rack: of its id, or of «a rack» when it has none."""
    if rack is None:
        return WARNINGS.say(f"warning.rack.noId.{what}", **values)
    return WARNINGS.say(f"warning.rack.{what}", rack=rack, **values)


def _ignored(rack: str | None, setting: str, value: object) -> Said:
    return _of_rack(rack, "settingIgnored", setting=setting, value=value)


def _of_location(location: str | None, what: str, **values: object) -> Said:
    """What the build says of a location: of its id, or of «a location» without one."""
    if location is None:
        return WARNINGS.say(f"warning.location.noId.{what}", **values)
    return WARNINGS.say(f"warning.location.{what}", location=location, **values)


class RackGenerator:
    """Racks: footprints (or centre lines thickened to `depth`) extruded by level.

    A shape's own `levels`, `level_height`, `depth` and `base_z` (a rack on a
    mezzanine) win over the rule's, and so do its `type`, `bay_width`,
    `slots_per_bay`, `level_heights` and `double_sided`, which make it a structured
    rack (ADR-0040): one straight run per footprint (the rectangle around it) or per
    segment of a centre line, cut into bays, carried in `properties.structure`.
    """

    params_model: ClassVar = RackParams

    def generate(
        self, shapes: Sequence[Shape], params: RackParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            if shape.kind == "point":
                continue
            levels = max(1, int(number(shape.properties.get("levels"), params.levels)))
            level_height = number(shape.properties.get("level_height"), params.level_height)
            if level_height <= 0:
                level_height = params.level_height
            depth = number(shape.properties.get("depth"), params.depth)
            base_z = max(0.0, number(shape.properties.get("base_z"), 0.0))
            layout = self._layout(shape, params, context)
            if layout is not None:
                heights = layout.level_heights or (level_height,) * levels
                result.extend(
                    self._structured(shape, layout, heights, depth, base_z, params, context)
                )
                continue
            if self._numbering(shape, params, context)[0] is not None:
                context.warn(_of_rack(_named(shape.properties), "codesNeedBays"))
            footprint = (
                shape.geometry
                if shape.kind == "polygon"
                else shape.geometry.buffer(depth / 2, cap_style="flat", join_style="mitre")
            )
            for polygon in polygons(footprint):
                shell, holes = outline(polygon)
                result.append(
                    ExtrusionPrimitive(
                        id=context.new_id(shape.properties.get("id")),
                        floor=context.floor,
                        layer=context.layer,
                        kind="rack",
                        shape=shell,
                        holes=holes,
                        base_z=base_z,
                        height=levels * level_height,
                        properties={"levels": levels, "level_height": level_height},
                        style=Style(fill=params.color, stroke="#5d6773", stroke_width=0.05),
                        draw_order=RACK_ORDER,
                    )
                )
        return result

    @staticmethod
    def _layout(shape: Shape, params: RackParams, context: GeneratorContext) -> "_Layout | None":
        """The structure's settings, the shape's over the rule's; `None` for a plain rack."""
        own = shape.properties
        name = _named(own)
        layout = _Layout(
            params.type, params.bay_width, params.slots_per_bay, params.level_heights,
            params.double_sided,
        )  # fmt: skip

        def given(key: str) -> bool:
            return own.get(key) not in (None, "")

        if given("type"):
            if own["type"] in BAY_WIDTHS:
                layout.type = own["type"]
            else:
                context.warn(_of_rack(name, "typeUnknown", type=own["type"]))
        if given("bay_width"):
            width = number(own["bay_width"], 0.0)
            if width > 0:
                layout.bay_width = width
            else:
                context.warn(_ignored(name, "bay_width", own["bay_width"]))
        if given("slots_per_bay"):
            slots = number(own["slots_per_bay"], 0.0)
            if slots == int(slots) and 1 <= slots <= MAX_SLOTS:
                layout.slots_per_bay = int(slots)
            else:
                context.warn(_ignored(name, "slots_per_bay", own["slots_per_bay"]))
        if given("level_heights"):
            heights = _heights(own["level_heights"])
            if heights is None:
                context.warn(_ignored(name, "level_heights", own["level_heights"]))
            else:
                layout.level_heights = heights
        if given("double_sided"):
            double = flag(own["double_sided"])
            if double is None:
                context.warn(_ignored(name, "double_sided", own["double_sided"]))
            else:
                layout.double_sided = double
        return layout if layout.structured else None

    @staticmethod
    def _numbering(
        shape: Shape, params: RackParams, context: GeneratorContext
    ) -> tuple[CodeSettings | None, dict[str, JsonValue]]:
        """How the rack's slots are named, the shape's settings over the rule's; and those
        settings as given, kept on the primitive (to convert it to the sketch)."""
        own = shape.properties
        name = _named(own)
        text = {
            key: str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
            for key in ("code_pattern", "aisle", "aisle_b")
            if (value := own.get(key, getattr(params, key))) not in (None, "")
        }
        pattern = text.get("code_pattern")
        if pattern is None:
            return None, {}
        numbering = own.get("numbering", params.numbering)
        if numbering not in ("forward", "reverse", "serpentine"):
            context.warn(_of_rack(name, "numberingUnknown", numbering=numbering))
            numbering = params.numbering
        numbers: dict[str, int] = {}
        for key in ("first_column", "column_step", "first_level", "first_slot"):
            value = number(own.get(key), float(getattr(params, key)))
            if value != int(value) or (key == "column_step" and value < 1):
                context.warn(_ignored(name, key, own.get(key)))
                value = float(getattr(params, key))
            numbers[key] = int(value)
        positions, problems = parse_positions(own.get("codes", []))
        for problem in problems:
            context.warn(_of_rack(name, problem.what, **problem.values))
        settings = CodeSettings(
            pattern=pattern,
            aisle=text.get("aisle", ""),
            aisle_b=text.get("aisle_b"),
            numbering=numbering,
            positions=positions,
            **numbers,
        )
        kept: dict[str, JsonValue] = {**text}
        if numbering != "forward":
            kept["numbering"] = numbering
        kept.update({key: value for key, value in numbers.items() if value != 1})
        if positions:
            kept["codes"] = [
                f"{bay}/{level}/{slot}/{side}={code}"
                for (bay, level, slot, side), code in sorted(positions.items())
            ]
        return settings, kept

    @staticmethod
    def _structured(
        shape: Shape,
        layout: "_Layout",
        heights: tuple[float, ...],
        depth: float,
        base_z: float,
        params: RackParams,
        context: GeneratorContext,
    ) -> list[Primitive]:
        kind: RackType = layout.type or "pallet"
        bay_width = layout.bay_width or BAY_WIDTHS[kind]
        bottoms, height = level_bottoms(heights)
        own_id = shape.properties.get("id")
        rack = str(own_id) if own_id else None  # "a rack" in the warnings, without one
        runs: list[Run] = []
        if isinstance(shape.geometry, shapely.Polygon):
            for polygon in polygons(shape.geometry):
                run = run_of_polygon(polygon)
                if run is None:
                    continue
                if polygon.area < 0.98 * run.polygon().area:
                    context.warn(_of_rack(rack, "notRectangle"))
                runs.append(run)
        else:
            points = [(x, y) for x, y, *_ in shape.geometry.coords]
            for start, end in itertools.pairwise(points):
                run = run_of_segment(start, end, depth)
                if run is not None:
                    runs.append(run)
        numbering, kept = RackGenerator._numbering(shape, params, context)
        counts = [bays_of(run.length, bay_width) for run in runs]
        if numbering is not None:
            beyond = [key for key in numbering.positions if key[0] > sum(counts)]
            if beyond:
                context.warn(
                    _of_rack(rack, "codesBeyond", n=len(beyond), bay=beyond[0][0], bays=sum(counts))
                )
        result: list[Primitive] = []
        for index, run in enumerate(runs):
            bays = counts[index]
            if run.length / bay_width >= MAX_BAYS + 0.5:
                context.warn(_of_rack(rack, "tooManyBays", max=MAX_BAYS))
            structure = RackStructure(
                type=kind,
                origin=run.origin,
                theta=run.theta,
                length=run.length,
                depth=run.depth,
                bays=bays,
                slots=layout.slots_per_bay or 1,
                sides=2 if layout.double_sided else 1,
                levels=bottoms,
            )
            # The first run keeps the shape's id; a centre line's next segments follow it.
            preferred = (
                own_id
                if index == 0
                else f"{own_id}-{index + 1}"
                if isinstance(own_id, str)
                else None
            )
            rack_id = context.new_id(preferred)
            if numbering is not None:
                try:
                    codes, problems = location_codes(
                        structure, numbering, rack_id, sum(counts[:index]), sum(counts)
                    )
                except PatternError as error:
                    context.warn(_of_rack(rack_id, error.what, **error.values))
                else:
                    structure = structure.model_copy(update={"codes": codes})
                    for problem in problems:
                        context.warn(_of_rack(rack_id, problem.what, **problem.values))
            properties: dict[str, JsonValue] = {"levels": len(heights)}
            if len(set(heights)) == 1:
                properties["level_height"] = heights[0]
            properties.update(kept)
            properties["structure"] = structure.model_dump(mode="json")
            shell, _ = outline(run.polygon())
            result.append(
                ExtrusionPrimitive(
                    id=rack_id,
                    floor=context.floor,
                    layer=context.layer,
                    kind="rack",
                    shape=shell,
                    base_z=base_z,
                    height=height,
                    properties=properties,
                    style=Style(fill=params.color, stroke="#5d6773", stroke_width=0.05),
                    draw_order=RACK_ORDER,
                )
            )
        return result


@dataclass(slots=True)
class _Layout:
    """A structured rack's settings (ADR-0040), before their defaults."""

    type: RackType | None
    bay_width: float | None
    slots_per_bay: int | None
    level_heights: tuple[float, ...] | None
    double_sided: bool | None

    @property
    def structured(self) -> bool:
        return any(
            value is not None
            for value in (
                self.type,
                self.bay_width,
                self.slots_per_bay,
                self.level_heights,
                self.double_sided,
            )
        )


class LocationParams(GeneratorParams):
    size: PositiveFloat = 1.0
    """Side of the square a point stands for (metres)."""

    height: NonNegativeFloat = 0.0
    """0: a location on the floor, drawn flat."""

    color: Color = "#b8860b"


class LocationGenerator:
    """Storage locations drawn by hand (ADR-0040): on the floor, a loading bay, a shelf
    the racks do not draw. Each shape names its `code`; a point is a square `size` wide,
    turned by its `rotation` (degrees). A shape's own `size`, `height` and `base_z` win
    over the rule's."""

    params_model: ClassVar = LocationParams

    def generate(
        self, shapes: Sequence[Shape], params: LocationParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            own = shape.properties
            code = str(own.get("code") or "").strip()
            name = _named(own)
            if not code or len(code) > MAX_CODE or not code.isprintable():
                context.warn(_of_location(name, "noCode", max=MAX_CODE))
                continue
            if shape.kind == "line":
                context.warn(_of_location(name, "line"))
                continue
            height = max(0.0, number(own.get("height"), params.height))
            base_z = max(0.0, number(own.get("base_z"), 0.0))
            if isinstance(shape.geometry, shapely.Point):
                size = number(own.get("size"), params.size)
                size = size if size > 0 else params.size
                half = size / 2
                square = affinity.rotate(
                    shapely.box(
                        shape.geometry.x - half,
                        shape.geometry.y - half,
                        shape.geometry.x + half,
                        shape.geometry.y + half,
                    ),
                    number(own.get("rotation"), 0.0),
                    origin=shape.geometry,
                )
                areas = [square]
            else:
                areas = polygons(shape.geometry)
            for index, polygon in enumerate(areas):
                if index:
                    context.warn(_of_location(name, "oneArea"))
                    break
                shell, holes = outline(polygon)
                result.append(
                    PolygonPrimitive(
                        id=context.new_id(own.get("id")),
                        floor=context.floor,
                        layer=context.layer,
                        kind="location",
                        shape=shell,
                        holes=holes,
                        properties={
                            "code": code,
                            **({"height": height} if height else {}),
                            **({"base_z": base_z} if base_z else {}),
                        },
                        style=Style(
                            fill=params.color, stroke=params.color, stroke_width=0.03, opacity=0.2
                        ),
                        draw_order=LOCATION_ORDER,
                    )
                )
        return result


class ZoneParams(GeneratorParams):
    type: Kind = "zone"
    """Zone type, usually captured by the rule, e.g. `zone[:_-](?P<type>\\w+)`; lower-cased."""

    @field_validator("type", mode="before")
    @classmethod
    def _lower_case(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    opacity: float = Field(default=0.3, ge=0.0, le=1.0)
    color: Color | None = None
    """Defaults to a colour by type (danger is red)."""

    exit_margin: NonNegativeFloat = 0.0
    """Metres outside the zone an entity inside must go before it has left:
    a position jittering on the edge does not enter and leave it again and again."""

    min_dwell: NonNegativeFloat = 0.0
    """Seconds an entity must stay before it has entered: shorter visits are no visits."""

    level: Kind | None = None
    """Makes the zones places (ADR-0025): `department`, `work_centre`... after ISA-95."""

    amenity: Kind | None = None
    """What an `amenity` zone is for (ADR-0028): `toilet`, `coffee`, `break_area`, `exit`,
    `muster_point`... where people walk to."""

    people: Literal["shown", "hidden"] = "shown"
    """`hidden`: a privacy zone, where people are neither shown nor recorded (a toilet)."""


def _ceiling(shape: Shape, zone_type: str, context: GeneratorContext) -> float | None:
    """A room's false ceiling, metres above its floor (iteration 19); a build warning when
    it is no height."""
    own = shape.properties.get("ceiling")
    if zone_type != "room" or own is None or own == "":
        return None
    value = number(own, 0.0)
    if value > 0 and math.isfinite(value):
        return round(value, 3)
    room = shape.properties.get("id") or ""
    context.warn(WARNINGS.say("warning.zone.ceilingInvalid", room=room, ceiling=own))
    return None


class ZoneGenerator:
    """Zones: translucent areas; also registered for zone.entered / zone.exited events.

    A shape's own `type`, `level`, `exit_margin` and `min_dwell` (a sketch zone's,
    an SVG `data-type`, `data-exit-margin`...) win over the rule's; its `parent`
    names the zone it belongs to (resolved with the floor's other zones, see
    `floormesh.mapping.places`). A building's rooms are zones of type `room`, drawn as
    an outline, with their `use`, `number` and `building` (ADR-0062).
    """

    params_model: ClassVar = ZoneParams

    @staticmethod
    def _type(shape: Shape, params: ZoneParams, context: GeneratorContext) -> str:
        own = shape.properties.get("type")
        if own is None:
            return params.type
        try:
            return ZoneParams(type=own).type
        except ValidationError:
            context.warn(WARNINGS.say("warning.zone.typeInvalid", given=own, type=params.type))
            return params.type

    @staticmethod
    def _level(shape: Shape, params: ZoneParams, context: GeneratorContext) -> str | None:
        own = shape.properties.get("level")
        if own is None or own == "":
            return params.level
        try:
            return ZoneParams(level=str(own).lower()).level
        except ValidationError:
            if params.level is None:
                context.warn(WARNINGS.say("warning.zone.levelInvalidNone", given=own))
            else:
                context.warn(
                    WARNINGS.say("warning.zone.levelInvalid", given=own, level=params.level)
                )
            return params.level

    def generate(
        self, shapes: Sequence[Shape], params: ZoneParams, context: GeneratorContext
    ) -> list[Primitive]:
        areas, lines = _polygons_and_lines(shapes)
        if lines:
            context.warn(WARNINGS.say("warning.zone.openLines", n=len(lines)))
        result: list[Primitive] = []
        for shape in areas:
            name = shape.properties.get("name")
            zone_type = self._type(shape, params, context)
            level = self._level(shape, params, context)
            amenity = shape.properties.get("amenity") or params.amenity
            hidden = str(shape.properties.get("people") or params.people).lower() == "hidden"
            parent = shape.properties.get("parent")
            color = params.color or ZONE_COLORS.get(zone_type, DEFAULT_ZONE_COLOR)
            # A building's room (ADR-0062): what it is for, its number, its building.
            room = {
                key: str(value).lower() if key == "use" else str(value)
                for key in ("use", "number", "building")
                if (value := shape.properties.get(key)) not in (None, "")
            }
            label = room_label(shape.properties) if zone_type == "room" else None
            ceiling = _ceiling(shape, zone_type, context)
            steadiness = {
                key: value
                for key in ("exit_margin", "min_dwell")
                if (value := max(0.0, number(shape.properties.get(key), getattr(params, key))))
            }
            for polygon in polygons(shape.geometry):
                shell, holes = outline(polygon)
                result.append(
                    PolygonPrimitive(
                        id=context.new_id(shape.properties.get("id")),
                        floor=context.floor,
                        layer=context.layer,
                        kind="zone",
                        shape=shell,
                        holes=holes,
                        properties={
                            "type": zone_type,
                            **({"name": name} if name else {}),
                            **({"level": level} if level else {}),
                            **({"amenity": str(amenity).lower()} if amenity else {}),
                            **({"people": "hidden"} if hidden else {}),
                            **({"parent": str(parent)} if parent else {}),
                            **steadiness,
                            **room,
                            **({"ceiling": ceiling} if ceiling else {}),
                            # Its label, number and name, where it has the most room.
                            **(
                                {"label": label, "label_at": area_label_at(polygon)}
                                if label
                                else {}
                            ),
                        },
                        style=(
                            Style(stroke=color, stroke_width=0.05)
                            if zone_type == "room"
                            else Style(
                                fill=color, stroke=color, stroke_width=0.05, opacity=params.opacity
                            )
                        ),
                        draw_order=ZONE_ORDER,
                    )
                )
        return result


class FixtureParams(GeneratorParams):
    widget: WidgetId | None = None
    """Widget of the points that do not name one."""


WIDGET_ID: Final = re.compile(WIDGET_ID_PATTERN)
FIXTURE_SHAPE_KEYS: Final = frozenset({"generator", "id", "rotation", "scale", "z"})
"""Shape properties that place a fixture, rather than describe it."""


class FixtureGenerator:
    """Fixtures: objects of the widget library placed on the map, from points with a `widget`.

    Each becomes a `model` primitive referencing `widget:<id>`, placed at the
    point (and its `z`), turned by `rotation` degrees and scaled by `scale`.
    They are part of the map: versioned with it, without live state.
    """

    params_model: ClassVar = FixtureParams

    def generate(
        self, shapes: Sequence[Shape], params: FixtureParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        not_points = without_widget = 0
        unknown: set[str] = set()
        for shape in shapes:
            if shape.kind != "point":
                not_points += 1
                continue
            widget = shape.properties.get("widget", params.widget)
            if not isinstance(widget, str) or not WIDGET_ID.match(widget):
                without_widget += 1
                continue
            if context.widgets is not None and widget not in context.widgets:
                unknown.add(widget)
            scale = number(shape.properties.get("scale"), 1.0)
            if not 0 < scale <= 100:
                context.warn(WARNINGS.say("warning.fixture.scaleOutOfRange", scale=scale))
                scale = 1.0
            x, y = shape.geometry.coords[0][:2]
            properties = {
                key: value
                for key, value in shape.properties.items()
                if key not in FIXTURE_SHAPE_KEYS and isinstance(value, str | int | float | bool)
            }
            result.append(
                ModelPrimitive(
                    id=context.new_id(shape.properties.get("id")),
                    floor=context.floor,
                    layer=context.layer,
                    kind="fixture",
                    ref=f"widget:{widget}",
                    transform=Transform(
                        translation=(x, y, number(shape.properties.get("z"), 0.0)),
                        theta=math.radians(number(shape.properties.get("rotation"), 0.0)),
                        scale=(scale, scale, scale),
                    ),
                    properties={**properties, "widget": widget},
                    draw_order=FIXTURE_ORDER,
                )
            )
        if not_points:
            context.warn(WARNINGS.say("warning.fixture.notPoints", n=not_points))
        if without_widget:
            context.warn(WARNINGS.say("warning.fixture.noWidget", n=without_widget))
        if unknown:
            widgets = ", ".join(sorted(unknown))
            context.warn(WARNINGS.say("warning.fixture.widgetsUnknown", widgets=widgets))
        return result


class PassthroughParams(GeneratorParams):
    color: Color = "#5d6773"
    width: NonNegativeFloat = 0.0


class PassthroughGenerator:
    """Anything else, drawn as it is: outlines and lines, without extra meaning."""

    params_model: ClassVar = PassthroughParams

    def generate(
        self, shapes: Sequence[Shape], params: PassthroughParams, context: GeneratorContext
    ) -> list[Primitive]:
        style = Style(stroke=params.color, stroke_width=params.width or None)
        result: list[Primitive] = []
        # Read all at once: a drawing's layer can hold a hundred thousand shapes.
        lines = iter(rings([s.geometry for s in shapes if s.kind == "line"]))
        areas = iter(outlines([s.geometry for s in shapes if s.kind == "polygon"]))
        for shape in shapes:
            if shape.kind == "line":
                points = next(lines)
                if len(points) >= 2:
                    result.append(
                        PolylinePrimitive(
                            id=context.new_id(shape.properties.get("id")),
                            floor=context.floor,
                            layer=context.layer,
                            kind="line",
                            points=points,
                            width=params.width,
                            style=style,
                            draw_order=LINE_ORDER,
                        )
                    )
            elif shape.kind == "polygon":
                for shell, holes in next(areas):
                    result.append(
                        PolygonPrimitive(
                            id=context.new_id(shape.properties.get("id")),
                            floor=context.floor,
                            layer=context.layer,
                            kind="shape",
                            shape=shell,
                            holes=holes,
                            style=style,
                            draw_order=LINE_ORDER,
                        )
                    )
        return result


class IgnoreParams(GeneratorParams):
    pass


class IgnoreGenerator:
    """Drop the layer (construction lines, anchors, annotations)."""

    params_model: ClassVar = IgnoreParams

    def generate(
        self, shapes: Sequence[Shape], params: IgnoreParams, context: GeneratorContext
    ) -> list[Primitive]:
        return []


__all__ = [
    "FixtureGenerator",
    "FloorGenerator",
    "IgnoreGenerator",
    "PassthroughGenerator",
    "RackGenerator",
    "WallGenerator",
    "ZoneGenerator",
]

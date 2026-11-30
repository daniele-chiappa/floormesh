"""Stairs, ramps and elevators (ADR-0064): what joins a floor to the floors above it.

One is drawn once, in the sketch of the floor it starts from, and names the floor it
reaches (`to`, the next floor up when it does not say); an elevator also the floors it
serves (`serves`, every floor it reaches unless it says). Stairs and ramps are drawn by
their walking line, `width` wide, on its axis or to its `left` or `right` (`side`, as a
wall's); an elevator by its shaft's outline.

Before any floor is generated, the build gathers them from every floor's sketch
(`gather`). The floor each one starts from draws it (the `stairs`, `ramp` and `elevator`
generators); every floor it reaches has its floors cut where it goes through, with a
`void` there, and every floor it rises from a ceiling cut the same way, in the
`ceiling_parts` of its building's floor and of its rooms with a false ceiling (`on_floor`).
An elevator has its walls, inside its outline, on every floor it joins, and its landing
door on every floor it serves.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

import shapely
from shapely.geometry.base import BaseGeometry

from floormesh.core.phrases import Said, Warned
from floormesh.editing.geometry import Pt, signed_area
from floormesh.mapping.generators import number, outline, polygons, ring
from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.manifest import FloorSpec, SiteManifest
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    Primitive,
    Style,
)
from floormesh.mapping.profiles import ELEVATOR_USES, ElevatorUse, capacity
from floormesh.mapping.shapes import Shape
from floormesh.mapping.stairs import (
    MAX_RISERS,
    RISER_MAX,
    SLOPE_MAX,
    Ramp,
    Stairs,
    axis_of,
    layout,
    ramp,
    steps_on_and_off,
)
from floormesh.mapping.walls import WallLine, resolve

type VerticalKind = Literal["stairs", "ramp", "elevator"]

VERTICALS: Final[dict[str, VerticalKind]] = {
    "stairs": "stairs",
    "ramp": "ramp",
    "elevator": "elevator",
}
"""The generators that draw them, and the kind of what they draw."""

WIDTHS: Final[dict[VerticalKind, float]] = {"stairs": 1.2, "ramp": 1.5}
"""A flight's or a ramp's width when it does not say, in metres."""

SIDES: Final = ("axis", "left", "right")

VOID_ORDER: Final = 5
"""Above floors (0), below zones (10): a void's outline in 2D."""

VOID_STYLE: Final = Style(stroke="#5d6773", stroke_width=0.03)

SHAFT_WALL: Final = 0.2
"""An elevator's walls' thickness when it does not say (`wall`), inside its outline."""

SHAFT_STYLE: Final = Style(fill="#a9a59d")
WALL_ORDER: Final = 30
OPENING_ORDER: Final = 32

DOOR_WIDTH: Final = 0.9
DOOR_HEIGHT: Final = 2.1
"""Landing doors: two leaves sliding apart (`door_width`, `door_height`)."""

CAR_GAP: Final = 0.05
"""Between an elevator's car and its shaft's walls, on each side, metres."""

WAIT: Final = 0.3
"""Metres past a landing door's wall where one waits for the car."""

STOREY: Final = 3.0
"""How high a shaft's walls stand on a floor whose storey height is not known."""


@dataclass(frozen=True, slots=True)
class Vertical:
    """A stairs, a ramp or an elevator, as the floors it joins see it."""

    id: str
    kind: VerticalKind
    layer: str
    bottom: str
    """The floor it starts from, where it is drawn."""

    floors: tuple[str, ...]
    """The floors it joins, from `bottom` up to the one it reaches, by elevation."""

    serves: tuple[str, ...]
    """The floors one gets on or off at: an elevator's may pass some by; stairs' and
    ramps' are their two ends."""

    footprint: shapely.Polygon
    rise: float
    """How high it climbs: from its floor's elevation to that of the floor it reaches."""

    problem: Said | None = None
    """Why it reaches no floor (`to` none above, or not a floor above): it stays on its own
    (`floors` is `bottom` alone), and the checks say so (`vertical-floor-missing`)."""

    ends: tuple[Pt, Pt] | None = None
    """A stairs' or a ramp's: where one steps on it, and where one steps off."""

    outline: tuple[Pt, ...] = ()
    """An elevator's: its shaft's outline as drawn, open, for its sides' numbers."""

    points: tuple[Pt, ...] = ()
    """A stairs' or a ramp's: its line as drawn."""

    said: Mapping[str, object] = field(default_factory=dict)
    """The shape's own properties: an elevator's walls and landing doors."""

    @property
    def top(self) -> str:
        return self.floors[-1]

    def pierces(self, floor: str) -> bool:
        """Whether it goes through this floor's slab: a floor above `bottom` it reaches."""
        return floor in self.floors[1:]

    def rises_from(self, floor: str) -> bool:
        """Whether it goes on above this floor: through the ceiling under the next."""
        return floor in self.floors[:-1]


def footprint(shape: Shape, kind: VerticalKind) -> tuple[shapely.Polygon | None, Warned | None]:
    """The area a shape takes up, or why it takes none (a warning with its phrase): a flight
    or a ramp along its line, `width` wide on its `side`; an elevator's shaft as it is
    drawn."""
    if kind == "elevator":
        if shape.kind != "polygon":
            return None, WARNINGS.say("warning.elevator.openLine").warned()
        found = polygons(shape.geometry)
        if not found:
            return None, WARNINGS.say("warning.elevator.emptyShaft").warned()
        return max(found, key=lambda p: p.area), None
    if shape.kind != "line":
        return None, WARNINGS.say(f"warning.{kind}.closedShape").warned()
    width = number(shape.properties.get("width"), WIDTHS[kind])
    if width <= 0:
        width = WIDTHS[kind]
    side = shape.properties.get("side", "axis")
    if side not in SIDES:
        side = "axis"
    line = shapely.LineString([point[:2] for point in shape.geometry.coords])
    if line.length < 0.05:
        return None, WARNINGS.say(f"warning.{kind}.short").warned()
    if side == "axis":
        area = line.buffer(width / 2, cap_style="flat", join_style="mitre")
    else:
        # Shapely puts a positive single-sided buffer on the line's left.
        distance = width if side == "left" else -width
        area = line.buffer(distance, cap_style="flat", join_style="mitre", single_sided=True)
    found = polygons(area)
    if not found:
        return None, WARNINGS.say(f"warning.{kind}.noGround").warned()
    return shapely.union_all(found) if len(found) > 1 else found[0], None  # type: ignore[return-value]


def by_elevation(manifest: SiteManifest) -> list[FloorSpec]:
    """The floors from the lowest up; floors at the same elevation in the manifest's order."""
    return sorted(manifest.floors, key=lambda floor: floor.elevation)


def gather(
    manifest: SiteManifest, sketches: Mapping[str, Sequence[Shape]]
) -> tuple[dict[int, Vertical], dict[str, list[str]]]:
    """The verticals the floors' sketches draw, by shape (`id(shape)`), and the warnings
    about them, by the floor they are drawn on."""
    ordered = by_elevation(manifest)
    known = {floor.id: floor for floor in ordered}
    found: dict[int, Vertical] = {}
    warnings: dict[str, list[str]] = {}
    for floor_id, shapes in sketches.items():
        bottom = known.get(floor_id)
        if bottom is None:
            continue
        for shape in shapes:
            kind = VERTICALS.get(str(shape.properties.get("generator")))
            if kind is None:
                continue
            said = warnings.setdefault(floor_id, [])
            ident = shape.properties.get("id", "?")
            area, _ = footprint(shape, kind)
            if area is None:
                continue  # its generator says why
            above = [floor for floor in ordered if floor.elevation > bottom.elevation]
            to = shape.properties.get("to")
            top: FloorSpec | None = None
            problem = None
            if to in (None, ""):
                if above:
                    top = above[0]
                else:
                    problem = WARNINGS.say(
                        "build.vertical.noFloorAbove", kind=kind, vertical=ident, floor=floor_id
                    )
            else:
                top = known.get(str(to))
                if top is None or top not in above:
                    problem = WARNINGS.say(
                        "build.vertical.notAbove", kind=kind, vertical=ident, to=to, floor=floor_id
                    )
                    top = None
            if top is None:
                floors: tuple[str, ...] = (floor_id,)
                serves: tuple[str, ...] = (floor_id,)
            else:
                # The floors in between, and the one it reaches (not others at its elevation).
                floors = (
                    floor_id,
                    *(f.id for f in above if f.elevation < top.elevation or f.id == top.id),
                )
                own = str(shape.properties.get("id", "?"))
                serves = _serves(shape.properties.get("serves"), floors, kind, own, said)
            if kind != "elevator":
                serves = (floors[0], floors[-1])
            found[id(shape)] = Vertical(
                id=str(shape.properties.get("id") or ""),
                kind=kind,
                layer=shape.layer,
                bottom=floor_id,
                floors=floors,
                serves=serves,
                footprint=area,
                rise=top.elevation - bottom.elevation if top else 0.0,
                problem=problem,
                ends=_ends(shape, kind),
                outline=_drawn(shape) if kind == "elevator" else (),
                points=_line(shape) if kind != "elevator" else (),
                said=dict(shape.properties),
            )
    return found, warnings


def _ends(shape: Shape, kind: VerticalKind) -> tuple[Pt, Pt] | None:
    if kind == "elevator":
        return None
    width = number(shape.properties.get("width"), WIDTHS[kind])
    side = shape.properties.get("side", "axis")
    points = [(float(x), float(y)) for x, y, *_ in shape.geometry.coords]
    found = steps_on_and_off(
        points, width if width > 0 else WIDTHS[kind], side if side in SIDES else "axis"
    )
    if found is None:
        return None
    on, off = found
    return (round(on[0], 3) + 0.0, round(on[1], 3) + 0.0), (
        round(off[0], 3) + 0.0,
        round(off[1], 3) + 0.0,
    )


def _line(shape: Shape) -> tuple[Pt, ...]:
    return tuple((float(x), float(y)) for x, y, *_ in shape.geometry.coords)


def flight_said(vertical: Vertical) -> tuple[dict[str, object], list[Said]]:
    """What a stairs' or a ramp's primitive says of its steps or its slope
    (`floormesh.mapping.stairs`), coordinates to the millimetre, and the warnings about it:
    its width, side and axis; a stairs' risers, riser, going, flights, landings and ends,
    `riser_max` and `max_risers` when it says its own; a ramp's slope, runs, landings and
    ends, `max_slope` when it says its own."""
    said, warnings = vertical.said, list[Said]()
    width = number(said.get("width"), WIDTHS[vertical.kind])
    width = width if width > 0 else WIDTHS[vertical.kind]
    side = said.get("side", "axis")
    side = side if side in SIDES else "axis"
    drawn: dict[str, object] = {"width": width, "side": side}
    axis = axis_of(vertical.points, width, side)  # type: ignore[arg-type]
    if axis is None or vertical.problem is not None:
        return drawn, warnings
    drawn["axis"] = [_mm(p) for p in axis]
    if vertical.kind == "stairs":
        riser_max = number(said.get("riser_max"), RISER_MAX)
        if not 0.05 <= riser_max <= 0.30:
            warnings.append(
                WARNINGS.say(
                    "warning.stairs.riserMaxIgnored",
                    stairs=vertical.id,
                    value=said.get("riser_max"),
                )
            )
            riser_max = RISER_MAX
        stairs = layout(vertical.points, width, side, vertical.rise, riser_max)  # type: ignore[arg-type]
        if stairs is None:
            warnings.append(WARNINGS.say("warning.stairs.noRoom", stairs=vertical.id))
            return drawn, warnings
        drawn |= {"rise": round(vertical.rise, 6), **_stairs_json(stairs)}
        if riser_max != RISER_MAX:
            drawn["riser_max"] = riser_max
        max_risers = int(number(said.get("max_risers"), MAX_RISERS))
        if max_risers != MAX_RISERS and max_risers > 0:
            drawn["max_risers"] = max_risers
        return drawn, warnings
    max_slope = number(said.get("max_slope"), SLOPE_MAX)
    if not 0 < max_slope <= 1:
        warnings.append(
            WARNINGS.say(
                "warning.ramp.maxSlopeIgnored", ramp=vertical.id, value=said.get("max_slope")
            )
        )
        max_slope = SLOPE_MAX
    found = ramp(vertical.points, width, side, vertical.rise, max_slope)  # type: ignore[arg-type]
    if found is None:
        warnings.append(WARNINGS.say("warning.ramp.noRoom", ramp=vertical.id))
        return drawn, warnings
    drawn |= {"rise": round(vertical.rise, 6), **_ramp_json(found)}
    if max_slope != SLOPE_MAX:
        drawn["max_slope"] = max_slope
    return drawn, warnings


def _landings_json(landings: Iterable[object]) -> list[dict[str, object]]:
    return [
        {"shape": [_mm(p) for p in landing.shape], "z": round(landing.z, 6)}  # type: ignore[attr-defined]
        for landing in landings
    ]


def _stairs_json(stairs: Stairs) -> dict[str, object]:
    said = stairs.as_json()
    said["riser"] = round(stairs.riser, 6)
    said["going"] = round(stairs.going, 6)
    said["flights"] = [
        {"start": _mm(f.start), "end": _mm(f.end), "risers": f.risers, "base": round(f.base, 6)}
        for f in stairs.flights
    ]
    said["landings"] = _landings_json(stairs.landings)
    said["ends"] = [_mm(p) for p in stairs.ends]
    if stairs.length is None:
        del said["length"]
    else:
        said["length"] = round(stairs.length, 3)
    return said


def _ramp_json(found: Ramp) -> dict[str, object]:
    said = found.as_json()
    said["slope"] = round(found.slope, 6)
    said["runs"] = [
        {"start": _mm(r.start), "end": _mm(r.end), "base": round(r.base, 6), "top": round(r.top, 6)}
        for r in found.runs
    ]
    said["landings"] = _landings_json(found.landings)
    said["ends"] = [_mm(p) for p in found.ends]
    if found.length is None:
        del said["length"]
    else:
        said["length"] = round(found.length, 3)
    return said


SYMBOL: Final = ("width", "axis", "flights", "landings", "risers", "riser", "going", "rise")
"""What the void at the top of stairs says of them, for clients to draw their upper part."""


def car_frame(outline: Sequence[Pt], theta: float, inset: float) -> tuple[Pt, tuple[float, float]]:
    """The middle of a shaft's outline seen facing `theta` (out of a landing door), and a
    car's depth (along) and width (across) inside it, `inset` in from each side."""
    fx, fy = math.cos(theta), math.sin(theta)
    along = [x * fx + y * fy for x, y in outline]
    across = [-x * fy + y * fx for x, y in outline]
    a, b = (min(along) + max(along)) / 2, (min(across) + max(across)) / 2
    depth = max(max(along) - min(along) - 2 * inset, 0.5)
    width = max(max(across) - min(across) - 2 * inset, 0.5)
    centre = (round(a * fx - b * fy, 4), round(a * fy + b * fx, 4))
    return centre, (round(depth, 4), round(width, 4))


def elevator_said(
    said: Mapping[str, object], area: shapely.Polygon, elevator: str
) -> tuple[ElevatorUse, int, list[Said]]:
    """Who an elevator is `for` (`both` unless it says), how many people its car carries
    (`capacity`, from its floor unless it says), and what it says of them that is ignored
    (ADR-0066), of the elevator named."""
    problems: list[Said] = []
    use = said.get("for", "both")
    if use not in ELEVATOR_USES:
        problems.append(WARNINGS.say("warning.elevator.forIgnored", elevator=elevator, use=use))
        use = "both"
    count = said.get("capacity")
    if isinstance(count, int) and not isinstance(count, bool) and count > 0:
        return use, count, problems  # type: ignore[return-value]
    if count is not None:
        problems.append(
            WARNINGS.say("warning.elevator.capacityIgnored", elevator=elevator, capacity=count)
        )
    return use, capacity(car_inside(area, said).area), problems  # type: ignore[return-value]


def car_inside(area: shapely.Polygon, said: Mapping[str, object]) -> BaseGeometry:
    """An elevator's car seen from above: its shaft's outline inside its walls (`wall`
    thick unless `walls` is false), `CAR_GAP` in from them."""
    thickness = number(said.get("wall"), SHAFT_WALL)
    if thickness <= 0:
        thickness = SHAFT_WALL
    inset = (thickness if said.get("walls") is not False else 0.0) + CAR_GAP
    return area.buffer(-inset, join_style="mitre")


def _drawn(shape: Shape) -> tuple[Pt, ...]:
    """A shaft's outline as drawn, open: its sides numbered from its first point."""
    exterior = getattr(shape.geometry, "exterior", None)
    return tuple(ring(exterior.coords)) if exterior is not None else ()


def _serves(
    value: object, floors: tuple[str, ...], kind: VerticalKind, own: str, said: list[str]
) -> tuple[str, ...]:
    """An elevator's floors served, in `floors`' order: every one unless it says; what is
    wrong with what it says warned of, of the `kind` with the id `own`."""
    if value in (None, "", []):
        return floors
    listed = (
        [part.strip() for part in value.split(",")]
        if isinstance(value, str)
        else [str(item) for item in value]
        if isinstance(value, list)
        else []
    )
    if wrong := [floor for floor in listed if floor and floor not in floors]:
        joins = ", ".join(floors)
        said.append(
            WARNINGS.say(
                f"build.{kind}.cannotServe", **{kind: own}, wrong=", ".join(wrong), floors=joins
            ).warned()
        )
    served = tuple(floor for floor in floors if floor in listed)
    if len(served) < 2:
        said.append(WARNINGS.say(f"build.{kind}.servesTooFew", **{kind: own}).warned())
        return floors
    return served


def on_floor(
    primitives: Sequence[Primitive],
    floor: str,
    verticals: Iterable[Vertical],
    storey: float | None,
    warnings: list[str],
) -> list[Primitive]:
    """The floor's primitives with what verticals make of it (ADR-0064): its floors cut
    where they go through, a `void` for each, the ceilings of its building floors and rooms
    cut where they go on above, and on every floor an elevator joins, its shaft's walls and
    its landing door."""
    verticals = list(verticals)
    used = {p.id for p in primitives}
    shafts = [
        part
        for v in verticals
        if v.kind == "elevator" and floor in v.floors
        for part in _shaft(v, floor, storey, used, warnings)
    ]
    return [*_cut(primitives, floor, verticals, used, warnings), *shafts]


def _cut(
    primitives: Sequence[Primitive],
    floor: str,
    verticals: Sequence[Vertical],
    used: set[str],
    warnings: list[str],
) -> list[Primitive]:
    through = [v for v in verticals if v.pierces(floor)]
    rising = [v for v in verticals if v.rises_from(floor) or v.pierces(floor)]
    if not rising:
        return list(primitives)
    holes = shapely.union_all([v.footprint for v in through]) if through else None
    above = [v.footprint for v in rising if v.rises_from(floor)]
    ceiling_cut = shapely.union_all(above) if above else None
    result: list[Primitive] = []
    for primitive in primitives:
        if not isinstance(primitive, PolygonPrimitive):
            result.append(primitive)
            continue
        if primitive.kind == "floor":
            result.extend(_cut_floor(primitive, holes, ceiling_cut, used, warnings))
        elif _false_ceiling(primitive) and ceiling_cut is not None:
            result.append(_with_ceiling(primitive, _area(primitive), ceiling_cut))
        else:
            result.append(primitive)
    for vertical in through:
        result.append(_void(vertical, floor, used))
    return result


def _area(primitive: PolygonPrimitive) -> BaseGeometry:
    return shapely.make_valid(shapely.Polygon(primitive.shape, primitive.holes))


def _false_ceiling(primitive: PolygonPrimitive) -> bool:
    return (
        primitive.kind == "zone"
        and primitive.properties.get("type") == "room"
        and number(primitive.properties.get("ceiling"), 0.0) > 0
    )


def _parts(geometry: BaseGeometry) -> list[dict[str, object]]:
    return [
        {"shape": [list(p) for p in shell], "holes": [[list(p) for p in hole] for hole in inner]}
        for shell, inner in (outline(polygon) for polygon in polygons(geometry))
    ]


def _with_ceiling(
    primitive: PolygonPrimitive, area: BaseGeometry, cut: BaseGeometry | None
) -> PolygonPrimitive:
    """With `ceiling_parts`: its ceiling's outlines, `area` less `cut`."""
    ceiling = area.difference(cut) if cut is not None and area.intersects(cut) else area
    properties = {**primitive.properties, "ceiling_parts": _parts(ceiling)}
    return primitive.model_copy(update={"properties": properties})


def _cut_floor(
    primitive: PolygonPrimitive,
    holes: BaseGeometry | None,
    ceiling_cut: BaseGeometry | None,
    used: set[str],
    warnings: list[str],
) -> list[PolygonPrimitive]:
    area = _area(primitive)
    pierced = holes is not None and area.intersects(holes)
    ceiling_changes = ceiling_cut is not None and area.intersects(ceiling_cut)
    if not pierced and not ceiling_changes:
        return [primitive]
    building = primitive.properties.get("building") == primitive.id
    floor = primitive
    if building and (pierced or ceiling_changes):
        # Its ceiling: the floor as drawn, less what goes on above (not what came up).
        floor = _with_ceiling(primitive, area, ceiling_cut)
    if not pierced:
        return [floor]
    pieces = sorted(polygons(area.difference(holes)), key=lambda p: -p.area)
    if not pieces:
        warnings.append(WARNINGS.say("build.floor.inShaft", floor=primitive.id).warned())
        return [floor]
    cut = []
    for index, piece in enumerate(pieces):
        shell, inner = outline(piece)
        own = primitive.id if index == 0 else _free(f"{primitive.id}:{index + 1}", used)
        cut.append(floor.model_copy(update={"id": own, "shape": shell, "holes": inner}))
    if len(cut) > 1:
        beside = ", ".join(p.id for p in cut[1:])
        warnings.append(
            WARNINGS.say(
                "build.floor.cut", floor=primitive.id, parts=len(cut), beside=beside
            ).warned()
        )
    return cut


def _free(preferred: str, used: set[str]) -> str:
    candidate, n = preferred, 1
    while candidate in used:
        n += 1
        candidate = f"{preferred}-{n}"
    used.add(candidate)
    return candidate


def _void(vertical: Vertical, floor: str, used: set[str]) -> PolygonPrimitive:
    """Where a vertical goes through a floor above its own: its outline, nothing to walk on."""
    shell, inner = outline(vertical.footprint)
    own = (
        vertical.id
        if vertical.id and vertical.id not in used
        else f"{vertical.id or vertical.kind}:{vertical.bottom}"
    )
    properties: dict[str, object] = {
        "vertical": vertical.id,
        "of": vertical.kind,
        "from": vertical.bottom,
        "served": floor in vertical.serves,
    }
    if vertical.kind == "elevator":
        use, count, _ = elevator_said(vertical.said, vertical.footprint, vertical.id)
        properties |= {"for": use, "capacity": count}
    if floor == vertical.top and vertical.ends is not None:
        properties["step_off"] = list(vertical.ends[1])
    if floor == vertical.top and vertical.kind == "stairs":
        drawn, _ = flight_said(vertical)
        properties |= {key: drawn[key] for key in SYMBOL if key in drawn}
    return PolygonPrimitive(
        id=_free(own, used),
        floor=floor,
        layer=vertical.layer,
        kind="void",
        shape=shell,
        holes=inner,
        properties=properties,  # type: ignore[arg-type]
        style=VOID_STYLE,
        draw_order=VOID_ORDER,
    )


def _shaft(
    vertical: Vertical, floor: str, storey: float | None, used: set[str], warnings: list[str]
) -> list[Primitive]:
    """An elevator's walls on a floor it joins, inside its outline and as high as the
    storey, and its landing door on a floor it serves: two leaves sliding apart, in the
    middle of the side it says (`door`, or `doors` for this floor; `none`: no door), its
    sides numbered from the outline's first point. Both say the floor it is drawn on
    (`from`), as its voids do: the editor of another floor keeps them as the build's."""
    corners = vertical.outline
    if len(corners) < 3:
        return []
    said = vertical.said
    thickness = number(said.get("wall"), SHAFT_WALL)
    if thickness <= 0:
        thickness = SHAFT_WALL
    inside = 1.0 if signed_area(corners) > 0 else -1.0
    parts: list[Primitive] = []
    if said.get("walls") is not False:
        height = storey if storey and storey > 0 else STOREY
        line = WallLine(
            key="shaft",
            points=corners,
            thickness=thickness,
            side="left" if inside > 0 else "right",
            closed=True,
            top=height,
        )
        first = _free(f"{vertical.id}:shaft", used)
        for n, run in enumerate(r for r in resolve([line])["shaft"] if r.parts):
            for piece in run.parts:
                shell, holes = outline(piece)
                parts.append(
                    ExtrusionPrimitive(
                        id=first if not parts else _free(f"{first}:r{n + 1}", used),
                        floor=floor,
                        layer=vertical.layer,
                        kind="wall",
                        shape=shell,
                        holes=holes,
                        base_z=0.0,
                        height=round(run.top, 9),
                        properties={
                            "thickness": thickness,
                            "side": "inside",
                            "wall": first,
                            "line": [_mm(run.start), _mm(run.end)],  # type: ignore[list-item]
                            "elevator": vertical.id,
                            "from": vertical.bottom,
                        },
                        style=SHAFT_STYLE,
                        draw_order=WALL_ORDER,
                    )
                )
    if floor not in vertical.serves:
        return parts
    side = _door_side(said, floor, len(corners), vertical.id, warnings)
    if side is None:
        return parts
    (ax, ay), (bx, by) = corners[side], corners[(side + 1) % len(corners)]
    length = math.hypot(bx - ax, by - ay)
    # Seen from the landing, left to right: its front is outside the shaft.
    ux, uy = (bx - ax) / length * inside, (by - ay) / length * inside
    width = number(said.get("door_width"), DOOR_WIDTH)
    room = length - 2 * thickness
    if width <= 0 or width > room:
        warnings.append(
            WARNINGS.say("build.elevator.doorTooWide", elevator=vertical.id, width=width).warned()
        )
        width = max(min(DOOR_WIDTH, room), 0.3)
    head = number(said.get("door_height"), DOOR_HEIGHT)
    middle = ((ax + bx) / 2, (ay + by) / 2)
    # On its walls' axis, half their thickness in: to the left of the front's direction.
    center = (middle[0] - uy * thickness / 2, middle[1] + ux * thickness / 2)
    parts.append(
        OpeningPrimitive(
            id=_free(f"{vertical.id}:door:{floor}", used),
            floor=floor,
            layer=vertical.layer,
            kind="door",
            center=_mm(center),  # type: ignore[arg-type]
            theta=math.atan2(uy, ux),
            width=round(width, 3),
            depth=max(0.6, thickness * 3),
            sill=0.0,
            head=head if head > 0 else DOOR_HEIGHT,
            motion="slide",
            leaves=2,
            leaf=0.04,
            properties={"elevator": vertical.id, "landing": floor, "from": vertical.bottom},
            style=Style(fill="#c9ccd1", stroke="#5d6773"),
            draw_order=OPENING_ORDER,
        )
    )
    return parts


def waiting_spot(door: OpeningPrimitive) -> Pt:
    """Where one waits for an elevator's car at a landing door: in front of its middle,
    `WAIT` past its wall (its depth, from its wall's axis)."""
    out = door.depth / 2 + WAIT
    return (
        door.center[0] + math.sin(door.theta) * out,
        door.center[1] - math.cos(door.theta) * out,
    )


def _door_side(
    said: Mapping[str, object], floor: str, sides: int, elevator: str, warnings: list[str]
) -> int | None:
    """Which side of the shaft its landing door is on, on this floor; `None`: no door.
    `doors` says it floor by floor, as text (`F1:2, F2:none`) or a list of such."""
    value: object = _floor_door(said.get("doors"), floor)
    if value is None:
        value = said.get("door", 0)
    if value is None or value is False or (isinstance(value, str) and value.strip() == "none"):
        return None
    side = -1
    if isinstance(value, int | float) and not isinstance(value, bool):
        side = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        side = int(value.strip())
    if not 0 <= side < sides:
        warnings.append(
            WARNINGS.say(
                "build.elevator.noSide", elevator=elevator, side=value, floor=floor
            ).warned()
        )
        return 0
    return side


def _floor_door(value: object, floor: str) -> str | None:
    """What `doors` says of a floor: its side or `none`; `None` when it says nothing."""
    items = (
        value.split(",")
        if isinstance(value, str)
        else [str(item) for item in value]
        if isinstance(value, list)
        else []
    )
    for item in items:
        named, _, side = item.partition(":")
        if named.strip() == floor:
            return side.strip()
    return None


def _mm(p: Pt) -> list[float]:
    return [round(p[0], 3) + 0.0, round(p[1], 3) + 0.0]

"""Tools that change a map's draft, as people do in the editor: features drawn as a preset,
elements of the drawings converted, copies and rows of racks, areas filled. Each write is
one revision of the draft and one entry in the audit log; the published map is never
touched (ADR-0060)."""

import math
import re
from typing import Annotated, Any, Final, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field, JsonValue, ValidationError

from floormesh.api.mcp.endpoint import caller
from floormesh.api.mcp.maps import FloorArg, Floors, MapArg, one_floor
from floormesh.api.mcp.tools import tool
from floormesh.auth.access import Principal
from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.editing.arrange import Ids, duplicate, rack_row, series
from floormesh.editing.buildings import make_building as make_building_of
from floormesh.editing.buildings import move_building as moved_building
from floormesh.editing.convert import (
    FILLED,
    FLIGHT_MIN,
    ConvertTarget,
    convert_to,
    geometry_of,
    targets_of,
)
from floormesh.editing.double_lines import DOUBLE_MAXIMUM, DOUBLE_MINIMUM, double_line_walls
from floormesh.editing.openings import followed, hosted_by
from floormesh.editing.presets import BY_ID, Preset, drawn_as, kind_of, new_shape
from floormesh.editing.stairs import ramp_line, stairs_line
from floormesh.mapping.buildings import RoomsRequest
from floormesh.mapping.checks import DraftCheck, Issue
from floormesh.mapping.fill import DEFAULT_TOLERANCE, MAX_TOLERANCE, FillRequest
from floormesh.mapping.generators import number
from floormesh.mapping.generators.builtin import WallSide, ZoneParams, flag, segment_heights
from floormesh.mapping.manifest import FloorSpec, SiteManifest
from floormesh.mapping.profiles import ELEVATOR_USES
from floormesh.mapping.query import Box
from floormesh.mapping.sketch import SketchDocument, SketchFeature, SketchGeometry
from floormesh.mapping.stairs import RISER_MAX, SLOPE_MAX
from floormesh.mapping.unions import DEFAULT_GAP, UnionError
from floormesh.mapping.unions import zone_from_union as zone_from_union_of
from floormesh.mapping.verticals import SIDES, VERTICALS, by_elevation
from floormesh.runtime import Runtime
from floormesh.views.errors import InvalidError, StaleRevisionError
from floormesh.views.maps import MapService
from floormesh.views.models import FloorEdit, FloorEdited

WRITES: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
REMOVES: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)

MAX_CONVERTED: Final = 5000
_ZONE: Final = re.compile(r"zone:(?P<type>[a-z][a-z0-9_]*)")
ISSUES_LISTED: Final = 20

ExpectArg = Annotated[
    str | None,
    Field(description="The draft's ETag you read: nothing is written if the draft changed since."),
]
CheckArg = Annotated[
    bool,
    Field(description="Check the floor after the change (it is built again: slow on huge plans)."),
]


class NewFeature(ContractModel):
    geometry: SketchGeometry
    """GeoJSON in site metres: a `Polygon`, a `LineString` or a `Point`."""

    preset: str
    """What it is drawn as: `walls`, `racks`, `floor`, `doors`, `zone:<type>` (`storage`,
    `picking`, `loading`... any type)... (the resource `floormesh://presets` lists them)."""

    id: str | None = None
    """Its id; a new one from its layer when left out."""

    properties: dict[str, JsonValue] = Field(default_factory=dict)
    """Over the preset's: `name`, `levels`, `height`... (see the generators)."""


class FeatureChange(ContractModel):
    id: str
    geometry: SketchGeometry | None = None
    """Its new shape; the one it has when left out."""

    preset: str | None = None
    """Drawn as another preset: what the former one's generator read goes."""

    properties: dict[str, JsonValue] = Field(default_factory=dict)
    """Set over its own; `null` takes one away."""


class Skipped(ContractModel):
    id: str
    reason: str


class FloorCheck(ContractModel):
    ok: bool
    """No error: publishing would not stop on this floor (clashes with other maps aside)."""

    errors: int
    warnings: int
    issues: tuple[Issue, ...]
    """The first 20."""


class EditResult(ContractModel):
    map: str
    floor: str
    etag: str
    """The draft's now: give it as `expect` to the next change."""

    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    hidden: tuple[str, ...]
    """Elements of the drawings hidden now (converted)."""

    shown: tuple[str, ...]
    skipped: tuple[Skipped, ...] = ()
    """What was asked for and left out, and why."""

    check: FloorCheck | None


class StairsMade(ContractModel):
    id: str
    line: tuple[Vec2, ...]
    """Its walking line as drawn (its axis), from its foot."""

    to: str
    """The floor it reaches."""

    risers: int | None = None
    riser: float | None = None
    going: float | None = None
    """Stairs': metres."""

    slope: float | None = None
    """A ramp's: its rise a metre."""

    edit: EditResult


class FillOutcome(ContractModel):
    map: str
    floor: str
    area: float
    """Square metres."""

    outline: tuple[Vec2, ...]
    """Counter-clockwise, its last point not repeating the first."""

    kept: EditResult | None
    """The change, when the area was kept as a zone or a floor."""


def register(server: MCPServer, runtime: Runtime, floors: Floors) -> None:
    def service() -> MapService:
        if runtime.maps is None:
            raise ToolError("maps need a database")
        return runtime.maps

    async def opened(
        principal: Principal, slug: str, floor: str | None
    ) -> tuple[str, SketchDocument]:
        maps = service()
        draft = await maps.draft(principal, slug)
        chosen = one_floor(floor, draft.version.floors)
        sketch, _ = await maps.sketch(principal, slug, chosen)
        return chosen, sketch

    async def manifest_of(principal: Principal, slug: str) -> SiteManifest | None:
        """The draft's manifest, when it has a valid one."""
        said = (await service().draft(principal, slug)).manifest
        try:
            return SiteManifest.model_validate(said) if said is not None else None
        except ValidationError:
            return None

    async def write(
        principal: Principal,
        slug: str,
        floor: str,
        edit: FloorEdit,
        expect: str | None,
        check: bool,
        skipped: tuple[Skipped, ...] = (),
    ) -> EditResult:
        maps = service()
        try:
            edited = await maps.edit_floor(principal, slug, floor, edit, if_match=expect)
        except StaleRevisionError:
            now = (await maps.draft(principal, slug)).etag
            raise ToolError(
                f"the draft changed since {expect}: it is {now} now. Read what changed "
                "before writing again"
            ) from None
        checked = await maps.check_floor(principal, slug, floor) if check else None
        return _result(slug, floor, edited, checked, skipped)

    @tool(server, annotations=REMOVES)
    async def edit_features(
        map: MapArg,
        floor: FloorArg = None,
        add: Annotated[tuple[NewFeature, ...], Field(description="Features to draw.")] = (),
        change: Annotated[tuple[FeatureChange, ...], Field(description="Features to change.")] = (),
        remove: Annotated[tuple[str, ...], Field(description="Ids of features to take away.")] = (),
        hide: Annotated[
            tuple[str, ...], Field(description="Ids of elements of the drawings to hide.")
        ] = (),
        show: Annotated[
            tuple[str, ...], Field(description="Ids of elements of the drawings to show again.")
        ] = (),
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """Draw, change and take away features of a floor's sketch in the draft, and hide or
        show elements of its drawings: all at once, one revision. A feature is drawn as a
        preset (walls, racks, zones, doors...); its id is new unless given. A door or window
        naming its wall in `wall` stays on it when the wall changes, and goes with it. A
        wall's segments may have heights of their own (`heights`, one a segment, `null` for
        the wall's: give them again when its points change), and a wall may be never cut
        down (`keep_whole`) or always low (`always_low`) when a view in 3D looks into a
        building; a room (`zone:room`) may have a false `ceiling`, metres above its floor.
        Values the build would ignore are refused, and nothing is written."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        held = {f.properties.id: f for f in sketch.features}
        ids = Ids(filter(None, held), await _drawing_ids(floors, principal, map, floor))
        upsert = [_new(item, ids) for item in add]
        for item in change:
            if item.id not in held:
                raise ToolError(f"the sketch has no feature {item.id!r}")
            upsert.append(_changed(held[item.id], item))
        for feature in upsert:
            _check_storeys(feature)
        if any(f.properties.generator in VERTICALS for f in upsert):
            manifest = await manifest_of(principal, map)
            for feature in upsert:
                _check_vertical(feature, floor, manifest)
        # Doors and windows stay on the walls changed, and go with those taken away (ADR-0062).
        plain = [_dict(f) for f in sketch.features]
        walls = [f for f in upsert if f.properties.generator == "wall" and f.properties.id in held]
        moved = followed(
            plain,
            {str(w.properties.id): _dict(held[w.properties.id]) for w in walls},
            {str(w.properties.id): _dict(w) for w in walls},
            frozenset(str(f.properties.id) for f in upsert),
        )
        upsert.extend(_feature(m) for m in moved)
        remove = (*remove, *(i for i in hosted_by(plain, remove) if i not in remove))
        edit = _edit(upsert=upsert, remove=remove, hide=hide, show=show)
        return await write(principal, map, floor, edit, expect, check)

    @tool(server, annotations=WRITES)
    async def make_stairs(
        map: MapArg,
        start: Annotated[Vec2, Field(description="Its foot, where one steps on: site metres.")],
        floor: FloorArg = None,
        toward: Annotated[
            Vec2 | None, Field(description="A point it sets off toward from `start`.")
        ] = None,
        direction: Annotated[
            float | None,
            Field(description="Or the way it sets off: degrees counter-clockwise from +x."),
        ] = None,
        to: Annotated[
            str | None, Field(description="The floor it reaches: the next one up if not given.")
        ] = None,
        kind: Literal["stairs", "ramp"] = "stairs",
        shape: Annotated[
            Literal["straight", "L", "U"],
            Field(description="One flight; two at a right angle; two side by side."),
        ] = "straight",
        turn: Annotated[
            Literal["left", "right"], Field(description="L and U: the way it turns.")
        ] = "left",
        width: Annotated[
            float | None, Field(gt=0, le=10, description="Metres: 1.2 (stairs), 1.5 (ramp).")
        ] = None,
        riser_max: Annotated[
            float, Field(ge=0.05, le=0.30, description="Stairs: the highest riser, metres.")
        ] = RISER_MAX,
        max_slope: Annotated[
            float, Field(gt=0, le=1, description="A ramp: its steepest, rise a metre.")
        ] = SLOPE_MAX,
        id: Annotated[str | None, Field(description="Its id: a new one if not given.")] = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> StairsMade:
        """Draw stairs or a ramp from a floor to one above, from where it starts and which way
        it sets off: the walking line is worked out so that the steps come out right (the
        fewest risers under `riser_max`, treads of a stride of 0.63 m) or the ramp as steep as
        `max_slope`; an `L` turns at a right angle, a `U` comes back alongside, a landing at
        every corner. Drawn into the floor's sketch as `edit_features` draws, one revision;
        it answers the line, the risers and their riser and going (or the slope)."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        if (toward is None) == (direction is None):
            raise ToolError("give either `toward` or `direction`")
        if toward is not None:
            if math.dist(start, toward) < 1e-6:
                raise ToolError("`toward` is `start`: no way to set off")
            heading = math.atan2(toward[1] - start[1], toward[0] - start[0])
        else:
            heading = math.radians(direction or 0.0)
        manifest = await manifest_of(principal, map)
        top, _ = _reach(floor, to, manifest, kind)
        here = next(f for f in (manifest.floors if manifest else ()) if f.id == floor)
        rise = top.elevation - here.elevation if top is not None else 0.0
        preset = BY_ID["stairs" if kind == "stairs" else "ramps"]
        size = width or float(str(preset.properties["width"]))
        made = (
            stairs_line(start, heading, rise, shape=shape, turn=turn, width=size,
                        riser_max=riser_max)
            if kind == "stairs"
            else ramp_line(start, heading, rise, shape=shape, turn=turn, width=size,
                           max_slope=max_slope)
        )  # fmt: skip
        if made is None:
            raise ToolError(f"no {kind} of this shape climbs {rise:g} m: try another")
        held = [f.properties.id for f in sketch.features]
        ids = Ids(filter(None, held), await _drawing_ids(floors, principal, map, floor))
        properties: dict[str, Any] = {**new_shape(preset), "to": top.id if top else to}
        if width is not None:
            properties["width"] = width
        if kind == "stairs" and riser_max != RISER_MAX:
            properties["riser_max"] = riser_max
        if kind == "ramp" and max_slope != SLOPE_MAX:
            properties["max_slope"] = max_slope
        properties["id"] = id or ids.new(str(properties["layer"]))
        line = {"type": "LineString", "coordinates": [list(p) for p in made.points]}
        feature = _feature({"geometry": line, "properties": properties})
        _check_vertical(feature, floor, manifest)
        result = await write(principal, map, floor, _edit(upsert=[feature]), expect, check)
        return StairsMade(
            id=str(properties["id"]), line=made.points, to=str(properties["to"]),
            risers=made.risers, riser=made.riser, going=made.going, slope=made.slope,
            edit=result,
        )  # fmt: skip

    @tool(server, annotations=WRITES)
    async def convert_drawing(
        map: MapArg,
        to: Annotated[
            ConvertTarget | Literal["double-wall"],
            Field(
                description="What the elements become; `double-wall`: walls of their double lines."
            ),
        ],
        floor: FloorArg = None,
        ids: Annotated[tuple[str, ...], Field(description="Elements of the drawings, by id.")] = (),
        layer: Annotated[str | None, Field(description="Or a drawing's layer, whole.")] = None,
        within: Annotated[
            Box | None, Field(description="Or those touching a box (with `layer`: of it).")
        ] = None,
        thickness: Annotated[float, Field(gt=0, le=5, description="Walls: metres.")] = 0.2,
        height: Annotated[float, Field(gt=0, le=50, description="Walls: metres.")] = 3.0,
        side: Annotated[
            WallSide,
            Field(
                description="Walls: their `axis` on the line, or a face: `left`/`right` of a "
                "line, `inside`/`outside` an outline."
            ),
        ] = "axis",
        zone_type: Annotated[str, Field(description="Zones: their type.")] = "zone",
        shape: Annotated[
            Literal["straight", "U"],
            Field(
                description="Stairs in an outline: one flight along it; or two side by side, "
                "a landing at the far end."
            ),
        ] = "straight",
        width: Annotated[
            float | None,
            Field(gt=0, le=10, description="Stairs and ramps on a line: metres (1.2, 1.5)."),
        ] = None,
        foot: Annotated[
            Vec2 | None,
            Field(
                description="Stairs and ramps: where they climb from, the line's end or the "
                "outline's corner nearest it; the line's start or the outline's first corner "
                "if not given."
            ),
        ] = None,
        to_floor: Annotated[
            str | None,
            Field(description="Stairs, ramps and shafts: the floor they reach; the next one up."),
        ] = None,
        apart: Annotated[
            tuple[float, float],
            Field(description="Double lines: how far apart a wall's faces may be, metres."),
        ] = (DOUBLE_MINIMUM, DOUBLE_MAXIMUM),
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """Convert elements of a floor's drawings (an imported DXF's lines, outlines and
        blocks) into sketch features: walls, zones, floors, racks, storage locations, doors,
        stairs, ramps or elevators' shafts. Each keeps its id, and its original is hidden:
        one revision for them all. What cannot become `to`, or is already in the sketch, is
        listed in `skipped`.

        Stairs and ramps walk along a line, or fill an outline that is a rectangle (90 % of
        it at least): one flight along it as wide as it, or (stairs, `shape: U`) two side by
        side with a landing at the far end; they climb from the end, or the corner, nearest
        `foot`. A shaft is the outline as it is. All reach `to_floor`, the next floor up if
        not given; `get_element` on the draft then tells their steps and the floors they
        join, and `check_draft` what is wrong with them.

        `double-wall` makes walls of a CAD plan's double lines (ADR-0062): parallel lines
        `apart` apart pair up, the nearest first, into walls on the axis between them, as
        thick as they are apart, their ends reaching the walls they meet; the walls join one
        another (make a building of them with `make_building`). Their ids are their lines'
        (`A..B`); lines that found no pair are listed in `skipped`."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        index, drawn, _ = await floors.draft(principal, map, floor)
        if ids:
            chosen = list(ids)
        elif layer is not None or within is not None:
            layers = (layer,) if layer is not None else ()
            chosen = [index.primitives[i].id for i in index.select(layers=layers, within=within)]
        else:
            raise ToolError("name the elements: by `ids`, a `layer` or a box (`within`)")
        if not chosen:
            raise ToolError(
                "no element of the drawings there: hidden ones (converted already) are not "
                "counted, nor the sketch's"
            )
        if len(chosen) > MAX_CONVERTED:
            raise ToolError(f"{len(chosen)} elements: convert at most {MAX_CONVERTED} at once")
        held = {f.properties.id for f in sketch.features}
        skipped: list[Skipped] = []
        upsert: list[SketchFeature] = []
        if to in ("stairs", "ramp", "elevator"):
            _reach(floor, to_floor, await manifest_of(principal, map), to)
        if to == "double-wall":
            elements: list[tuple[str, dict[str, Any]]] = []
            for element_id in chosen:
                primitive = index.find(element_id)
                geometry = geometry_of(primitive) if primitive is not None else None
                if primitive is None or element_id not in drawn:
                    skipped.append(
                        Skipped(
                            id=element_id,
                            reason="not an element of the floor's drawings, or hidden",
                        )
                    )
                elif geometry is None or geometry["type"] == "Point":
                    skipped.append(Skipped(id=element_id, reason="no line"))
                else:
                    elements.append((element_id, geometry))
            low, high = sorted(apart)
            found = double_line_walls(elements, minimum=low, maximum=high, height=height)
            skipped += [
                Skipped(id=e, reason=f"no line {low:g} to {high:g} m from it to pair with")
                for e in found.unpaired
            ]
            walls = [w for w in found.walls if w["id"] not in held]
            if not walls:
                raise ToolError(f"no double lines {low:g} to {high:g} m apart there")
            edit = FloorEdit(upsert=tuple(_feature(w) for w in walls), hide=tuple(found.used))
            return await write(principal, map, floor, edit, expect, check, tuple(skipped))
        for element_id in chosen:
            primitive = index.find(element_id)
            if primitive is None or element_id not in drawn:
                reason = "not an element of the floor's drawings, or hidden"
            elif element_id in held:
                reason = "already in the sketch"
            else:
                converted = convert_to(
                    primitive, to, thickness=thickness, height=height, side=side,
                    zone_type=zone_type, shape=shape, width=width, to=to_floor,
                    foot=foot,
                )  # fmt: skip
                if converted is not None:
                    upsert.append(_feature(converted))
                    continue
                reason = _not_converted(geometry_of(primitive), to, side, shape)
            skipped.append(Skipped(id=element_id, reason=reason))
        if not upsert:
            raise ToolError(f"nothing to convert: {', '.join(s.reason for s in skipped[:3])}")
        edit = FloorEdit(upsert=tuple(upsert), hide=tuple(f.properties.id or "" for f in upsert))
        return await write(principal, map, floor, edit, expect, check, tuple(skipped))

    @tool(server, annotations=WRITES)
    async def arrange(
        map: MapArg,
        how: Annotated[
            Literal["series", "duplicate", "rack_row"],
            Field(
                description="`series`: copies on a grid; `duplicate`: one copy moved; "
                "`rack_row`: one rectangle split into a row of racks with aisles."
            ),
        ],
        ids: Annotated[tuple[str, ...], Field(min_length=1, description="Sketch features.")],
        floor: FloorArg = None,
        columns: Annotated[int, Field(ge=1, le=500, description="Series: along `angle`.")] = 1,
        rows: Annotated[int, Field(ge=1, le=500, description="Series: to its left.")] = 1,
        column_step: Annotated[float, Field(description="Series: metres between columns.")] = 0,
        row_step: Annotated[float, Field(description="Series: metres between rows.")] = 0,
        angle: Annotated[float, Field(description="Series: degrees from the x axis.")] = 0,
        offset: Annotated[Vec2, Field(description="Duplicate: `[dx, dy]` metres.")] = (0, 0),
        count: Annotated[int, Field(ge=2, le=200, description="Rack row: racks.")] = 2,
        aisle: Annotated[float, Field(ge=0, description="Rack row: metres between racks.")] = 3,
        along: Annotated[
            Literal["long", "short"], Field(description="Rack row: the side racks run along.")
        ] = "long",
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """Copies of sketch features, as the editor makes them: a series on a grid (1 x 12
        at 2.8 m makes twelve), a duplicate, or a rectangle split into a row of racks with
        aisles between them (the first keeps the rectangle's id). Copies get new ids and
        leave the originals' devices behind. Elements of the drawings are converted first
        (`convert_drawing`)."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        held = {f.properties.id: f for f in sketch.features}
        missing = [i for i in ids if i not in held]
        if missing:
            raise ToolError(
                f"not in the sketch: {', '.join(missing)} (convert elements of the drawings first)"
            )
        made = Ids(filter(None, held), await _drawing_ids(floors, principal, map, floor))
        items = [_dict(held[i]) for i in ids]
        if how == "series":
            copies = series(
                items, made, columns=columns, rows=rows, column_step=column_step,
                row_step=row_step, angle=angle,
            )  # fmt: skip
            if not copies:
                raise ToolError("a series of one makes nothing: give columns or rows past 1")
        elif how == "duplicate":
            copies = duplicate(items, made, offset)
        else:
            if len(items) != 1:
                raise ToolError("a rack row splits one rectangle: give one id")
            row = rack_row(items[0], made, count=count, aisle=aisle, along=along)
            if row is None:
                raise ToolError(
                    f"{ids[0]} is no rectangle, or too narrow for {count} racks and their aisles"
                )
            copies = [row[0], *row[1]]
        edit = FloorEdit(upsert=tuple(_feature(c) for c in copies))
        return await write(principal, map, floor, edit, expect, check)

    @tool(server, annotations=WRITES)
    async def make_building(
        map: MapArg,
        walls: Annotated[
            tuple[str, ...],
            Field(min_length=1, description="Walls of the sketch that close one ring."),
        ],
        floor: FloorArg = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """Walls drawn before (converted from a drawing, its double lines...) made a building,
        as the editor's *Make a building* (ADR-0062): lines whose ends meet in one loop, or
        one closed wall. The building's floor runs along their outer faces, it is numbered
        after the floor's others (`number` 3), with no name: people's screens call it
        *Building 3* in their language until it is given one; the walls say they are its. Then
        `building_rooms` works its rooms out."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        plain = [_dict(f) for f in sketch.features]
        numbers = [
            float(n)
            for f in sketch.features
            if f.properties.generator == "building" and isinstance(n := _number_of(f), int | float)
        ]
        number = int(max(numbers, default=0)) + 1
        taken = await _drawing_ids(floors, principal, map, floor)
        ids = Ids(filter(None, (f.properties.id for f in sketch.features)), taken)
        made = make_building_of(plain, walls, ids.new("building"), number)
        if isinstance(made, str):
            raise ToolError(made)
        edit = FloorEdit(upsert=tuple(_feature(f) for f in (made.building, *made.walls)))
        return await write(principal, map, floor, edit, expect, check)

    @tool(server, annotations=WRITES)
    async def move_building(
        map: MapArg,
        building: Annotated[
            str, Field(description="The building's id: a feature of the `building` generator.")
        ],
        dx: Annotated[float, Field(description="Metres along x.", allow_inf_nan=False)] = 0,
        dy: Annotated[float, Field(description="Metres along y.", allow_inf_nan=False)] = 0,
        turn: Annotated[
            float,
            Field(
                description="Degrees, counter-clockwise, about the middle of its outline's box.",
                allow_inf_nan=False,
            ),
        ] = 0,
        floor: FloorArg = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """A building moved as one, as the editor moves it (ADR-0062): turned, then moved,
        with its walls, rooms and areas outside its walls, the doors and windows on its
        walls, and what stands wholly inside its outline (racks, locations, fixtures,
        zones). What lies across its outline stays, as do other buildings and their walls;
        ids do not change."""
        if dx == 0 and dy == 0 and turn == 0:
            raise ToolError("nothing to move: give dx, dy or turn")
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        moved = moved_building([_dict(f) for f in sketch.features], building, dx, dy, turn)
        if not moved:
            raise ToolError(f"no building {building!r} on floor {floor}")
        edit = FloorEdit(upsert=tuple(_feature(f) for f in moved))
        return await write(principal, map, floor, edit, expect, check)

    @tool(server, annotations=WRITES)
    async def zone_from_union(
        map: MapArg,
        ids: Annotated[
            tuple[str, ...],
            Field(
                min_length=1, description="Areas of the sketch: rooms, floors, buildings, zones."
            ),
        ],
        use: Annotated[
            str, Field(description="What the zones are for: `agv`, `walkway`, `robot`, any type.")
        ],
        name: Annotated[str | None, Field(description="The zones' name.")] = None,
        gap: Annotated[
            float, Field(ge=0, le=5, description="Metres: the thickest wall bridged.")
        ] = DEFAULT_GAP,
        floor: FloorArg = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """Areas united into a copy as zones of a use (ADR-0062), as the editor's *Make a
        zone of their union*: where AGVs, people or robots go. The walls between them are
        bridged up to `gap` thick; pieces that stay apart make a zone each (`AGV 1`,
        `AGV 2`). The zones are copies: they do not follow the areas afterwards."""
        principal = caller()
        floor, sketch = await opened(principal, map, floor)
        held = {f.properties.id: f for f in sketch.features}
        missing = [i for i in ids if i not in held]
        if missing:
            raise ToolError(f"not in the sketch: {', '.join(missing)}")
        try:
            kind = ZoneParams(type=use).type
            found = zone_from_union_of([held[i] for i in ids], kind, name, gap)
        except (ValidationError, UnionError) as error:
            raise ToolError(str(error)) from None
        made = Ids(filter(None, held), await _drawing_ids(floors, principal, map, floor))
        zones = [
            z.model_copy(
                update={
                    "properties": z.properties.model_copy(
                        update={"id": made.new(z.properties.layer)}
                    )
                }
            )
            for z in found.zones
        ]
        return await write(principal, map, floor, FloorEdit(upsert=tuple(zones)), expect, check)

    @tool(server, annotations=WRITES)
    async def building_rooms(
        map: MapArg,
        building: Annotated[
            str, Field(description="The building's id: a feature of the `building` generator.")
        ],
        floor: FloorArg = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> EditResult:
        """A building's rooms worked out again from its walls and room separations, as the
        editor does after each change to them (ADR-0062): rooms are zones of type `room`
        numbered after the building's (`1.03`); those that stay keep their ids, names and
        uses, and are numbered after the building again when its number changed. Its floor
        runs along its walls' outer faces. Draw them first with
        `edit_features`: the building (preset `buildings`, with its `number`), its walls
        (`walls`, `building` set to its id) and the lines parting rooms no wall parts
        (`room-separations`)."""
        principal = caller()
        maps = service()
        floor, sketch = await opened(principal, map, floor)
        request = RoomsRequest(building=building, features=tuple(sketch.features))
        found = await maps.building_rooms(principal, map, floor, request)
        if not found.closed:
            raise ToolError(f"the walls of {building} close no ring: draw them round first")
        upsert = (*found.rooms, *((found.building,) if found.building else ()))
        edit = FloorEdit(upsert=upsert, remove=found.removed)
        return await write(principal, map, floor, edit, expect, check)

    @tool(server, annotations=WRITES)
    async def fill_area(
        map: MapArg,
        x: float,
        y: float,
        floor: FloorArg = None,
        tolerance: Annotated[
            float,
            Field(gt=0, le=MAX_TOLERANCE, description="The widest gap closed, metres."),
        ] = DEFAULT_TOLERANCE,
        keep_as: Annotated[
            str | None,
            Field(description="Keep it as a feature: `floor`, `zone:storage`, `locations`..."),
        ] = None,
        name: Annotated[str | None, Field(description="The kept feature's name.")] = None,
        expect: ExpectArg = None,
        check: CheckArg = True,
    ) -> FillOutcome:
        """The area of a floor of the draft a point lands in, closed by what is drawn around
        it (gaps of a few centimetres closed): its outline and area, as the editor's fill.
        With `keep_as`, it is drawn into the sketch as that preset."""
        principal = caller()
        maps = service()
        floor, _ = await opened(principal, map, floor)
        filled = await maps.fill_area(
            principal, map, floor, FillRequest(point=(x, y), tolerance=tolerance)
        )
        if not filled.closed or filled.polygon is None:
            raise ToolError(f"no closed area there: {filled.message or 'it is open'}")
        kept = None
        if keep_as is not None:
            ring = [list(p) for p in filled.polygon]
            geometry = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
            feature = NewFeature.model_validate({
                "geometry": geometry, "preset": keep_as,
                "properties": {"name": name} if name else {},
            })  # fmt: skip
            kept = await edit_features(map=map, floor=floor, add=(feature,), expect=expect,
                                       check=check)  # fmt: skip
        return FillOutcome(
            map=map, floor=floor, area=round(filled.area or 0.0, 3),
            outline=filled.polygon, kept=kept,
        )  # fmt: skip


async def _drawing_ids(floors: Floors, principal: Principal, slug: str, floor: str) -> set[str]:
    """Ids new features may not take: the floor's drawings' elements (none known of a floor
    that does not build), and the zones of the published maps, whose ids are unique across
    maps."""
    taken = {zone.id for zone in await floors.maps.published_zones()}
    try:
        _, drawn, _ = await floors.draft(principal, slug, floor)
    except InvalidError:
        return taken
    return drawn | taken


def _preset(name: str) -> Preset:
    """A preset by its id; `zone:<type>` of any type as well, as layer rules make them."""
    preset = BY_ID.get(name)
    if preset is None and (zone := _ZONE.fullmatch(name)) is not None:
        kind = zone.group("type")
        return Preset(
            id=name, label=f"Zone: {kind}", layer=name, generator="zone",
            kinds=("polygon",), properties={"type": kind},
        )  # fmt: skip
    if preset is None:
        raise ToolError(f"no preset {name!r}: {', '.join(BY_ID)}, or zone:<type>")
    return preset


def _new(item: NewFeature, ids: Ids) -> SketchFeature:
    preset = _preset(item.preset)
    kind = kind_of(item.geometry)
    if kind not in preset.kinds:
        raise ToolError(
            f"a {kind} cannot be drawn as {preset.id}: it takes {', '.join(preset.kinds)}"
        )
    properties: dict[str, Any] = {**new_shape(preset), **item.properties}
    if preset.generator == "fixture" and "widget" not in properties:
        raise ToolError("a fixture needs its widget: `properties.widget`")
    properties["id"] = item.id or ids.new(str(properties["layer"]))
    if item.id:
        ids.given.add(item.id)
    return _feature({"geometry": item.geometry.model_dump(), "properties": properties})


def _changed(feature: SketchFeature, change: FeatureChange) -> SketchFeature:
    own = feature.properties.model_dump(exclude_none=True)
    if change.preset is not None:
        own = drawn_as(own, _preset(change.preset))
    properties = {**own, **change.properties, "id": change.id}
    properties = {key: value for key, value in properties.items() if value is not None}
    geometry = change.geometry or feature.geometry
    return _feature({"geometry": geometry.model_dump(), "properties": properties})


def _feature(feature: dict[str, Any]) -> SketchFeature:
    try:
        return SketchFeature.model_validate(
            {
                "type": "Feature",
                "geometry": feature["geometry"],
                "properties": feature["properties"],
            }
        )
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ToolError(f"invalid feature: {first['msg']} ({where})") from None


def _check_storeys(feature: SketchFeature) -> None:
    """Refuse what the build would ignore of the properties of iteration 19: a wall's
    `heights`, `keep_whole` and `always_low`, a room's `ceiling`."""
    own = feature.properties.model_dump(exclude_none=True)
    name = own.get("id")
    geometry = feature.geometry
    if own.get("generator") == "wall":
        if "heights" in own:
            if geometry.type == "Polygon":
                segments = len(geometry.coordinates[0]) - 1
            elif geometry.type == "LineString":
                segments = len(geometry.coordinates) - 1
            else:
                segments = 0
            if segment_heights(own["heights"], segments)[1]:
                raise ToolError(
                    f"{name}: heights must be one a segment ({segments} now), each null "
                    "(the wall's height) or metres above its base"
                )
        for key in ("keep_whole", "always_low"):
            if key in own and flag(own[key]) is None:
                raise ToolError(f"{name}: {key} must be true or false")
    ceiling = own.get("ceiling")
    if ceiling is not None and ceiling != "":
        if own.get("generator") != "zone" or own.get("type") != "room":
            raise ToolError(f"{name}: only a room (zone:room) has a false ceiling")
        value = number(ceiling, 0.0)
        if not math.isfinite(value) or value <= 0:
            raise ToolError(f"{name}: ceiling must be metres above the room's floor")


def _check_vertical(feature: SketchFeature, floor: str, manifest: SiteManifest | None) -> None:
    """Refuse what the build would ignore of a stairs', a ramp's or an elevator's properties
    (ADR-0064): the floor it reaches, its side and sizes, an elevator's floors served and
    landing doors, who it is for and how many people its car carries (ADR-0066)."""
    own = feature.properties.model_dump(exclude_none=True)
    kind = VERTICALS.get(str(own.get("generator")))
    if kind is None:
        return
    name = f"{kind} {own.get('id')}"
    _, joins = _reach(floor, own.get("to"), manifest, name)
    if kind != "elevator":
        if own.get("side", "axis") not in SIDES:
            raise ToolError(f"{name}: side must be {', '.join(SIDES)}")
        _positive(own, "width", name)
        if kind == "ramp":
            if "max_slope" in own and not 0 < number(own["max_slope"], -1.0) <= 1:
                raise ToolError(f"{name}: max_slope must be a rise per metre, over 0 up to 1")
            return
        if "riser_max" in own and not 0.05 <= number(own["riser_max"], -1.0) <= 0.30:
            raise ToolError(f"{name}: riser_max must be 0.05 to 0.30 m")
        risers = number(own.get("max_risers"), 1.0)
        if not risers.is_integer() or risers < 1:
            raise ToolError(f"{name}: max_risers must be a whole number of risers")
        return
    for key in ("wall", "door_width", "door_height"):
        _positive(own, key, name)
    if "walls" in own and flag(own["walls"]) is None:
        raise ToolError(f"{name}: walls must be true or false")
    if own.get("for", "both") not in ELEVATOR_USES:
        raise ToolError(f"{name}: for must be {', '.join(ELEVATOR_USES)}")
    count = own.get("capacity")
    if count is not None and (not isinstance(count, int) or isinstance(count, bool) or count < 1):
        raise ToolError(f"{name}: capacity must be a whole number of people, 1 or more")
    served = joins
    if own.get("serves") not in (None, "", []):
        listed = _items(own["serves"])
        if wrong := [f for f in listed if f not in joins]:
            raise ToolError(f"{name} cannot serve {', '.join(wrong)}: it joins {', '.join(joins)}")
        served = [f for f in joins if f in listed]
        if len(served) < 2:
            raise ToolError(f"{name} must serve two floors at least, of {', '.join(joins)}")
    geometry = feature.geometry
    sides = len(geometry.coordinates[0]) - 1 if geometry.type == "Polygon" else 0
    _door_side(own.get("door", 0), sides, f"{name}: door")
    for item in _items(own.get("doors")):
        landing, _, side = item.partition(":")
        if landing.strip() not in served:
            raise ToolError(f"{name}: doors names {landing.strip()!r}, a floor it does not serve")
        _door_side(side.strip(), sides, f"{name}: doors on {landing.strip()}")


def _not_converted(geometry: dict[str, Any] | None, to: str, side: str, shape: str) -> str:
    """Why an element of the drawings did not become `to`."""
    can = targets_of(geometry) if geometry is not None else ()
    line = "door" in can  # only lines become doors
    if to in ("stairs", "ramp") and geometry is not None and geometry["type"] != "Point":
        if line and side in ("inside", "outside"):
            return f"stairs and ramps stand on a line's `axis`, `left` or `right`, not `{side}`"
        if line and shape == "U":
            return "on a line, stairs are as it goes: a U is drawn with `make_stairs`"
        if not line and to not in can:
            return f"its outline is no rectangle: {to} fill one ({FILLED:.0%} of it at least)"
        if not line and to == "ramp":
            return "a ramp fills its outline in one run: no U"
        if not line:
            return f"too narrow for a U: its flights would be under {FLIGHT_MIN:g} m"
    reason = f"its shape becomes {', '.join(can) or 'nothing'}"
    return reason + (f", not a {to} with `side: {side}`" if to in can else "")


def _reach(
    floor: str, to: object, manifest: SiteManifest | None, name: str
) -> tuple[FloorSpec | None, list[str]]:
    """The floor a vertical drawn on `floor` reaches (`to`, else the next one up), and the
    floors it joins, from `floor` up to it."""
    floors = by_elevation(manifest) if manifest is not None else []
    here = next((f for f in floors if f.id == floor), None)
    above = [f for f in floors if here is not None and f.elevation > here.elevation]
    if to in (None, ""):
        if not above:
            raise ToolError(f"{name}: there is no floor above {floor} to reach")
        top = above[0]
    else:
        found = next((f for f in above if f.id == str(to)), None)
        if found is None:
            raise ToolError(
                f"{name}: {to!r} is not a floor above {floor} "
                f"({', '.join(f.id for f in above) or 'there is none'})"
            )
        top = found
    joins = [floor] + [f.id for f in above if f.elevation < top.elevation or f is top]
    return top, joins


def _items(value: object) -> list[str]:
    """A list as text (`"a, b"`) or as a list."""
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(item) for item in value] if isinstance(value, list) else []


def _positive(own: dict[str, Any], key: str, name: str) -> None:
    if key in own and not (math.isfinite(value := number(own[key], -1.0)) and value > 0):
        raise ToolError(f"{name}: {key} must be metres over 0")


def _door_side(value: object, sides: int, what: str) -> None:
    """A side of the shaft's outline (from 0), or `none`, as the build reads it."""
    if value is None or value is False or (isinstance(value, str) and value.strip() == "none"):
        return
    side = -1
    if isinstance(value, int | float) and not isinstance(value, bool):
        side = int(value) if float(value).is_integer() else -1
    elif isinstance(value, str) and value.strip().isdigit():
        side = int(value.strip())
    if not 0 <= side < sides:
        raise ToolError(f"{what} must be a side, 0 to {sides - 1}, or none")


def _number_of(feature: SketchFeature) -> float | None:
    """A building's number, when it is one."""
    try:
        return float(str((feature.properties.model_extra or {}).get("number")))
    except ValueError:
        return None


def _dict(feature: SketchFeature) -> dict[str, Any]:
    return {
        "id": feature.properties.id,
        "geometry": feature.geometry.model_dump(),
        "properties": feature.properties.model_dump(exclude_none=True),
    }


def _edit(**changes: Any) -> FloorEdit:
    try:
        return FloorEdit.model_validate(changes)
    except ValidationError as error:
        raise ToolError(f"invalid change: {error.errors()[0]['msg']}") from None


def _result(
    slug: str,
    floor: str,
    edited: FloorEdited,
    checked: DraftCheck | None,
    skipped: tuple[Skipped, ...],
) -> EditResult:
    check = None
    if checked is not None:
        check = FloorCheck(
            ok=checked.ok,
            errors=sum(1 for i in checked.issues if i.severity == "error"),
            warnings=sum(1 for i in checked.issues if i.severity == "warning"),
            issues=checked.issues[:ISSUES_LISTED],
        )
    return EditResult(
        map=slug,
        floor=floor,
        etag=edited.draft.etag,
        added=edited.added,
        changed=edited.changed,
        removed=edited.removed,
        hidden=edited.hidden,
        shown=edited.shown,
        skipped=skipped,
        check=check,
    )

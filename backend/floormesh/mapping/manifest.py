"""Site manifest: floors, their source files and the layer rules (spec §8).

```yaml
site: demo-plant
title: Demo plant
floors:
  - id: A1
    elevation: 0.0
    sources:
      - file: maps/a1-structure.dxf
        units: mm
      - file: maps/a1-layout.svg
        calibration: { anchors_layer: anchors }
layer_rules:
  - match: "(?i)^(walls|muri|a-wall)$"
    generator: wall
    params: { height: 4.5, thickness: 0.2 }
checks: { min_headroom: 2.2 }
profiles:
  - { id: agv, name: Tugger AGV, width: 0.8, length: 1.2, max_slope: 0.04 }
```
"""

from pathlib import PurePosixPath
from typing import Annotated, Any, Literal, Self

import shapely
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    field_validator,
    model_validator,
)

from floormesh.core.geometry import Vec2
from floormesh.core.types import Color, FloorId, Identifier
from floormesh.mapping.patterns import PatternError, compile_pattern
from floormesh.mapping.scene import DEFAULT_SLAB

type LengthUnit = Literal["m", "cm", "mm", "in", "ft"]

UNIT_TO_METERS: dict[str, float] = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}

MAX_PATTERN_LENGTH = 200


class ManifestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Calibration(ManifestModel):
    anchors_layer: str
    """Layer holding 2 or more anchor points whose site coordinates are given as
    `data-x` / `data-y` (meters)."""


def _valid_patterns(value: tuple[str, ...]) -> tuple[str, ...]:
    for pattern in value:
        if len(pattern) > MAX_PATTERN_LENGTH:
            raise ValueError(f"pattern longer than {MAX_PATTERN_LENGTH} characters")
        try:
            compile_pattern(pattern)
        except PatternError as error:
            raise ValueError(f"invalid regular expression {pattern!r}: {error}") from None
    return value


class LayerFilter(ManifestModel):
    """The layers of a drawing to keep, by pattern (RE2, searched in the layer name)."""

    include: tuple[str, ...] = ()
    """Layers to keep; none: every layer."""

    exclude: tuple[str, ...] = ()
    """Layers to leave out, even when included."""

    @field_validator("include", "exclude")
    @classmethod
    def _patterns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _valid_patterns(value)

    def keeps(self, layer: str) -> bool:
        if any(compile_pattern(p).search(layer) for p in self.exclude):
            return False
        return not self.include or any(compile_pattern(p).search(layer) for p in self.include)


type BlockAction = Literal["explode", "footprint", "point", "drop"]


class BlockRule(ManifestModel):
    """What becomes of the references to the blocks a pattern names (ADR-0057)."""

    match: str
    """Regular expression (RE2) searched in the block's name; for a dynamic block, its own
    name rather than the anonymous one CAD inserts for each of its variants."""

    action: BlockAction
    """`explode`: its entities, as without a rule; `footprint`: the smallest rotated
    rectangle around what it draws, as a polygon (a rack, a pallet); `point`: a point, as
    `blocks_as_points` makes one (a door); `drop`: nothing."""

    @field_validator("match")
    @classmethod
    def _pattern(cls, value: str) -> str:
        return _valid_patterns((value,))[0]


class SourceSpec(ManifestModel):
    file: str
    """Path of the source file, relative to the site (e.g. `maps/a1.dxf`)."""

    units: LengthUnit | None = None
    """Drawing units. DXF: overrides the `$INSUNITS` header. SVG: size of one user unit
    (default `m`). Ignored when `calibration` is given."""

    offset: Vec2 = (0.0, 0.0)
    """Site coordinates of the drawing's origin, in meters."""

    rotation: float = 0.0
    """Rotation of the drawing around its origin, in degrees counter-clockwise."""

    calibration: Calibration | None = None
    blocks_as_points: tuple[str, ...] = ()
    """DXF: regular expressions of layers whose block references become points, with the
    block's `rotation` (degrees), `width` along its x axis and name (`block`), centred on its
    insertion line: door blocks for the `door` generator (ADR-0022). Others are exploded."""

    skip_hidden: bool = False
    """DXF: leave out what CAD does not show, entities on layers turned off or frozen and
    those flagged invisible. A block reference on a frozen layer goes whole; one on a layer
    turned off keeps what its block draws on other layers (ADR-0057)."""

    layers: LayerFilter | None = None
    """DXF: the layers to keep and to leave out. Entities on layer `0` inside a block take
    the reference's layer; a block reference on a layer left out goes whole, without being
    exploded (ADR-0057)."""

    blocks: tuple[BlockRule, ...] = ()
    """DXF: what becomes of block references, by block name; the first rule matching wins.
    `blocks_as_points` applies to the references no rule names (ADR-0057)."""

    crop: tuple[Vec2, ...] | None = None
    """DXF: two corners of a rectangle, or a polygon, in the drawing's own coordinates and
    units, so that it stays on the same part of the drawing however it is placed. What lies
    outside is left out; what crosses it is cut (ADR-0057)."""

    merge: bool = False
    """DXF: join the lines of a layer that share an end, to the millimetre, into
    polylines; a chain that closes becomes a polygon (ADR-0057)."""

    simplify: PositiveFloat | None = None
    """DXF: remove the vertices of lines and polygons within this distance (metres) of the
    rest (Douglas-Peucker), keeping polygons valid (ADR-0057)."""

    min_size: PositiveFloat | None = None
    """DXF: lines and polygons that fit in a square of this side (metres) are left out.
    Points are kept (ADR-0057)."""

    @field_validator("blocks_as_points")
    @classmethod
    def _patterns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in value:
            try:
                compile_pattern(pattern)
            except PatternError as error:
                raise ValueError(f"invalid regular expression {pattern!r}: {error}") from None
        return value

    @field_validator("crop")
    @classmethod
    def _crop(cls, value: tuple[Vec2, ...] | None) -> tuple[Vec2, ...] | None:
        if value is not None and _crop_polygon(value) is None:
            raise ValueError(
                "a crop is two corners differing in x and y, or a polygon of three points or "
                "more that does not cross itself"
            )
        return value

    @property
    def crop_polygon(self) -> shapely.Polygon | None:
        """`crop` as a polygon, in the drawing's coordinates."""
        return _crop_polygon(self.crop) if self.crop is not None else None

    @field_validator("file")
    @classmethod
    def _relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError("source files are referenced by a relative path inside the site")
        return path.as_posix()

    @property
    def extension(self) -> str:
        return PurePosixPath(self.file).suffix.lower().lstrip(".")


def _crop_polygon(points: tuple[Vec2, ...]) -> shapely.Polygon | None:
    if len(points) == 2:
        (x0, y0), (x1, y1) = points
        if x0 == x1 or y0 == y1:
            return None
        return shapely.box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if len(points) < 3:
        return None
    polygon = shapely.Polygon(points)
    return polygon if polygon.is_valid and polygon.area > 0 else None


class FloorSpec(ManifestModel):
    id: FloorId
    name: str | None = None
    elevation: float = 0.0
    height: PositiveFloat | None = None
    """Metres from this floor to the one above it: walls drawn `to_storey` reach it
    (ADR-0062). Without it, the gap to the next floor up."""

    slab: NonNegativeFloat | None = None
    """Metres of the slab under this floor's level, under its buildings' floors (iteration
    19); 0.25 when it does not say. The storey's height stays from floor to floor."""

    sources: tuple[SourceSpec, ...] = ()
    """Drawings and the sketch; a floor drawn from scratch starts without any."""

    suppress: tuple[Identifier, ...] = ()
    """Ids of primitives to leave out, e.g. CAD elements redrawn in the sketch (ADR-0016)."""


class LayerRule(ManifestModel):
    match: str
    """Regular expression searched in the layer name; named groups become parameters.
    RE2 syntax: no lookaround or backreferences (`floormesh.mapping.patterns`)."""

    generator: str
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("match")
    @classmethod
    def _valid_pattern(cls, value: str) -> str:
        if len(value) > MAX_PATTERN_LENGTH:
            raise ValueError(f"pattern longer than {MAX_PATTERN_LENGTH} characters")
        try:
            compile_pattern(value)
        except PatternError as error:
            raise ValueError(f"invalid regular expression: {error}") from None
        return value

    def search(self, layer: str) -> dict[str, Any] | None:
        """Parameters for `layer` (rule params plus named groups), or `None` if no match."""
        found = compile_pattern(self.match).search(layer)
        if found is None:
            return None
        groups = {name: value for name, value in found.groupdict().items() if value is not None}
        return {**self.params, **groups}


class WallType(ManifestModel):
    """A kind of wall (ADR-0062): what walls of this `type` are, unless a wall says otherwise.
    Changing it changes them. Built in (`floormesh.mapping.wall_types`), or a map's own."""

    id: Identifier
    name: str = Field(min_length=1, max_length=80)
    thickness: PositiveFloat
    height: PositiveFloat | None = None
    """Metres, where the type does not go up to the floor above."""

    to_storey: bool = False
    side: Literal["inside", "centre", "outside"] = "centre"
    """Where the Wall tool puts walls of the type on their line, unless told otherwise: a
    default for drawing only, as walls keep their side."""

    color: Color | None = None
    keep_whole: bool = False
    """Never cut down when a view looks into a building (iteration 19): glass, fences."""

    always_low: bool = False
    """Always cut down to the plinth when a view looks into a building (iteration 19)."""

    finish: Literal["brick"] | None = None
    """What its faces show (bricks), on the faces a wall's `finish_on` says."""

    opacity: float | None = Field(default=None, gt=0, le=1)
    """How much of its walls hides what is behind them, 1 (the default) all: glass less."""

    @model_validator(mode="after")
    def _one_way_to_cut(self) -> Self:
        if self.keep_whole and self.always_low:
            raise ValueError(f"wall type {self.id!r}: never cut down and always low at once")
        return self


type ProfileKind = Literal["person", "vehicle"]

PERSON_SPEED = 1.2
"""Metres a second people walk on the level (ADR-0065)."""

PERSON_REACH = 0.4
"""How far from walls and racks people's routes keep, metres (ADR-0028)."""

VEHICLE_SPEED = 1.0
VEHICLE_SLOPE = 0.05
VEHICLE_CLEARANCE = 0.1
VEHICLE_LANES: tuple[str, ...] = ("agv",)

ZoneTypes = Annotated[tuple[Annotated[str, Field(min_length=1)], ...], Field(min_length=1)]
"""Types of zone, at least one."""


class Profile(ManifestModel):
    """How someone or something gets about a map (iteration 21, ADR-0066). People walk
    where people walk (walkways and amenities), by stairs unless they cannot; vehicles go
    along their lanes, never by stairs, up and down ramps no steeper than they climb, and
    into the elevators they fit. What it does not say comes from its kind."""

    id: Identifier
    name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: ProfileKind = "vehicle"
    speed: PositiveFloat | None = None
    """Metres a second on the level: `PERSON_SPEED` for people, `VEHICLE_SPEED` for
    vehicles when it does not say."""

    max_slope: float | None = Field(default=None, gt=0, le=1)
    """The steepest ramp it goes up or down, a fraction (0.05 is 5 %): any for people,
    `VEHICLE_SLOPE` for vehicles when it does not say."""

    stairs: bool | None = None
    """Whether it takes stairs: people do unless it says not, vehicles never."""

    width: PositiveFloat | None = None
    """A vehicle's width, metres."""

    length: PositiveFloat | None = None
    """A vehicle's length, front to back, metres."""

    clearance: NonNegativeFloat | None = None
    """A vehicle's margin on each side, metres: from walls and racks, in an elevator's car
    and through its door (`VEHICLE_CLEARANCE`)."""

    lanes: ZoneTypes | None = None
    """The types of zone a vehicle goes on (`VEHICLE_LANES`); on a floor with none of
    them, wherever there is floor."""

    @model_validator(mode="after")
    def _as_its_kind(self) -> Self:
        if self.kind == "person":
            said = [
                name
                for name in ("width", "length", "clearance", "lanes")
                if getattr(self, name) is not None
            ]
            if said:
                raise ValueError(
                    f"profile {self.id!r}: people walk where people walk, "
                    f"so {', '.join(said)} is for vehicles"
                )
            return self
        if self.width is None or self.length is None:
            raise ValueError(f"profile {self.id!r}: a vehicle needs its width and length")
        if self.stairs:
            raise ValueError(f"profile {self.id!r}: vehicles do not take stairs")
        return self

    @property
    def pace(self) -> float:
        """Metres a second on the level."""
        if self.speed is not None:
            return self.speed
        return PERSON_SPEED if self.kind == "person" else VEHICLE_SPEED

    @property
    def steepest(self) -> float | None:
        """The steepest ramp it takes; `None`: any."""
        if self.max_slope is not None:
            return self.max_slope
        return None if self.kind == "person" else VEHICLE_SLOPE

    @property
    def takes_stairs(self) -> bool:
        return self.kind == "person" and self.stairs is not False

    @property
    def margin(self) -> float:
        """A vehicle's margin on each side; none for people."""
        if self.kind == "person":
            return 0.0
        return VEHICLE_CLEARANCE if self.clearance is None else self.clearance

    @property
    def reach(self) -> float:
        """How far from walls and racks its routes keep: as far as people's, or a vehicle's
        half width and its margin."""
        if self.kind == "person" or self.width is None:
            return PERSON_REACH
        return self.width / 2 + self.margin

    @property
    def goes_on(self) -> tuple[str, ...]:
        """The types of zone it goes on: walkways and amenities for people."""
        if self.kind == "person":
            return ("walkway", "amenity")
        return VEHICLE_LANES if self.lanes is None else self.lanes


class CheckOptions(ManifestModel):
    """What the draft's check looks at in 3D. Only warnings: they never block publishing."""

    clearance: bool = True
    """Report fixtures inside walls or racks, and racks going into walls or other racks."""

    min_headroom: NonNegativeFloat | None = 2.1
    """Metres of clear height under what is raised above the floor (a mezzanine, a wall
    or rack standing on one): less is reported. `null` turns the check off."""


class SiteManifest(ManifestModel):
    site: Identifier
    title: str | None = None
    floors: tuple[FloorSpec, ...] = Field(min_length=1)
    layer_rules: tuple[LayerRule, ...] = ()
    checks: CheckOptions = CheckOptions()
    wall_types: tuple[WallType, ...] = ()
    """The map's own kinds of walls, besides the built-in ones; one of the same id is the
    map's version of it."""

    profiles: tuple[Profile, ...] = ()
    """How its people and vehicles get about, besides the built-in `person` and
    `wheelchair` (`floormesh.mapping.profiles`); one of the same id is the map's version
    of it (ADR-0066)."""

    north: float | None = Field(default=None, ge=-360, le=360)
    """Where geographic north is on the plan, in degrees counter-clockwise from the site's
    `+y` axis (up on the plan); unknown without it. It orients what screens show and moves
    no coordinate (ADR-0059)."""

    @model_validator(mode="after")
    def _unique_floors(self) -> Self:
        ids = [floor.id for floor in self.floors]
        if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"duplicate floor id(s): {', '.join(duplicates)}")
        types = [kind.id for kind in self.wall_types]
        if duplicates := sorted({i for i in types if types.count(i) > 1}):
            raise ValueError(f"duplicate wall type(s): {', '.join(duplicates)}")
        profiles = [profile.id for profile in self.profiles]
        if duplicates := sorted({i for i in profiles if profiles.count(i) > 1}):
            raise ValueError(f"duplicate profile(s): {', '.join(duplicates)}")
        return self

    def storey_height(self, floor: FloorSpec) -> float | None:
        """How high `floor`'s storey is: its own `height`, else the gap to the next floor
        up; `None` for a top floor that does not say."""
        if floor.height is not None:
            return floor.height
        above = [f.elevation for f in self.floors if f.elevation > floor.elevation]
        return min(above) - floor.elevation if above else None

    @staticmethod
    def slab(floor: FloorSpec) -> float:
        """How thick the slab under `floor`'s level is (iteration 19)."""
        return DEFAULT_SLAB if floor.slab is None else floor.slab

    def ceiling(self, floor: FloorSpec) -> float | None:
        """How high above `floor` its buildings' ceilings are: under the slab of the floor
        above, or as high as its storey when that is lower or the top; `None` when the
        storey's height is not known, or no ceiling is left under the slab above."""
        storey = self.storey_height(floor)
        if storey is None:
            return None
        above = [f for f in self.floors if f.elevation > floor.elevation]
        if above:
            up = min(above, key=lambda f: f.elevation)
            storey = min(storey, up.elevation - floor.elevation - self.slab(up))
        return round(storey, 6) if storey > 0 else None

    def rule_for(self, layer: str) -> tuple[LayerRule, dict[str, Any]] | None:
        """The first rule matching the layer, with its parameters."""
        for rule in self.layer_rules:
            params = rule.search(layer)
            if params is not None:
                return rule, params
        return None

    @property
    def files(self) -> list[str]:
        return sorted({source.file for floor in self.floors for source in floor.sources})

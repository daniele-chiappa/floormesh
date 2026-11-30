"""What a shape is drawn as (the editor's "Draw as"): a layer, a generator and the
properties new shapes start with. Defined here; the editor reads them from
`contracts/presets.json`, which `python -m floormesh.contracts` writes."""

from collections.abc import Mapping
from typing import Any, Final, Literal

from pydantic import Field, JsonValue

from floormesh.core.model import ContractModel
from floormesh.core.types import Color
from floormesh.editing.sources import DEFAULT_LAYER_RULES
from floormesh.mapping.generators.builtin import FLOOR_USES
from floormesh.mapping.manifest import VEHICLE_CLEARANCE, Profile, WallType
from floormesh.mapping.primitives import Pattern
from floormesh.mapping.profiles import BUILT_IN as PROFILES
from floormesh.mapping.sketch import SketchGeometry
from floormesh.mapping.wall_types import BUILT_IN

type DrawKind = Literal["polygon", "line", "point"]

ZONE_TYPES: Final = (
    "danger",
    "picking",
    "charging",
    "storage",
    "office",
    # Where vehicles and robots go (ADR-0062): often a copy of floors united.
    "agv",
    "robot",
    # Walking routes (ADR-0028): where people walk, and the places they walk to.
    "walkway",
    "amenity",
)


class Preset(ContractModel):
    id: str
    label: str
    layer: str
    generator: str
    kinds: tuple[DrawKind, ...]
    """The shapes it accepts."""

    properties: dict[str, JsonValue] = Field(default_factory=dict)
    """What new shapes start with."""


class FloorUse(ContractModel):
    """A use a floor is drawn after (ADR-0062): a building's area outside its walls."""

    id: str
    color: Color
    pattern: Pattern | None = None


class Presets(ContractModel):
    """`contracts/presets.json`: what the editor and agents draw shapes as, and what a new
    manifest's layers become."""

    zone_types: tuple[str, ...]
    wall_types: tuple[WallType, ...]
    """The built-in kinds of walls (ADR-0062); a map adds its own in its manifest."""

    profiles: tuple[Profile, ...]
    """The built-in ways of getting about (ADR-0066), `person` and `wheelchair`; a map adds
    its vehicles in its manifest."""

    vehicle_clearance: float = VEHICLE_CLEARANCE
    """A vehicle's margin on each side when its profile does not say (metres)."""

    floor_uses: tuple[FloorUse, ...]
    """The uses a floor is coloured after (`lawn`, `courtyard`...); any other is a floor."""

    presets: tuple[Preset, ...]
    layer_rules: tuple[dict[str, JsonValue], ...]


PRESETS: Final = (
    Preset(id="floor", label="Floor", layer="floor", generator="floor", kinds=("polygon",)),
    Preset(
        id="walls", label="Walls", layer="walls", generator="wall", kinds=("line", "polygon"),
        properties={"height": 3, "thickness": 0.2},
    ),
    # Buildings drawn by their walls (ADR-0062): a building's floor, and the lines that part
    # its rooms where no wall does.
    Preset(
        id="buildings", label="Buildings", layer="buildings", generator="building",
        kinds=("polygon",),
    ),
    Preset(
        id="room-separations", label="Room separations", layer="rooms", generator="separation",
        kinds=("line",),
    ),
    # A building's areas outside its walls: floors of a use, with `building` set to go with it.
    Preset(
        id="outdoor", label="Outdoor area", layer="outdoor", generator="floor",
        kinds=("polygon",), properties={"use": "courtyard"},
    ),
    Preset(
        id="lawn", label="Lawn", layer="outdoor", generator="floor", kinds=("polygon",),
        properties={"use": "lawn"},
    ),
    Preset(
        id="racks", label="Racks", layer="racks", generator="rack", kinds=("polygon", "line"),
        properties={"levels": 1},
    ),
    *(
        Preset(
            id=f"zone:{type_}", label=f"Zone: {type_}", layer=f"zone:{type_}", generator="zone",
            kinds=("polygon",), properties={"type": type_},
        )
        for type_ in ZONE_TYPES
    ),
    Preset(
        id="fixtures", label="Fixtures", layer="fixtures", generator="fixture", kinds=("point",)
    ),
    # Storage locations drawn by hand (ADR-0040): on the floor, a loading bay.
    Preset(
        id="locations", label="Locations", layer="locations", generator="location",
        kinds=("polygon", "point"),
    ),
    # Cable trays (ADR-0021): cables run in them, hidden unless one of them is selected.
    Preset(
        id="trays", label="Cable trays", layer="trays", generator="tray", kinds=("line",),
        properties={"width": 0.3, "base_z": 3},
    ),
    # Doors, gates, sectional doors and windows (ADR-0022): drawn jamb to jamb on a wall,
    # left to right seen from their front, where swinging leaves open.
    *(
        Preset(id=id_, label=label, layer="openings", generator=generator, kinds=("line", "point"))
        for id_, label, generator in (
            ("doors", "Doors", "door"),
            ("gates", "Gates", "gate"),
            ("sectional-doors", "Sectional doors", "sectional-door"),
            ("windows", "Windows", "window"),
        )
    ),
    # Stairs, ramps and elevators (ADR-0064): drawn on the floor they start from, they reach
    # the next floor up unless they say `to`; stairs and ramps by their walking line.
    Preset(
        id="stairs", label="Stairs", layer="stairs", generator="stairs", kinds=("line",),
        properties={"width": 1.2},
    ),
    Preset(
        id="ramps", label="Ramps", layer="ramps", generator="ramp", kinds=("line",),
        properties={"width": 1.5},
    ),
    Preset(
        id="elevators", label="Elevators", layer="elevators", generator="elevator",
        kinds=("polygon",),
    ),
    Preset(
        id="markings", label="Lines and markings", layer="markings", generator="passthrough",
        kinds=("line", "polygon"),
    ),
)  # fmt: skip

BY_ID: Final = {preset.id: preset for preset in PRESETS}


def kind_of(geometry: SketchGeometry) -> DrawKind:
    return {"Polygon": "polygon", "LineString": "line", "Point": "point"}[geometry.type]  # type: ignore[return-value]


def new_shape(preset: Preset) -> dict[str, Any]:
    """The properties of a shape drawn as `preset`."""
    return {"layer": preset.layer, "generator": preset.generator, **preset.properties}


def drawn_as(properties: Mapping[str, Any], preset: Preset) -> dict[str, Any]:
    """A shape drawn as another preset: what the former generator read goes, its id and
    name stay."""
    kept = {key: properties[key] for key in ("id", "name") if properties.get(key)}
    return {**kept, **new_shape(preset)}


def all_presets() -> Presets:
    return Presets(
        zone_types=ZONE_TYPES,
        wall_types=BUILT_IN,
        profiles=PROFILES,
        floor_uses=tuple(
            FloorUse(id=use, color=color, pattern=pattern)
            for use, (color, pattern) in FLOOR_USES.items()
        ),
        presets=PRESETS,
        layer_rules=DEFAULT_LAYER_RULES,
    )

"""A floor scene's storage locations (ADR-0040): its racks' slots with codes, and the
locations drawn by hand, each with its outline and height."""

import math
from collections.abc import Iterator

from floormesh.core.geometry import Vec2
from floormesh.core.locations import Location
from floormesh.mapping.primitives import ExtrusionPrimitive, PolygonPrimitive
from floormesh.mapping.racks import RackStructure, slot_index
from floormesh.mapping.scene import FloorScene


def locations_of(scene: FloorScene, map_slug: str) -> Iterator[Location]:
    """Every location of a floor, slot by slot along each rack, then those drawn by hand."""
    for primitive in scene.primitives:
        if isinstance(primitive, ExtrusionPrimitive) and primitive.kind == "rack":
            raw = primitive.properties.get("structure")
            if isinstance(raw, dict):
                yield from _slots(primitive, RackStructure.model_validate(raw), map_slug)
        elif isinstance(primitive, PolygonPrimitive) and primitive.kind == "location":
            code = primitive.properties.get("code")
            if not isinstance(code, str) or not code:
                continue
            yield Location(
                code=code,
                map=map_slug,
                floor=primitive.floor,
                source=primitive.id,
                footprint=primitive.shape,
                base=_number(primitive.properties.get("base_z")),
                height=_number(primitive.properties.get("height")),
            )


def _slots(rack: ExtrusionPrimitive, s: RackStructure, map_slug: str) -> Iterator[Location]:
    if not s.codes:
        return
    bay_width = s.length / s.bays
    slot_width = bay_width / s.slots
    side_depth = s.depth / s.sides
    tops = (*s.levels[1:], rack.height)
    for side in range(s.sides):
        for bay in range(s.bays):
            for level, bottom in enumerate(s.levels):
                for slot in range(s.slots):
                    code = s.codes[slot_index(s, bay, level, slot, side)]
                    if not code:
                        continue
                    u = bay * bay_width + slot * slot_width
                    v = side * side_depth
                    yield Location(
                        code=code,
                        map=map_slug,
                        floor=rack.floor,
                        source=rack.id,
                        bay=bay + 1,
                        level=level + 1,
                        slot=slot + 1,
                        side=side + 1,
                        footprint=(
                            _at(s, u, v),
                            _at(s, u + slot_width, v),
                            _at(s, u + slot_width, v + side_depth),
                            _at(s, u, v + side_depth),
                        ),
                        base=round(rack.base_z + bottom, 3),
                        height=round(tops[level] - bottom, 3),
                    )


def _at(s: RackStructure, u: float, v: float) -> Vec2:
    """The site point `u` metres along a rack's run and `v` to its left."""
    ux, uy = math.cos(s.theta), math.sin(s.theta)
    return (
        round(s.origin[0] + ux * u - uy * v, 3) + 0.0,
        round(s.origin[1] + uy * u + ux * v, 3) + 0.0,
    )


def _number(value: object) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0

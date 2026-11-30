"""Places: zones in a tree (ADR-0025).

A zone with a `level` (a free label: `department`, `work_centre`, after
ISA-95) is a place. Its `parent` is the zone it names, or else the smallest
place of its floor that contains it: drawing work centres inside a department
is enough. Zones without a level stay out of the tree unless they name a
parent.

The builder resolves the tree once per floor and writes each zone's parent
into its properties, so that the scene says it, with a warning for each
parent it cannot keep: not a zone of the floor, a cycle, deeper than
`MAX_DEPTH`. A place reaching outside the parent it names keeps it, with a
warning.
"""

from collections.abc import Sequence
from typing import Final

import shapely

from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.primitives import PolygonPrimitive, Primitive

MAX_DEPTH: Final = 6
"""Levels of places below a root: site, area, department, work centre, work unit..."""

INSIDE: Final = 0.99
"""Share of a place's area that must lie in another for that one to contain it."""


def _parent_of(zone: PolygonPrimitive) -> str | None:
    parent = zone.properties.get("parent")
    return parent if isinstance(parent, str) and parent else None


def _is_place(zone: PolygonPrimitive) -> bool:
    return isinstance(zone.properties.get("level"), str)


def place_tree(primitives: Sequence[Primitive], warnings: list[str]) -> list[Primitive]:
    """The primitives, with each zone's parent resolved (in its properties)."""
    zones = [p for p in primitives if isinstance(p, PolygonPrimitive) and p.kind == "zone"]
    if not zones:
        return list(primitives)
    by_id = {z.id: z for z in zones}
    areas = {z.id: shapely.Polygon(z.shape) for z in zones}
    parents: dict[str, str | None] = {}
    named: set[str] = set()
    for zone in zones:
        parent = _parent_of(zone)
        if parent is not None:
            if parent == zone.id or parent not in by_id:
                warnings.append(
                    WARNINGS.say("build.zone.parentMissing", zone=zone.id, parent=parent).warned()
                )
                parents[zone.id] = None
            else:
                parents[zone.id] = parent
                named.add(zone.id)
        elif _is_place(zone):
            parents[zone.id] = _container(zone, zones, areas)
        else:
            parents[zone.id] = None
    _cut_cycles(parents, warnings)
    _cut_depth(parents, warnings)
    for child in sorted(named):
        parent = parents[child]
        if parent is None:
            continue
        area = areas[child].area
        outside = areas[child].difference(areas[parent]).area
        if area > 0 and outside / area > 1 - INSIDE:
            warnings.append(
                WARNINGS.say("build.zone.outsideParent", zone=child, parent=parent).warned()
            )
    result: list[Primitive] = []
    for primitive in primitives:
        if isinstance(primitive, PolygonPrimitive) and primitive.id in parents:
            properties = {k: v for k, v in primitive.properties.items() if k != "parent"}
            if (parent := parents[primitive.id]) is not None:
                properties["parent"] = parent
            if properties != primitive.properties:
                primitive = primitive.model_copy(update={"properties": properties})
        result.append(primitive)
    return result


def _container(
    zone: PolygonPrimitive,
    zones: Sequence[PolygonPrimitive],
    areas: dict[str, shapely.Polygon],
) -> str | None:
    """The smallest other place containing `zone`, if any."""
    own = areas[zone.id]
    if own.area <= 0:
        return None
    around = [
        other
        for other in zones
        if other.id != zone.id
        and _is_place(other)
        and areas[other.id].area > own.area
        and own.intersection(areas[other.id]).area / own.area >= INSIDE
    ]
    return min(around, key=lambda other: areas[other.id].area).id if around else None


def _cut_cycles(parents: dict[str, str | None], warnings: list[str]) -> None:
    for start in sorted(parents):
        seen = [start]
        at = parents[start]
        while at is not None:
            if at in seen:
                # `seen[-1]` names a zone already on its way up: that link goes.
                warnings.append(
                    WARNINGS.say("build.zone.parentCycle", zone=seen[-1], parent=at).warned()
                )
                parents[seen[-1]] = None
                break
            seen.append(at)
            at = parents[at]


def _cut_depth(parents: dict[str, str | None], warnings: list[str]) -> None:
    def depth(zone: str) -> int:
        levels = 0
        at = parents[zone]
        while at is not None:
            levels += 1
            at = parents[at]
        return levels

    for zone in sorted(parents, key=depth):
        if depth(zone) > MAX_DEPTH:
            warnings.append(WARNINGS.say("build.zone.tooDeep", zone=zone, max=MAX_DEPTH).warned())
            parents[zone] = None

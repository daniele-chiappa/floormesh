"""Questions asked of a floor's scene: what it holds by kind and layer, what lies in a box
or near a point, and what holds a point. The MCP server's tools ask them (ADR-0060).

A `FloorIndex` is made once for a scene: the box of each primitive in arrays, its
outline as a shapely geometry the first time a question needs it.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Final

import numpy as np
import shapely
from pydantic import JsonValue

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    InstancesPrimitive,
    ModelPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)
from floormesh.mapping.scene import FloorScene

type Box = tuple[float, float, float, float]
"""`(min x, min y, max x, max y)`, in site metres."""

SUMMARY_PROPERTIES: Final = 6
"""Properties an element's summary carries at most: those with a number, a word or a flag."""

SUMMARY_TEXT: Final = 120
"""Characters of a property's text in a summary."""


class ElementSummary(ContractModel):
    """What a list says of an element of the scene; its whole geometry is asked by id."""

    id: str
    kind: str
    layer: str
    type: str
    """How it is drawn: `polygon`, `extrusion`, `polyline`, `instances`, `model`, `opening`."""

    name: str | None = None
    center: Vec2
    """The middle of its box."""

    box: Box
    properties: dict[str, JsonValue]
    """A few of its properties: numbers, flags and short texts."""


def _mm(value: float) -> float:
    return round(value, 3)


class FloorIndex:
    def __init__(self, scene: FloorScene) -> None:
        self.scene = scene
        self.primitives = scene.primitives
        self.boxes = np.array([_box(p) for p in self.primitives], dtype=float).reshape(-1, 4)
        self.kinds = np.array([p.kind for p in self.primitives], dtype=object)
        self.layers = np.array([p.layer for p in self.primitives], dtype=object)
        self._pads = [
            p.width / 2 if isinstance(p, PolylinePrimitive) else 0.0 for p in self.primitives
        ]
        """A line's half width: what it reaches beyond its geometry."""
        self._by_id: dict[str, int] = {}
        for index, primitive in enumerate(self.primitives):
            self._by_id.setdefault(primitive.id, index)
        self._geometries: dict[int, shapely.Geometry] = {}

    def __len__(self) -> int:
        return len(self.primitives)

    def find(self, element_id: str) -> Primitive | None:
        index = self._by_id.get(element_id)
        return self.primitives[index] if index is not None else None

    def counts(self) -> tuple[dict[str, int], dict[str, int]]:
        """Primitives by kind and by layer, the most numerous first."""
        return _counted(self.kinds), _counted(self.layers)

    def summary(self, index: int) -> ElementSummary:
        primitive = self.primitives[index]
        min_x, min_y, max_x, max_y = (float(v) for v in self.boxes[index])
        name = primitive.properties.get("name")
        return ElementSummary(
            id=primitive.id,
            kind=primitive.kind,
            layer=primitive.layer,
            type=primitive.type,
            name=name[:SUMMARY_TEXT] if isinstance(name, str) else None,
            center=(_mm((min_x + max_x) / 2), _mm((min_y + max_y) / 2)),
            box=(_mm(min_x), _mm(min_y), _mm(max_x), _mm(max_y)),
            properties=_scalars(primitive.properties),
        )

    def select(
        self,
        *,
        kinds: Iterable[str] = (),
        layers: Iterable[str] = (),
        name: str | None = None,
        within: Box | None = None,
        near: tuple[Vec2, float] | None = None,
    ) -> list[int]:
        """The primitives of these kinds and layers (any, when none are given), whose name or
        id holds `name` (any case), touching the box `within`, within a distance of a point:
        in the scene's order, or the nearest first."""
        mask = np.ones(len(self), dtype=bool)
        if wanted := set(kinds):
            mask &= np.isin(self.kinds, list(wanted))
        if wanted := set(layers):
            mask &= np.isin(self.layers, list(wanted))
        if within is not None:
            mask &= self._touching(within)
        if near is not None:
            (x, y), radius = near
            mask &= self._touching((x - radius, y - radius, x + radius, y + radius))
        indices = [int(i) for i in np.flatnonzero(mask)]
        if name:
            wanted_name = name.casefold()
            indices = [i for i in indices if wanted_name in _label(self.primitives[i])]
        if within is not None:
            box = shapely.box(*within)
            indices = [i for i in indices if self._distance(i, box) <= 0.0]
        if near is not None:
            (x, y), radius = near
            point = shapely.Point(x, y)
            distances = [(self._distance(i, point), i) for i in indices]
            indices = [i for d, i in sorted(distances) if d <= radius]
        return indices

    def distance(self, index: int, point: Vec2) -> float:
        return self._distance(index, shapely.Point(*point))

    def containing(self, point: Vec2) -> list[int]:
        """The outlines (polygons and extrusions) the point is on or inside, holes left out:
        the smallest first, the most particular place."""
        x, y = point
        boxes = self.boxes
        candidates = np.flatnonzero(
            (boxes[:, 0] <= x) & (boxes[:, 2] >= x) & (boxes[:, 1] <= y) & (boxes[:, 3] >= y)
        )
        found: list[tuple[float, int]] = []
        target = shapely.Point(x, y)
        for i in (int(c) for c in candidates):
            if not isinstance(self.primitives[i], PolygonPrimitive | ExtrusionPrimitive):
                continue
            geometry = self._geometry(i)
            if shapely.covers(geometry, target):
                found.append((float(shapely.area(geometry)), i))
        return [i for _, i in sorted(found)]

    def _touching(self, box: Box) -> np.ndarray:
        min_x, min_y, max_x, max_y = box
        b = self.boxes
        result: np.ndarray = (
            (b[:, 0] <= max_x) & (b[:, 2] >= min_x) & (b[:, 1] <= max_y) & (b[:, 3] >= min_y)
        )
        return result

    def _distance(self, index: int, other: shapely.Geometry) -> float:
        reach = float(shapely.distance(self._geometry(index), other)) - self._pads[index]
        return max(reach, 0.0)

    def _geometry(self, index: int) -> shapely.Geometry:
        geometry = self._geometries.get(index)
        if geometry is None:
            geometry = _geometry(self.primitives[index])
            self._geometries[index] = geometry
        return geometry


def _label(primitive: Primitive) -> str:
    name = primitive.properties.get("name")
    return f"{primitive.id}\n{name if isinstance(name, str) else ''}".casefold()


def _counted(values: np.ndarray) -> dict[str, int]:
    return dict(Counter(str(v) for v in values).most_common())


def _scalars(properties: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    kept: dict[str, JsonValue] = {}
    for key, value in properties.items():
        if len(kept) == SUMMARY_PROPERTIES:
            break
        if key == "name":
            continue
        if isinstance(value, str):
            kept[key] = value[:SUMMARY_TEXT]
        elif isinstance(value, bool | int) or (isinstance(value, float) and math.isfinite(value)):
            kept[key] = value
    return kept


def _points(primitive: Primitive) -> list[Vec2]:
    match primitive:
        case PolygonPrimitive() | ExtrusionPrimitive():
            return list(primitive.shape)
        case PolylinePrimitive():
            return list(primitive.points)
        case InstancesPrimitive():
            return [(t.translation[0], t.translation[1]) for t in primitive.transforms]
        case ModelPrimitive():
            return [(primitive.transform.translation[0], primitive.transform.translation[1])]
        case OpeningPrimitive():
            return opening_outline(primitive)
    return []  # pragma: no cover - every type is matched


def _box(primitive: Primitive) -> Box:
    points = _points(primitive)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    pad = primitive.width / 2 if isinstance(primitive, PolylinePrimitive) else 0.0
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def opening_outline(opening: OpeningPrimitive) -> list[Vec2]:
    cx, cy = opening.center
    ux, uy = math.cos(opening.theta), math.sin(opening.theta)
    w, d = opening.width / 2, opening.depth / 2
    return [
        (cx + ux * a - uy * b, cy + uy * a + ux * b)
        for a, b in ((-w, -d), (w, -d), (w, d), (-w, d))
    ]


def _geometry(primitive: Primitive) -> shapely.Geometry:
    match primitive:
        case PolygonPrimitive() | ExtrusionPrimitive():
            return shapely.Polygon(primitive.shape, primitive.holes)
        case PolylinePrimitive():
            points = list(primitive.points)
            if primitive.closed:
                points.append(points[0])
            return shapely.LineString(points)  # its width is the index's pad
        case OpeningPrimitive():
            return shapely.Polygon(opening_outline(primitive))
    points = _points(primitive)
    return shapely.MultiPoint(points) if len(points) > 1 else shapely.Point(*points[0])

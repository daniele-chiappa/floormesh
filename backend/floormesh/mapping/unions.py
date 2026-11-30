"""Areas united into zones of a use (ADR-0062): where AGVs, people or robots go.

Rooms, floors, buildings and zones, of one building or several, united into a copy as zones
of a `use`: the walls between them are bridged up to `gap` thick (a mitred closing), so that
three offices side by side make one zone; pieces that stay apart make a zone each, the
name given numbered (`AGV 1`, `AGV 2`). The zones are copies: they do not follow the areas
afterwards. Holes stay holes (a courtyard).

What the editor asks (`POST …/union`, storing nothing) and agents do (`zone_from_union`).
"""

import math
from collections.abc import Sequence
from typing import Final

import shapely
from pydantic import Field, field_validator

from floormesh.core.model import ContractModel
from floormesh.core.types import Kind
from floormesh.mapping.importers.geojson import geometry_of
from floormesh.mapping.sketch import SketchFeature

DEFAULT_GAP: Final = 0.5
"""Metres: the thickest wall bridged between the areas united."""

_GRID: Final = 1e-6
_PLACES: Final = 4


class UnionRequest(ContractModel):
    """Areas to unite, as the editor has them now: closed outlines (rooms, floors,
    buildings, zones)."""

    features: tuple[SketchFeature, ...] = Field(min_length=1, max_length=5_000)
    use: Kind
    """What the zones are for: `agv`, `walkway` (people), `robot`, any type of zone;
    lower-cased."""

    @field_validator("use", mode="before")
    @classmethod
    def _lower_case(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    name: str | None = Field(default=None, max_length=190)
    gap: float = Field(default=DEFAULT_GAP, ge=0, le=5)
    """Metres: the thickest wall bridged between the areas."""


class UnionResult(ContractModel):
    zones: tuple[SketchFeature, ...]
    """The zones, the largest first, without ids: the editor and agents give them theirs."""


class UnionError(ValueError):
    """An area is no closed outline, or nothing is left of them."""


def zone_from_union(
    features: Sequence[SketchFeature], use: str, name: str | None = None, gap: float = DEFAULT_GAP
) -> UnionResult:
    """The zones of `use` the areas make, united, the walls between them bridged."""
    areas = []
    for feature in features:
        if feature.geometry.type != "Polygon":
            raise UnionError(f"{feature.properties.id or 'a feature'} is no area: unite outlines")
        areas.append(geometry_of(feature))
    united = shapely.union_all(areas, grid_size=_GRID)
    if gap > 0:
        bridged = united.buffer(gap / 2, join_style="mitre").buffer(-gap / 2, join_style="mitre")
        united = shapely.union(bridged, united, grid_size=_GRID)
    pieces = sorted(
        (p for p in shapely.get_parts(united) if isinstance(p, shapely.Polygon) and p.area > 0),
        key=lambda p: (-round(p.area, 6), p.bounds[0], p.bounds[1]),
    )
    if not pieces:
        raise UnionError("the areas make nothing to unite")
    zones = []
    for n, piece in enumerate(pieces, start=1):
        label = name if not name or len(pieces) == 1 else f"{name} {n}"
        properties = {
            "layer": f"zone:{use}", "generator": "zone", "type": use,
            **({"name": label} if label else {}),
        }  # fmt: skip
        zones.append(
            SketchFeature.model_validate({"geometry": _polygon(piece), "properties": properties})
        )
    return UnionResult(zones=tuple(zones))


def _polygon(polygon: shapely.Polygon) -> dict[str, object]:
    """A polygon as GeoJSON, a tenth of a millimetre, without vertices along its edges."""
    simple = polygon.simplify(0)
    if isinstance(simple, shapely.Polygon) and not simple.is_empty:
        polygon = simple
    rings = [polygon.exterior, *polygon.interiors]
    return {
        "type": "Polygon",
        "coordinates": [[[_rounded(x), _rounded(y)] for x, y, *_ in ring.coords] for ring in rings],
    }


def _rounded(value: float) -> float:
    scale = 10**_PLACES
    return math.floor(value * scale + 0.5) / scale + 0.0

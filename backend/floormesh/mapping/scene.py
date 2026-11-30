"""Per-floor scene description, the main map contract (`scene.json`)."""

from typing import Literal, Self

from pydantic import model_validator

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier
from floormesh.mapping.primitives import Primitive

DEFAULT_SLAB = 0.25
"""Metres of the slab under a floor's level, when the manifest does not say (iteration 19)."""


class Bounds(ContractModel):
    """Axis-aligned bounding box on the floor plane, in meters."""

    min: Vec2
    max: Vec2

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min[0] > self.max[0] or self.min[1] > self.max[1]:
            raise ValueError("bounds min must not exceed max")
        return self


class FloorInfo(ContractModel):
    id: FloorId
    name: str | None = None
    elevation: float = 0.0
    """Height of the floor level in meters; entity and primitive heights are relative to it."""

    height: float | None = None
    """How high its storey is, metres: the manifest's `height`, else the gap to the floor
    above; `null` for a top floor that does not say (iteration 19)."""

    slab: float = DEFAULT_SLAB
    """Metres of the slab under its level, its buildings' floors' (iteration 19)."""

    ceiling: float | None = None
    """Metres above it of its buildings' ceilings: under the slab of the floor above, or as
    high as its storey; `null` when its storey's height is not known (iteration 19)."""


class FloorScene(ContractModel):
    """Everything a client needs to draw the static map of one floor."""

    schema_version: Literal[1] = 1
    site: Identifier
    """Id of the map (site) the floor belongs to."""

    floor: FloorInfo
    bounds: Bounds
    north: float | None = None
    """Where geographic north is on the plan, in radians counter-clockwise from `+y`, in
    `(-π, π]`; `null` when the site's manifest does not say (ADR-0059)."""

    primitives: tuple[Primitive, ...] = ()

    @model_validator(mode="after")
    def _consistent_primitives(self) -> Self:
        seen: set[str] = set()
        for primitive in self.primitives:
            if primitive.floor != self.floor.id:
                raise ValueError(
                    f"primitive {primitive.id!r} is on floor {primitive.floor!r}, "
                    f"not {self.floor.id!r}"
                )
            if primitive.id in seen:
                raise ValueError(f"duplicate primitive id {primitive.id!r}")
            seen.add(primitive.id)
        return self

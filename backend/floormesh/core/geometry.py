"""Vectors, orientation and angle helpers in the site frame (see ADR-0002).

The site frame is right-handed and z-up, in meters; angles are radians,
counter-clockwise seen from above, measured from `+x`.
"""

import math
from typing import Annotated, Any, Self

from pydantic import AfterValidator, Field, model_validator

from floormesh.core.model import ContractModel

# `type` aliases become named definitions in the JSON Schema, hence named
# types in generated clients, instead of being inlined at every use.
type Vec2 = tuple[float, float]
"""Point or vector on the floor plane, `(x, y)` in meters."""

type Vec3 = tuple[float, float, float]
"""Point or vector in the site frame, `(x, y, z)` in meters."""


def _open_ring(points: tuple[Vec2, ...]) -> tuple[Vec2, ...]:
    if len(points) > 1 and points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3:
        raise ValueError("a ring needs at least 3 distinct points")
    return points


type Ring = Annotated[tuple[Vec2, ...], Field(min_length=3), AfterValidator(_open_ring)]
"""Closed outline given as an open list of at least 3 points.

The first point is not repeated at the end; an explicitly closed ring is opened
on input.
"""

_MIN_QUATERNION_NORM = 1e-9


def normalize_angle(angle: float) -> float:
    """Map an angle in radians to the half-open interval `(-pi, pi]`."""
    wrapped = math.remainder(angle, math.tau)
    return math.pi if wrapped == -math.pi else wrapped


class Quaternion(ContractModel):
    """Unit quaternion `(x, y, z, w)` giving a full 3D attitude in the site frame.

    Inputs are normalized to unit length; a zero quaternion is rejected.
    """

    x: float
    y: float
    z: float
    w: float

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not all(k in data for k in "xyzw"):
            return data  # let field validation report the problem
        try:
            components = [float(data[k]) for k in "xyzw"]
        except (TypeError, ValueError):
            return data
        norm = math.sqrt(sum(c * c for c in components))
        if not (math.isfinite(norm) and norm > _MIN_QUATERNION_NORM):
            raise ValueError("quaternion must have a non-zero, finite norm")
        return {**data, **{k: c / norm for k, c in zip("xyzw", components, strict=True)}}

    def yaw(self) -> float:
        """Rotation about `+z` in radians, in `(-pi, pi]`."""
        siny_cosp = 2.0 * (self.w * self.z + self.x * self.y)
        cosy_cosp = 1.0 - 2.0 * (self.y * self.y + self.z * self.z)
        return normalize_angle(math.atan2(siny_cosp, cosy_cosp))

    @classmethod
    def from_yaw(cls, theta: float) -> Self:
        half = theta / 2.0
        return cls(x=0.0, y=0.0, z=math.sin(half), w=math.cos(half))

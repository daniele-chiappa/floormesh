"""Geometry extracted from source files, already in site meters (ADR-0002)."""

import math
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.geometry.base import BaseGeometry

type ShapeKind = Literal["polygon", "line", "point"]


@dataclass(frozen=True, slots=True)
class Shape:
    layer: str
    geometry: BaseGeometry
    """`Polygon`, `LineString` or `Point`, in site meters."""

    properties: dict[str, Any] = field(default_factory=dict)
    """`data-*` attributes (SVG) and similar metadata."""

    @property
    def kind(self) -> ShapeKind:
        if isinstance(self.geometry, shapely.Polygon):
            return "polygon"
        if isinstance(self.geometry, shapely.LineString):
            return "line"
        return "point"


class Affine2D:
    """2D affine transform `p' = A @ p + t`, used to bring drawings into the site frame."""

    def __init__(self, matrix: NDArray[np.float64] | None = None) -> None:
        self.matrix: NDArray[np.float64] = (
            np.eye(3) if matrix is None else np.asarray(matrix, dtype=np.float64)
        )

    @classmethod
    def from_parts(
        cls, *, scale: float = 1.0, rotation_deg: float = 0.0, offset: tuple[float, float] = (0, 0)
    ) -> "Affine2D":
        angle = math.radians(rotation_deg)
        c, s = math.cos(angle) * scale, math.sin(angle) * scale
        return cls(np.array([[c, -s, offset[0]], [s, c, offset[1]], [0.0, 0.0, 1.0]]))

    def then(self, other: "Affine2D") -> "Affine2D":
        """This transform followed by `other`."""
        return Affine2D(other.matrix @ self.matrix)

    def apply(self, geometry: BaseGeometry) -> BaseGeometry:
        a, b, xoff = self.matrix[0]
        d, e, yoff = self.matrix[1]
        return shapely.affinity.affine_transform(geometry, [a, b, d, e, xoff, yoff])

    def apply_all(self, geometries: NDArray[np.object_]) -> NDArray[np.object_]:
        """`apply` to 2D geometries, all at once: computed as shapely's affine transform
        computes each, the same floats."""
        a, b, xoff = self.matrix[0]
        d, e, yoff = self.matrix[1]

        def moved(coordinates: NDArray[np.float64]) -> NDArray[np.float64]:
            x, y = coordinates.T
            return np.stack([a * x + b * y + xoff, d * x + e * y + yoff]).T

        return np.asarray(shapely.transform(geometries, moved))

    def point(self, x: float, y: float) -> tuple[float, float]:
        px, py, _ = self.matrix @ np.array([x, y, 1.0])
        return float(px), float(py)

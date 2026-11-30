"""Sketches: what people draw on a floor, as GeoJSON in site metres (ADR-0016).

A sketch is one more source of a floor, next to its CAD files: it goes through
the same pipeline (importer → layer rules → generators), so drafts, previews,
publishing and rollback work as for any drawing. The editor writes one sketch
per floor, `sketch/<floor>.geojson`.

Coordinates are metres in the site frame (ADR-0002), never geographic: the
manifest's `units`, `offset` and `rotation` do not apply. Each feature's
`properties` say which layer it belongs to and may name its generator
directly, so what the editor draws never depends on the layer rules:

    {"type": "Feature",
     "geometry": {"type": "Polygon",
                  "coordinates": [[[26, 3], [34, 3], [34, 9], [26, 9], [26, 3]]]},
     "properties": {"layer": "zone:danger", "generator": "zone", "type": "danger",
                    "id": "press-area", "name": "Press area"}}

Points with a `widget` are fixtures: objects of the widget library placed on the
map (a fire extinguisher, a machine), versioned with the map.
"""

import json
from collections import Counter
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from floormesh.core.types import Identifier, LayerName, WidgetId

MAX_FEATURES: Final = 20_000
MAX_REPORTED_ERRORS: Final = 5
FIXTURES_LAYER: Final = "fixtures"

type SketchPosition = Annotated[list[float], Field(min_length=2, max_length=3)]
"""`[x, y]` or `[x, y, z]`, metres."""


def _finite(position: list[float]) -> list[float]:
    if any(value != value or value in (float("inf"), float("-inf")) for value in position):
        raise ValueError("coordinates must be finite numbers")
    return position


class _Geometry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PointGeometry(_Geometry):
    type: Literal["Point"]
    coordinates: SketchPosition

    @field_validator("coordinates")
    @classmethod
    def _check(cls, value: list[float]) -> list[float]:
        return _finite(value)


class LineStringGeometry(_Geometry):
    type: Literal["LineString"]
    coordinates: Annotated[list[SketchPosition], Field(min_length=2)]

    @field_validator("coordinates")
    @classmethod
    def _check(cls, value: list[list[float]]) -> list[list[float]]:
        return [_finite(p) for p in value]


class PolygonGeometry(_Geometry):
    type: Literal["Polygon"]
    coordinates: Annotated[
        list[Annotated[list[SketchPosition], Field(min_length=4)]], Field(min_length=1)
    ]
    """The outline, then holes; each ring closed (its last position repeats the first)."""

    @field_validator("coordinates")
    @classmethod
    def _closed(cls, rings: list[list[list[float]]]) -> list[list[list[float]]]:
        for ring in rings:
            for position in ring:
                _finite(position)
            if ring[0][:2] != ring[-1][:2]:
                raise ValueError("polygon rings must be closed: repeat the first position")
        return rings


type SketchGeometry = Annotated[
    PointGeometry | LineStringGeometry | PolygonGeometry, Field(discriminator="type")
]


class SketchProperties(BaseModel):
    """What a feature is. Other keys are generator parameters (`height`, `levels`, ...)."""

    model_config = ConfigDict(extra="allow", frozen=True)

    layer: LayerName
    generator: Identifier | None = None
    """Generator to use, bypassing the layer rules (what the editor always sets)."""

    id: Identifier | None = None
    name: Annotated[str, Field(max_length=200)] | None = None
    widget: WidgetId | None = None
    """For points: the widget placed here (a fixture)."""

    rotation: float = 0.0
    """For fixtures: degrees, counter-clockwise from +x."""

    scale: Annotated[float, Field(gt=0, le=100)] = 1.0

    @model_validator(mode="after")
    def _plain_values(self) -> Self:
        for key, value in (self.model_extra or {}).items():
            if isinstance(value, dict):
                raise ValueError(f"property {key!r}: nested objects are not supported")
        return self

    def as_shape_properties(self) -> dict[str, Any]:
        """Properties handed to generators (the layer is the shape's own field).

        Defaults are left out, so that generators apply their own.
        """
        return self.model_dump(exclude={"layer"}, exclude_none=True, exclude_defaults=True)


class SketchFeature(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["Feature"] = "Feature"
    geometry: SketchGeometry
    properties: SketchProperties


class SketchDocument(BaseModel):
    """A floor's sketch: GeoJSON `FeatureCollection` in site metres."""

    model_config = ConfigDict(extra="forbid", frozen=True, title="SketchDocument")

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: Annotated[list[SketchFeature], Field(max_length=MAX_FEATURES)] = []

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        counts = Counter(f.properties.id for f in self.features if f.properties.id)
        duplicates = sorted(i for i, n in counts.items() if n > 1)
        if duplicates:
            raise ValueError(f"duplicate feature id(s): {', '.join(duplicates)}")
        return self

    def to_bytes(self) -> bytes:
        return (
            json.dumps(self.model_dump(mode="json", exclude_none=True), indent=1) + "\n"
        ).encode()


def sketch_path(floor: str) -> str:
    return f"sketch/{floor}.geojson"


def describe_errors(error: ValidationError) -> str:
    """The first validation errors of a sketch, located by feature number (1-based)."""
    messages = []
    for item in error.errors()[:MAX_REPORTED_ERRORS]:
        location = list(item["loc"])
        prefix = ""
        if len(location) >= 2 and location[0] == "features" and isinstance(location[1], int):
            prefix = f"feature {location[1] + 1}: "
            location = location[2:]
        # Discriminated unions add the tag to the location: `geometry.Polygon.coordinates`.
        path = ".".join(str(part) for part in location)
        messages.append(f"{prefix}{path + ': ' if path else ''}{item['msg']}")
    more = len(error.errors()) - MAX_REPORTED_ERRORS
    return "; ".join(messages) + (f" (and {more} more)" if more > 0 else "")

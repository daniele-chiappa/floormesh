"""GeoJSON importer: sketches drawn in the editor (ADR-0016).

Coordinates are site metres already, so the source's `units`, `offset`,
`rotation` and `calibration` do not apply. Each feature becomes one shape on
its `properties.layer`, with the other properties (`generator`, `id`, `name`,
generator parameters...) as shape properties.

Files written by other tools are accepted when they only add what GeoJSON
allows (`bbox`, a collection `name`, a feature `id`). A `crs` is refused:
sketches have no geographic reference.
"""

import json
from typing import Any, ClassVar

import shapely
from pydantic import ValidationError
from shapely.geometry.base import BaseGeometry

from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.shapes import Shape
from floormesh.mapping.sketch import SketchDocument, SketchFeature, describe_errors


def _tolerate_foreign_members(document: Any) -> Any:
    """Drop the GeoJSON members other tools write and a sketch does not use."""
    if not isinstance(document, dict):
        return document
    document = {k: v for k, v in document.items() if k not in ("bbox", "name")}
    features = document.get("features")
    if isinstance(features, list):
        document["features"] = [_feature(f) for f in features]
    return document


def _feature(feature: Any) -> Any:
    if not isinstance(feature, dict):
        return feature
    feature = {k: v for k, v in feature.items() if k not in ("bbox", "id")}
    geometry = feature.get("geometry")
    if isinstance(geometry, dict):
        feature["geometry"] = {k: v for k, v in geometry.items() if k != "bbox"}
    return feature


def _feature_ids(document: Any) -> None:
    """A feature's top-level `id` becomes `properties.id` when that is missing."""
    if not isinstance(document, dict) or not isinstance(document.get("features"), list):
        return
    for feature in document["features"]:
        if not isinstance(feature, dict) or "id" not in feature:
            continue
        properties = feature.get("properties")
        if isinstance(properties, dict) and "id" not in properties:
            properties["id"] = str(feature["id"])


def parse(data: bytes, name: str) -> SketchDocument:
    """A sketch file, tolerating what other tools add; `SourceImportError` says what is wrong."""
    try:
        raw = json.loads(data)
    except (ValueError, UnicodeDecodeError) as error:
        raise SourceImportError(f"{name}: not a readable JSON file ({error})") from None
    if isinstance(raw, dict) and "crs" in raw:
        raise SourceImportError(
            f"{name}: sketches are in site metres and have no coordinate "
            "reference system; remove `crs`"
        )
    _feature_ids(raw)
    try:
        return SketchDocument.model_validate(_tolerate_foreign_members(raw))
    except ValidationError as error:
        raise SourceImportError(f"{name}: not a valid sketch: {describe_errors(error)}") from None


def geometry_of(feature: SketchFeature) -> BaseGeometry:
    geometry = feature.geometry
    if geometry.type == "Point":
        return shapely.Point(geometry.coordinates[:2])
    if geometry.type == "LineString":
        return shapely.LineString([p[:2] for p in geometry.coordinates])
    shell, *holes = [[p[:2] for p in ring] for ring in geometry.coordinates]
    return shapely.Polygon(shell, holes)


class GeoJsonImporter:
    extensions: ClassVar[tuple[str, ...]] = ("geojson",)
    sketch: ClassVar[bool] = True
    """Shapes drawn in the editor: built after the drawings, never suppressed."""

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        document = parse(data, source.file)
        result = ImportResult()
        if source.units or source.offset != (0.0, 0.0) or source.rotation or source.calibration:
            result.warnings.append(
                "units, offset, rotation and calibration do not apply to sketches "
                "(their coordinates are site metres)"
            )
        invalid = 0
        for feature in document.features:
            geometry = geometry_of(feature)
            if not geometry.is_valid:
                invalid += 1
            properties = feature.properties.as_shape_properties()
            if feature.geometry.type == "Point" and len(feature.geometry.coordinates) == 3:
                properties.setdefault("z", feature.geometry.coordinates[2])
            result.shapes.append(
                Shape(layer=feature.properties.layer, geometry=geometry, properties=properties)
            )
        if invalid:
            result.warnings.append(
                f"{invalid} self-intersecting or degenerate shape(s) were repaired or skipped"
            )
        return result

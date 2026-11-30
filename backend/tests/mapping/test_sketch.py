from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.mapping.sketch import SketchDocument, sketch_path

SQUARE = [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]


def feature(geometry: dict[str, Any], **properties: object) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {"layer": "zone:danger", **properties},
    }


def test_a_sketch_holds_polygons_lines_and_points() -> None:
    sketch = SketchDocument.model_validate(
        {
            "type": "FeatureCollection",
            "features": [
                feature(
                    {"type": "Polygon", "coordinates": [SQUARE]},
                    generator="zone",
                    id="z1",
                    name="Press",
                ),
                feature(
                    {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
                    layer="walls",
                    height=4.5,
                ),
                feature(
                    {"type": "Point", "coordinates": [2, 2]},
                    layer="fixtures",
                    widget="extinguisher",
                    rotation=90,
                ),
            ],
        }
    )

    zone, wall, fixture = sketch.features
    assert zone.properties.as_shape_properties() == {
        "generator": "zone",
        "id": "z1",
        "name": "Press",
    }  # defaults (rotation, scale) are left to generators
    assert wall.properties.as_shape_properties()["height"] == 4.5  # extra keys are parameters
    assert fixture.properties.widget == "extinguisher"
    assert SketchDocument.model_validate_json(sketch.to_bytes()) == sketch
    assert sketch_path("A1") == "sketch/A1.geojson"


@pytest.mark.parametrize(
    ("geometry", "message"),
    [
        ({"type": "Polygon", "coordinates": [[[0, 0], [4, 0], [4, 4], [0, 4]]]}, "closed"),
        ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 0]]]}, "at least 4"),
        ({"type": "LineString", "coordinates": [[0, 0]]}, "at least 2"),
        ({"type": "Point", "coordinates": [1]}, "at least 2"),
        ({"type": "Point", "coordinates": [1, "x"]}, "number"),
        (
            {"type": "MultiPoint", "coordinates": [[1, 1]]},
            "does not match any of the expected tags",
        ),
    ],
)
def test_bad_geometries_are_refused(geometry: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        SketchDocument.model_validate({"features": [feature(geometry)]})


def test_infinite_coordinates_are_refused() -> None:
    with pytest.raises(ValidationError, match="finite"):
        SketchDocument.model_validate(
            {"features": [feature({"type": "Point", "coordinates": [1, float("inf")]})]}
        )


def test_properties_need_a_layer_and_flat_values() -> None:
    with pytest.raises(ValidationError, match="layer"):
        SketchDocument.model_validate(
            {
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [0, 0]},
                        "properties": {},
                    }
                ]
            }
        )
    with pytest.raises(ValidationError, match="nested objects"):
        SketchDocument.model_validate(
            {"features": [feature({"type": "Point", "coordinates": [0, 0]}, extra={"a": 1})]}
        )


def test_feature_ids_are_unique() -> None:
    point = {"type": "Point", "coordinates": [0, 0]}
    with pytest.raises(ValidationError, match="duplicate feature id"):
        SketchDocument.model_validate(
            {"features": [feature(point, id="a"), feature(point, id="a")]}
        )

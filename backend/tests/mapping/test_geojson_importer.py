"""The GeoJSON importer and sketches in the pipeline (ADR-0016)."""

import json
from typing import Any

import pytest
import shapely

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.importers import ImporterRegistry, SourceImportError
from floormesh.mapping.importers.geojson import GeoJsonImporter
from floormesh.mapping.manifest import SiteManifest, SourceSpec
from floormesh.mapping.primitives import ExtrusionPrimitive, ModelPrimitive, PolygonPrimitive
from floormesh.mapping.shapes import Shape

SQUARE = [[[0, 0], [4, 0], [4, 3], [0, 3], [0, 0]]]


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def polygon(rings: Any = SQUARE, **properties: Any) -> dict[str, Any]:
    return feature({"type": "Polygon", "coordinates": rings}, **properties)


def collection(*features: dict[str, Any], **extra: Any) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": list(features), **extra}).encode()


def load(data: bytes, **source: Any) -> tuple[list[Shape], list[str]]:
    result = GeoJsonImporter().load(data, SourceSpec(file="sketch/A1.geojson", **source))
    return result.shapes, result.warnings


def test_the_importer_is_registered_for_geojson_files() -> None:
    registry = ImporterRegistry.discover()

    assert isinstance(registry.for_source(SourceSpec(file="sketch/A1.GeoJSON")), GeoJsonImporter)


def test_features_become_shapes_in_site_metres_with_their_properties() -> None:
    shapes, warnings = load(
        collection(
            polygon(layer="zone:danger", generator="zone", id="press", name="Press", type="danger"),
            feature(
                {"type": "LineString", "coordinates": [[0, 0], [10, 0, 2]]},
                layer="walls",
                height=4.5,
            ),
            feature(
                {"type": "Point", "coordinates": [2, 3, 1.2]},
                layer="fixtures",
                widget="extinguisher",
                rotation=90,
            ),
        )
    )

    assert warnings == []
    zone, wall, fixture = shapes
    assert (zone.layer, zone.kind) == ("zone:danger", "polygon")
    assert zone.geometry.equals(shapely.box(0, 0, 4, 3))
    assert zone.properties == {
        "generator": "zone",
        "id": "press",
        "name": "Press",
        "type": "danger",
    }
    # Lines and outlines are flat; defaults (rotation 0, scale 1) are left to generators.
    assert list(wall.geometry.coords) == [(0, 0), (10, 0)]
    assert wall.properties == {"height": 4.5}
    assert list(fixture.geometry.coords) == [(2, 3)]
    assert fixture.properties == {"widget": "extinguisher", "rotation": 90, "z": 1.2}


def test_holes_are_kept() -> None:
    hole = [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]
    [shape], _ = load(collection(polygon([*SQUARE, hole], layer="floor")))

    assert shape.geometry.area == pytest.approx(11)


def test_what_other_tools_add_is_tolerated() -> None:
    data = collection(
        {
            "type": "Feature",
            "id": 7,
            "bbox": [0, 0, 4, 3],
            "geometry": {"type": "Polygon", "coordinates": SQUARE, "bbox": [0, 0, 4, 3]},
            "properties": {"layer": "floor"},
        },
        name="export",
        bbox=[0, 0, 4, 3],
    )

    [shape], _ = load(data)

    assert shape.properties == {"id": "7"}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"{not json", "not a readable JSON file"),
        (
            collection(polygon(), crs={"type": "name"}),
            "have no coordinate reference system; remove `crs`",
        ),
        (collection(polygon()), "feature 1: properties.layer: Field required"),
        (
            collection(polygon(layer="a"), polygon([[[0, 0], [1, 0], [1, 1], [0, 1]]], layer="b")),
            "feature 2: geometry.Polygon.coordinates: Value error, polygon rings must be closed",
        ),
        (
            collection(feature({"type": "MultiPoint", "coordinates": [[0, 0]]}, layer="a")),
            "feature 1: geometry: Input tag 'MultiPoint' found using 'type' does not match",
        ),
        (b'{"type": "Feature"}', "type: Input should be 'FeatureCollection'"),
    ],
)
def test_unusable_files_are_refused_with_a_reason(data: bytes, message: str) -> None:
    with pytest.raises(SourceImportError, match=r"^sketch/A1\.geojson: ") as raised:
        load(data)

    assert message in str(raised.value)


def test_many_errors_are_summarised() -> None:
    data = collection(*[polygon() for _ in range(8)])

    with pytest.raises(SourceImportError, match=r"feature 5: .*\(and 3 more\)$"):
        load(data)


def test_placement_settings_do_not_apply_and_repairs_are_reported() -> None:
    bowtie = [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]
    shapes, warnings = load(collection(polygon(bowtie, layer="floor")), units="mm", offset=(5, 5))

    assert shapely.get_coordinates(shapes[0].geometry)[0].tolist() == [0, 0]
    assert warnings == [
        "units, offset, rotation and calibration do not apply to sketches "
        "(their coordinates are site metres)",
        "1 self-intersecting or degenerate shape(s) were repaired or skipped",
    ]


class TestInThePipeline:
    """Sketch features name their generator; the others still follow the rules."""

    MANIFEST = SiteManifest.model_validate(
        {
            "site": "s",
            "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}],
            "layer_rules": [
                {"match": r"^zone[:_-](?P<type>\w+)$", "generator": "zone"},
                {"match": "^racks$", "generator": "rack", "params": {"levels": 3}},
                {"match": "^notes$", "generator": "ignore"},
            ],
        }
    )

    def build(self, *features: dict[str, Any]) -> tuple[list[Any], list[str]]:
        result = SitePipeline().build(self.MANIFEST, {"sketch/A1.geojson": collection(*features)})
        floor = result.floors["A1"]
        return list(floor.scene.primitives), floor.warnings

    def test_rules_apply_to_features_without_a_generator(self) -> None:
        [zone], warnings = self.build(polygon(layer="zone:danger", id="z1"))

        assert isinstance(zone, PolygonPrimitive)
        assert zone.properties == {"type": "danger"}
        assert warnings == []

    def test_a_named_generator_bypasses_the_rules(self) -> None:
        primitives, warnings = self.build(
            polygon(layer="notes", generator="wall", id="w1", height=5),
            polygon(layer="my walls", generator="wall", id="w2"),
        )

        assert [(p.id, p.kind) for p in primitives] == [("w1", "wall"), ("w2", "wall")]
        assert all(isinstance(p, ExtrusionPrimitive) for p in primitives)
        assert [p.height for p in primitives] == [5.0, 3.0]
        assert warnings == []

    def test_the_rule_parameters_apply_when_it_names_the_same_generator(self) -> None:
        [zone, rack] = self.build(
            polygon(layer="racks", generator="rack", id="r1"),
            polygon(layer="zone:danger", generator="zone", type="picking", id="z1"),
        )[0]

        assert isinstance(rack, ExtrusionPrimitive)
        assert rack.properties["levels"] == 3
        # The shape's own zone type wins over the one the rule captured.
        assert zone.properties == {"type": "picking"}

    def test_fixtures_are_checked_against_the_known_widgets(self) -> None:
        pipeline = SitePipeline(widgets=lambda: ["extinguisher"])
        point = {"type": "Point", "coordinates": [1, 2]}
        data = collection(
            feature(point, layer="fixtures", generator="fixture", widget="extinguisher"),
            feature(point, layer="fixtures", generator="fixture", widget="press"),
        )

        floor = pipeline.build(self.MANIFEST, {"sketch/A1.geojson": data}).floors["A1"]

        assert [p.ref for p in floor.scene.primitives if isinstance(p, ModelPrimitive)] == [
            "widget:extinguisher",
            "widget:press",
        ]
        assert floor.warnings == [
            "layer 'fixtures': unknown widget(s) press: clients draw the generic one"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.fixture.widgetsUnknown", params={"widgets": "press", "layer": "fixtures"}
        )

    def test_an_unknown_generator_skips_the_features_with_a_warning(self) -> None:
        primitives, warnings = self.build(
            polygon(layer="floor", generator="nope"), polygon(layer="zone:x", id="z")
        )

        assert [p.id for p in primitives] == ["z"]
        assert len(warnings) == 1
        assert warnings[0].startswith("layer 'floor': unknown generator 'nope'; available: ")
        assert warnings[0].endswith(": 1 shape(s) skipped")
        phrase = phrase_of(warnings[0])
        assert phrase is not None
        assert (phrase.key, phrase.params["layer"], phrase.params["generator"]) == (
            "build.layer.generatorUnknown",
            "floor",
            "nope",
        )


class TestSketchesOverDrawings:
    """Drawings are built first, then `suppress` hides, then the sketch (ADR-0016)."""

    SVG = (
        b'<svg xmlns="http://www.w3.org/2000/svg" '
        b'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 50">'
        b'<g inkscape:groupmode="layer" inkscape:label="zone:danger">'
        b'<rect x="10" y="10" width="10" height="10" data-id="press-area"/></g>'
        b'<g inkscape:groupmode="layer" inkscape:label="walls">'
        b'<line x1="0" y1="0" x2="50" y2="0"/><line x1="0" y1="10" x2="50" y2="10"/></g>'
        b"</svg>"
    )

    def build(self, sketch: bytes | None, suppress: tuple[str, ...] = ()) -> Any:
        sources = [{"file": "hall.svg", "units": "m"}]
        files = {"hall.svg": self.SVG}
        if sketch is not None:
            sources.append({"file": "sketch/A1.geojson"})
            files["sketch/A1.geojson"] = sketch
        manifest = SiteManifest.model_validate(
            {
                "site": "s",
                "floors": [{"id": "A1", "sources": sources, "suppress": list(suppress)}],
                "layer_rules": [
                    {"match": r"^zone:(?P<type>\w+)$", "generator": "zone"},
                    {"match": "^walls$", "generator": "wall"},
                ],
            }
        )
        return SitePipeline().build(manifest, files).floors["A1"]

    def test_a_converted_element_keeps_its_id(self) -> None:
        converted = polygon(layer="zone:danger", generator="zone", id="press-area", type="picking")

        floor = self.build(collection(converted), suppress=("press-area",))

        [zone] = floor.zones
        assert (zone.id, zone.type) == ("press-area", "picking")  # the sketch's, not the CAD's
        assert floor.warnings == []

    def test_without_suppress_the_drawing_keeps_the_id(self) -> None:
        clash = polygon(layer="zone:danger", generator="zone", id="press-area", type="picking")

        floor = self.build(collection(clash))

        assert sorted((z.id, z.type) for z in floor.zones) == [
            ("press-area", "danger"),
            ("zone-danger-1", "picking"),
        ]
        assert floor.warnings == [
            "layer 'zone:danger': the id 'press-area' is already used (by the drawings or "
            "another shape): built as 'zone-danger-1'"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="build.layer.idTaken",
            params={"layer": "zone:danger", "id": "press-area", "built": "zone-danger-1"},
        )

    def test_drawing_ids_do_not_depend_on_the_sketch(self) -> None:
        alone = [p.id for p in self.build(None).scene.primitives if p.kind == "wall"]
        line = feature({"type": "LineString", "coordinates": [[0, 5], [9, 5]]}, layer="walls")
        with_sketch = self.build(collection(line, polygon(layer="walls", generator="wall")))

        assert alone == ["walls-1", "walls-2"]
        assert [p.id for p in with_sketch.scene.primitives if p.id in alone] == alone
        assert len([p for p in with_sketch.scene.primitives if p.kind == "wall"]) == 4

    def test_suppress_hides_drawings_only(self) -> None:
        mine = polygon(layer="zone:office", generator="zone", id="mine")

        floor = self.build(collection(mine), suppress=("walls-1", "mine"))

        ids = {p.id for p in floor.scene.primitives}
        assert "walls-1" not in ids
        assert "mine" in ids  # a sketch shape is deleted in the editor, not suppressed
        assert floor.warnings == ["suppressed id(s) not found: mine"]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="build.suppressedMissing", params={"ids": "mine"}
        )


class TestDrawingsByFile:
    """What each drawing of a floor made, for the editor to show or hide it (iteration 15)."""

    ANNEX = (
        b'<svg xmlns="http://www.w3.org/2000/svg" '
        b'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 50">'
        b'<g inkscape:groupmode="layer" inkscape:label="zone:danger">'
        b'<rect x="60" y="10" width="10" height="10" data-id="annex-area"/></g>'
        b'<g inkscape:groupmode="layer" inkscape:label="walls">'
        b'<line x1="60" y1="30" x2="90" y2="30"/></g>'
        b"</svg>"
    )

    def build(self, sketch: bytes | None = None, suppress: tuple[str, ...] = ()) -> Any:
        sources = [{"file": "hall.svg", "units": "m"}, {"file": "annex.svg", "units": "m"}]
        files = {"hall.svg": TestSketchesOverDrawings.SVG, "annex.svg": self.ANNEX}
        if sketch is not None:
            sources.append({"file": "sketch/A1.geojson"})
            files["sketch/A1.geojson"] = sketch
        manifest = SiteManifest.model_validate(
            {
                "site": "s",
                "floors": [{"id": "A1", "sources": sources, "suppress": list(suppress)}],
                "layer_rules": [
                    {"match": r"^zone:(?P<type>\w+)$", "generator": "zone"},
                    {"match": "^walls$", "generator": "wall"},
                ],
            }
        )
        return SitePipeline().build(manifest, files).floors["A1"]

    def test_each_drawing_knows_its_primitives_numbered_as_one_layer(self) -> None:
        floor = self.build()

        assert {file: set(ids) for file, ids in floor.sources.items()} == {
            "hall.svg": {"press-area", "walls-1", "walls-2"},
            "annex.svg": {"annex-area", "walls-3"},  # the layer's numbering goes on
        }
        assert list(floor.sources) == ["hall.svg", "annex.svg"]

    def test_cut_walls_go_with_their_drawing_and_converted_elements_with_the_sketch(self) -> None:
        wall = next(p for p in self.build().scene.primitives if p.id == "walls-1")
        assert isinstance(wall, ExtrusionPrimitive)
        y = sum(point[1] for point in wall.shape) / len(wall.shape)
        door = feature(
            {"type": "LineString", "coordinates": [[20, y], [21, y]]},
            layer="openings",
            generator="door",
            id="door",
        )
        converted = polygon(layer="zone:danger", generator="zone", id="press-area")

        floor = self.build(collection(door, converted), suppress=("press-area",))

        hall = set(floor.sources["hall.svg"])
        assert {"walls-1", "walls-1:2"} <= hall  # both pieces of the wall the door cut
        assert "press-area" not in hall  # the sketch's now
        assert not any(id.startswith("door") for ids in floor.sources.values() for id in ids)

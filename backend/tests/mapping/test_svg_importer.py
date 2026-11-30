from typing import Any

import pytest
import shapely

from floormesh.mapping.importers import SourceImportError
from floormesh.mapping.importers.svg import SvgImporter
from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.shapes import Shape

HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" '
    'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 50">'
)


def load(body: str, **source: Any) -> list[Shape]:
    spec = SourceSpec(file="a.svg", **source)
    return SvgImporter().load(f"{HEAD}{body}</svg>".encode(), spec).shapes


def only(shapes: list[Shape]) -> Shape:
    [shape] = shapes
    return shape


class TestLayers:
    def test_inkscape_layers_data_layer_and_top_level_groups(self) -> None:
        shapes = load(
            '<g inkscape:groupmode="layer" inkscape:label="walls"><g id="g12">'
            '<line x1="0" y1="0" x2="10" y2="0"/></g></g>'
            '<g data-layer="zone:danger"><rect width="1" height="1"/></g>'
            '<g id="racks"><rect width="2" height="2"/></g>'
            '<rect width="3" height="3"/>'
        )

        assert [s.layer for s in shapes] == ["walls", "zone:danger", "racks", "0"]

    def test_data_attributes_become_properties(self) -> None:
        shape = only(
            load('<g id="z"><rect width="1" height="1" data-id="press" data-max-speed="2"/></g>')
        )

        assert shape.properties == {"id": "press", "max_speed": "2"}


class TestGeometry:
    def test_units_and_y_flip_put_the_viewbox_bottom_left_at_the_origin(self) -> None:
        shape = only(load('<rect x="10" y="0" width="20" height="10"/>', units="cm"))

        assert shape.geometry.bounds == pytest.approx((0.1, 0.4, 0.3, 0.5))

    def test_offset_and_rotation(self) -> None:
        shape = only(load('<circle cx="0" cy="50" r="1"/>', offset=(5, 5), rotation=90))

        assert shape.geometry.centroid.coords[0] == pytest.approx((5, 5), abs=1e-6)

    def test_transforms_compose(self) -> None:
        shape = only(
            load(
                '<g transform="translate(10 0)"><rect transform="scale(2)" '
                'x="1" y="1" width="1" height="1"/></g>'
            )
        )

        # Document space: x 12..14, y 2..4, flipped against the 50-unit viewBox height.
        assert shape.geometry.bounds == pytest.approx((12, 46, 14, 48))

    @pytest.mark.parametrize(
        ("element", "kind"),
        [
            ('<rect width="2" height="1"/>', "polygon"),
            ('<circle cx="5" cy="5" r="2"/>', "polygon"),
            ('<ellipse cx="5" cy="5" rx="3" ry="1"/>', "polygon"),
            ('<line x1="0" y1="0" x2="5" y2="5"/>', "line"),
            ('<polyline points="0,0 5,0 5,5"/>', "line"),
            ('<polygon points="0,0 5,0 5,5"/>', "polygon"),
            ('<path d="M0 0 C 10 0, 10 10, 20 10"/>', "line"),
            ('<path d="M0 0 H 10 V 10 Z"/>', "polygon"),
        ],
    )
    def test_elements(self, element: str, kind: str) -> None:
        assert only(load(element)).kind == kind

    def test_curves_are_flattened(self) -> None:
        shape = only(load('<path d="M0 0 C 10 0, 10 10, 20 10"/>'))

        assert len(shape.geometry.coords) > 10

    def test_paths_with_several_subpaths_give_several_shapes(self) -> None:
        shapes = load('<path d="M0 0 H 10 V 10 Z M 20 0 L 30 0"/>')

        assert [s.kind for s in shapes] == ["polygon", "line"]

    def test_unsupported_elements_are_reported(self) -> None:
        result = SvgImporter().load(
            f'{HEAD}<foreignObject/><text>hi</text><rect width="1" height="1"/></svg>'.encode(),
            SourceSpec(file="a.svg"),
        )

        assert len(result.shapes) == 1
        assert result.warnings == ["unsupported element <foreignObject> skipped"]


class TestCalibration:
    ANCHORS = (
        '<g inkscape:groupmode="layer" inkscape:label="anchors">'
        '<circle cx="10" cy="40" r="1" data-x="6" data-y="6"/>'
        '<circle cx="90" cy="40" r="1" data-x="54" data-y="6"/>'
        '<circle cx="90" cy="10" r="1" data-x="54" data-y="24"/></g>'
    )

    def test_anchors_map_the_drawing_onto_site_coordinates(self) -> None:
        shapes = load(
            self.ANCHORS + '<rect x="10" y="10" width="80" height="30"/>',
            calibration={"anchors_layer": "anchors"},
        )

        rect = next(s for s in shapes if s.layer == "0")
        assert rect.geometry.bounds == pytest.approx((6, 6, 54, 24))
        anchors = [s for s in shapes if s.layer == "anchors"]
        assert all(isinstance(a.geometry, shapely.Point) for a in anchors)

    def test_missing_anchors_fail_clearly(self) -> None:
        with pytest.raises(SourceImportError, match="calibration with layer 'anchors' failed"):
            load('<rect width="1" height="1"/>', calibration={"anchors_layer": "anchors"})


class TestHostileInput:
    def test_entity_expansion_is_refused(self) -> None:
        bomb = (
            '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
            '<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;">]>'
            '<svg xmlns="http://www.w3.org/2000/svg"><text>&lol2;</text></svg>'
        )

        with pytest.raises(SourceImportError, match="not a readable SVG"):
            SvgImporter().load(bomb.encode(), SourceSpec(file="a.svg"))

    def test_external_entities_are_refused(self) -> None:
        xxe = (
            '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            '<svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text></svg>'
        )

        with pytest.raises(SourceImportError, match="not a readable SVG"):
            SvgImporter().load(xxe.encode(), SourceSpec(file="a.svg"))

    @pytest.mark.parametrize("data", [b"not xml", b"<html/>"])
    def test_not_an_svg(self, data: bytes) -> None:
        with pytest.raises(SourceImportError):
            SvgImporter().load(data, SourceSpec(file="a.svg"))

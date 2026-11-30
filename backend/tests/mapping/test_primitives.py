import math
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    PolygonPrimitive,
    Primitive,
    Style,
    Transform,
)
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene

primitive_adapter: TypeAdapter[Primitive] = TypeAdapter(Primitive)

SQUARE = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]


def base(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {"id": "p1", "floor": "A1", "layer": "walls", "kind": "wall"}
    fields.update(overrides)
    return fields


class TestPrimitives:
    @pytest.mark.parametrize(
        ("payload", "expected_type"),
        [
            (base(type="polygon", shape=SQUARE), "PolygonPrimitive"),
            (base(type="extrusion", shape=SQUARE, height=4.5), "ExtrusionPrimitive"),
            (base(type="polyline", points=SQUARE[:2]), "PolylinePrimitive"),
            (base(type="instances", ref="rack-upright", transforms=[{}]), "InstancesPrimitive"),
            (base(type="model", ref="models/dock.glb"), "ModelPrimitive"),
        ],
    )
    def test_union_is_discriminated_by_type(
        self, payload: dict[str, Any], expected_type: str
    ) -> None:
        assert type(primitive_adapter.validate_python(payload)).__name__ == expected_type

    def test_unknown_type_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="union_tag_invalid"):
            primitive_adapter.validate_python(base(type="circle"))

    def test_explicitly_closed_rings_are_opened(self) -> None:
        polygon = PolygonPrimitive.model_validate(base(shape=[*SQUARE, SQUARE[0]]))

        assert polygon.shape == tuple(SQUARE)

    def test_rings_need_three_distinct_points(self) -> None:
        with pytest.raises(ValidationError, match="at least 3 distinct points"):
            PolygonPrimitive.model_validate(base(shape=[(0, 0), (1, 0), (0, 0)]))

    def test_holes_are_rings_too(self) -> None:
        with pytest.raises(ValidationError, match="holes"):
            PolygonPrimitive.model_validate(base(shape=SQUARE, holes=[[(1, 1), (2, 2)]]))

    def test_polylines_need_two_points(self) -> None:
        with pytest.raises(ValidationError, match="points"):
            primitive_adapter.validate_python(base(type="polyline", points=[(0, 0)]))

    @pytest.mark.parametrize("height", [0.0, -1.0])
    def test_extrusions_need_a_positive_height(self, height: float) -> None:
        with pytest.raises(ValidationError, match="height"):
            ExtrusionPrimitive.model_validate(base(shape=SQUARE, height=height))

    def test_vectors_serialize_as_arrays(self) -> None:
        polygon = PolygonPrimitive.model_validate(base(shape=SQUARE))

        assert polygon.model_dump(mode="json")["shape"] == [list(p) for p in SQUARE]


class TestStyleAndTransform:
    def test_colors_are_normalized_to_lower_case(self) -> None:
        assert Style(fill="#E24B4A").fill == "#e24b4a"

    @pytest.mark.parametrize("color", ["red", "#e24b4", "#e24b4a80", "e24b4a"])
    def test_invalid_colors_are_rejected(self, color: str) -> None:
        with pytest.raises(ValidationError, match="fill"):
            Style(fill=color)

    @pytest.mark.parametrize("opacity", [-0.1, 1.1])
    def test_opacity_is_a_fraction(self, opacity: float) -> None:
        with pytest.raises(ValidationError, match="opacity"):
            Style(opacity=opacity)

    def test_transform_defaults_to_identity_and_normalizes_theta(self) -> None:
        assert Transform() == Transform(translation=(0, 0, 0), theta=0.0, scale=(1, 1, 1))
        assert Transform(theta=3 * math.pi).theta == pytest.approx(math.pi)

    def test_scale_must_be_positive(self) -> None:
        with pytest.raises(ValidationError, match="scale factors must be positive"):
            Transform(scale=(1.0, 0.0, 1.0))


class TestFloorScene:
    def scene(self, *primitives: dict[str, Any], floor: str = "A1") -> FloorScene:
        return FloorScene.model_validate(
            {
                "site": "demo-plant",
                "floor": {"id": floor, "elevation": 0.0},
                "bounds": {"min": (0, 0), "max": (40, 20)},
                "primitives": list(primitives),
            }
        )

    def test_json_round_trip_keeps_primitive_types(self) -> None:
        scene = self.scene(
            base(type="polygon", id="floor", kind="floor", shape=SQUARE),
            base(type="extrusion", id="wall-1", shape=SQUARE, height=4.5),
        )

        restored = FloorScene.model_validate_json(scene.model_dump_json())

        assert restored == scene
        assert [p.type for p in restored.primitives] == ["polygon", "extrusion"]
        assert restored.schema_version == 1

    def test_primitives_must_belong_to_the_scene_floor(self) -> None:
        with pytest.raises(ValidationError, match="is on floor 'B2'"):
            self.scene(base(type="polygon", floor="B2", shape=SQUARE))

    def test_primitive_ids_are_unique(self) -> None:
        polygon = base(type="polygon", shape=SQUARE)

        with pytest.raises(ValidationError, match="duplicate primitive id 'p1'"):
            self.scene(polygon, polygon)

    def test_bounds_must_be_ordered(self) -> None:
        with pytest.raises(ValidationError, match="min must not exceed max"):
            Bounds(min=(10, 0), max=(0, 10))

    def test_floor_info_defaults(self) -> None:
        assert FloorInfo(id="A1") == FloorInfo(id="A1", name=None, elevation=0.0)

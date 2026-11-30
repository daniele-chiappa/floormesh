import io
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import trimesh
from pydantic import ValidationError

from floormesh.core.events import EVENT_TYPES
from floormesh.widgets.meshes import MeshError, check_model, icon_mesh
from floormesh.widgets.models import Fallback, Match, WidgetSpec
from floormesh.widgets.procedural import procedural_mesh

BASE = {"view2d": {"icon": "icon.svg", "size": [1.2, 0.8]}}


def spec(**fields: Any) -> WidgetSpec:
    return WidgetSpec.model_validate(
        {"id": "w", "parts": ["body", "beacon"], "base": BASE, **fields}
    )


def load_glb(data: bytes) -> trimesh.Trimesh:
    mesh = trimesh.load(io.BytesIO(data), file_type="glb", force="mesh")
    assert isinstance(mesh, trimesh.Trimesh)
    return mesh


class TestSpec:
    def test_the_history_keeps_declared_attributes_but_those_left_out(self) -> None:
        schema = {"battery": "number", "ap": "string", "ap_candidates": "array"}
        widget = spec(attributes_schema=schema, history={"exclude": ["ap_candidates"]})
        assert widget.recorded_attributes() == frozenset({"battery", "ap"})
        assert spec(attributes_schema=schema).recorded_attributes() == frozenset(schema)
        assert spec().recorded_attributes() is None  # nothing declared: everything kept
        with pytest.raises(ValidationError, match=r"history excludes undeclared attribute.*rssi"):
            spec(attributes_schema=schema, history={"exclude": ["rssi"]})

    def test_the_base_needs_an_icon_and_a_size(self) -> None:
        with pytest.raises(ValidationError, match=r"view2d\.icon and view2d\.size"):
            spec(base={"view2d": {"icon": "icon.svg"}})

    def test_variants_may_only_style_declared_parts(self) -> None:
        with pytest.raises(ValidationError, match=r"state 'err' styles undeclared part.*fork"):
            spec(
                states=[
                    {
                        "id": "err",
                        "when": "status == 'error'",
                        "parts": {"fork": {"color": "#ff0000"}},
                    }
                ]
            )

    def test_at_most_sixteen_unique_parts(self) -> None:
        with pytest.raises(ValidationError, match="at most 16"):
            spec(parts=[f"p{i}" for i in range(17)])
        with pytest.raises(ValidationError, match="unique"):
            spec(parts=["body", "body"])

    def test_events_are_known_and_clearable(self) -> None:
        with pytest.raises(ValidationError, match=r"unknown event 'zone\.entred'"):
            spec(events=[{"on": "zone.entred"}])
        with pytest.raises(ValidationError, match="need `until` to be cleared"):
            spec(events=[{"on": "entity.updated", "duration": "until_cleared"}])

        rules = spec(
            events=[
                {"on": "connector.lost", "duration": "until_cleared"},
                {"on": "zone.entered", "duration": "until_cleared"},
                {"on": "zone.entered", "duration": "5s"},
            ]
        ).events
        assert [r.clearing_event for r in rules] == ["connector.restored", "zone.exited", None]

    def test_conditions_are_checked_where_they_are_written(self) -> None:
        with pytest.raises(ValidationError, match=r"unknown name.*event"):
            spec(states=[{"id": "s", "when": "event.zone.type == 'danger'"}])
        spec(
            events=[{"on": "zone.entered", "when": "event.zone.type == 'danger' and kind == 'agv'"}]
        )

    def test_binding_targets(self) -> None:
        with pytest.raises(ValidationError, match="must look like nodes"):
            spec(base={**BASE, "view3d": {"bindings": {"fork.y": "attributes.lift"}}})

    def test_match_specificity(self) -> None:
        assert Match().specificity == 0
        assert Match(kind="agv", tags_any=("x",), where="status == 'a'").specificity == 3  # type: ignore[arg-type]

    def test_attribute_types(self) -> None:
        widget = spec(
            attributes_schema={"battery": "number", "load": "boolean", "target": "location"}
        )

        assert widget.attribute_problems({"battery": 50, "load": True, "target": "A-1"}) == []
        assert widget.attribute_problems({"battery": True, "load": "yes", "target": 7}) == [
            "battery should be a number",
            "load should be a boolean",
            "target should be a location",
        ]


ICON = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">
  <g data-part="body" fill="#112233"><rect width="100" height="50"/></g>
  <circle cx="75" cy="25" r="10" style="fill:#f00" data-part="beacon"/>
  <rect x="0" y="0" width="10" height="10" fill="none" data-part="beacon"/>
  <path d="M 10 10 L 20 10 L 15 20 Z"/>
</svg>"""


class TestIconMeshes:
    def test_icons_become_flat_meshes_with_colours_and_parts(self) -> None:
        data, used = icon_mesh(ICON, ["body", "beacon"], (1.2, 0.6))
        mesh = load_glb(data)

        assert used == {"body", "beacon"}
        parts = np.asarray(mesh.vertex_attributes["_PART"]).ravel()
        assert set(np.unique(parts)) == {-1.0, 0.0, 1.0}  # the unnamed triangle is no part
        colours = {tuple(c) for c in mesh.visual.vertex_colors.tolist()}  # type: ignore[union-attr]
        # #112233, red and black, linearized: glTF vertex colours are linear.
        assert {(1, 4, 8, 255), (255, 0, 0, 255), (0, 0, 0, 255)} <= colours
        # y-up: the icon lies in the x/z plane, 1.2 m long and 0.6 m wide, centred.
        (min_x, _, min_z), (max_x, _, max_z) = mesh.bounds
        assert (min_x, max_x) == pytest.approx((-0.6, 0.6))
        assert (min_z, max_z) == pytest.approx((-0.3, 0.3))

    def test_the_icon_front_is_plus_x(self) -> None:
        mesh = load_glb(icon_mesh(ICON, ["body", "beacon"], (1.2, 0.6))[0])
        beacon = mesh.vertices[np.asarray(mesh.vertex_attributes["_PART"]).ravel() == 1.0]

        assert beacon[:, 0].mean() == pytest.approx(0.3, abs=0.02)  # circle at 3/4 of the width

    def test_undeclared_parts_and_missing_frames_fail(self) -> None:
        with pytest.raises(MeshError, match=r"undeclared part.*beacon"):
            icon_mesh(ICON, ["body"], (1, 1))
        with pytest.raises(MeshError, match="viewBox"):
            icon_mesh(
                b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>',
                [],
                (1, 1),
            )
        with pytest.raises(MeshError, match="no filled shapes"):
            icon_mesh(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"/>', [], (1, 1))


def model(parts: list[float], *, colours: bool = True, with_part: bool = True) -> bytes:
    box = trimesh.creation.box((1, 1, 1))
    if colours:
        box.visual = trimesh.visual.ColorVisuals(
            mesh=box, vertex_colors=np.tile([200, 0, 0, 255], (8, 1))
        )
    if with_part:
        box.vertex_attributes["_PART"] = np.array((parts * 8)[:8], dtype=np.float32)
    data: bytes = trimesh.Scene([box]).export(file_type="glb")  # type: ignore[no-untyped-call]
    return data


class TestModels:
    def test_valid_models_report_their_parts(self) -> None:
        assert check_model(model([0, 1, -1]), ["body", "beacon"]) == {"body", "beacon"}

    @pytest.mark.parametrize(
        ("data", "message"),
        [
            (model([0], colours=False), "vertex colours"),
            (model([0], with_part=False), "_PART"),
            (model([0, 5]), "_PART index 5 is beyond the 2 declared parts"),
            (b"not a glb", "not a binary glTF"),
        ],
    )
    def test_invalid_models(self, data: bytes, message: str) -> None:
        with pytest.raises(MeshError, match=message):
            check_model(data, ["body", "beacon"])

    def test_fallbacks_carry_parts_by_name(self) -> None:
        agv = load_glb(
            procedural_mesh(
                Fallback(generator="agv_box", params={"size": [1.2, 0.8, 0.4]}),
                ["body", "beacon", "fork", "battery"],
            )
        )
        box = load_glb(
            procedural_mesh(Fallback(generator="box", params={"size": [2, 1, 1]}), ["body"])
        )

        assert set(np.unique(agv.vertex_attributes["_PART"])) == {0.0, 1.0, 2.0, 3.0}
        assert agv.bounds[1][1] == pytest.approx(0.4)  # height along +y
        assert set(np.unique(box.vertex_attributes["_PART"])) == {0.0}
        with pytest.raises(
            MeshError, match=r"invalid parameters of 'box': size\.1: Input should be greater than 0"
        ):
            procedural_mesh(Fallback(generator="box", params={"size": [1, -1, 1]}), [])


def test_the_studio_suggests_every_event_of_the_bus() -> None:
    # The widget studio's list of events, written by hand, is the server's.
    source = (Path(__file__).resolve().parents[3] / "frontend/src/lib/widget-spec.ts").read_text()
    block = source.split("export const EVENT_NAMES = [", 1)[1].split("] as const", 1)[0]
    assert re.findall(r"'([a-z_.]+)'", block) == sorted(EVENT_TYPES)

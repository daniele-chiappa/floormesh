"""Procedural models of widgets as plugins (ADR-0022): generators, parts, variants."""

import io
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pytest
import trimesh
from pydantic import PositiveFloat

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.state import EntityStore
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.meshes import NO_PART, MeshError
from floormesh.widgets.models import Fallback
from floormesh.widgets.package import WidgetError, build_package
from floormesh.widgets.procedural import (
    FALLBACK_MESH,
    MeshGeneratorRegistry,
    MeshParams,
    Piece,
    default_generators,
    procedural_mesh,
)
from floormesh.widgets.procedural.builtin import box
from floormesh.widgets.registry import WidgetRegistry
from tests.support import FakeClock, pos

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"

ICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<rect width="10" height="10" fill="#888" data-part="body"/>'
    b'<rect width="2" height="2" fill="#0a0" data-part="status"/></svg>'
)


def load_glb(data: bytes) -> trimesh.Trimesh:
    mesh = trimesh.load(io.BytesIO(data), file_type="glb", force="mesh")
    assert isinstance(mesh, trimesh.Trimesh)
    return mesh


class PillarParams(MeshParams):
    height: PositiveFloat = 2.0


class Pillar:
    """A pillar with a lamp on top, and a plinth nobody recolours."""

    title: ClassVar[str] = "Pillar"
    parts: ClassVar[tuple[str, ...]] = ("shaft", "lamp")
    params_model: ClassVar[type[MeshParams]] = PillarParams

    def build(self, params: PillarParams) -> list[Piece]:
        return [
            Piece(box((0.4, 0.4, 0.1), (0, 0, 0.05)), "#333333"),
            Piece(box((0.2, 0.2, params.height), (0, 0, params.height / 2)), "#999999", "shaft"),
            Piece(box((0.3, 0.3, 0.1), (0, 0, params.height + 0.05)), "#ffcc00", "lamp"),
        ]


@pytest.fixture
def pillars() -> Any:
    """`pillar` installed next to the built-in generators, for the test."""
    installed = default_generators()
    installed.register("pillar", Pillar())
    yield installed
    installed._generators.pop("pillar")


def widget(**view3d: Any) -> dict[str, Any]:
    return {
        "id": "crate",
        "match": {"kind": "crate"},
        "parts": ["body", "status"],
        "attributes_schema": {"height": "number"},
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}, "view3d": view3d},
    }


def crate(height: object = None) -> Entity:
    attributes = {"height": height} if height is not None else {}
    return Entity.model_validate(
        {
            "id": "crate-1",
            "kind": "crate",
            "source": "sim",
            "position": pos(1, 1),
            "attributes": attributes,
        }
    )


def test_generators_are_plugins_with_parameters_and_parts() -> None:
    installed = default_generators()
    assert {"box", "agv_box"} <= set(installed.names)
    assert installed.broken == {}
    agv_box = next(i for i in installed.infos() if i.name == "agv_box")
    assert agv_box.parts == ("body", "beacon", "battery", "fork")
    assert "size" in agv_box.params["properties"]  # type: ignore[operator]

    registry = MeshGeneratorRegistry()
    registry.register("pillar", Pillar())
    [info] = registry.infos()
    assert (info.name, info.title, info.parts) == ("pillar", "Pillar", ("shaft", "lamp"))
    assert info.description.startswith("A pillar with a lamp on top")
    with pytest.raises(LookupError, match="unknown mesh generator 'column'; available: pillar"):
        registry.get("column")


def test_a_generator_s_parts_become_the_widget_s() -> None:
    registry = MeshGeneratorRegistry()
    registry.register("pillar", Pillar())
    fallback = Fallback(generator="pillar", params={"height": 3}, parts={"lamp": "status"})
    mesh = load_glb(procedural_mesh(fallback, ["body", "status"], registry=registry))

    parts = mesh.vertex_attributes["_PART"]
    # The plinth is never recoloured, the shaft (not a part of the widget) is its body,
    # the lamp is its status.
    assert set(np.unique(parts)) == {NO_PART, 0.0, 1.0}
    assert mesh.bounds[1][1] == pytest.approx(3.1)  # y up in glTF

    with pytest.raises(MeshError, match=r"invalid parameters of 'pillar': height: Input should"):
        procedural_mesh(Fallback(generator="pillar", params={"height": 0}), [], registry=registry)
    with pytest.raises(MeshError, match=r"pillar.*: width: Extra inputs are not permitted"):
        procedural_mesh(Fallback(generator="pillar", params={"width": 1}), [], registry=registry)


def test_a_package_names_a_generator_installed_and_its_parameters() -> None:
    with pytest.raises(WidgetError) as unknown:
        build_package(widget(fallback={"generator": "zeppelin"}), {"icon.svg": ICON}, label="c")
    assert unknown.value.problems[0].startswith("fallback: unknown mesh generator 'zeppelin'")

    with pytest.raises(WidgetError) as wrong:
        build_package(
            widget(fallback={"generator": "box", "params_from": {"depth": "attributes.height"}}),
            {"icon.svg": ICON},
            label="c",
        )
    assert wrong.value.problems == ("fallback: 'box' has no parameter(s) depth",)


def test_entities_get_their_own_model_from_their_attributes(
    clock: FakeClock, pillars: MeshGeneratorRegistry
) -> None:
    fallback = {
        "generator": "pillar",
        "params": {"height": 1},
        "params_from": {"height": "attributes.height"},
        "parts": {"lamp": "status"},
    }
    package = build_package(widget(fallback=fallback), {"icon.svg": ICON}, label="c")
    registry = WidgetRegistry([*WidgetRegistry.load().packages(), package])
    engine = WidgetEngine(registry, EntityStore(), EventBus(), clock=clock)

    base = engine.resolve(crate())
    assert base.view3d.model == FALLBACK_MESH  # no height: the widget's own box
    tall = engine.resolve(crate(2.5)).view3d.model
    assert tall is not None
    assert tall.startswith("fallback-")
    assert engine.resolve(crate(2.5)).view3d.model == tall  # the same parameters, the same name
    assert engine.resolve(crate(1)).view3d.model == FALLBACK_MESH
    assert engine.resolve(crate(-3)).view3d.model == FALLBACK_MESH  # refused: the widget's own

    data = package.mesh(tall)
    assert data is not None
    assert load_glb(data).bounds[1][1] == pytest.approx(2.6)  # the lamp on top
    assert package.mesh("fallback-0123456789abcdef") is None  # nobody was resolved with it
    assert package.mesh(tall) is data  # built once


# The plugin guide's example (docs/plugins.md), as a package of its own.
BOLLARDS = '''
from typing import ClassVar

from pydantic import PositiveFloat

from floormesh.widgets.procedural import MeshParams, Piece
from floormesh.widgets.procedural.builtin import box


class BollardParams(MeshParams):
    height: PositiveFloat = 1.0


class BollardGenerator:
    """A bollard with a reflective band (parts `body`, `band`)."""

    title: ClassVar[str] = "Bollard"
    parts: ClassVar[tuple[str, ...]] = ("body", "band")
    params_model: ClassVar = BollardParams

    def build(self, params: BollardParams) -> list[Piece]:
        h = params.height
        return [
            Piece(box((0.2, 0.2, h), (0, 0, h / 2)), "#f2c230", "body"),
            Piece(box((0.21, 0.21, 0.08), (0, 0, h * 0.8)), "#ffffff", "band"),
        ]
'''


def test_a_generator_of_a_package_installed_is_found_and_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "floormesh_bollards.py").write_text(BOLLARDS)
    dist = tmp_path / "floormesh_bollards-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: floormesh-bollards\nVersion: 1.0\n"
    )
    (dist / "entry_points.txt").write_text(
        "[floormesh.mesh_generators]\n"
        "bollard = floormesh_bollards:BollardGenerator\n"
        "lamppost = floormesh_bollards:LamppostGenerator\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    installed = MeshGeneratorRegistry.discover()

    info = next(i for i in installed.infos() if i.name == "bollard")
    assert (info.title, info.parts) == ("Bollard", ("body", "band"))
    assert info.description.startswith("A bollard with a reflective band")
    properties: Any = info.params["properties"]
    assert properties["height"]["default"] == 1.0
    assert set(BUILT_IN) <= set(installed.names)  # next to the built-in ones
    assert installed.broken["lamppost"].startswith("AttributeError")  # reported, not fatal

    # A widget naming it, with its band as the widget's `status`.
    monkeypatch.setattr("floormesh.widgets.procedural._default", installed)
    fallback = {"generator": "bollard", "params": {"height": 1.2}, "parts": {"band": "status"}}
    package = build_package(widget(fallback=fallback), {"icon.svg": ICON}, label="c")
    data = package.mesh(FALLBACK_MESH)
    assert data is not None
    mesh = load_glb(data)
    assert mesh.bounds[1][1] == pytest.approx(1.2)  # y up in glTF
    assert set(np.unique(mesh.vertex_attributes["_PART"])) == {0.0, 1.0}  # body, status


BUILT_IN = [
    "access_point",
    "agv_box",
    "box",
    "cabinet",
    "camera",
    "cart",
    "cylinder",
    "elevator_car",
    "person",
    "rack_unit",
    "sensor",
]


@pytest.mark.parametrize("name", BUILT_IN)
def test_built_in_models_stand_on_the_floor_with_their_parts(name: str) -> None:
    generator = default_generators().get(name)
    data = procedural_mesh(Fallback(generator=name), list(generator.parts))
    mesh = load_glb(data)

    assert len(data) < 64 * 1024  # small: clients download one per combination in use
    assert mesh.bounds[0][1] == pytest.approx(0, abs=1e-6)  # glTF y is up: on the floor
    used = {int(p) for p in np.unique(mesh.vertex_attributes["_PART"]) if p >= 0}
    assert {generator.parts[i] for i in used} == set(generator.parts)  # every part is used


def test_built_in_models_follow_their_parameters() -> None:
    def top(name: str, **params: Any) -> float:
        parts = list(default_generators().get(name).parts)
        return float(
            load_glb(procedural_mesh(Fallback(generator=name, params=params), parts)).bounds[1][1]
        )

    def parts(name: str, **params: Any) -> set[float]:
        names = list(default_generators().get(name).parts)
        mesh = load_glb(procedural_mesh(Fallback(generator=name, params=params), names))
        return set(np.unique(mesh.vertex_attributes["_PART"]))

    assert top("rack_unit", units=2) == pytest.approx(2 * 0.04445)
    assert top("person", height=1.9) == pytest.approx(1.9)
    assert top("access_point", height=2.5) == pytest.approx(2.5 + 0.06 + 0.004)
    assert top("access_point", mount="wall", height=2.5) == pytest.approx(2.5 + 0.175)
    assert top("cart", handle=0, load=0) == pytest.approx(0.3)  # the deck, nothing on it
    assert 1.0 not in parts("cart", load=0)  # no load: no part `load`
    assert 1.0 not in parts("cylinder", band=False)


def test_a_cabinet_is_as_high_as_its_units_and_holds_devices_at_their_slots(
    clock: FakeClock,
) -> None:
    registry = WidgetRegistry.load([EXAMPLES])
    engine = WidgetEngine(registry, EntityStore(), EventBus(), clock=clock)

    def cabinet(**attributes: Any) -> Entity:
        return Entity.model_validate(
            {
                "id": "cab",
                "kind": "cabinet",
                "source": "sim",
                "position": pos(0, 0),
                "attributes": attributes,
            }
        )

    standing = engine.resolve(cabinet(units=42)).view3d
    assert standing.model == FALLBACK_MESH  # the widget's own: 42 units
    assert standing.slots is not None
    assert standing.slots.origin == pytest.approx((0.33, 0, 0.1))
    assert standing.slots.pitch == pytest.approx(0.04445)
    assert standing.slots.count == 42
    hung = engine.resolve(cabinet(units=12, mount="wall", base_z=1.6)).view3d
    assert hung.model is not None
    assert hung.model.startswith("fallback-")
    assert hung.slots is not None
    assert hung.slots.origin[2] == pytest.approx(1.62)
    assert hung.slots.count == 12
    package = registry.get("cabinet")
    assert package is not None
    data = package.mesh(hung.model)
    assert data is not None
    assert load_glb(data).bounds[:, 1].tolist() == pytest.approx(
        [1.6, 1.6 + 0.02 + 12 * 0.04445 + 0.04]
    )

    two = Entity.model_validate(
        {"id": "sw", "kind": "switch", "source": "sim", "attributes": {"units": 2, "slot": 3}}
    )
    switch = engine.resolve(two).view3d
    assert switch.model is not None
    assert switch.model.startswith("fallback-")  # a 2-unit switch
    assert switch.slots is None  # it holds nothing


def test_sirens_hang_on_walls_or_stand_on_poles() -> None:
    generator = default_generators().get("siren")
    parts = list(generator.parts)
    on_wall = load_glb(procedural_mesh(Fallback(generator="siren"), parts))
    on_pole = load_glb(procedural_mesh(Fallback(generator="siren", params={"pole": True}), parts))
    assert on_wall.bounds[0][1] == pytest.approx(2.6)  # glTF y is up: it hangs at its height
    assert on_pole.bounds[0][1] == pytest.approx(0, abs=1e-6)
    used = {int(p) for p in np.unique(on_wall.vertex_attributes["_PART"]) if p >= 0}
    assert {generator.parts[i] for i in used} == {"body", "beacon"}


def test_an_elevator_car_is_as_big_as_its_shaft_says_its_leaves_at_its_door() -> None:
    parts = ["body", "door_left", "door_right"]
    fallback = Fallback(generator="elevator_car", params={"size": [1.5, 1.2, 2.3], "door": 0.8})
    mesh = load_glb(procedural_mesh(fallback, parts))
    # glTF: x is the car's front, y up, z its right (its left is -z).
    assert mesh.bounds.flatten().tolist() == pytest.approx([-0.75, 0, -0.6, 0.75, 2.3, 0.6])
    part = np.asarray(mesh.vertex_attributes["_PART"]).ravel()
    left, right = mesh.vertices[part == 1], mesh.vertices[part == 2]
    assert min(left[:, 0].min(), right[:, 0].min()) > 0.6  # just inside its front
    assert (left[:, 2].max(), right[:, 2].min()) == pytest.approx((0.005, -0.005))  # closed
    assert left[:, 2].min() == pytest.approx(-0.405)  # half the door, and a centimetre over

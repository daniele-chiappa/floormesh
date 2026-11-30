"""Baking a floor scene into `scene.glb`."""

import json
import struct

import trimesh

from floormesh.mapping.gltf import scene_to_glb
from floormesh.mapping.primitives import PolygonPrimitive, PolylinePrimitive, Style
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene


def test_a_floor_of_lines_and_outlines_bakes_to_an_empty_scene() -> None:
    # A plan drawn as it is (lines, outlines without fill) has no surface to bake;
    # trimesh refused to export the empty scene, and the draft's build failed.
    scene = FloorScene(
        site="s",
        floor=FloorInfo(id="A"),
        bounds=Bounds(min=(0, 0), max=(10, 10)),
        primitives=(
            PolylinePrimitive(id="l", floor="A", layer="0", kind="line", points=((0, 0), (5, 5))),
            PolygonPrimitive(
                id="o",
                floor="A",
                layer="0",
                kind="shape",
                shape=((0, 0), (1, 0), (1, 1)),
                style=Style(stroke="#333333"),
            ),
        ),
    )

    data = scene_to_glb(scene)

    magic, version, length = struct.unpack("<4sII", data[:12])
    assert (magic, version, length) == (b"glTF", 2, len(data))
    size, kind = struct.unpack("<I4s", data[12:20])
    assert (kind, size % 4) == (b"JSON", 0)
    assert json.loads(data[20 : 20 + size])["scenes"] == [{}]
    loaded = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="glb")
    assert isinstance(loaded, trimesh.Scene)
    assert not loaded.geometry

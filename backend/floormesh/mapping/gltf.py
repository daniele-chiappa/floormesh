"""Bake a floor scene into a binary glTF (`scene.glb`) with trimesh.

Filled polygons become flat meshes (lifted a millimetre per draw order to
avoid z-fighting), extrusions become prisms; outlines, polylines, instances and
models are left to the clients. Colours are vertex colours, as the widget models use
(spec §9.2). glTF is y-up: site coordinates map to `(x, z, -y)` (ADR-0002).
"""

import json
import struct
from typing import Any, Final

import numpy as np
import shapely
import trimesh

from floormesh.mapping.primitives import ExtrusionPrimitive, PolygonPrimitive, Style
from floormesh.mapping.scene import FloorScene

Z_UP_TO_Y_UP: Final = np.array(
    [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
)
FLAT_STEP: Final = 0.001


def linear_rgba(colour: str, alpha: float = 1.0) -> list[int]:
    """`#rrggbb` (sRGB) as linear RGBA bytes: glTF vertex colours are linear."""
    value = colour.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return [
        *(round(_srgb_to_linear(int(value[i : i + 2], 16) / 255) * 255) for i in (0, 2, 4)),
        round(alpha * 255),
    ]


def _srgb_to_linear(channel: float) -> float:
    if channel <= 0.04045:
        return channel / 12.92
    return float(((channel + 0.055) / 1.055) ** 2.4)


def _rgba(style: Style) -> list[int]:
    return linear_rgba(style.fill or style.stroke or "#999999", style.opacity)


def scene_to_glb(scene: FloorScene) -> bytes:
    baked: Any = trimesh.Scene()  # trimesh's Scene is only partly typed
    for primitive in scene.primitives:
        # Outline-only polygons (no fill) are markings, not surfaces: left to clients, like lines.
        outline_only = isinstance(primitive, PolygonPrimitive) and primitive.style.fill is None
        if isinstance(primitive, PolygonPrimitive | ExtrusionPrimitive) and not outline_only:
            polygon = shapely.Polygon(primitive.shape, primitive.holes)
            if isinstance(primitive, ExtrusionPrimitive):
                mesh = trimesh.creation.extrude_polygon(polygon, primitive.height)
                mesh.apply_translation([0.0, 0.0, primitive.base_z])
            else:
                vertices, faces = trimesh.creation.triangulate_polygon(polygon)
                z = np.full((len(vertices), 1), primitive.draw_order * FLAT_STEP)
                mesh = trimesh.Trimesh(np.hstack([vertices, z]), faces, process=False)
            colors = np.tile(_rgba(primitive.style), (len(mesh.vertices), 1))
            mesh.visual = trimesh.visual.ColorVisuals(mesh=mesh, vertex_colors=colors)
            baked.add_geometry(mesh, node_name=primitive.id, geom_name=primitive.id)
    if not baked.geometry:
        return _empty_glb()
    baked.apply_transform(Z_UP_TO_Y_UP)
    data: bytes = baked.export(file_type="glb")
    return data


def _empty_glb() -> bytes:
    """A glTF of one empty scene: what a floor of lines and outlines alone bakes to (trimesh
    refuses to export an empty scene, and the build failed)."""
    document = json.dumps(
        {"asset": {"version": "2.0", "generator": "FloorMesh"}, "scene": 0, "scenes": [{}]},
        separators=(",", ":"),
    ).encode()
    document += b" " * (-len(document) % 4)  # chunks are 4-byte aligned, JSON padded with spaces
    header = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(document))
    return header + struct.pack("<I4s", len(document), b"JSON") + document

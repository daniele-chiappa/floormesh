"""Meshes of widgets: flat icon meshes from SVG, and model validation.

Every widget mesh uses the same convention (spec §9.2), so icons and models
are the same kind of object for clients: vertex colours (`COLOR_0`, linear as glTF
requires) carry the base colour, and the custom attribute `_PART` carries the index of the part in
the widget's `parts` list (`-1`: not a part, never recoloured). The entity's
front is `+x`; meshes are exported y-up, like scenes (ADR-0002).
"""

import json
import re
import struct
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Final
from xml.etree.ElementTree import Element

import numpy as np
import shapely
import trimesh
from defusedxml import ElementTree
from numpy.typing import NDArray

from floormesh.core.geometry import Vec2
from floormesh.mapping.generators import polygons
from floormesh.mapping.gltf import Z_UP_TO_Y_UP, linear_rgba
from floormesh.mapping.importers.svg import (
    SVG,
    element_geometry,
    svg_matrix,
    transform_geometry,
)

NO_PART: Final = -1.0
DEFAULT_COLOR: Final = "#8a8f98"
PAINT_STEP: Final = 0.0005
"""Metres between stacked icon shapes, so later shapes stay on top in 3D too."""

_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_SKIPPED = frozenset({"defs", "metadata", "title", "desc", "style", "symbol", "text", "image"})


class MeshError(ValueError):
    pass


@dataclass(slots=True)
class _Piece:
    polygon: shapely.Polygon
    color: str
    part: str | None


# --- SVG icons -------------------------------------------------------------------------------


def _fill(element: Element, inherited: str) -> str:
    fill = element.get("fill")
    style = element.get("style") or ""
    for declaration in style.split(";"):
        name, _, value = declaration.partition(":")
        if name.strip() == "fill":
            fill = value.strip()
    if fill is None or fill == "inherit":
        return inherited
    if fill == "none":
        return "none"
    if _HEX.match(fill):
        return fill if len(fill) == 7 else "#" + "".join(c * 2 for c in fill[1:])
    return DEFAULT_COLOR  # named colours and gradients are not supported: stay neutral


def _pieces(
    element: Element, matrix: NDArray[np.float64], fill: str, part: str | None, depth: int
) -> Iterator[_Piece]:
    if depth > 32:
        return
    for child in element:
        tag = child.tag.removeprefix(SVG) if isinstance(child.tag, str) else ""
        if tag in _SKIPPED:
            continue
        child_matrix = matrix @ svg_matrix(child.get("transform"))
        child_fill = _fill(child, fill)
        child_part = child.get("data-part") or part
        if tag == "g":
            yield from _pieces(child, child_matrix, child_fill, child_part, depth + 1)
            continue
        geometry = element_geometry(tag, child)
        if geometry is None or child_fill == "none":
            continue
        for polygon in polygons(transform_geometry(geometry, child_matrix)):
            yield _Piece(polygon, child_fill, child_part)


def rgba(color: str) -> list[int]:
    return linear_rgba(color)


def to_glb(mesh: trimesh.Trimesh) -> bytes:
    scene: Any = trimesh.Scene([mesh])  # trimesh's Scene is only partly typed
    scene.apply_transform(Z_UP_TO_Y_UP)
    data: bytes = scene.export(file_type="glb")
    return data


def build_mesh(
    vertices: Sequence[Any], faces: Sequence[Any], colors: Sequence[Any], parts: Sequence[float]
) -> trimesh.Trimesh:
    mesh = trimesh.Trimesh(np.asarray(vertices), np.asarray(faces), process=False)
    mesh.visual = trimesh.visual.ColorVisuals(mesh=mesh, vertex_colors=np.asarray(colors))
    mesh.vertex_attributes["_PART"] = np.asarray(parts, dtype=np.float32)
    return mesh


def icon_mesh(svg: bytes, parts: Sequence[str], size: Vec2) -> tuple[bytes, set[str]]:
    """Triangulate an SVG icon into a flat mesh of `size` metres, centred on the origin.

    Returns the `.glb` and the parts the icon uses. The SVG's `viewBox` is the
    icon's frame: its centre is the entity's position, and `+x` (right) its front.
    Only filled shapes are kept; strokes, text and images are ignored.
    """
    try:
        root = ElementTree.fromstring(svg)
    except Exception as error:
        raise MeshError(f"not a readable SVG file ({error})") from None
    min_x, min_y, width, height = _frame(root)
    pieces = list(_pieces(root, np.eye(3), _fill(root, "#000000"), root.get("data-part"), 0))
    if not pieces:
        raise MeshError("the icon has no filled shapes")

    index = {name: float(i) for i, name in enumerate(parts)}
    used = {piece.part for piece in pieces if piece.part is not None}
    if undeclared := used - set(parts):
        raise MeshError(f"the icon uses undeclared part(s) {', '.join(sorted(undeclared))}")

    scale_x, scale_y = size[0] / width, size[1] / height
    centre_x, centre_y = min_x + width / 2, min_y + height / 2
    vertices: list[list[float]] = []
    faces: list[list[int]] = []
    colors: list[list[int]] = []
    part_ids: list[float] = []
    for order, piece in enumerate(pieces):
        points, triangles = trimesh.creation.triangulate_polygon(piece.polygon)
        offset = len(vertices)
        for x, y in points:
            # SVG is y-down: flip so that the icon reads the same seen from above.
            vertices.append(
                [(x - centre_x) * scale_x, -(y - centre_y) * scale_y, order * PAINT_STEP]
            )
            colors.append(rgba(piece.color))
            part_ids.append(index.get(piece.part, NO_PART) if piece.part else NO_PART)
        faces.extend([int(a) + offset, int(b) + offset, int(c) + offset] for a, b, c in triangles)
    return to_glb(build_mesh(vertices, faces, colors, part_ids)), used


def _frame(root: Element) -> tuple[float, float, float, float]:
    view_box = root.get("viewBox")
    if view_box:
        values = [float(v) for v in re.split(r"[\s,]+", view_box.strip()) if v]
        if len(values) == 4 and values[2] > 0 and values[3] > 0:
            return values[0], values[1], values[2], values[3]
    raise MeshError("widget icons need a viewBox with a positive width and height")


# --- models ------------------------------------------------------------------------------------

_COMPONENTS: Final = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}


def _glb_chunks(data: bytes) -> tuple[dict[str, Any], bytes]:
    if len(data) < 20 or data[:4] != b"glTF":
        raise MeshError("not a binary glTF (.glb) file")
    json_length, json_type = struct.unpack_from("<I4s", data, 12)
    if json_type != b"JSON":
        raise MeshError("the .glb does not start with a JSON chunk")
    document: dict[str, Any] = json.loads(data[20 : 20 + json_length])
    binary = b""
    offset = 20 + json_length
    if offset + 8 <= len(data):
        bin_length, bin_type = struct.unpack_from("<I4s", data, offset)
        if bin_type == b"BIN\x00":
            binary = data[offset + 8 : offset + 8 + bin_length]
    return document, binary


def _accessor_values(document: dict[str, Any], binary: bytes, index: int) -> NDArray[np.float64]:
    accessor = document["accessors"][index]
    code = _COMPONENTS.get(accessor["componentType"])
    if code is None or accessor.get("type") != "SCALAR" or "bufferView" not in accessor:
        raise MeshError("_PART must be a scalar attribute")
    view = document["bufferViews"][accessor["bufferView"]]
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    item = struct.calcsize(code)
    stride = view.get("byteStride") or item
    count = accessor["count"]
    return np.array(
        [struct.unpack_from("<" + code, binary, start + i * stride)[0] for i in range(count)],
        dtype=np.float64,
    )


def check_model(data: bytes, parts: Sequence[str]) -> set[str]:
    """Check a widget model: vertex colours, `_PART` on every primitive, valid indices.

    Returns the parts the model uses.
    """
    document, binary = _glb_chunks(data)
    used: set[int] = set()
    primitives = [p for mesh in document.get("meshes", []) for p in mesh.get("primitives", [])]
    if not primitives:
        raise MeshError("the model has no mesh")
    for primitive in primitives:
        attributes = primitive.get("attributes", {})
        if "COLOR_0" not in attributes:
            raise MeshError("the model must carry vertex colours (COLOR_0)")
        if "_PART" not in attributes:
            raise MeshError("the model must carry the part of each vertex (_PART)")
        values = _accessor_values(document, binary, attributes["_PART"])
        used.update(int(v) for v in values if v >= 0)
    if out_of_range := sorted(i for i in used if i >= len(parts)):
        raise MeshError(f"_PART index {out_of_range[0]} is beyond the {len(parts)} declared parts")
    return {parts[i] for i in used}

"""SVG importer.

- Layers are Inkscape layers (`<g inkscape:groupmode="layer" inkscape:label="walls">`),
  groups with a `data-layer` attribute, or top-level groups named by their
  `inkscape:label` or `id`. Nested unnamed groups belong to their parent's layer.
- `path`, `rect`, `circle`, `ellipse`, `line`, `polyline` and `polygon` are read,
  with their `transform`s; curves are approximated by polylines.
- `data-*` attributes become shape properties (`data-height="5"` → `height`).
- Coordinates: one user unit is one `units` (default meters), and the y axis is
  flipped so that the bottom-left of the `viewBox` is the site origin. With a
  `calibration`, the drawing is fitted onto the anchors' site coordinates instead.

The XML is parsed with defusedxml: entity declarations and external references
are refused, as the files may come from users.
"""

import math
import re
from collections.abc import Iterator
from typing import Any, ClassVar, Final
from xml.etree.ElementTree import Element

import numpy as np
import shapely
import svgelements  # type: ignore[import-untyped]
from defusedxml import ElementTree
from numpy.typing import NDArray
from shapely.geometry.base import BaseGeometry

from floormesh.mapping.calibration import CalibrationError, fit_similarity
from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.manifest import UNIT_TO_METERS, SourceSpec
from floormesh.mapping.shapes import Affine2D, Shape

SVG: Final = "{http://www.w3.org/2000/svg}"
INKSCAPE: Final = "{http://www.inkscape.org/namespaces/inkscape}"
CURVE_SEGMENTS: Final = 16
CIRCLE_SEGMENTS: Final = 48
MAX_DEPTH: Final = 64
_NUMBER = re.compile(r"^\s*(-?[\d.]+(?:e-?\d+)?)")


def _number(value: str | None, default: float = 0.0) -> float:
    if value is None:
        return default
    match = _NUMBER.match(value)
    return float(match[1]) if match else default


def svg_matrix(transform: str | None) -> NDArray[np.float64]:
    if not transform:
        return np.eye(3)
    m = svgelements.Matrix(transform)
    return np.array([[m.a, m.c, m.e], [m.b, m.d, m.f], [0.0, 0.0, 1.0]])


def _properties(element: Element) -> dict[str, Any]:
    props: dict[str, Any] = {
        key[5:].replace("-", "_"): value
        for key, value in element.attrib.items()
        if key.startswith("data-") and key != "data-layer"
    }
    if element.get("id") and "id" not in props:
        props["id"] = element.get("id")
    if label := element.get(f"{INKSCAPE}label"):
        props.setdefault("name", label)
    return props


class SvgImporter:
    extensions: ClassVar[tuple[str, ...]] = ("svg",)

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        try:
            root = ElementTree.fromstring(data)
        except Exception as error:  # defusedxml raises several exception types
            raise SourceImportError(f"{source.file}: not a readable SVG file ({error})") from None
        if root.tag != f"{SVG}svg":
            raise SourceImportError(f"{source.file}: the root element is not <svg>")

        result = ImportResult()
        anchors = source.calibration.anchors_layer if source.calibration else None
        raw: list[Shape] = list(self._walk(root, np.eye(3), None, 0, anchors, result))
        transform = self._site_transform(root, raw, source, result)
        result.shapes = [
            Shape(shape.layer, transform.apply(shape.geometry), shape.properties) for shape in raw
        ]
        return result

    # --- document traversal -------------------------------------------------------------

    def _walk(
        self,
        element: Element,
        matrix: NDArray[np.float64],
        layer: str | None,
        depth: int,
        anchors_layer: str | None,
        result: ImportResult,
    ) -> Iterator[Shape]:
        if depth > MAX_DEPTH:
            result.warnings.append("groups nested too deeply were skipped")
            return
        for child in element:
            tag = child.tag.removeprefix(SVG) if isinstance(child.tag, str) else ""
            child_matrix = matrix @ svg_matrix(child.get("transform"))
            if tag == "g":
                child_layer = self._layer_of(child, layer, depth)
                yield from self._walk(
                    child, child_matrix, child_layer, depth + 1, anchors_layer, result
                )
            elif tag in ("defs", "metadata", "title", "desc", "style", "symbol"):
                continue
            else:
                geometry = element_geometry(
                    tag, child, anchor=layer is not None and layer == anchors_layer
                )
                if geometry is None:
                    if tag not in ("text", "tspan", "image", "use", "namedview"):
                        result.warnings.append(f"unsupported element <{tag}> skipped")
                    continue
                properties = _properties(child)
                for part in getattr(geometry, "geoms", [geometry]):
                    yield Shape(layer or "0", transform_geometry(part, child_matrix), properties)

    @staticmethod
    def _layer_of(group: Element, inherited: str | None, depth: int) -> str | None:
        if explicit := group.get("data-layer"):
            return explicit
        if group.get(f"{INKSCAPE}groupmode") == "layer" and group.get(f"{INKSCAPE}label"):
            return group.get(f"{INKSCAPE}label")
        if depth == 0 and inherited is None:
            return group.get(f"{INKSCAPE}label") or group.get("id")
        return inherited

    # --- document space → site space -----------------------------------------------------

    def _site_transform(
        self, root: Element, shapes: list[Shape], source: SourceSpec, result: ImportResult
    ) -> Affine2D:
        flip = Affine2D(np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, 1.0]]))
        if source.calibration is not None:
            anchors = [s for s in shapes if s.layer == source.calibration.anchors_layer]
            pairs = [
                (
                    (s.geometry.centroid.x, -s.geometry.centroid.y),
                    (float(s.properties["x"]), float(s.properties["y"])),
                )
                for s in anchors
                if "x" in s.properties and "y" in s.properties
            ]
            try:
                calibrated = fit_similarity([p[0] for p in pairs], [p[1] for p in pairs])
            except CalibrationError as error:
                raise SourceImportError(
                    f"{source.file}: calibration with layer "
                    f"{source.calibration.anchors_layer!r} failed: {error}"
                ) from None
            if calibrated.residual > 0.05:
                result.warnings.append(
                    f"calibration anchors disagree by up to {calibrated.residual:.2f} m"
                )
            return flip.then(calibrated.transform)

        min_x, min_y, _, height = _view_box(root)
        unit = UNIT_TO_METERS[source.units or "m"]
        origin = Affine2D(np.array([[1.0, 0.0, -min_x], [0.0, -1.0, min_y + height], [0, 0, 1.0]]))
        return origin.then(
            Affine2D.from_parts(scale=unit, rotation_deg=source.rotation, offset=source.offset)
        )


def element_geometry(tag: str, element: Element, *, anchor: bool = False) -> Any:
    """Geometry of one SVG shape element in its own coordinates, or `None`.

    Circles become points when `anchor` is set (calibration anchors).
    """
    get = element.get
    if tag == "rect":
        x, y = _number(get("x")), _number(get("y"))
        w, h = _number(get("width")), _number(get("height"))
        return shapely.box(x, y, x + w, y + h) if w > 0 and h > 0 else None
    if tag == "circle":
        cx, cy, r = _number(get("cx")), _number(get("cy")), _number(get("r"))
        return shapely.Point(cx, cy) if anchor else _ellipse(cx, cy, r, r)
    if tag == "ellipse":
        return _ellipse(
            _number(get("cx")), _number(get("cy")), _number(get("rx")), _number(get("ry"))
        )
    if tag == "line":
        return shapely.LineString(
            [(_number(get("x1")), _number(get("y1"))), (_number(get("x2")), _number(get("y2")))]
        )
    if tag in ("polyline", "polygon"):
        values = [float(v) for v in re.split(r"[\s,]+", (get("points") or "").strip()) if v]
        points = list(zip(values[::2], values[1::2], strict=False))
        if tag == "polygon" and len(points) >= 3:
            return shapely.Polygon(points)
        return shapely.LineString(points) if len(points) >= 2 else None
    if tag == "path":
        return _path(get("d") or "")
    return None


def _view_box(root: Element) -> tuple[float, float, float, float]:
    if view_box := root.get("viewBox"):
        values = [float(v) for v in re.split(r"[\s,]+", view_box.strip()) if v]
        if len(values) == 4:
            return values[0], values[1], values[2], values[3]
    return 0.0, 0.0, _number(root.get("width")), _number(root.get("height"))


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> shapely.Polygon | None:
    if rx <= 0 or ry <= 0:
        return None
    angles = np.linspace(0, math.tau, CIRCLE_SEGMENTS, endpoint=False)
    return shapely.Polygon(np.column_stack([cx + rx * np.cos(angles), cy + ry * np.sin(angles)]))


def _path(d: str) -> Any:
    """Closed subpaths become polygons, open ones lines; several become a collection."""
    try:
        path = svgelements.Path(d)
    except Exception:
        return None
    parts: list[BaseGeometry] = []
    for subpath in path.as_subpaths():
        points: list[tuple[float, float]] = []
        closed = False
        for segment in subpath:
            if isinstance(segment, svgelements.Move):
                points.append((segment.end.x, segment.end.y))
            elif isinstance(segment, svgelements.Close):
                closed = True
            elif isinstance(segment, svgelements.Line):
                points.append((segment.end.x, segment.end.y))
            else:
                samples = segment.npoint(np.linspace(0, 1, CURVE_SEGMENTS + 1)[1:])
                points.extend((float(x), float(y)) for x, y in samples)
        if closed and len(points) >= 3:
            parts.append(shapely.Polygon(points))
        elif len(points) >= 2:
            parts.append(shapely.LineString(points))
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else shapely.GeometryCollection(parts)


def transform_geometry(geometry: Any, matrix: NDArray[np.float64]) -> Any:
    a, c, e = matrix[0]
    b, d, f = matrix[1]
    return shapely.affinity.affine_transform(geometry, [a, c, b, d, e, f])

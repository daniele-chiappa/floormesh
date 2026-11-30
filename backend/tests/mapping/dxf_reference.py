"""The DXF importer of release 0.7.0, frozen: the reference the importer of now must
match (iteration 17).

The importer of now reads blocks once and makes its shapes in bulk; it must still give
the same shapes, in the same order, with the same properties: generators give
primitives their ids in the order of the shapes, and zones, views, `suppress` lists and
sketches name those ids. `tests/mapping/test_import_reference.py` compares the two on a
corpus of drawings, and `scripts/bench/same_import.py` on a drawing of your own. Do not
change this file but to follow an API it uses; a fix to the importer that changes its
output on purpose bumps `PIPELINE_REVISION` and changes this file the same way.
"""

import io
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, ClassVar, Final, Literal

import shapely
from ezdxf import bbox, recover
from ezdxf import path as dxf_path
from ezdxf.audit import Auditor
from ezdxf.document import Drawing
from ezdxf.dynblkhelper import get_dynamic_block_record_handle, is_dynamic_block_definition
from ezdxf.entities.dxfgfx import DXFGraphic
from ezdxf.entities.hatch import Hatch
from ezdxf.entities.insert import Insert
from ezdxf.entities.point import Point
from ezdxf.math import BoundingBox
from shapely.errors import GEOSException
from shapely.geometry.base import BaseGeometry, BaseMultipartGeometry

from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.manifest import UNIT_TO_METERS, BlockAction, LayerFilter, SourceSpec
from floormesh.mapping.patterns import Pattern, compile_pattern
from floormesh.mapping.shapes import Affine2D, Shape

INSUNITS_TO_METERS: Final = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
MAX_BLOCK_DEPTH: Final = 16
FLATTENING_METERS: Final = 0.01
"""Curves are approximated within one centimetre."""
MERGE_GRID_METERS: Final = 0.001
"""Lines meeting within a millimetre are joined: scenes are rounded to millimetres."""
SIMPLIFY_GRID_METERS: Final = 1e-6
"""Outlines go on a micrometre grid before GEOS simplifies them or makes them valid
(`_simplified`, `_clipped`): coordinates near zero can hold it forever."""

type _Whole = tuple[Literal["point", "footprint"], str]
"""A block reference kept whole, and the block name it goes by."""


@dataclass(frozen=True, slots=True)
class _Rules:
    """What a source asks of the walk through its model space and blocks."""

    as_points: Sequence[Pattern] = ()
    hidden: Mapping[str, str] | None = None
    """Layers CAD does not show, by lower-case name, with the reason; `None`: keep all."""
    layers: LayerFilter | None = None
    blocks: Sequence[tuple[Pattern, BlockAction]] = ()
    names: "_BlockNames | None" = None
    crop: shapely.Polygon | None = None
    """In the drawing's coordinates, prepared."""
    extents: "_BlockExtents | None" = None


class _BlockNames:
    """The names block rules match: a dynamic block's own rather than that of the anonymous
    block CAD inserts for one of its variants. Each block is looked up once."""

    def __init__(self, doc: Drawing) -> None:
        self._doc = doc
        self._names: dict[str, str] = {}

    def of(self, insert: Insert) -> str:
        name = str(insert.dxf.name)
        if name not in self._names:
            self._names[name] = rule_name(self._doc, name)
        return self._names[name]


def rule_name(doc: Drawing, block: str) -> str:
    """The name block rules match for a block: a dynamic block's own name when `block` is
    the anonymous one CAD made for one of its variants, else `block` itself."""
    layout = doc.blocks.get(block)
    if layout is None or is_dynamic_block_definition(layout.block_record):
        return block
    handle = get_dynamic_block_record_handle(layout.block_record)
    record = doc.entitydb.get(handle) if handle else None
    return str(record.dxf.name) if record is not None else block


def read_drawing(data: bytes, file: str) -> tuple[Drawing, Auditor]:
    """A DXF file read, repaired where it can be."""
    try:
        return recover.read(io.BytesIO(data))
    except Exception as error:
        raise SourceImportError(f"{file}: not a readable DXF file ({error})") from None


class _Footprints:
    """The smallest rotated rectangle around what a block draws: measured once per block,
    in its own coordinates, then placed with each reference."""

    def __init__(self, doc: Drawing, tolerance: float) -> None:
        self._doc = doc
        self._tolerance = tolerance
        self._outlines: dict[str, BaseGeometry | None] = {}

    def of(self, insert: Insert) -> BaseGeometry | None:
        """The reference's footprint in the drawing, or `None` for a block drawing nothing."""
        name = str(insert.dxf.name)
        if name not in self._outlines:
            block = self._doc.blocks.get(name)
            points = self._points(block, 0) if block is not None else []
            self._outlines[name] = (
                shapely.oriented_envelope(shapely.MultiPoint(points)) if points else None
            )
        outline = self._outlines[name]
        if outline is None:
            return None
        x, y, translation = (insert.matrix44().get_row(i) for i in (0, 1, 3))
        return shapely.affinity.affine_transform(
            outline, [x[0], y[0], x[1], y[1], translation[0], translation[1]]
        )

    def _points(self, entities: Iterable[DXFGraphic], depth: int) -> list[tuple[float, float]]:
        points: list[tuple[float, float]] = []
        for entity in entities:
            if not isinstance(entity, Insert):
                for geometry in _geometries(entity, self._tolerance) or ():
                    points.extend((x, y) for x, y in shapely.get_coordinates(geometry))
            elif depth < MAX_BLOCK_DEPTH:
                for copy in entity.multi_insert() if entity.mcount > 1 else (entity,):
                    try:
                        children = list(copy.virtual_entities())
                    except Exception:  # an unreadable nested block: the rest still counts
                        children = []
                    points += self._points(children, depth + 1)
        return points


class _BlockExtents:
    """Where block references lie in the drawing, from their block's extents: each block is
    measured once, in its own coordinates."""

    def __init__(self, doc: Drawing) -> None:
        self._doc = doc
        self._cache = bbox.Cache()
        self._boxes: dict[str, BoundingBox | None] = {}

    def of(self, insert: Insert) -> BaseGeometry | None:
        """The reference's outline in the drawing, or `None` when unknown (an empty or
        missing block)."""
        name = str(insert.dxf.name)
        if name not in self._boxes:
            block = self._doc.blocks.get(name)
            measured = bbox.extents(block, cache=self._cache) if block is not None else None
            self._boxes[name] = measured if measured is not None and measured.has_data else None
        box = self._boxes[name]
        if box is None:
            return None
        low, high = box.extmin, box.extmax
        corners = [
            (x, y, z) for x in (low.x, high.x) for y in (low.y, high.y) for z in (low.z, high.z)
        ]
        placed = insert.matrix44().transform_vertices(corners)
        return shapely.MultiPoint([(v.x, v.y) for v in placed]).convex_hull


class ReferenceDxfImporter:
    extensions: ClassVar[tuple[str, ...]] = ("dxf",)

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        doc, auditor = read_drawing(data, source.file)
        result = ImportResult()
        if auditor.has_errors:
            result.warnings.append(
                f"{len(auditor.errors)} structural error(s) repaired while reading"
            )

        scale = self._scale(doc, source, result)
        tolerance = FLATTENING_METERS / scale
        grid = SIMPLIFY_GRID_METERS / scale  # the same grid, in the drawing's units
        transform = Affine2D.from_parts(
            scale=scale, rotation_deg=source.rotation, offset=source.offset
        )
        skipped: dict[str, int] = {}
        crop = source.crop_polygon
        if crop is not None:
            shapely.prepare(crop)
        rules = _Rules(
            as_points=[compile_pattern(p) for p in source.blocks_as_points],
            hidden=_hidden_layers(doc) if source.skip_hidden else None,
            layers=source.layers,
            blocks=[(compile_pattern(rule.match), rule.action) for rule in source.blocks],
            names=_BlockNames(doc) if source.blocks else None,
            crop=crop,
            extents=_BlockExtents(doc) if crop is not None else None,
        )
        footprints = _Footprints(doc, tolerance)
        for entity, layer, whole in _entities(doc.modelspace(), None, 0, result, rules):
            properties: dict[str, Any] = {}
            if whole is not None and isinstance(entity, Insert):  # a block kept whole
                action, name = whole
                if action == "point":
                    point, properties = _block_point(doc, entity, name, scale, source)
                    geometries: list[BaseGeometry] = [point]
                else:
                    outline = footprints.of(entity)
                    geometries = [outline] if outline is not None else []
                    properties = {"block": name}
            else:
                found = _geometries(entity, tolerance)
                if found is None:
                    skipped[entity.dxftype()] = skipped.get(entity.dxftype(), 0) + 1
                    continue
                geometries = found
            if crop is not None and geometries:
                geometries = [part for g in geometries for part in _clipped(g, crop, grid)]
                if not geometries:
                    result.skipped["outside_crop"] += 1
                    continue
            for geometry in geometries:
                result.shapes.append(Shape(layer, transform.apply(geometry), dict(properties)))
        # In site metres, in this order: what is joined may then be simplified, and what is
        # left small after both goes.
        if source.merge:
            result.shapes = _merged(result.shapes)
        if source.simplify is not None:
            result.shapes = [_simplified(s, source.simplify) for s in result.shapes]
        if source.min_size is not None:
            _leave_small_out(result, source.min_size)
        for kind, count in sorted(skipped.items()):
            if kind not in ("TEXT", "MTEXT", "DIMENSION", "ATTRIB", "ATTDEF", "VIEWPORT"):
                result.warnings.append(
                    f"{count} unsupported {kind} entit{'y' if count == 1 else 'ies'} skipped"
                )
        return result

    @staticmethod
    def _scale(doc: Drawing, source: SourceSpec, result: ImportResult) -> float:
        if source.units is not None:
            return UNIT_TO_METERS[source.units]
        insunits = int(doc.header.get("$INSUNITS", 0))
        if insunits in INSUNITS_TO_METERS:
            return INSUNITS_TO_METERS[insunits]
        result.warnings.append("drawing units unknown ($INSUNITS unset): assuming meters")
        return 1.0


def _hidden_layers(doc: Drawing) -> dict[str, str]:
    """The layers CAD does not show, by lower-case name (CAD names ignore case)."""
    hidden = {}
    for layer in doc.layers:
        if layer.is_frozen():
            hidden[str(layer.dxf.name).lower()] = "layer_frozen"
        elif layer.is_off():
            hidden[str(layer.dxf.name).lower()] = "layer_off"
    return hidden


def _entities(
    container: Any,
    parent_layer: str | None,
    depth: int,
    result: ImportResult,
    rules: _Rules,
) -> Iterator[tuple[DXFGraphic, str, _Whole | None]]:
    """The entities to draw, with their layer; block references kept whole come as they
    are, with what to make of them."""
    for entity in container:
        layer = str(entity.dxf.get("layer", "0"))
        if layer == "0" and parent_layer is not None:
            layer = parent_layer
        action: BlockAction | None = None
        whole: _Whole | None = None
        if isinstance(entity, Insert):
            action, name = _action(entity, layer, rules)
            if action == "point" or action == "footprint":
                whole = (action, name)
        if rules.hidden is not None:
            invisible = bool(entity.dxf.get("invisible", 0))
            reason = "invisible" if invisible else rules.hidden.get(layer.lower())
            # A reference on a layer turned off still shows what its block draws on other
            # layers (what it draws on layer 0 takes its layer, and goes), unless it is kept
            # whole.
            if reason is not None and (
                reason != "layer_off" or whole is not None or action is None
            ):
                result.skipped[reason] += 1
                continue
        if rules.layers is not None and not rules.layers.keeps(layer):
            result.skipped["layer_excluded"] += 1
            continue
        if action == "drop":
            result.skipped["block_dropped"] += 1
            continue
        if isinstance(entity, Insert) and entity.mcount > 1:
            # An array of references (MINSERT): each copy, as a reference of its own.
            yield from _entities(entity.multi_insert(), parent_layer, depth, result, rules)
            continue
        if whole is not None:
            yield entity, layer, whole
            continue
        if isinstance(entity, Insert):
            if rules.crop is not None and rules.extents is not None:
                outline = rules.extents.of(entity)
                if outline is not None and not rules.crop.intersects(outline):
                    result.skipped["outside_crop"] += 1  # never exploded
                    continue
            if depth >= MAX_BLOCK_DEPTH:
                result.warnings.append("blocks nested too deeply were skipped")
                continue
            try:
                children = list(entity.virtual_entities())
            except Exception as error:
                result.warnings.append(f"block {entity.dxf.get('name')!r} skipped: {error}")
                continue
            yield from _entities(children, layer, depth + 1, result, rules)
        else:
            yield entity, layer, None


def _action(insert: Insert, layer: str, rules: _Rules) -> tuple[BlockAction, str]:
    """What becomes of a block reference, and the block name that goes with it: the first
    rule naming its block, else a point on a layer of `blocks_as_points`, else exploded."""
    if rules.blocks and rules.names is not None:
        name = rules.names.of(insert)
        for pattern, action in rules.blocks:
            if pattern.search(name):
                return action, name
    if any(p.search(layer) for p in rules.as_points):
        return "point", str(insert.dxf.name)
    return "explode", str(insert.dxf.name)


def _block_point(
    doc: Drawing, insert: Insert, name: str, scale: float, source: SourceSpec
) -> tuple[shapely.Point, dict[str, Any]]:
    """A block reference as a point in the drawing's coordinates, with its properties:
    centred on its insertion line along the block's x extent, with its rotation and width
    (a door block: its jambs), and `name` as its block."""
    xscale = float(insert.dxf.get("xscale", 1.0))
    yscale = float(insert.dxf.get("yscale", 1.0))
    rotation = float(insert.dxf.get("rotation", 0.0))
    box = bbox.extents(doc.blocks.get(str(insert.dxf.name)) or [])
    low, high = (box.extmin.x, box.extmax.x) if box.has_data else (0.0, 0.0)
    local = (low + high) / 2 * xscale
    angle = math.radians(rotation)
    x = insert.dxf.insert.x + local * math.cos(angle)
    y = insert.dxf.insert.y + local * math.sin(angle)
    properties: dict[str, Any] = {
        "block": name,
        "rotation": rotation + source.rotation,
        "width": abs(high - low) * abs(xscale) * scale,
    }
    if xscale * yscale < 0:  # mirrored: its hinges on the other side
        properties["hinge"] = "right"
    return shapely.Point(x, y), properties


def _clipped(geometry: BaseGeometry, crop: shapely.Polygon, grid: float) -> list[BaseGeometry]:
    """The parts of `geometry` inside `crop`, of the same kind: a line crossing it twice
    gives two lines, a polygon touching it along an edge gives nothing. An outline crossing
    itself, as CAD ones may, is made valid first, on a grid of `grid` (drawing units) that
    takes coordinates near zero away; what GEOS still cannot cut is kept whole."""
    try:
        if crop.contains(geometry):
            return [geometry]
        if not crop.intersects(geometry):
            return []
        valid = geometry
        if not geometry.is_valid:
            valid = shapely.make_valid(shapely.set_precision(geometry, grid, mode="pointwise"))
        cut = shapely.intersection(valid, crop)
    except GEOSException:
        return [geometry]
    kind = type(geometry)
    return [part for part in _parts(cut) if isinstance(part, kind) and not part.is_empty]


def _parts(geometry: BaseGeometry) -> Iterator[BaseGeometry]:
    if isinstance(geometry, BaseMultipartGeometry):
        for part in geometry.geoms:
            yield from _parts(part)
    else:
        yield geometry


def _merged(shapes: list[Shape]) -> list[Shape]:
    """The lines of each layer that share an end joined into polylines, where two of them
    meet and no more (not through a T); a chain that closes becomes a polygon. A layer's
    lines take the place of its first one; other shapes stay as they are."""
    lines: dict[str, list[shapely.LineString]] = {}
    for shape in shapes:
        if isinstance(shape.geometry, shapely.LineString) and not shape.properties:
            lines.setdefault(shape.layer, []).append(shape.geometry)
    merged: list[Shape] = []
    for shape in shapes:
        if not isinstance(shape.geometry, shapely.LineString) or shape.properties:
            merged.append(shape)
            continue
        layer_lines = lines.pop(shape.layer, None)
        if layer_lines is None:  # this layer's lines are already in
            continue
        # Rounded vertex by vertex: noding them would split lines where they cross.
        snapped = shapely.set_precision(
            shapely.MultiLineString(layer_lines), MERGE_GRID_METERS, mode="pointwise"
        )
        for part in _parts(shapely.line_merge(snapped)):
            if isinstance(part, shapely.LineString) and part.length > 0:
                closed = part.is_ring  # closed and not crossing itself
                merged.append(Shape(shape.layer, shapely.Polygon(part.coords) if closed else part))
    return merged


def _simplified(shape: Shape, tolerance: float) -> Shape:
    """A line by Douglas-Peucker; a polygon by GEOS's simplifier keeping it valid. Both
    once their vertices are on a micrometre grid: on coordinates near zero (subnormal
    numbers) that simplifier loops forever and Douglas-Peucker divides by zero, and scenes
    are rounded to millimetres anyway. What GEOS cannot simplify (a polygon crossing
    itself, as CAD outlines may) stays as it is."""
    simpler: BaseGeometry
    if not isinstance(shape.geometry, (shapely.Polygon, shapely.LineString)):
        return shape
    try:
        snapped = shapely.set_precision(shape.geometry, SIMPLIFY_GRID_METERS, mode="pointwise")
        polygon = isinstance(shape.geometry, shapely.Polygon)
        simpler = shapely.simplify(snapped, tolerance, preserve_topology=polygon)
    except GEOSException:
        return shape
    if simpler.is_empty or type(simpler) is not type(shape.geometry):
        return shape
    return replace(shape, geometry=simpler)


def _leave_small_out(result: ImportResult, size: float) -> None:
    """Lines and polygons fitting in a square of side `size` go; points stay."""
    kept = [s for s in result.shapes if s.kind == "point" or _extent(s.geometry) >= size]
    if dropped := len(result.shapes) - len(kept):
        result.skipped["under_min_size"] += dropped
        result.shapes = kept


def _extent(geometry: BaseGeometry) -> float:
    min_x, min_y, max_x, max_y = geometry.bounds
    return float(max(max_x - min_x, max_y - min_y))


def _geometries(entity: DXFGraphic, tolerance: float) -> list[Any] | None:
    if isinstance(entity, Point):
        location = entity.dxf.location
        return [shapely.Point(location.x, location.y)]
    try:
        paths = (
            dxf_path.from_hatch(entity)
            if isinstance(entity, Hatch)
            else [dxf_path.make_path(entity)]
        )
    except TypeError:
        return None
    geometries: list[Any] = []
    for path in paths:
        for sub_path in path.sub_paths():
            points = [(v.x, v.y) for v in sub_path.flattening(distance=tolerance)]
            if len(points) < 2:
                continue
            closed = sub_path.is_closed or isinstance(entity, Hatch)
            if closed and len(points) >= 4:
                geometries.append(shapely.Polygon(points))
            else:
                geometries.append(shapely.LineString(points))
    return geometries

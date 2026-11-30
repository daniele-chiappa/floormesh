"""DXF importer (ezdxf).

Reads the model space: lines, polylines, arcs, circles, ellipses, splines,
hatches and points. Block references are expanded recursively, arrays of them
(MINSERT) copy by copy, and entities
drawn on layer `0` inside a block take the layer of the reference, as in CAD. What a
block draws in straight lines is read once, in the block's coordinates, and each
reference places it with its matrix; its curves are copied and placed one by one, as
ezdxf's virtual entities are, so that every shape is what it was; and straight shapes
are made at the end, all at once, then moved into the site's metres at once
(iteration 17);
on the layers of `blocks_as_points`, they are kept whole as points instead
(door blocks, ADR-0022), and rules by block name make references points, footprints
or nothing. What a source asks to leave out goes: what CAD does not show, layers by
pattern, what lies outside a crop, what is too small; lines can be joined and
simplified (ADR-0057).
Units come from the manifest, else from the `$INSUNITS` header. DXF is y-up
like the site frame, so no flip is needed.
"""

import contextlib
import gc
import io
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, ClassVar, Final, Literal

import numpy as np
import shapely
from ezdxf import bbox, recover
from ezdxf import path as dxf_path
from ezdxf.audit import Auditor
from ezdxf.document import Drawing
from ezdxf.dynblkhelper import get_dynamic_block_record_handle, is_dynamic_block_definition
from ezdxf.entities.copy import CopyNotSupported
from ezdxf.entities.dxfgfx import DXFGraphic
from ezdxf.entities.ellipse import Ellipse
from ezdxf.entities.hatch import Hatch
from ezdxf.entities.insert import Insert
from ezdxf.entities.line import Line
from ezdxf.entities.lwpolyline import LWPolyline
from ezdxf.entities.point import Point
from ezdxf.entities.polyline import Polyline
from ezdxf.entities.solid import Face3d
from ezdxf.explode import virtual_block_reference_entities
from ezdxf.filemanagement import dxf_stream_info
from ezdxf.filemanagement import read as load_drawing
from ezdxf.lldxf.const import DXFStructureError
from ezdxf.math import ABS_TOL, REL_TOL, BoundingBox, Matrix44, Vec3
from ezdxf.math.transformtools import InsertTransformationError, NonUniformScalingError
from numpy.typing import NDArray
from shapely.errors import GEOSException
from shapely.geometry.base import BaseGeometry, BaseMultipartGeometry

from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.manifest import UNIT_TO_METERS, BlockAction, LayerFilter, SourceSpec
from floormesh.mapping.patterns import Pattern, compile_pattern
from floormesh.mapping.phases import phase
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
    straight: "_Straight | None" = None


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
    """A DXF file read, repaired where it can be. ezdxf's loader reads a sound file a
    third quicker than its recovery, which loads what the loader cannot: a file whose
    structure needs repairing (iteration 17)."""
    doc = _loaded(data)
    if doc is not None:
        return doc, doc.audit()
    try:
        return recover.read(io.BytesIO(data))
    except Exception as error:
        raise SourceImportError(f"{file}: not a readable DXF file ({error})") from None


def _loaded(data: bytes) -> Drawing | None:
    """The file as ezdxf's loader reads it, `None` when it cannot: the recovery tells
    what is wrong."""
    try:
        # The header names its encoding: utf-8 since AutoCAD 2007, a code page before.
        header = io.TextIOWrapper(io.BytesIO(data), encoding="cp1252", errors="ignore")
        encoding = dxf_stream_info(header).encoding
        return load_drawing(
            io.TextIOWrapper(io.BytesIO(data), encoding=encoding, errors="surrogateescape")
        )
    except Exception:
        return None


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


@dataclass(frozen=True, slots=True)
class _Outline:
    """What a straight entity of a block draws, in the block's coordinates: the vertices
    of each of its paths, as ezdxf's path makes them (x, y, z), or its point."""

    paths: tuple[NDArray[np.float64], ...]
    point: bool = False


class _Straight:
    """The straight entities of the drawing's blocks, read once each: lines, polylines
    without arcs, 3D faces and points, whose vertices a reference's matrix places as
    ezdxf would have placed a copy of them."""

    def __init__(self, tolerance: float) -> None:
        self._tolerance = tolerance
        self._outlines: dict[str, _Outline | None] = {}
        """By handle: entities of the drawing; a virtual one (no handle) is read each time."""

    def of(self, entity: DXFGraphic) -> "_Outline | None":
        handle = entity.dxf.handle
        if handle is None:
            return self._read(entity)
        if handle not in self._outlines:
            self._outlines[handle] = self._read(entity)
        return self._outlines[handle]

    def _read(self, entity: DXFGraphic) -> _Outline | None:
        if type(entity) is Point:
            location = entity.dxf.location
            return _Outline((np.array([[location.x, location.y, location.z]]),), point=True)
        if type(entity) is Line:  # its path: from its start to its end
            start, end = entity.dxf.start, entity.dxf.end
            return _Outline((np.array([[start.x, start.y, start.z], [end.x, end.y, end.z]]),))
        if type(entity) is LWPolyline:
            if entity.has_arc:
                return None
        elif type(entity) is Polyline:
            if not entity.is_2d_polyline or entity.has_arc or entity.dxf.flags & (2 | 4):
                return None  # curves fitted through its vertices, or arcs
        elif type(entity) not in (Line, Face3d):
            return None
        path = dxf_path.make_path(entity)
        return _Outline(
            tuple(
                np.array([(v.x, v.y, v.z) for v in sub.flattening(distance=self._tolerance)])
                for sub in path.sub_paths()
            )
        )


@dataclass(frozen=True, slots=True)
class _Placed:
    """A straight entity of a block, where a reference places it: the block's own entity
    (its layer and flags) and the reference's matrix."""

    entity: DXFGraphic
    outline: _Outline
    matrix: Matrix44

    @property
    def dxf(self) -> Any:
        return self.entity.dxf

    def dxftype(self) -> str:
        return str(self.entity.dxftype())

    def geometries(self) -> list[BaseGeometry]:
        """As `_geometries` makes them of the entity placed, in the drawing's coordinates."""
        m = list(self.matrix)
        geometries: list[BaseGeometry] = []
        for vertices in self.outline.paths:
            x, y, z = vertices[:, 0], vertices[:, 1], vertices[:, 2]
            # As Matrix44.transform computes it, term by term: the same floats.
            placed = np.stack(
                [x * m[0] + y * m[4] + z * m[8] + m[12], x * m[1] + y * m[5] + z * m[9] + m[13],
                 x * m[2] + y * m[6] + z * m[10] + m[14]], axis=1,
            )  # fmt: skip
            if self.outline.point:
                return [shapely.Point(placed[0, 0], placed[0, 1])]
            if len(placed) < 2:
                continue
            points = placed[:, :2]
            closed = Vec3(placed[0]).isclose(Vec3(placed[-1]))
            if closed and len(points) >= 4:
                geometries.append(shapely.Polygon(points))
            else:
                geometries.append(shapely.LineString(points))
        return geometries


class _Shapes:
    """An import's shapes, in the order the walk finds them, made at its end in bulk: the
    vertices of straight entities placed by their references' matrices at once, made
    lines, polygons and points at once, then every shape moved into the site's metres at
    once; each computed as one at a time computed it, the same floats."""

    def __init__(self) -> None:
        self._layers: list[str] = []
        self._properties: list[dict[str, Any]] = []
        self._geometries: list[BaseGeometry | None] = []
        """Each shape's geometry in the drawing's coordinates, `None` for one of the paths."""
        self._paths: list[NDArray[np.float64]] = []
        self._slots: list[int] = []
        """The shape each path makes."""
        self._placed_by: list[int] = []
        """Each path's matrix, as an index in `_matrices`; -1: where it is already."""
        self._points: list[bool] = []
        self._matrices: list[list[float]] = []
        self._last: Matrix44 | None = None
        """The matrix last placed by: a reference's entities come one after another."""

    def add(
        self, layer: str, geometries: Iterable[BaseGeometry], properties: dict[str, Any]
    ) -> None:
        for geometry in geometries:
            self._layers.append(layer)
            self._properties.append(dict(properties))
            self._geometries.append(geometry)

    def place(self, layer: str, outline: _Outline, matrix: Matrix44 | None) -> None:
        """A straight entity: one shape for each of its paths, where `matrix` places it."""
        index = -1
        if matrix is not None:
            if matrix is not self._last:
                self._matrices.append(list(matrix))
                self._last = matrix
            index = len(self._matrices) - 1
        for vertices in outline.paths:
            self._slots.append(len(self._geometries))
            self._paths.append(vertices)
            self._placed_by.append(index)
            self._points.append(outline.point)
            self._layers.append(layer)
            self._properties.append({})
            self._geometries.append(None)

    def made(self, transform: Affine2D) -> list[Shape]:
        geometries = np.empty(len(self._geometries), dtype=object)
        geometries[:] = self._geometries
        self._geometries = []
        # Those made one by one are moved where they go; the paths are made there, so
        # that a large drawing's geometries are not made twice.
        added = np.flatnonzero([geometry is not None for geometry in geometries])
        if added.size:
            geometries[added] = transform.apply_all(geometries[added])
        if self._paths:
            self._make_paths(geometries, transform)
        # A path of fewer than two vertices draws nothing.
        kept = np.flatnonzero([geometry is not None for geometry in geometries])
        return [Shape(self._layers[i], geometries[i], self._properties[i]) for i in kept.tolist()]

    def _make_paths(self, geometries: NDArray[np.object_], transform: Affine2D) -> None:
        """As `_Placed.geometries` and `_geometries` make them, for every path at once, and
        moved as `Affine2D.apply_all` moves them: the same floats."""
        lengths = np.fromiter(map(len, self._paths), dtype=np.intp, count=len(self._paths))
        vertices = np.concatenate(self._paths)
        self._paths = []  # in `vertices` now: a large drawing's are hundreds of MB
        x, y, z = vertices[:, 0], vertices[:, 1], vertices[:, 2]  # views, placed in place
        by = np.repeat(np.asarray(self._placed_by, dtype=np.intp), lengths)
        placed = by >= 0
        if placed.any():
            matrices = np.asarray(self._matrices)
            at = by[placed]
            px, py, pz = x[placed], y[placed], z[placed]

            def m(column: int) -> NDArray[np.float64]:
                """A column of each vertex's matrix, one at a time: all sixteen at once
                would take 128 bytes a vertex."""
                return np.asarray(matrices[at, column])

            # As Matrix44.transform computes it, term by term.
            x[placed] = px * m(0) + py * m(4) + pz * m(8) + m(12)
            y[placed] = px * m(1) + py * m(5) + pz * m(9) + m(13)
            z[placed] = px * m(2) + py * m(6) + pz * m(10) + m(14)
        ends = np.cumsum(lengths)
        starts = ends - lengths
        slots = np.asarray(self._slots, dtype=np.intp)
        points = np.asarray(self._points, dtype=bool)
        first = np.stack([x[starts], y[starts], z[starts]], axis=1)
        last = np.stack([x[ends - 1], y[ends - 1], z[ends - 1]], axis=1)
        closed = _close(first, last)
        polygons = ~points & closed & (lengths >= 4)
        lines = ~points & ~polygons & (lengths >= 2)
        a, b, xoff = transform.matrix[0]
        d, e, yoff = transform.matrix[1]
        moved_x = a * x + b * y + xoff
        moved_y = d * x + e * y + yoff
        del vertices, x, y, z
        xy = np.stack([moved_x, moved_y], axis=1)
        if points.any():
            geometries[slots[points]] = shapely.points(
                moved_x[starts[points]], moved_y[starts[points]]
            )
        del moved_x, moved_y
        for kind, make in ((lines, shapely.linestrings), (polygons, _polygons)):
            paths = np.flatnonzero(kind)
            # A slice of paths at a time: their vertices copied, and a polygon's ring made
            # before the polygon, for those paths only.
            for chunk in (
                paths[i : i + PATHS_AT_ONCE] for i in range(0, len(paths), PATHS_AT_ONCE)
            ):
                counts = lengths[chunk]
                before = np.cumsum(counts) - counts
                at = np.repeat(starts[chunk] - before, counts) + np.arange(int(counts.sum()))
                indices = np.repeat(np.arange(len(chunk)), counts)
                geometries[slots[chunk]] = make(xy[at], indices=indices)


PATHS_AT_ONCE: Final = 50_000
"""Paths made into geometries at once: the copies they take stay small."""


def _polygons(coordinates: NDArray[np.float64], *, indices: NDArray[np.intp]) -> Any:
    return shapely.polygons(shapely.linearrings(coordinates, indices=indices))


def _close(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.bool_]:
    """`Vec3.isclose` of rows of `a` and `b`, as ezdxf computes it."""
    diff = np.abs(b - a)
    near = (diff <= np.abs(REL_TOL * b)) | (diff <= np.abs(REL_TOL * a)) | (diff <= ABS_TOL)
    return np.asarray(near.all(axis=1))


def _children(insert: Insert, straight: _Straight) -> Iterator[DXFGraphic | _Placed]:
    """What a block reference draws, where it draws it, in the order of its block: as
    `Insert.virtual_entities()` has it, but a straight entity comes with the reference's
    matrix instead of copied and transformed."""
    block = insert.block()
    if block is None:
        raise DXFStructureError(
            f'Required block definition for "{insert.dxf.name}" does not exist.'
        )
    matrix = insert.matrix44()
    for entity in block:
        if entity.dxftype() == "ATTDEF":  # its values are the reference's ATTRIBs
            continue
        outline = straight.of(entity)
        if outline is not None:
            yield _Placed(entity, outline, matrix)
        else:
            yield from _transformed(_copies(entity), matrix)


def _copies(entity: DXFGraphic) -> list[DXFGraphic]:
    """A copy of a block's entity to place, as ezdxf makes it."""
    try:
        copy = entity.copy()
    except CopyNotSupported:
        virtual = getattr(entity, "virtual_entities", None)
        return list(virtual()) if virtual is not None else []
    if hasattr(copy, "remove_association"):
        copy.remove_association()
    return [copy]


def _transformed(entities: Iterable[DXFGraphic], matrix: Matrix44) -> Iterator[DXFGraphic]:
    """Entities placed by `matrix`, as ezdxf places a block's: what an uneven scale
    cannot keep (an arc, a polyline's arcs) changes kind."""
    for entity in entities:
        try:
            entity.transform(matrix)
        except NotImplementedError:
            continue
        except NonUniformScalingError:
            kind = entity.dxftype()
            if kind in ("ARC", "CIRCLE"):
                if abs(entity.dxf.radius) > ABS_TOL:
                    yield Ellipse.from_arc(entity).transform(matrix)
            elif kind in ("LWPOLYLINE", "POLYLINE"):
                yield from _transformed(entity.virtual_entities(), matrix)  # type: ignore[attr-defined]
        except InsertTransformationError:
            yield from _transformed(virtual_block_reference_entities(entity), matrix)  # type: ignore[arg-type]
        else:
            yield entity


class DxfImporter:
    extensions: ClassVar[tuple[str, ...]] = ("dxf",)

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        with phase("import.read"):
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
        straight = _Straight(tolerance)
        rules = _Rules(
            as_points=[compile_pattern(p) for p in source.blocks_as_points],
            hidden=_hidden_layers(doc) if source.skip_hidden else None,
            layers=source.layers,
            blocks=[(compile_pattern(rule.match), rule.action) for rule in source.blocks],
            names=_BlockNames(doc) if source.blocks else None,
            crop=crop,
            extents=_BlockExtents(doc) if crop is not None else None,
            straight=straight,
        )
        footprints = _Footprints(doc, tolerance)
        shapes = _Shapes()
        with phase("import.walk"):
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
                elif crop is None and (placing := _outline(entity, straight)) is not None:
                    shapes.place(layer, *placing)
                    continue
                else:
                    found = (
                        entity.geometries()
                        if isinstance(entity, _Placed)
                        else _geometries(entity, tolerance)
                    )
                    if found is None:
                        skipped[entity.dxftype()] = skipped.get(entity.dxftype(), 0) + 1
                        continue
                    geometries = found
                if crop is not None and geometries:
                    geometries = [part for g in geometries for part in _clipped(g, crop, grid)]
                    if not geometries:
                        result.skipped["outside_crop"] += 1
                        continue
                shapes.add(layer, geometries, properties)
        # The drawing as read is no longer needed: its entities, hundreds of MB on a large
        # plan, go before the shapes are made, not beside them (ezdxf's objects hold one
        # another, so only the cycle collector frees them).
        del doc, auditor, rules, footprints
        with contextlib.suppress(UnboundLocalError):  # a drawing that draws nothing
            del entity  # the walk's last entity: it holds the drawing too
        gc.collect()
        with phase("import.shapes"):
            result.shapes = shapes.made(transform)
        # In site metres, in this order: what is joined may then be simplified, and what is
        # left small after both goes.
        if source.merge:
            with phase("import.merge"):
                result.shapes = _merged(result.shapes)
        if source.simplify is not None:
            with phase("import.simplify"):
                result.shapes = _simplified_all(result.shapes, source.simplify)
        if source.min_size is not None:
            with phase("import.min_size"):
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


def _outline(
    entity: DXFGraphic | _Placed, straight: _Straight
) -> tuple[_Outline, Matrix44 | None] | None:
    """A straight entity's vertices and where they go: a block's by its reference's matrix,
    the model space's where they are."""
    if isinstance(entity, _Placed):
        return entity.outline, entity.matrix
    outline = straight.of(entity)
    return (outline, None) if outline is not None else None


def _entities(
    container: Any,
    parent_layer: str | None,
    depth: int,
    result: ImportResult,
    rules: _Rules,
) -> Iterator[tuple[DXFGraphic | _Placed, str, _Whole | None]]:
    """The entities to draw, with their layer; block references kept whole come as they
    are, with what to make of them, and the straight entities of blocks as placed."""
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
                children = (
                    list(_children(entity, rules.straight))
                    if rules.straight is not None
                    else list(entity.virtual_entities())
                )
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


def _simplified_all(shapes: list[Shape], tolerance: float) -> list[Shape]:
    """`_simplified` of every shape, the polygons and the lines each all at once. When GEOS
    fails on one of them, they are simplified one at a time, as each would have been."""
    which = [
        i
        for i, shape in enumerate(shapes)
        if isinstance(shape.geometry, (shapely.Polygon, shapely.LineString))
    ]
    geometries = np.empty(len(which), dtype=object)
    geometries[:] = [shapes[i].geometry for i in which]
    polygons = np.array([isinstance(g, shapely.Polygon) for g in geometries], dtype=bool)
    simpler = np.empty(len(which), dtype=object)
    try:
        snapped = shapely.set_precision(geometries, SIMPLIFY_GRID_METERS, mode="pointwise")
        simpler[polygons] = shapely.simplify(snapped[polygons], tolerance, preserve_topology=True)
        simpler[~polygons] = shapely.simplify(
            snapped[~polygons], tolerance, preserve_topology=False
        )
    except GEOSException:
        return [_simplified(shape, tolerance) for shape in shapes]
    simplified = list(shapes)
    for i, geometry in zip(which, simpler, strict=True):
        if not geometry.is_empty and type(geometry) is type(shapes[i].geometry):
            simplified[i] = replace(shapes[i], geometry=geometry)
    return simplified


def _leave_small_out(result: ImportResult, size: float) -> None:
    """Lines and polygons fitting in a square of side `size` go; points stay."""
    if not result.shapes:
        return
    geometries = np.empty(len(result.shapes), dtype=object)
    geometries[:] = [shape.geometry for shape in result.shapes]
    bounds = shapely.bounds(geometries)
    extents = np.maximum(bounds[:, 2] - bounds[:, 0], bounds[:, 3] - bounds[:, 1])
    points = np.array([shape.kind == "point" for shape in result.shapes], dtype=bool)
    keep = points | (extents >= size)
    if dropped := int(len(keep) - keep.sum()):
        result.skipped["under_min_size"] += dropped
        result.shapes = [shape for shape, kept in zip(result.shapes, keep, strict=True) if kept]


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

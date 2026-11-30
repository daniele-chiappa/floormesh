"""What a CAD drawing holds, told before any build (ADR-0057).

`analyse` reads a DXF and tells its layers (their state in CAD, colour, entities by
type, block references, extents), its blocks (by the name block rules match, how often
they are placed, their size), its units and its extents. It explodes no block and
flattens no curve: each block is measured once, in its own coordinates, and what it
holds is carried to where it is placed (what it draws on layer `0` taking the
reference's layer), so a drawing is told in about the time it takes to read it.

`estimate` imports a source with its rules, as a build does, and tells what is left: the
shapes, what was left out and why, and the primitives and scene size of the drawing on
its own, drawn as it is (`passthrough`).
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from ezdxf import bbox
from ezdxf.document import Drawing
from ezdxf.entities.dxfgfx import DXFGraphic
from ezdxf.entities.insert import Insert
from ezdxf.math import BoundingBox, Matrix44
from pydantic import Field

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.importers.dxf import MAX_BLOCK_DEPTH, read_drawing, rule_name
from floormesh.mapping.manifest import FloorSpec, LayerRule, LengthUnit, SiteManifest, SourceSpec
from floormesh.mapping.phases import phase
from floormesh.mapping.primitives import PolygonPrimitive, PolylinePrimitive, Primitive

INSUNITS: Final[dict[int, LengthUnit]] = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}
ANALYSIS_REVISION: Final = 1
"""Bump when `analyse` tells something else of the same file: cached analyses are left."""

type LayerState = Literal["shown", "off", "frozen"]


class DrawingBox(ContractModel):
    """An axis-aligned box in the drawing's own coordinates and units."""

    min: Vec2
    max: Vec2


class LayerFacts(ContractModel):
    name: str
    color: int
    """AutoCAD colour index, 1 to 255 (7 is white on a dark background, black on a light
    one)."""

    state: LayerState
    entities: dict[str, int] = Field(default_factory=dict)
    """What is drawn on it, by DXF type; what blocks draw counts where they are placed."""

    references: int = 0
    """Block references placed on it, inside blocks too."""

    extents: DrawingBox | None = None


class BlockFacts(ContractModel):
    name: str
    """The name block rules match: a dynamic block's own, its variants together."""

    references: int
    """How many times it is placed, inside other blocks too."""

    entities: int
    """What one of its references draws, nested blocks included (its largest variant)."""

    size: Vec2 | None = None
    """Width and height of what it draws, in the drawing's units (its largest variant)."""


class DrawingAnalysis(ContractModel):
    """What a DXF or DWG file of a draft holds, before any rule (ADR-0057)."""

    file: str
    version: str
    """The DXF version, as `AC1032` (AutoCAD 2018); that of the converted DXF for a DWG."""

    units: LengthUnit | None
    """From `$INSUNITS`; `null` when the drawing does not say."""

    extents: DrawingBox | None
    layers: tuple[LayerFacts, ...]
    blocks: tuple[BlockFacts, ...]
    """The blocks placed in the model space, the most placed first."""

    warnings: tuple[str, ...] = ()


class DrawingEstimate(ContractModel):
    """What a source's rules make of its drawing, as a build makes it (ADR-0057)."""

    shapes: int
    """Shapes imported, before layer rules."""

    skipped: dict[str, int] = Field(default_factory=dict)
    """What the rules left out, by reason, as in a build report."""

    primitives: int
    """The primitives of the drawing on its own, drawn as it is (`passthrough`)."""

    vertices: int
    scene_bytes: int
    """The size of their `scene.json`."""

    warnings: tuple[str, ...] = ()


def analyse(data: bytes, file: str) -> DrawingAnalysis:
    """What a DXF holds. CPU-bound: run it in a worker thread from async code."""
    with phase("analysis.read"):
        doc, auditor = read_drawing(data, file)
    with phase("analysis.measure"):
        measure = _Measure(doc)
        space = measure.holding(doc.modelspace(), 0)
    warnings = list(measure.warnings)
    if auditor.has_errors:
        warnings.insert(0, f"{len(auditor.errors)} structural error(s) repaired while reading")
    insunits = int(doc.header.get("$INSUNITS", 0))
    return DrawingAnalysis(
        file=file,
        version=str(doc.dxfversion),
        units=INSUNITS.get(insunits),
        extents=_box(_union(space.boxes.values())),
        layers=_layers(doc, space),
        blocks=_blocks(doc, space, measure),
        warnings=tuple(warnings),
    )


def estimate(source: SourceSpec, data: bytes, pipeline: SitePipeline) -> DrawingEstimate:
    """What `source`'s rules make of its file: built as the only source of a floor whose
    every layer is drawn as it is. CPU-bound: run it in a worker thread."""
    manifest = SiteManifest(
        site="estimate",
        floors=(FloorSpec(id="estimate", sources=(source,)),),
        layer_rules=(LayerRule(match=".*", generator="passthrough"),),
    )
    floor = pipeline.build_floor(manifest, "estimate", {source.file: data})
    primitives = floor.scene.primitives
    return DrawingEstimate(
        shapes=sum(floor.layers.values()),
        skipped=floor.skipped,
        primitives=len(primitives),
        vertices=sum(_vertices(p) for p in primitives),
        scene_bytes=len(floor.scene.model_dump_json()),
        warnings=tuple(floor.warnings),
    )


@dataclass(slots=True)
class _Holding:
    """What one placement of a block, or the model space, holds, by layer; inside a block,
    layer `0` stands for the layer of the reference placing it."""

    entities: dict[str, Counter[str]] = field(default_factory=dict)
    boxes: dict[str, BoundingBox] = field(default_factory=dict)
    references: Counter[str] = field(default_factory=Counter)
    """Block references, by the layer they are on."""
    placed: Counter[str] = field(default_factory=Counter)
    """Placements, by block (its DXF name)."""
    total: int = 0
    """Entities, every layer together."""

    def extend(self, layer: str, box: BoundingBox) -> None:
        if layer in self.boxes:
            self.boxes[layer].extend(box)
        else:
            self.boxes[layer] = BoundingBox(box)

    def add(self, other: "_Holding", layer: str, matrices: Sequence[Matrix44]) -> None:
        """`other` placed once by each of `matrices`, by a reference on `layer`."""
        times = len(matrices)

        def where(own: str) -> str:
            return layer if own == "0" else own

        for own, counts in other.entities.items():
            mine = self.entities.setdefault(where(own), Counter())
            for kind, count in counts.items():
                mine[kind] += count * times
        for own, box in other.boxes.items():
            corners = list(box.cube_vertices()) if box.has_data else []
            for matrix in matrices:
                self.extend(where(own), BoundingBox(matrix.transform_vertices(corners)))
        for own, count in other.references.items():
            self.references[where(own)] += count * times
        for name, count in other.placed.items():
            self.placed[name] += count * times
        self.total += other.total * times


class _Measure:
    """Blocks measured once each, in their own coordinates."""

    def __init__(self, doc: Drawing) -> None:
        self._doc = doc
        self.blocks: dict[str, _Holding] = {}
        self._measuring: set[str] = set()
        self.warnings: list[str] = []

    def holding(self, entities: Iterable[DXFGraphic], depth: int) -> _Holding:
        holding = _Holding()
        drawn: dict[str, list[DXFGraphic]] = {}
        for entity in entities:
            layer = str(entity.dxf.get("layer", "0"))
            if isinstance(entity, Insert):
                name = str(entity.dxf.name)
                copies = list(entity.multi_insert()) if entity.mcount > 1 else [entity]
                holding.references[layer] += len(copies)
                holding.placed[name] += len(copies)
                holding.add(self._block(name, depth), layer, [c.matrix44() for c in copies])
            else:
                drawn.setdefault(layer, []).append(entity)
                holding.entities.setdefault(layer, Counter())[entity.dxftype()] += 1
                holding.total += 1
        for layer, group in drawn.items():
            box = bbox.extents(group, fast=True)
            if box.has_data:
                holding.extend(layer, box)
        return holding

    def _block(self, name: str, depth: int) -> _Holding:
        if name in self.blocks:
            return self.blocks[name]
        layout = self._doc.blocks.get(name)
        if layout is None:
            self.warnings.append(f"block {name!r} is placed but not defined")
            return _Holding()
        if name in self._measuring or depth >= MAX_BLOCK_DEPTH:
            self.warnings.append(f"block {name!r} is nested in itself or too deeply")
            return _Holding()
        self._measuring.add(name)
        holding = self.holding(layout, depth + 1)
        self._measuring.discard(name)
        self.blocks[name] = holding
        return holding


def _layers(doc: Drawing, space: _Holding) -> tuple[LayerFacts, ...]:
    table = {str(layer.dxf.name).lower(): layer for layer in doc.layers}
    names = {str(layer.dxf.name) for layer in doc.layers}
    seen = {*space.entities, *space.boxes, *space.references}
    names |= {name for name in seen if name.lower() not in table}
    facts = []
    for name in sorted(names, key=str.lower):
        entry = table.get(name.lower())
        entities: Counter[str] = Counter()
        references = 0
        box = BoundingBox()
        for written in seen:  # CAD names ignore case: one layer, however it is written
            if written.lower() == name.lower():
                entities.update(space.entities.get(written, {}))
                references += space.references.get(written, 0)
                if written in space.boxes:
                    box.extend(space.boxes[written])
        state: LayerState = "shown"
        if entry is not None and entry.is_frozen():
            state = "frozen"
        elif entry is not None and entry.is_off():
            state = "off"
        facts.append(
            LayerFacts(
                name=name,
                color=abs(int(entry.dxf.color)) if entry is not None else 7,
                state=state,
                entities=dict(sorted(entities.items())),
                references=references,
                extents=_box(box),
            )
        )
    return tuple(facts)


def _blocks(doc: Drawing, space: _Holding, measure: _Measure) -> tuple[BlockFacts, ...]:
    by_name: dict[str, list[str]] = {}
    for block in space.placed:
        by_name.setdefault(rule_name(doc, block), []).append(block)
    facts = []
    for name, variants in by_name.items():
        holdings = [measure.blocks.get(v, _Holding()) for v in variants]
        sizes = [
            (box.size.x, box.size.y)
            for box in (_union(h.boxes.values()) for h in holdings)
            if box.has_data
        ]
        facts.append(
            BlockFacts(
                name=name,
                references=sum(space.placed[v] for v in variants),
                entities=max(h.total for h in holdings),
                size=(max(w for w, _ in sizes), max(h for _, h in sizes)) if sizes else None,
            )
        )
    return tuple(sorted(facts, key=lambda b: (-b.references, b.name.lower())))


def _union(boxes: Iterable[BoundingBox]) -> BoundingBox:
    union = BoundingBox()
    for box in boxes:
        union.extend(box)
    return union


def _box(box: BoundingBox) -> DrawingBox | None:
    if not box.has_data:
        return None
    return DrawingBox(min=(box.extmin.x, box.extmin.y), max=(box.extmax.x, box.extmax.y))


def _vertices(primitive: Primitive) -> int:
    if isinstance(primitive, PolygonPrimitive):
        return len(primitive.shape) + sum(len(hole) for hole in primitive.holes)
    if isinstance(primitive, PolylinePrimitive):
        return len(primitive.points)
    return 1

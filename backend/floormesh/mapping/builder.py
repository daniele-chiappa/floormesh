"""From a site manifest and its source files to one `FloorScene` per floor.

For each floor: every source file is imported into site meters, shapes are
grouped by layer, each layer goes to the generator of the first matching rule
(or the one a shape names in its `generator` property, as sketches do), and the
resulting primitives form the floor's scene. Zones become `Zone`s for
the zone engine. Stairs, ramps and elevators join floors (ADR-0064): every floor's
sketch is read first, so that a floor knows those that reach it from below. The whole
build is keyed by a hash of the manifest, the source
files and the FloorMesh version, so an unchanged site is never rebuilt.
"""

import functools
import hashlib
import itertools
import json
import math
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Final

import numpy as np
from pydantic import ValidationError

from floormesh import __version__
from floormesh.core.geometry import Vec2
from floormesh.core.zones import Zone
from floormesh.mapping.generators import ENTRY_POINT_GROUP as GENERATORS
from floormesh.mapping.generators import (
    GeneratorContext,
    GeneratorRegistry,
    UnknownGeneratorError,
    number,
)
from floormesh.mapping.generators.builtin import WallParams, joined_walls
from floormesh.mapping.generators.openings import cut_walls
from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.importers import ENTRY_POINT_GROUP as IMPORTERS
from floormesh.mapping.importers import ImporterRegistry, ImportResult
from floormesh.mapping.manifest import FloorSpec, SiteManifest
from floormesh.mapping.phases import phase
from floormesh.mapping.places import place_tree
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    InstancesPrimitive,
    ModelPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene
from floormesh.mapping.shapes import Shape
from floormesh.mapping.verticals import Vertical, gather, on_floor
from floormesh.mapping.wall_types import wall_types


class SiteBuildError(ValueError):
    """The site cannot be built; the message lists every problem."""


@dataclass(slots=True)
class FloorBuild:
    scene: FloorScene
    zones: list[Zone]
    warnings: list[str] = field(default_factory=list)
    layers: dict[str, int] = field(default_factory=dict)
    """Shapes imported per layer, before the rules (drawings and sketch)."""
    skipped: dict[str, int] = field(default_factory=dict)
    """What the sources asked to leave out, by reason (ADR-0057)."""
    sources: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """The ids of the scene's primitives each drawing made, by file (the sketch aside): what
    the editor shows or hides of each drawing (iteration 15)."""


@dataclass(slots=True)
class SiteBuild:
    site: str
    source_hash: str
    floors: dict[str, FloorBuild]

    @property
    def zones(self) -> list[Zone]:
        return [zone for floor in self.floors.values() for zone in floor.zones]

    @property
    def warnings(self) -> list[str]:
        return [f"{floor_id}: {w}" for floor_id, b in self.floors.items() for w in b.warnings]


PIPELINE_REVISION: Final = 15
"""Bump whenever importers or generators change their output, to invalidate cached scenes."""


@functools.cache
def pipeline_fingerprint() -> str:
    """What makes a scene besides its sources: FloorMesh's version, the pipeline's revision
    and the distributions (`name==version`) that provide importers and generators, so that
    upgrading any of them builds the scenes again."""
    plugins = {
        f"{point.dist.name}=={point.dist.version}" if point.dist else f"{point.value}==?"
        for group in (IMPORTERS, GENERATORS)
        for point in entry_points(group=group)
    }
    return "\n".join([f"floormesh {__version__} pipeline {PIPELINE_REVISION}", *sorted(plugins)])


EMPTY_DIGEST: Final = hashlib.sha256(b"").digest()
"""A missing file's, as an empty one."""


def source_hash(
    manifest: SiteManifest, files: Mapping[str, bytes], *, pipeline: str | None = None
) -> str:
    """Identity of a build: manifest, source files and the pipeline that builds them."""
    digests = {name: hashlib.sha256(data).digest() for name, data in files.items()}
    return source_hash_of(manifest, digests, pipeline=pipeline)


def source_hash_of(
    manifest: SiteManifest, digests: Mapping[str, bytes], *, pipeline: str | None = None
) -> str:
    """`source_hash` from the files' SHA-256 digests: a stored version's, without its files."""
    digest = hashlib.sha256()
    digest.update(f"{pipeline if pipeline is not None else pipeline_fingerprint()}\n".encode())
    digest.update(json.dumps(manifest.model_dump(mode="json"), sort_keys=True).encode())
    for name in manifest.files:
        digest.update(f"\n{name}\n".encode())
        digest.update(digests.get(name, EMPTY_DIGEST))
    return digest.hexdigest()


class SitePipeline:
    def __init__(
        self,
        importers: ImporterRegistry | None = None,
        generators: GeneratorRegistry | None = None,
        *,
        widgets: Callable[[], Collection[str]] | None = None,
    ) -> None:
        self.importers = importers or ImporterRegistry.discover()
        self.generators = generators or GeneratorRegistry.discover()
        self.widgets = widgets
        """The widget ids known now, to warn about fixtures of unknown widgets."""

    def build(self, manifest: SiteManifest, files: Mapping[str, bytes]) -> SiteBuild:
        """Build every floor. CPU-bound: run it in a worker thread from async code."""
        self._check(manifest, manifest.files, files)
        widgets = frozenset(self.widgets()) if self.widgets is not None else None
        # Stairs, ramps and elevators join floors (ADR-0064): every floor's sketch first.
        sketched = {floor.id: self._sketches(floor, files) for floor in manifest.floors}
        verticals, said = gather(
            manifest, {floor: _shapes(results) for floor, results in sketched.items()}
        )
        floors = {
            floor.id: self._floor(
                manifest, floor, files, widgets, sketched[floor.id], verticals, said
            )
            for floor in manifest.floors
        }
        return SiteBuild(
            site=manifest.site, source_hash=source_hash(manifest, files), floors=floors
        )

    def build_floor(
        self, manifest: SiteManifest, floor_id: str, files: Mapping[str, bytes]
    ) -> FloorBuild:
        """Build one floor, for a quick preview; `files` needs only that floor's sources."""
        floor = next((f for f in manifest.floors if f.id == floor_id), None)
        if floor is None:
            raise SiteBuildError(f"the manifest has no floor {floor_id!r}")
        self._check(manifest, sorted({s.file for s in floor.sources}), files)
        widgets = frozenset(self.widgets()) if self.widgets is not None else None
        # The other floors' sketches given, for the stairs and shafts that reach this one.
        sketched = {
            other.id: self._sketches(other, files, given_only=other.id != floor_id)
            for other in manifest.floors
        }
        verticals, said = gather(
            manifest, {other: _shapes(results) for other, results in sketched.items()}
        )
        return self._floor(manifest, floor, files, widgets, sketched[floor_id], verticals, said)

    def _sketches(
        self, floor: FloorSpec, files: Mapping[str, bytes], *, given_only: bool = False
    ) -> dict[int, ImportResult]:
        """A floor's sketch sources imported, by their place in its sources; with
        `given_only`, those whose file is in `files`."""
        results: dict[int, ImportResult] = {}
        for index, source in enumerate(floor.sources):
            importer = self.importers.for_source(source)
            if not getattr(importer, "sketch", False):
                continue
            if given_only and source.file not in files:
                continue
            with phase("import"):
                results[index] = importer.load(files[source.file], source)
        return results

    def _check(
        self, manifest: SiteManifest, needed: Sequence[str], files: Mapping[str, bytes]
    ) -> None:
        problems = [f"missing source file {name!r}" for name in needed if name not in files]
        problems += self._rule_problems(manifest)
        if problems:
            raise SiteBuildError("; ".join(problems))

    def _rule_problems(self, manifest: SiteManifest) -> list[str]:
        problems = []
        for index, rule in enumerate(manifest.layer_rules):
            try:
                self.generators.get(rule.generator)
            except UnknownGeneratorError as error:
                problems.append(f"layer rule {index + 1}: {error}")
        return problems

    def _floor(
        self,
        manifest: SiteManifest,
        floor: FloorSpec,
        files: Mapping[str, bytes],
        widgets: frozenset[str] | None,
        sketched: Mapping[int, ImportResult],
        verticals: Mapping[int, Vertical],
        said: Mapping[str, Sequence[str]],
    ) -> FloorBuild:
        warnings: list[str] = []
        drawings: list[Shape] = []
        origins: list[str] = []
        """The file each of `drawings` comes from."""
        drawn: dict[str, None] = {}
        """The drawings' files, in order."""
        sketches: list[Shape] = []
        skipped: Counter[str] = Counter()
        for index, source in enumerate(floor.sources):
            importer = self.importers.for_source(source)
            if index in sketched:
                result = sketched[index]
            else:
                with phase("import"):
                    result = importer.load(files[source.file], source)
            if getattr(importer, "sketch", False):
                sketches.extend(result.shapes)
            else:
                drawings.extend(result.shapes)
                origins.extend([source.file] * len(result.shapes))
                drawn[source.file] = None
            warnings.extend(f"{source.file}: {w}" for w in result.warnings)
            skipped.update(result.skipped)

        # The drawings first, so that their ids never depend on the sketch; then what
        # `suppress` hides goes; then the sketch, which may take the ids hidden elements
        # had (a CAD zone converted to the sketch keeps its id, and the views using it).
        used_ids: set[str] = set()
        made: dict[str, str] = {}
        with phase("generate"):
            primitives = self._generate(
                manifest, floor, drawings, used_ids, widgets, warnings, origins=(origins, made)
            )
            if floor.suppress:
                hidden = set(floor.suppress)
                if missing := sorted(hidden - {p.id for p in primitives}):
                    ids = ", ".join(missing)
                    warnings.append(WARNINGS.say("build.suppressedMissing", ids=ids).warned())
                primitives = [p for p in primitives if p.id not in hidden]
                used_ids -= hidden
                for gone in hidden:
                    made.pop(gone, None)  # the sketch may take its id: not the drawing's now
            primitives += self._generate(
                manifest,
                floor,
                sketches,
                used_ids,
                widgets,
                warnings,
                sketch=True,
                verticals=verticals,
            )
        warnings.extend(said.get(floor.id, ()))
        with phase("finish"):
            # Stairs, ramps and elevators go through the floors above, an elevator's shaft
            # with its walls and landing doors on every floor it joins (ADR-0064).
            primitives = on_floor(
                primitives, floor.id, verticals.values(), manifest.storey_height(floor), warnings
            )
            # Doors, gates and windows cut the walls they stand in (ADR-0022).
            primitives = cut_walls(primitives)
            # Zones nest into places (ADR-0025).
            primitives = place_tree(primitives, warnings)

        with phase("scene"):
            scene = FloorScene(
                site=manifest.site,
                floor=FloorInfo(
                    id=floor.id,
                    name=floor.name,
                    elevation=floor.elevation,
                    height=manifest.storey_height(floor),
                    slab=manifest.slab(floor),
                    ceiling=manifest.ceiling(floor),
                ),
                bounds=_bounds(primitives),
                north=_radians(manifest.north) if manifest.north is not None else None,
                primitives=tuple(sorted(primitives, key=lambda p: (p.draw_order, p.id))),
            )
            layers = Counter(shape.layer for shape in (*drawings, *sketches))
            return FloorBuild(
                scene=scene,
                zones=zones_of(scene),
                warnings=warnings,
                layers=dict(sorted(layers.items())),
                skipped=dict(sorted(skipped.items())),
                sources=_sources(drawn, made, scene),
            )

    def _generate(
        self,
        manifest: SiteManifest,
        floor: FloorSpec,
        shapes: Sequence[Shape],
        used_ids: set[str],
        widgets: frozenset[str] | None,
        warnings: list[str],
        *,
        sketch: bool = False,
        origins: tuple[Sequence[str], dict[str, str]] | None = None,
        verticals: Mapping[int, Vertical] | None = None,
    ) -> list[Primitive]:
        """With `origins` (each shape's file, and where to note each primitive's), a layer's
        shapes are generated file by file, in the same order: generators work shape by shape,
        so the primitives and their ids are the same."""
        storey = manifest.storey_height(floor)
        # Shapes may name their generator (sketches always do): they bypass the rules.
        groups: dict[tuple[str, str], list[tuple[Shape, str]]] = {}
        files = origins[0] if origins else [""] * len(shapes)
        for shape, file in zip(shapes, files, strict=True):
            chosen = shape.properties.get("generator")
            groups.setdefault((shape.layer, chosen if isinstance(chosen, str) else ""), []).append(
                (shape, file)
            )

        # Walls drawn to meet are joined across the floor's layers (ADR-0062).
        types = wall_types(manifest)
        joined = (
            joined_walls(shapes, lambda layer: wall_params(manifest, layer), storey, types)
            if sketch
            else {}
        )
        primitives: list[Primitive] = []
        for (layer, chosen), group in sorted(groups.items()):
            matched = manifest.rule_for(layer)
            if chosen:
                name = chosen
                # The rule's parameters apply only when it names the same generator.
                raw_params = matched[1] if matched and matched[0].generator == chosen else {}
            elif matched is None:
                warnings.append(
                    WARNINGS.say("build.layer.noRule", layer=layer, n=len(group)).warned()
                )
                continue
            else:
                name, raw_params = matched[0].generator, matched[1]
            try:
                generator = self.generators.get(name)
            except UnknownGeneratorError as error:
                warnings.append(_unknown(layer, error, len(group)))
                continue
            try:
                params = generator.params_model.model_validate(raw_params)
            except ValidationError as error:
                raise SiteBuildError(
                    f"floor {floor.id}, layer {layer!r}: invalid parameters for generator "
                    f"{name!r}: {error}"
                ) from None
            for file, run in itertools.groupby(group, key=lambda pair: pair[1]):
                context = GeneratorContext(
                    floor=floor.id,
                    layer=layer,
                    used_ids=used_ids,
                    widgets=widgets,
                    storey_height=storey,
                    wall_types=types,
                    joined=joined,
                    verticals=verticals or {},
                )
                generated = generator.generate([shape for shape, _ in run], params, context)
                primitives.extend(generated)
                if origins:
                    origins[1].update((p.id, file) for p in generated)
                warnings.extend(context.warnings)
                if sketch:
                    # Editors address sketch shapes by id: say when one is built under another.
                    warnings.extend(
                        WARNINGS.say(
                            "build.layer.idTaken", layer=layer, id=own, built=given
                        ).warned()
                        for own, given in context.renamed
                    )
        return primitives


def _unknown(layer: str, error: UnknownGeneratorError, shapes: int) -> str:
    """The warning of a layer's shapes skipped: their generator is unknown, or broken."""
    if error.reason is not None:
        said = WARNINGS.say(
            "build.layer.generatorBroken",
            layer=layer,
            generator=error.generator,
            reason=error.reason,
            n=shapes,
        )
    else:
        said = WARNINGS.say(
            "build.layer.generatorUnknown",
            layer=layer,
            generator=error.generator,
            available=error.available,
            n=shapes,
        )
    return said.warned()


def _shapes(results: Mapping[int, ImportResult]) -> list[Shape]:
    return [shape for _, result in sorted(results.items()) for shape in result.shapes]


def wall_params(manifest: SiteManifest, layer: str) -> WallParams:
    """A layer's wall parameters, its rule's when it names walls."""
    matched = manifest.rule_for(layer)
    raw = matched[1] if matched and matched[0].generator == "wall" else {}
    try:
        return WallParams.model_validate(raw)
    except ValidationError:
        return WallParams()  # the rule's error is said when its layer is generated


def _sources(
    files: Iterable[str], made: Mapping[str, str], scene: FloorScene
) -> dict[str, tuple[str, ...]]:
    """The scene's primitives by the drawing that made them: pieces of a cut wall
    (`<wall>:2`) and an opening's lintel (`<opening>:lintel`) go with what they come from."""
    by_file: dict[str, list[str]] = {file: [] for file in files}
    for primitive in scene.primitives:
        file = made.get(primitive.id) or made.get(primitive.id.rpartition(":")[0])
        if file is not None:
            by_file[file].append(primitive.id)
    return {file: tuple(ids) for file, ids in by_file.items()}


def zones_of(scene: FloorScene) -> list[Zone]:
    """The zones of a floor scene, for the zone engine."""
    zones = []
    for primitive in scene.primitives:
        if isinstance(primitive, PolygonPrimitive) and primitive.kind == "zone":
            properties = primitive.properties
            name = properties.get("name")
            parent = properties.get("parent")
            level = properties.get("level")
            zones.append(
                Zone(
                    id=primitive.id,
                    floor=primitive.floor,
                    type=str(properties.get("type", "zone")),
                    name=name if isinstance(name, str) else None,
                    parent=parent if isinstance(parent, str) else None,
                    level=level if isinstance(level, str) else None,
                    shape=primitive.shape,
                    holes=primitive.holes,
                    exit_margin=max(0.0, number(properties.get("exit_margin"), 0.0)),
                    min_dwell=max(0.0, number(properties.get("min_dwell"), 0.0)),
                    private=properties.get("people") == "hidden",
                )
            )
    return zones


def _bounds(primitives: Sequence[Primitive]) -> Bounds:
    """The box around what the primitives draw: their outlines' and lines' vertices, the
    places of instances and models, openings from jamb to jamb (the cut they make is no
    part of what is seen). The smallest and largest coordinates, as GEOS's envelope of
    them all has them, without making a geometry of each."""
    points: list[Vec2] = []
    for primitive in primitives:
        if isinstance(primitive, PolygonPrimitive | ExtrusionPrimitive):
            points.extend(primitive.shape)
        elif isinstance(primitive, PolylinePrimitive):
            points.extend(primitive.points)
        elif isinstance(primitive, InstancesPrimitive):
            points.extend(t.translation[:2] for t in primitive.transforms)
        elif isinstance(primitive, ModelPrimitive):
            points.append(primitive.transform.translation[:2])
        elif isinstance(primitive, OpeningPrimitive):
            dx = math.cos(primitive.theta) * primitive.width / 2
            dy = math.sin(primitive.theta) * primitive.width / 2
            x, y = primitive.center
            points.extend([(x - dx, y - dy), (x + dx, y + dy)])
    if not points:
        return Bounds(min=(0.0, 0.0), max=(0.0, 0.0))
    xy = np.asarray(points, dtype=np.float64)
    (min_x, min_y), (max_x, max_y) = xy.min(axis=0).tolist(), xy.max(axis=0).tolist()
    return Bounds(min=(round(min_x, 3), round(min_y, 3)), max=(round(max_x, 3), round(max_y, 3)))


def _radians(degrees: float) -> float:
    """An angle in degrees as radians in `(-π, π]`, rounded as coordinates are."""
    turned = math.radians(degrees) % math.tau
    return round(turned - math.tau if turned > math.pi else turned, 6)

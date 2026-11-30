"""Procedural models of widgets (ADR-0022): generators installed as plugins.

A generator makes a widget's 3D model from parameters: pieces of triangle
mesh, in metres, z up, standing on the floor with the front towards `+x`,
each with a base colour and one of the generator's parts. A widget's
`view3d.fallback` names the generator, gives its parameters, maps the
generator's parts onto its own (`parts`), and may take parameters from the
entity (`params_from`, e.g. `units: attributes.units`).

The model built with the widget's own parameters is its `fallback` mesh.
Every other combination (from an entity's attributes, or a state's parameters)
is a **variant**, named by a digest of the combination. It is registered when
an entity is resolved with it, and built the first time a client asks for it.
Clients never choose parameters: a name nobody was resolved with is unknown.

Generators register through the `floormesh.mesh_generators` entry point group;
`box` and `agv_box` are built in.
"""

import hashlib
import json
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, ClassVar, Final, Protocol

import structlog
import trimesh
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.core.model import ContractModel
from floormesh.widgets.meshes import DEFAULT_COLOR, NO_PART, MeshError, build_mesh, rgba, to_glb
from floormesh.widgets.models import Fallback, Slots

log = structlog.get_logger(__name__)

ENTRY_POINT_GROUP: Final = "floormesh.mesh_generators"
FALLBACK_MESH: Final = "fallback"
"""The name of a widget's procedural model with its own parameters."""

VARIANT_PREFIX: Final = "fallback-"
MAX_VARIANTS: Final = 4096
"""Combinations of parameters remembered per widget (the oldest are forgotten)."""

MAX_VARIANT_MESHES: Final = 256
"""Variant meshes kept built per widget."""


class MeshParams(BaseModel):
    """Parameters of a generator: unknown keys are errors. Their docstrings describe them
    to people (in the JSON Schema)."""

    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)


@dataclass(frozen=True, slots=True)
class Piece:
    """A piece of a procedural model: its mesh, base colour and part (`None`: never recoloured)."""

    mesh: trimesh.Trimesh
    color: str = DEFAULT_COLOR
    part: str | None = None


class MeshGenerator(Protocol):
    """A procedural model. It may also have `slots(params) -> Slots | None`: where the
    entities inside the model's entity are drawn (ADR-0022)."""

    title: ClassVar[str]
    """A short name for people (the studio's list)."""

    parts: ClassVar[tuple[str, ...]]
    """The parts its pieces belong to, which widgets map onto theirs."""

    params_model: ClassVar[type[MeshParams]]

    def build(self, params: Any) -> list[Piece]: ...


class UnknownMeshGeneratorError(LookupError):
    pass


class MeshGeneratorInfo(ContractModel):
    """A procedural generator, for the widget studio."""

    name: str
    title: str
    description: str
    parts: tuple[str, ...]
    params: dict[str, JsonValue]
    """Its parameters, as a JSON Schema."""


class MeshGeneratorRegistry:
    def __init__(self) -> None:
        self._generators: dict[str, MeshGenerator] = {}
        self.broken: dict[str, str] = {}

    @classmethod
    def discover(cls) -> "MeshGeneratorRegistry":
        registry = cls()
        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            try:
                registry.register(entry_point.name, entry_point.load()())
            except Exception as error:
                log.exception("mesh generator plugin failed to load", plugin=entry_point.name)
                registry.broken[entry_point.name] = f"{type(error).__name__}: {error}"
        return registry

    def register(self, name: str, generator: MeshGenerator) -> None:
        self._generators[name] = generator

    def get(self, name: str) -> MeshGenerator:
        if name in self._generators:
            return self._generators[name]
        if name in self.broken:
            raise UnknownMeshGeneratorError(
                f"mesh generator {name!r} failed to load: {self.broken[name]}"
            )
        available = ", ".join(sorted(self._generators)) or "none"
        raise UnknownMeshGeneratorError(f"unknown mesh generator {name!r}; available: {available}")

    @property
    def names(self) -> list[str]:
        return sorted(self._generators)

    def infos(self) -> list[MeshGeneratorInfo]:
        infos = []
        for name in self.names:
            generator = self._generators[name]
            doc = (type(generator).__doc__ or "").strip()
            infos.append(
                MeshGeneratorInfo(
                    name=name,
                    title=generator.title,
                    description=" ".join(doc.split()),
                    parts=generator.parts,
                    params=generator.params_model.model_json_schema(),
                )
            )
        return infos


_default: MeshGeneratorRegistry | None = None


def default_generators() -> MeshGeneratorRegistry:
    """The generators installed (discovered once)."""
    global _default
    if _default is None:
        _default = MeshGeneratorRegistry.discover()
    return _default


def _problem(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'params'}: {e['msg']}" for e in error.errors()
    )


def validated(
    fallback: Fallback,
    params: Mapping[str, Any] | None = None,
    registry: MeshGeneratorRegistry | None = None,
) -> tuple[MeshGenerator, MeshParams]:
    """The generator and its parameters (the widget's, or these); `MeshError` if invalid."""
    try:
        generator = (registry or default_generators()).get(fallback.generator)
    except UnknownMeshGeneratorError as error:
        raise MeshError(str(error)) from None
    try:
        values = generator.params_model.model_validate(
            dict(fallback.params if params is None else params)
        )
    except ValidationError as error:
        raise MeshError(
            f"invalid parameters of {fallback.generator!r}: {_problem(error)}"
        ) from None
    return generator, values


def procedural_mesh(
    fallback: Fallback,
    parts: Sequence[str],
    params: Mapping[str, Any] | None = None,
    registry: MeshGeneratorRegistry | None = None,
) -> bytes:
    """The model a generator makes, as a `.glb` with vertex colours and parts.

    A generator's part becomes the widget's part `fallback.parts` maps it to (or
    of the same name); one the widget does not have goes to its `body`, if any.
    """
    generator, values = validated(fallback, params, registry)
    pieces = generator.build(values)
    if not pieces:
        raise MeshError(f"{fallback.generator!r} made nothing with these parameters")
    index = {name: float(i) for i, name in enumerate(parts)}
    mapping = fallback.parts or {}
    vertices: list[Any] = []
    faces: list[Any] = []
    colors: list[Any] = []
    part_ids: list[float] = []
    for piece in pieces:
        offset = len(vertices)
        vertices.extend(piece.mesh.vertices.tolist())
        faces.extend((piece.mesh.faces + offset).tolist())
        colors.extend([rgba(piece.color)] * len(piece.mesh.vertices))
        if piece.part is None:
            part = NO_PART
        else:
            name = mapping.get(piece.part, piece.part)
            part = index.get(name, index.get("body", NO_PART))
        part_ids.extend([part] * len(piece.mesh.vertices))
    return to_glb(build_mesh(vertices, faces, colors, part_ids))


def _slots(fallback: Fallback, params: Mapping[str, Any]) -> Slots | None:
    try:
        generator, values = validated(fallback, params)
    except MeshError:
        return None
    slots = getattr(generator, "slots", None)
    return slots(values) if slots is not None else None


def _key(fallback: Fallback, params: Mapping[str, Any]) -> str:
    return json.dumps(
        [fallback.generator, params, fallback.parts or {}], sort_keys=True, default=str
    )


class Variants:
    """A widget's procedural models with other parameters than its own, by name."""

    def __init__(self, parts: Sequence[str], base: Fallback | None) -> None:
        self._parts = tuple(parts)
        self._base = _key(base, base.params) if base is not None else None
        self._base_slots = _slots(base, base.params) if base is not None else None
        self._names: OrderedDict[str, tuple[str | None, Slots | None]] = OrderedDict()
        self._specs: dict[str, tuple[Fallback, dict[str, Any]]] = {}
        self._meshes: OrderedDict[str, bytes] = OrderedDict()

    def model(self, fallback: Fallback, entity: Entity | None = None) -> str | None:
        """The mesh an entity is drawn with: `fallback` (the widget's own parameters), a
        variant's name, or `fallback` again when the entity's parameters are invalid."""
        return self.resolve(fallback, entity)[0]

    def resolve(
        self, fallback: Fallback, entity: Entity | None = None
    ) -> tuple[str | None, Slots | None]:
        """The mesh an entity is drawn with (as `model`), and the slots of that model."""
        params = dict(fallback.params)
        if fallback.params_from and entity is not None:
            context = entity_context(entity)
            for param, source in fallback.params_from.items():
                value = source.evaluate(context)
                if value is not None:
                    params[param] = value
        key = _key(fallback, params)
        if key == self._base:
            return FALLBACK_MESH, self._base_slots
        if key in self._names:
            self._names.move_to_end(key)
            name, slots = self._names[key]
        else:
            name, slots = self._register(key, fallback, params)
        if name is None and self._base is not None:
            return FALLBACK_MESH, self._base_slots
        return name, slots

    def _register(
        self, key: str, fallback: Fallback, params: dict[str, Any]
    ) -> tuple[str | None, Slots | None]:
        try:
            generator, values = validated(fallback, params)
        except MeshError as error:
            log.info(
                "procedural parameters refused", generator=fallback.generator, error=str(error)
            )
            choice: tuple[str | None, Slots | None] = (None, None)
        else:
            name = VARIANT_PREFIX + hashlib.sha256(key.encode()).hexdigest()[:16]
            self._specs[name] = (fallback, params)
            slots = getattr(generator, "slots", None)
            choice = (name, slots(values) if slots is not None else None)
        self._names[key] = choice
        while len(self._names) > MAX_VARIANTS:
            _, (forgotten, _) = self._names.popitem(last=False)
            if forgotten is not None:
                self._specs.pop(forgotten, None)
                self._meshes.pop(forgotten, None)
        return choice

    def mesh(self, name: str) -> bytes | None:
        """A variant's `.glb`, built when first asked for; `None` for an unknown name."""
        if name in self._meshes:
            self._meshes.move_to_end(name)
            return self._meshes[name]
        spec = self._specs.get(name)
        if spec is None:
            return None
        fallback, params = spec
        data = procedural_mesh(fallback, self._parts, params)
        self._meshes[name] = data
        while len(self._meshes) > MAX_VARIANT_MESHES:
            self._meshes.popitem(last=False)
        return data

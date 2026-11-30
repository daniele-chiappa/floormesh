"""Widget packages: a definition (`widget.yaml`) and the files it references.

Building a package checks everything up front, so that a broken widget fails
when it is loaded or published rather than when an entity needs it: the
definition, every referenced file (kinds, sizes, SVG safety), that each
declared part is used by the icon and by the model (spec §9.2), and template
encoding. Meshes are built once, at that time. Packages on disk (system
widgets) and versions stored in the database (ADR-0018) go through the same
`build_package`.
"""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import yaml
from pydantic import ValidationError

from floormesh.widgets.files import MAX_FILE_BYTES, MAX_TEMPLATE_BYTES, svg_problems
from floormesh.widgets.meshes import MeshError, check_model, icon_mesh
from floormesh.widgets.models import Variant, WidgetSpec
from floormesh.widgets.procedural import (
    FALLBACK_MESH,
    UnknownMeshGeneratorError,
    Variants,
    default_generators,
    procedural_mesh,
)
from floormesh.yamlio import load_yaml

MANIFEST: Final = "widget.yaml"

type Reader = Callable[[str], bytes | None]
"""Returns a file of the package by name, or `None` if there is none."""


class WidgetError(ValueError):
    """The package is invalid; the message lists every problem."""

    def __init__(self, message: str, problems: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.problems = tuple(problems) or (message,)
        """Each problem on its own, without the widget's id."""


@dataclass(slots=True)
class WidgetPackage:
    spec: WidgetSpec
    meshes: dict[str, bytes]
    """Icon and model meshes by asset name, plus `fallback` for a procedural model."""

    files: dict[str, bytes]
    """Templates and badges by file name."""

    layers: dict[str, dict[str, Any]] = field(default_factory=dict)
    """The base and every variant, pre-dumped for fast merging (see the resolver)."""

    document: dict[str, Any] = field(default_factory=dict)
    """The definition as written (to clone the package)."""

    sources: dict[str, bytes] = field(default_factory=dict)
    """Every file the definition references, as read (to clone the package)."""

    system: bool = True
    """A package on disk; `False` for a widget defined in the web client (ADR-0018)."""

    variants: Variants = field(default_factory=lambda: Variants((), None))
    """Its procedural model with other parameters (ADR-0022), built when asked for."""

    def mesh(self, name: str) -> bytes | None:
        """A mesh by name: an icon, a model, `fallback`, or a procedural variant."""
        return self.meshes.get(name) or self.variants.mesh(name)

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def checksum(self) -> str:
        digest = hashlib.sha256(self.spec.model_dump_json().encode())
        for name in sorted({**self.meshes, **self.files}):
            digest.update(name.encode())
            digest.update(self.meshes.get(name) or self.files[name])
        return digest.hexdigest()[:16]


def _variants(spec: WidgetSpec) -> list[Variant]:
    return [spec.base, *spec.states, *spec.events]


def load_package(root: Path) -> WidgetPackage:
    """A package from a directory with `widget.yaml` (a system widget)."""
    try:
        document = load_yaml((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise WidgetError(f"{root.name}: cannot read {MANIFEST}: {error}") from None

    def read(name: str) -> bytes | None:
        path = root / name
        return path.read_bytes() if path.is_file() else None

    return build_package(document, read, label=root.name)


def build_package(
    document: object, read: Reader | Mapping[str, bytes], *, label: str, system: bool = True
) -> WidgetPackage:
    """Check a definition and the files it references, and build its meshes.

    `read` gives the files by name (a mapping, or a function returning `None`
    for a missing file). Raises `WidgetError` listing every problem.
    """
    try:
        spec = WidgetSpec.model_validate(document)
    except ValidationError as error:
        raise WidgetError(
            f"{label}: invalid {MANIFEST}: {error}", [f"invalid definition: {error}"]
        ) from None
    fetch: Reader = read.get if isinstance(read, Mapping) else read

    problems: list[str] = []
    meshes: dict[str, bytes] = {}
    files: dict[str, bytes] = {}
    sources: dict[str, bytes] = {}

    def read_file(name: str, limit: int) -> bytes | None:
        if name in sources:
            return sources[name]
        data = fetch(name)
        if data is None:
            problems.append(f"missing file {name!r}")
            return None
        if len(data) > limit:
            problems.append(f"{name!r} is larger than {limit // 1024} KiB")
            return None
        if name.lower().endswith(".svg") and (unsafe := svg_problems(data)):
            problems.extend(f"{name}: {problem}" for problem in unsafe)
            return None
        sources[name] = data
        return data

    icon_parts: set[str] = set()
    for variant in _variants(spec):
        view2d = variant.view2d
        if view2d is not None and view2d.icon and view2d.icon not in meshes:
            data = read_file(view2d.icon, MAX_FILE_BYTES)
            size = view2d.size or (spec.base.view2d.size if spec.base.view2d else None)
            if data is not None and size is not None:
                try:
                    meshes[view2d.icon], used = icon_mesh(data, spec.parts, size)
                    icon_parts |= used
                except MeshError as error:
                    problems.append(f"{view2d.icon}: {error}")
        badge = view2d.badge if view2d is not None else None
        if badge and badge not in files and (data := read_file(badge, MAX_FILE_BYTES)) is not None:
            files[badge] = data
        for template in (variant.templates or {}).values():
            if (
                template not in files
                and (data := read_file(template, MAX_TEMPLATE_BYTES)) is not None
            ):
                try:
                    data.decode("utf-8")
                    files[template] = data
                except UnicodeDecodeError:
                    problems.append(f"template {template!r} is not UTF-8 text")
        model = variant.view3d.model if variant.view3d is not None else None
        if model and model not in meshes and (data := read_file(model, MAX_FILE_BYTES)) is not None:
            try:
                if missing := set(spec.parts) - check_model(data, spec.parts):
                    names = ", ".join(sorted(missing))
                    problems.append(f"{model}: declared part(s) {names} are not in the model")
                meshes[model] = data
            except MeshError as error:
                problems.append(f"{model}: {error}")

    base3d = spec.base.view3d
    fallbacks = [v.view3d.fallback for v in _variants(spec) if v.view3d and v.view3d.fallback]
    for fallback in fallbacks:
        try:
            generator = default_generators().get(fallback.generator)
        except UnknownMeshGeneratorError as error:
            problems.append(f"fallback: {error}")
            continue
        fields = generator.params_model.model_fields
        if unknown := sorted(set(fallback.params_from or {}) - set(fields)):
            problems.append(
                f"fallback: {fallback.generator!r} has no parameter(s) {', '.join(unknown)}"
            )
    if base3d is not None and base3d.fallback is not None and not problems:
        try:
            meshes[FALLBACK_MESH] = procedural_mesh(base3d.fallback, spec.parts)
        except MeshError as error:
            problems.append(f"fallback: {error}")

    if not problems and (missing := set(spec.parts) - icon_parts):
        problems.append(f"declared part(s) {', '.join(sorted(missing))} are not in any icon")
    if problems:
        raise WidgetError(f"{spec.id}: " + "; ".join(problems), problems)

    return WidgetPackage(
        spec=spec,
        meshes=meshes,
        files=files,
        layers=_layers(spec),
        document=dict(document) if isinstance(document, Mapping) else {},
        sources=sources,
        system=system,
        variants=Variants(spec.parts, base3d.fallback if base3d is not None else None),
    )


_VARIANT_ONLY: Final = {"id", "priority", "when", "on", "duration", "until", "auto_open"}


def _layers(spec: WidgetSpec) -> dict[str, dict[str, Any]]:
    layers = {"base": spec.base.model_dump(exclude_none=True)}
    for state in spec.states:
        layers[f"state:{state.id}"] = state.model_dump(exclude_none=True, exclude=_VARIANT_ONLY)
    for index, event in enumerate(spec.events):
        layers[f"event:{index}"] = event.model_dump(exclude_none=True, exclude=_VARIANT_ONLY)
    return layers

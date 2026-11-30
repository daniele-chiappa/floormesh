"""Importers turn source files (SVG, DXF, DWG, ...) into shapes in site meters.

They register through the `floormesh.importers` entry point group, so a plugin
can add a format (an IFC/BIM importer, for instance) as a separate package.
"""

from collections import Counter
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import ClassVar, Final, Protocol

import structlog

from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.shapes import Shape

log = structlog.get_logger(__name__)

ENTRY_POINT_GROUP: Final = "floormesh.importers"


class SourceImportError(ValueError):
    """The file cannot be imported; the message says why and what to do."""


@dataclass(slots=True)
class ImportResult:
    shapes: list[Shape] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)
    """What the source asked to leave out, by reason (`layer_off`, `layer_frozen`,
    `invisible`, `layer_excluded`, `block_dropped`, `outside_crop`, `under_min_size`): a
    block reference left out whole counts once (ADR-0057)."""


class Importer(Protocol):
    extensions: ClassVar[tuple[str, ...]]
    """Lower-case file extensions handled, without the dot."""

    # An importer may also set `sketch = True`: its shapes are drawn in the editor, built
    # after the drawings and never hidden by `suppress` (ADR-0016).

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        """Parse the file and return its shapes in site meters. Runs in a worker thread."""
        ...


class ImporterRegistry:
    def __init__(self) -> None:
        self._by_extension: dict[str, Importer] = {}
        self.broken: dict[str, str] = {}

    @classmethod
    def discover(cls) -> "ImporterRegistry":
        registry = cls()
        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            try:
                registry.register(entry_point.load()())
            except Exception as error:
                log.exception("importer plugin failed to load", plugin=entry_point.name)
                registry.broken[entry_point.name] = f"{type(error).__name__}: {error}"
        return registry

    def register(self, importer: Importer) -> None:
        for extension in importer.extensions:
            self._by_extension[extension] = importer

    def for_source(self, source: SourceSpec) -> Importer:
        importer = self._by_extension.get(source.extension)
        if importer is None:
            known = ", ".join(sorted(self._by_extension)) or "none"
            raise SourceImportError(f"{source.file}: unsupported file type (supported: {known})")
        return importer

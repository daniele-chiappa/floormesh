"""Procedural generators: shapes of one layer + parameters → renderer-neutral primitives.

They register through the `floormesh.generators` entry point group. Parameters
come from the matching layer rule (with the regex's named groups) and are
validated by the generator's `params_model`. Shapes may override some of them
with their own properties (an SVG `data-height`, for instance).
"""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, ClassVar, Final, Protocol

import numpy as np
import shapely
import structlog
from pydantic import BaseModel, ConfigDict
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

from floormesh.core.geometry import Vec2
from floormesh.core.phrases import Phrase, Said, Warned
from floormesh.mapping.manifest import WallType
from floormesh.mapping.primitives import Primitive
from floormesh.mapping.shapes import Shape
from floormesh.mapping.walls import Run

if TYPE_CHECKING:
    from floormesh.mapping.verticals import Vertical

log = structlog.get_logger(__name__)

ENTRY_POINT_GROUP: Final = "floormesh.generators"
COORDINATE_DECIMALS: Final = 3
"""Millimetre precision keeps scene files small."""

_ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class GeneratorParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(slots=True)
class GeneratorContext:
    floor: str
    layer: str
    used_ids: set[str]
    """Ids already taken on this floor (shared by every layer)."""

    widgets: Collection[str] | None = None
    """Ids of the widgets clients know, to check fixtures; `None` when unknown."""

    storey_height: float | None = None
    """Metres from this floor to the one above (`SiteManifest.storey_height`), for walls
    drawn `to_storey`; `None` when the manifest does not tell."""

    wall_types: Mapping[str, WallType] = field(default_factory=dict)
    """The kinds of walls the map has (`floormesh.mapping.wall_types`), by id."""

    joined: Mapping[int, Sequence[Run]] = field(default_factory=dict)
    """The runs of the floor's walls that meet one another, by shape (`id(shape)`): their
    network spans the floor's layers (`floormesh.mapping.walls`, ADR-0062)."""

    verticals: "Mapping[int, Vertical]" = field(default_factory=dict)
    """The stairs, ramps and elevators the sketch draws, by shape (`id(shape)`), with the
    floors they join: gathered from every floor before any is generated (ADR-0064)."""

    warnings: list[str] = field(default_factory=list)
    renamed: list[tuple[str, str]] = field(default_factory=list)
    """Shapes whose own id was already taken: (their id, the id they got)."""

    _counter: int = 0
    _base: str | None = None

    def new_id(self, preferred: Any = None) -> str:
        """A unique primitive id: the shape's own id when usable, else `<layer>-<n>`."""
        usable = isinstance(preferred, str) and _ID_OK.match(preferred)
        if usable and preferred not in self.used_ids:
            self.used_ids.add(preferred)
            return str(preferred)
        if self._base is None:
            self._base = (
                re.sub(r"[^A-Za-z0-9._-]+", "-", self.layer).strip("-._").lower() or "shape"
            )
        base = self._base
        while True:
            self._counter += 1
            candidate = f"{base}-{self._counter}"
            if candidate not in self.used_ids:
                self.used_ids.add(candidate)
                if usable:
                    self.renamed.append((str(preferred), candidate))
                return candidate

    def warn(self, message: str | Said) -> None:
        """A warning about the layer: plain English, or what a phrasebook said, whose phrase
        then names the layer too (`layer`) for clients to write it in their language."""
        if isinstance(message, Said):
            params = {**message.phrase.params, "layer": self.layer}
            phrase = Phrase(key=message.phrase.key, params=params)
            self.warnings.append(Warned(f"layer {self.layer!r}: {message.text}", phrase))
        else:
            self.warnings.append(f"layer {self.layer!r}: {message}")


class Generator(Protocol):
    params_model: ClassVar[type[GeneratorParams]]

    def generate(
        self, shapes: Sequence[Shape], params: Any, context: GeneratorContext
    ) -> list[Primitive]: ...


class UnknownGeneratorError(LookupError):
    """A generator no plugin registers (`available`: those that are), or one whose plugin
    failed to load (`reason`)."""

    def __init__(self, generator: str, *, available: str = "", reason: str | None = None) -> None:
        super().__init__(
            f"generator {generator!r} failed to load: {reason}"
            if reason is not None
            else f"unknown generator {generator!r}; available: {available}"
        )
        self.generator = generator
        self.available = available
        self.reason = reason


class GeneratorRegistry:
    def __init__(self) -> None:
        self._generators: dict[str, Generator] = {}
        self.broken: dict[str, str] = {}

    @classmethod
    def discover(cls) -> "GeneratorRegistry":
        registry = cls()
        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            try:
                registry.register(entry_point.name, entry_point.load()())
            except Exception as error:
                log.exception("generator plugin failed to load", plugin=entry_point.name)
                registry.broken[entry_point.name] = f"{type(error).__name__}: {error}"
        return registry

    def register(self, name: str, generator: Generator) -> None:
        self._generators[name] = generator

    def get(self, name: str) -> Generator:
        if name in self._generators:
            return self._generators[name]
        if name in self.broken:
            raise UnknownGeneratorError(name, reason=self.broken[name])
        available = ", ".join(sorted(self._generators)) or "none"
        raise UnknownGeneratorError(name, available=available)

    @property
    def names(self) -> list[str]:
        return sorted(self._generators)


# --- geometry helpers shared by generators ------------------------------------------------


def polygons(geometry: Any) -> list[shapely.Polygon]:
    """Valid, counter-clockwise polygons from any geometry (invalid input is repaired).

    Slivers that rounding to `COORDINATE_DECIMALS` would leave with fewer than three
    corners (a CAD hatch thinner than a millimetre) are dropped.
    """
    if geometry.is_empty:
        return []
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    parts = getattr(geometry, "geoms", [geometry])
    result: list[shapely.Polygon] = []
    for part in parts:
        if isinstance(part, shapely.Polygon) and part.area > 0:
            if len(ring(part.exterior.coords)) >= 3:
                result.append(orient(part, sign=1.0))
        elif hasattr(part, "geoms"):
            result.extend(polygons(part))
    return result


type Outline = tuple[tuple[Vec2, ...], tuple[tuple[Vec2, ...], ...]]
"""A polygon's shell and holes, as `outline` gives them."""


def outlines(geometries: Sequence[BaseGeometry]) -> list[list[Outline]]:
    """`[outline(p) for p in polygons(g)]` of each geometry, for many at once: valid
    polygons, most of them, are oriented and read all together; the others one at a time.
    The same outlines, in the same order."""
    found: list[list[Outline]] = [[] for _ in geometries]
    array = np.empty(len(geometries), dtype=object)
    array[:] = geometries
    simple = (
        (shapely.get_type_id(array) == shapely.GeometryType.POLYGON)
        & ~shapely.is_empty(array)
        & shapely.is_valid(array)
    )
    for i in np.flatnonzero(~simple).tolist():
        found[i] = [outline(p) for p in polygons(geometries[i])]
    which = np.flatnonzero(simple)
    which = which[shapely.area(array[which]) > 0]
    oriented = shapely.orient_polygons(array[which])  # as `orient(part, sign=1.0)`
    shells = shapely.get_exterior_ring(oriented)
    coordinates = shapely.get_coordinates(shells)
    ends = np.cumsum(shapely.get_num_coordinates(shells)).tolist()
    holes = shapely.get_num_interior_rings(oriented).tolist()
    start = 0
    for i, polygon, end, has_holes in zip(which.tolist(), oriented, ends, holes, strict=True):
        # The ring of an oriented shell is as long as that of the shell before.
        shell = ring(coordinates[start:end].tolist())
        start = end
        if len(shell) >= 3:
            inner = (
                tuple(r for r in (ring(h.coords) for h in polygon.interiors) if len(r) >= 3)
                if has_holes
                else ()
            )
            found[i] = [(shell, inner)]
    return found


def rings(geometries: Sequence[BaseGeometry]) -> list[tuple[Vec2, ...]]:
    """`ring(g.coords)` of each line, for many at once."""
    array = np.empty(len(geometries), dtype=object)
    array[:] = geometries
    coordinates = shapely.get_coordinates(array)
    ends = np.cumsum(shapely.get_num_coordinates(array)).tolist()
    found = []
    start = 0
    for end in ends:
        found.append(ring(coordinates[start:end].tolist()))
        start = end
    return found


def ring(coords: Any) -> tuple[Vec2, ...]:
    # `+ 0.0` turns the -0.0 that rounding can produce into 0.0.
    points = [
        (round(x, COORDINATE_DECIMALS) + 0.0, round(y, COORDINATE_DECIMALS) + 0.0)
        for x, y, *_ in coords
    ]
    # Rounding can merge neighbours; drop consecutive duplicates, then the closing point
    # (which rounding may have merged with the ones before it).
    deduped = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
    if len(deduped) > 1 and deduped[0] == deduped[-1]:
        deduped.pop()
    return tuple(deduped)


def outline(polygon: shapely.Polygon) -> tuple[tuple[Vec2, ...], tuple[tuple[Vec2, ...], ...]]:
    holes = tuple(r for r in (ring(h.coords) for h in polygon.interiors) if len(r) >= 3)
    return ring(polygon.exterior.coords), holes


def number(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default

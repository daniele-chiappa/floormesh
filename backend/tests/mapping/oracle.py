"""What tells two imports, or two scenes, apart (iteration 17): the importer of now
against the importer of 0.7.0 (`dxf_reference`), on the tests' drawings and on drawings of
your own (`scripts/bench/same_import.py`, `scripts/bench/same_maps.py`)."""

import math
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Final

import numpy as np
import shapely

from floormesh.mapping.importers import ImportResult
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.shapes import Shape

TOLERANCE: Final = 1e-6
"""A micrometre, in site metres: scenes are rounded to millimetres."""

LIMIT: Final = 20
"""Differences told at most: past the first few, the rest follow from them."""


def differences(expected: ImportResult, got: ImportResult) -> list[str]:
    """How `got` differs from `expected`: its shapes, in order (their layer, kind,
    properties and coordinates within `TOLERANCE`), what was left out and the warnings."""
    found: list[str] = []
    if dict(expected.skipped) != dict(got.skipped):
        found.append(f"skipped: {dict(expected.skipped)} != {dict(got.skipped)}")
    if expected.warnings != got.warnings:
        found.append(f"warnings: {expected.warnings} != {got.warnings}")
    if len(expected.shapes) != len(got.shapes):
        found.append(f"shapes: {len(expected.shapes)} != {len(got.shapes)}")
    for index, (one, other) in enumerate(zip(expected.shapes, got.shapes, strict=False)):
        found.extend(f"shape {index}: {problem}" for problem in _shape(one, other))
        if len(found) >= LIMIT:
            break
    return found[:LIMIT]


def _shape(one: Shape, other: Shape) -> Iterator[str]:
    if one.layer != other.layer:
        yield f"layer {one.layer!r} != {other.layer!r}"
    if one.geometry.geom_type != other.geometry.geom_type:
        yield f"{one.geometry.geom_type} != {other.geometry.geom_type}"
        return
    if not same(one.properties, other.properties):
        yield f"properties {one.properties} != {other.properties}"
    if (rings := _rings(one.geometry)) != (other_rings := _rings(other.geometry)):
        yield f"rings {rings} != {other_rings}"
        return
    a, b = shapely.get_coordinates(one.geometry), shapely.get_coordinates(other.geometry)
    if a.shape != b.shape:
        yield f"{len(a)} != {len(b)} vertices"
    elif len(a) and (gap := float(np.max(np.abs(a - b)))) > TOLERANCE:
        yield f"vertices up to {gap:.3g} m apart"


def _rings(geometry: shapely.Geometry) -> list[int]:
    """The vertices of each ring of a polygon, for it and its holes."""
    if isinstance(geometry, shapely.Polygon):
        return [len(geometry.exterior.coords), *(len(h.coords) for h in geometry.interiors)]
    return []


def same(one: Any, other: Any) -> bool:
    """Equal, but floats within `TOLERANCE` (relative for large ones)."""
    if isinstance(one, float) or isinstance(other, float):
        if not isinstance(one, int | float) or not isinstance(other, int | float):
            return False
        return math.isclose(one, other, rel_tol=1e-9, abs_tol=TOLERANCE)
    if isinstance(one, Mapping) and isinstance(other, Mapping):
        return one.keys() == other.keys() and all(same(one[k], other[k]) for k in one)
    if isinstance(one, Sequence) and not isinstance(one, str):
        return (
            isinstance(other, Sequence)
            and not isinstance(other, str)
            and len(one) == len(other)
            and all(same(a, b) for a, b in zip(one, other, strict=True))
        )
    return bool(one == other)


def scene_differences(expected: FloorScene, got: FloorScene) -> list[str]:
    """How two scenes of a floor differ: their primitives, in order, by id and content."""
    found: list[str] = []
    if len(expected.primitives) != len(got.primitives):
        found.append(f"primitives: {len(expected.primitives)} != {len(got.primitives)}")
    for one, other in zip(expected.primitives, got.primitives, strict=False):
        if one.id != other.id:
            found.append(f"id {one.id!r} != {other.id!r}")
        elif not same(one.model_dump(mode="json"), other.model_dump(mode="json")):
            found.append(f"primitive {one.id!r} differs")
        if len(found) >= LIMIT:
            break
    if not same(expected.bounds.model_dump(), got.bounds.model_dump()):
        found.append(f"bounds {expected.bounds} != {got.bounds}")
    return found[:LIMIT]

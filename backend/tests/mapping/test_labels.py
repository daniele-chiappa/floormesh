"""Where an area's label goes (ADR-0062): the point furthest inside it."""

from typing import Any

import pytest
import shapely

from floormesh.mapping.labels import PRECISION, label_point
from tests.editing.vectors import vectors


@pytest.mark.parametrize("case", vectors("labels")["cases"], ids=lambda c: c["about"])
def test_the_labels_the_editor_places(case: dict[str, Any]) -> None:
    rings = [[tuple(p) for p in ring] for ring in case["rings"]]
    at = label_point(rings)

    assert list(at) == case["at"]  # to the millimetre, as the editor's engine
    polygon = shapely.Polygon(rings[0], rings[1:])
    widest = shapely.maximum_inscribed_circle(polygon, 0.001).length  # GEOS's answer
    assert polygon.contains(shapely.Point(at))
    assert shapely.Point(at).distance(polygon.boundary) >= widest - PRECISION - 0.001


def test_a_degenerate_area_gives_its_first_point() -> None:
    assert label_point([[(1, 2), (5, 2), (3, 2)]]) == (1.0, 2.0)
    assert label_point([[]]) == (0.0, 0.0)

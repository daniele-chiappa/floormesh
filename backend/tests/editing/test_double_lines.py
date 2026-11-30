"""Walls from a drawing's double lines (ADR-0062), as the editor makes them."""

from typing import Any

import pytest

from floormesh.editing.double_lines import double_line_walls
from tests.editing.vectors import close, vectors


@pytest.mark.parametrize("case", vectors("double-lines")["cases"], ids=lambda c: c["about"][:50])
def test_double_lines_make_walls(case: dict[str, Any]) -> None:
    found = double_line_walls([(e["id"], e["geometry"]) for e in case["elements"]])

    close(found.walls, case["walls"])
    assert (found.used, found.unpaired) == (case["used"], case["unpaired"])


def test_how_far_apart_lines_may_be_is_the_caller_s() -> None:
    lines = [
        ("near", {"type": "LineString", "coordinates": [[0, 0], [8, 0]]}),
        ("far", {"type": "LineString", "coordinates": [[0, 0.8], [8, 0.8]]}),
    ]
    assert double_line_walls(lines).unpaired == ["near", "far"]
    (wall,) = double_line_walls(lines, maximum=1, height=4.5).walls
    assert wall["properties"] | {} == {
        "id": "near..far", "layer": "walls", "generator": "wall", "thickness": 0.8,
        "height": 4.5, "join": True,
    }  # fmt: skip

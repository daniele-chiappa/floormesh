"""Stairs' flights, steps and landings, and ramps' slopes, from their walking line
(ADR-0064): the cases the editor's engine passes too (`contracts/editing/stairs.json`,
`ramps.json`)."""

from typing import Any

import pytest

from floormesh.mapping.stairs import RISER_MAX, SLOPE_MAX, layout, ramp
from tests.editing.vectors import close, vectors


@pytest.mark.parametrize("case", vectors("stairs")["cases"], ids=lambda c: c["about"])
def test_a_walking_line_s_stairs(case: dict[str, Any]) -> None:
    found = layout(
        [tuple(p) for p in case["points"]],
        case["width"],
        case["side"],
        case["rise"],
        case.get("riser_max", RISER_MAX),
    )

    close(found.as_json() if found else None, case["stairs"])


def test_the_steps_climb_the_rise_and_the_landings_lie_between_the_flights() -> None:
    found = layout([(0, 0), (3, 0), (3, 3), (0, 3)], 1.0, "axis", 3.5)

    assert found is not None
    flights = found.flights
    assert sum(f.risers for f in flights) * found.riser == pytest.approx(3.5)
    assert [f.base for f in flights] == pytest.approx([0, 8 * found.riser, 15 * found.riser])
    assert [landing.z for landing in found.landings] == pytest.approx([f.base for f in flights[1:]])
    assert 0.60 <= 2 * found.riser + found.going <= 0.66


@pytest.mark.parametrize("case", vectors("ramps")["cases"], ids=lambda c: c["about"])
def test_a_line_s_ramp(case: dict[str, Any]) -> None:
    found = ramp(
        [tuple(p) for p in case["points"]],
        case["width"],
        case["side"],
        case["rise"],
        case.get("max_slope", SLOPE_MAX),
    )

    close(found.as_json() if found else None, case["ramp"])

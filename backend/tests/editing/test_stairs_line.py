"""Stairs and ramps worked out from where they start and which way they go (`make_stairs`,
ADR-0064): the line drawn makes the steps asked for."""

import math

import pytest
import shapely

from floormesh.editing.stairs import WELL, ramp_line, stairs_line
from floormesh.mapping.stairs import layout, ramp


def test_straight_stairs_up_a_storey_have_the_line_of_the_plan() -> None:
    made = stairs_line((2, 2), 0.0, 3.5)

    assert made is not None
    assert made.points == ((2.0, 2.0), (7.32, 2.0))  # 19 treads of 0.28
    assert (made.risers, made.riser, made.going) == (20, 0.175, 0.28)


def test_an_l_and_a_u_turn_with_a_landing_at_each_corner() -> None:
    north = math.pi / 2
    l_shaped = stairs_line((0, 0), north, 3.5, shape="L", turn="right", width=1.2)
    u_shaped = stairs_line((0, 0), north, 3.5, shape="U", width=1.2)

    assert l_shaped is not None
    assert u_shaped is not None
    # Up to the north, then right (east) after a corner landing 1.2 m square.
    (a, b, c) = l_shaped.points
    assert a == (0, 0)
    assert b == pytest.approx((0, 9 * 0.28 + 0.6), abs=1e-3)
    assert c[0] == pytest.approx(0.6 + 9 * 0.28, abs=1e-3)
    # Back down south alongside, the flights' axes 1.2 m + the well apart (to the west).
    (_, _, d, e) = u_shaped.points
    assert d[0] == pytest.approx(-(1.2 + WELL), abs=1e-3)
    assert e[1] < d[1]
    for made in (l_shaped, u_shaped):
        assert made.risers == 20
        assert made.going == pytest.approx(0.28, abs=1e-3)
        stairs = layout(made.points, 1.2, "axis", 3.5)
        assert stairs is not None
        assert [f.risers for f in stairs.flights] == [10, 10]  # 18 treads, 9 each
        assert not stairs.steep
    # 17 risers, 15 treads: the first flight the larger.
    odd = stairs_line((0, 0), 0.0, 3.0, shape="L")
    assert odd is not None
    found = layout(odd.points, 1.2, "axis", 3.0)
    assert found is not None
    assert [f.risers for f in found.flights] == [9, 8]


def test_lower_risers_more_of_them() -> None:
    made = stairs_line((0, 0), 0.0, 3.0, riser_max=0.15)

    assert made is not None
    assert (made.risers, made.riser) == (20, 0.15)
    assert made.going == pytest.approx(0.33)


def test_a_ramp_as_steep_as_allowed() -> None:
    straight = ramp_line((0, 0), 0.0, 1.0)
    turned = ramp_line((0, 0), 0.0, 1.0, shape="U", max_slope=0.1)

    assert straight is not None
    assert turned is not None
    assert shapely.LineString(straight.points).length == pytest.approx(12.5, abs=0.01)
    assert straight.slope == pytest.approx(0.08, abs=1e-4)
    found = ramp(turned.points, 1.5, "axis", 1.0, 0.1)
    assert found is not None
    assert not found.steep
    assert len(found.runs) == 2


def test_nothing_to_climb_nothing_made() -> None:
    assert stairs_line((0, 0), 0.0, 0.0) is None
    assert ramp_line((0, 0), 0.0, -1.0) is None

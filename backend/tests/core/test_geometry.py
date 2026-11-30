import math

import pytest
from pydantic import ValidationError

from floormesh.core.geometry import Quaternion, normalize_angle


@pytest.mark.parametrize(
    ("angle", "expected"),
    [
        (0.0, 0.0),
        (math.pi, math.pi),
        (-math.pi, math.pi),
        (3 * math.pi / 2, -math.pi / 2),
        (-3 * math.pi / 2, math.pi / 2),
        (5 * math.tau + 0.25, 0.25),
    ],
)
def test_normalize_angle_maps_into_half_open_interval(angle: float, expected: float) -> None:
    assert normalize_angle(angle) == pytest.approx(expected)


def test_quaternion_is_normalized_to_unit_length() -> None:
    q = Quaternion(x=0.0, y=0.0, z=2.0, w=0.0)

    assert (q.x, q.y, q.z, q.w) == (0.0, 0.0, 1.0, 0.0)


@pytest.mark.parametrize("w", [0.0, math.inf, math.nan])
def test_quaternion_rejects_degenerate_norms(w: float) -> None:
    with pytest.raises(ValidationError, match="non-zero, finite norm"):
        Quaternion(x=0.0, y=0.0, z=0.0, w=w)


@pytest.mark.parametrize("theta", [0.0, 0.5, -2.0, math.pi])
def test_yaw_round_trips_through_quaternion(theta: float) -> None:
    assert Quaternion.from_yaw(theta).yaw() == pytest.approx(theta)


def test_yaw_ignores_pitch_and_roll_free_rotation_about_z() -> None:
    # 90 degrees about +z
    q = Quaternion(x=0.0, y=0.0, z=math.sin(math.pi / 4), w=math.cos(math.pi / 4))

    assert q.yaw() == pytest.approx(math.pi / 2)

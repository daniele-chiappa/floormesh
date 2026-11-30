import math
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from floormesh.core.entity import Position
from floormesh.core.geometry import Quaternion

T0 = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)


def make(**overrides: object) -> Position:
    fields: dict[str, object] = {"x": 1.0, "y": 2.0, "floor": "A1", "ts_source": T0}
    fields.update(overrides)
    return Position.model_validate(fields)


def test_defaults_put_the_entity_on_the_floor_without_orientation() -> None:
    before = datetime.now(UTC)
    position = make()

    assert position.z == 0.0
    assert position.theta is None
    assert position.orientation is None
    assert before <= position.ts_received <= datetime.now(UTC)


def test_floor_is_mandatory() -> None:
    with pytest.raises(ValidationError, match="floor"):
        Position.model_validate({"x": 0.0, "y": 0.0, "ts_source": T0})


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        make(ts_source=datetime(2026, 9, 26, 12, 0))  # noqa: DTZ001


def test_timestamps_are_normalized_to_utc() -> None:
    rome = timezone(timedelta(hours=2))
    position = make(ts_source=datetime(2026, 9, 26, 14, 0, tzinfo=rome))

    assert position.ts_source == T0
    assert position.ts_source.tzinfo is UTC
    assert position.model_dump(mode="json")["ts_source"] == "2026-09-26T12:00:00Z"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_coordinates_are_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        make(x=value)


@pytest.mark.parametrize(
    ("theta", "expected"), [(3 * math.pi / 2, -math.pi / 2), (-math.pi, math.pi)]
)
def test_theta_is_normalized(theta: float, expected: float) -> None:
    assert make(theta=theta).theta == pytest.approx(expected)


def test_orientation_is_authoritative_over_theta() -> None:
    position = make(theta=0.0, orientation={"x": 0.0, "y": 0.0, "z": 1.0, "w": 1.0})

    assert position.theta == pytest.approx(math.pi / 2)
    expected = Quaternion.from_yaw(math.pi / 2)
    assert position.orientation is not None
    assert position.orientation.model_dump() == pytest.approx(expected.model_dump())


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        make(speed=3.0)


def test_positions_are_immutable() -> None:
    position = make()

    with pytest.raises(ValidationError, match="frozen"):
        position.x = 5.0  # type: ignore[misc]


def test_json_round_trip() -> None:
    position = make(z=1.5, theta=0.3, orientation=Quaternion.from_yaw(0.3))

    assert Position.model_validate_json(position.model_dump_json()) == position

"""Helpers shared by the test suite."""

from datetime import UTC, datetime, timedelta

from floormesh.core.entity import Position

T0 = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    """`T0` plus `seconds`."""
    return T0 + timedelta(seconds=seconds)


def pos(x: float, y: float, *, t: float = 0.0, floor: str = "A1", **extra: object) -> Position:
    """A position measured and received at `at(t)`."""
    return Position.model_validate(
        {"x": x, "y": y, "floor": floor, "ts_source": at(t), "ts_received": at(t), **extra}
    )


class FakeClock:
    """Deterministic clock: returns `now`, which tests move forward explicitly."""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

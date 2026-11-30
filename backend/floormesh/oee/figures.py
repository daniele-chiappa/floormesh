"""An OEE worked out from the time in each state and the pieces counted (ADR-0055).

Whatever the period (an hour, a shift, a month) and whoever it is of (an entity, a
place's entities added up), the same sums give the same ratios: availability = run /
planned, performance = ideal / run, quality = good / pieces, OEE their product. A ratio
whose denominator is nothing is `None`: no time planned, nothing run, no pieces.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from floormesh.oee.names import IDEAL, MICRO, PIECES, PLANNED, RUN, SCRAP, SETUP, STOP

DIGITS: Final = 4


@dataclass(slots=True)
class Figures:
    """The sums an OEE is made of: seconds, and pieces."""

    planned: float = 0.0
    run: float = 0.0
    setup: float = 0.0
    micro: float = 0.0
    """Run time lost to short stops (part of `run`)."""

    stops: dict[str | None, float] = field(default_factory=dict)
    """Stopped, by reason (`None`: no reason said)."""

    ideal: float = 0.0
    pieces: float = 0.0
    scrap: float = 0.0

    def add(self, other: "Figures") -> "Figures":
        self.planned += other.planned
        self.run += other.run
        self.setup += other.setup
        self.micro += other.micro
        for reason, seconds in other.stops.items():
            self.stops[reason] = self.stops.get(reason, 0.0) + seconds
        self.ideal += other.ideal
        self.pieces += other.pieces
        self.scrap += other.scrap
        return self

    @property
    def stopped(self) -> float:
        return sum(self.stops.values())

    @property
    def unaccounted(self) -> float:
        """Planned time in no state: paused, done, offline, no data."""
        return max(0.0, self.planned - self.run - self.setup - self.stopped)

    @property
    def good(self) -> float:
        return max(0.0, self.pieces - self.scrap)

    @property
    def availability(self) -> float | None:
        return _ratio(self.run, self.planned)

    @property
    def performance(self) -> float | None:
        return _ratio(self.ideal, self.run)

    @property
    def quality(self) -> float | None:
        return _ratio(self.good, self.pieces)

    @property
    def oee(self) -> float | None:
        a, p, q = self.availability, self.performance, self.quality
        if a is None:
            return None
        if a == 0:
            return 0.0
        if p is None or q is None:
            return None
        return _round(a * p * q)

    def take(
        self, total: str, value: float, pieces: str = PIECES, scrap: str | None = SCRAP
    ) -> None:
        """One hourly total's value, as its name says what it is."""
        if total == PLANNED:
            self.planned += value
        elif total == RUN:
            self.run += value
        elif total == SETUP:
            self.setup += value
        elif total == MICRO:
            self.micro += value
        elif total == STOP or total.startswith(f"{STOP}."):
            reason = total[len(STOP) + 1 :] or None
            self.stops[reason] = self.stops.get(reason, 0.0) + value
        elif total == IDEAL:
            self.ideal += value
        elif total == pieces:
            self.pieces += value
        elif scrap is not None and total == scrap:
            self.scrap += value


def figures(values: Iterable[tuple[str, float]], pieces: str, scrap: str | None) -> Figures:
    """The sums of `(total, value)` pairs, an entity's or many's."""
    found = Figures()
    for total, value in values:
        found.take(total, value, pieces, scrap)
    return found


def live(found: Figures) -> Mapping[str, float | None]:
    """The ratios, as metrics have them."""
    return {
        "availability": _round(found.availability),
        "performance": _round(found.performance),
        "quality": _round(found.quality),
        "oee": found.oee,
    }


def _ratio(part: float, whole: float) -> float | None:
    return part / whole if whole > 0 else None


def _round(value: float | None) -> float | None:
    if value is None:
        return None
    return float(f"{value:.{DIGITS}g}")

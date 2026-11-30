"""Simulated meters (ADR-0048): a simulator's `meters`.

Each meter has a load of its own: a base (lighting, standby, leaks) and, for each
bench it serves, a load by what the bench does (running, paused, and while nobody
is at it). A meter reads its own load and its branches' (a hall's main meter reads
its lines), with a little noise, and its counter grows by what it read over time.
The counter (`energy`, in the carrier's unit) and the mean rate since the last report
(`power`, the unit an hour) are reported every `every`.

Benches are the crew's (`connectors.crew`): what each does comes from there. Without
a crew, or for a meter without benches, the load is the base.

An `intervention` says what the loads draw now, of what they are given as: a demo's site
that switched its machines off between shifts. The past a backfill makes up uses the
loads as given until the intervention and these after (`energy.backfill`, ADR-0051).
"""

import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Self

from pydantic import Field, NonNegativeFloat, model_validator

from floormesh.connectors.base import ConnectorConfig
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, Identifier
from floormesh.widgets.models import Carrier


class BenchLoad(ConnectorConfig):
    """What a bench draws through a meter, by what it does (in the meter's unit an hour)."""

    bench: Identifier
    running: NonNegativeFloat
    paused: NonNegativeFloat = 0.0
    """While its operator is away or on a break."""

    off: NonNegativeFloat = 0.0
    """While nobody is on shift at it."""


class Intervention(ConnectorConfig):
    """What loads draw now, of what they are given as (1: unchanged)."""

    base: NonNegativeFloat = 1.0
    paused: NonNegativeFloat = 1.0
    off: NonNegativeFloat = 1.0
    """While nobody is on shift: 0.3 for machines switched off between shifts."""


UNCHANGED = Intervention()


class SimulatedMeter(ConnectorConfig):
    id: Identifier
    carrier: Carrier = "electricity"
    at: Vec2
    parent: Identifier | None = None
    measures: Identifier | None = None
    base: NonNegativeFloat = 0.0
    """Its own load whatever happens (the unit an hour)."""

    benches: tuple[BenchLoad, ...] = ()
    noise: float = Field(default=0.03, ge=0, le=0.5)
    """The relative spread of a reading."""

    start: NonNegativeFloat = 0.0
    """Its counter when the simulation starts."""


class Meters(ConnectorConfig):
    meters: tuple[SimulatedMeter, ...] = Field(min_length=1)
    every: Duration = timedelta(seconds=10)
    intervention: Intervention | None = None
    """What the loads draw now, of what they are given as; the made-up past uses the
    loads as given until the intervention (ADR-0051)."""

    @model_validator(mode="after")
    def _a_tree(self) -> Self:
        ids = [m.id for m in self.meters]
        if len(set(ids)) != len(ids):
            raise ValueError("meter ids must be unique")
        known = {m.id: m for m in self.meters}
        for meter in self.meters:
            seen = {meter.id}
            at = meter.parent
            while at is not None:
                parent = known.get(at)
                if parent is None:
                    raise ValueError(f"meter {meter.id!r}: no meter {at!r} to be a branch of")
                if parent.carrier != meter.carrier:
                    raise ValueError(f"meter {meter.id!r}: {at!r} measures {parent.carrier}")
                if at in seen:
                    raise ValueError(f"meter {meter.id!r}: its branches make a loop")
                seen.add(at)
                at = parent.parent
        return self


@dataclass(slots=True)
class _Meter:
    config: SimulatedMeter
    energy: float
    since_report: float = 0.0
    """What it read since its last report."""

    children: list["_Meter"] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class MeterReading:
    entity_id: str
    attributes: dict[str, Any]


class MeterSimulation:
    """The meters of a simulator: `step` them, and `reports` when it is time."""

    def __init__(
        self,
        config: Meters,
        rng: random.Random,
        doing: Callable[[str], str | None] = lambda _: None,
    ) -> None:
        """`doing` says what a bench does now: `running`, `paused`, or `None` (off)."""
        self.config = config
        self._rng = rng
        self._doing = doing
        self.meters = {m.id: _Meter(m, m.start) for m in config.meters}
        for meter in self.meters.values():
            if meter.config.parent is not None:
                self.meters[meter.config.parent].children.append(meter)
        self._due = 0.0

    def own_load(self, meter: SimulatedMeter) -> float:
        """What a meter's own loads draw now (its branches apart), the unit an hour."""
        change = self.config.intervention or UNCHANGED
        load = meter.base * change.base
        for bench in meter.benches:
            doing = self._doing(bench.bench)
            if doing == "running":
                load += bench.running
            else:
                load += bench.paused * change.paused if doing else bench.off * change.off
        return load

    def load(self, meter: _Meter) -> float:
        """What a meter reads now: its own loads and its branches'."""
        return self.own_load(meter.config) + sum(self.load(child) for child in meter.children)

    def step(self, seconds: float) -> list[MeterReading]:
        """Advance by `seconds`; the meters' readings when `every` has passed."""
        for meter in self.meters.values():
            spread = 1 + self._rng.uniform(-1, 1) * meter.config.noise
            used = max(0.0, self.load(meter) * spread) * seconds / 3600
            meter.energy += used
            meter.since_report += used
        self._due -= seconds
        if self._due > 0:
            return []
        every = self.config.every.total_seconds()
        span = every - self._due if self._due > -every else every
        self._due = every
        readings = []
        for meter in self.meters.values():
            attributes: dict[str, Any] = {
                "carrier": meter.config.carrier,
                "energy": round(meter.energy, 3),
                "power": round(meter.since_report / span * 3600, 3),
            }
            if meter.config.parent is not None:
                attributes["parent_meter"] = meter.config.parent
            if meter.config.measures is not None:
                attributes["measures"] = meter.config.measures
            meter.since_report = 0.0
            readings.append(MeterReading(meter.config.id, attributes))
        return readings


def bench_doing(phases: Mapping[str, str]) -> Callable[[str], str | None]:
    """What a bench does from its terminal's phase (`running`, `paused`), off without."""
    return phases.get

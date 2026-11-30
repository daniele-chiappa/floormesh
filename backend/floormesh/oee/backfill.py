"""A past of OEE for a demo (ADR-0055): the time in each state, by the hour, and each stop.

Made up with the pieces of the demo's past (`floormesh.energy.backfill`), hour by hour:

- a simulator's bench runs its share of the time planned (in a shift, out of planned
  stops), at its orders' ideal cycle less a little (its pieces); the rest of that time
  goes to a setup when a shift starts, to stops nobody planned (for its crew's
  `reasons`, `unexplained` of them with none said) and to nothing (its operator away);
- an emulated machine (`emulators.opcua`) is set up when a shift starts, stops `stops`
  times an hour of work for `stop_for` or so, for a reason it always says, and makes a
  piece every `cycle` or so, its program's `ideal`, `scrap` of them scrapped.

Each stop is also kept one by one (`oee_stops`), for the Pareto's counts. An entity's
hours are made up only before its first real one (`oee.planned`).
"""

import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from floormesh.connectors.crew import Crew, CrewBench, likelier_first
from floormesh.core.shifts import Schedule
from floormesh.emulators.opcua import OpcUaEmulator
from floormesh.oee.names import IDEAL, PLANNED, RUN, SETUP, stop_total
from floormesh.oee.stops import Stop
from floormesh.widgets.totals import HOUR, TotalRow

BENCH: Final = "workbench"
MACHINE: Final = "machine"
SHIFT_SETUP: Final = timedelta(minutes=15)
"""A bench's setup when a shift starts, in the past made up (its crew's is compressed)."""

MACHINE_REASONS: Final = ("material", "tooling", "quality", "breakdown")


@dataclass(frozen=True, slots=True)
class EmulatedMachine:
    """A machine an emulator serves (`emulators.opcua`), as its past is made up."""

    id: str
    cycle: float
    ideal: float
    """Seconds a piece."""

    scrap: float
    setup: float
    """Seconds, when a shift starts."""

    stops: float
    """Stops an hour of work."""

    stop_for: float


def emulated(emulator: OpcUaEmulator) -> list[EmulatedMachine]:
    """The machines an emulator's file serves, their ids their browse names."""
    return [
        EmulatedMachine(
            m.id,
            m.cycle.total_seconds(),
            (m.ideal or m.cycle).total_seconds(),
            m.scrap,
            m.setup.total_seconds(),
            m.stops,
            m.stop_for.total_seconds(),
        )
        for m in emulator.machines
    ]


type Row = Callable[[str, str, str, float], list[TotalRow]]
"""(entity, total, kind, value) → the hour's row, unless the entity has real ones then."""


def shift_starts(schedule: Schedule | None, hour: datetime) -> bool:
    """Whether a shift starts in the hour (at midnight without a calendar)."""
    if schedule is None:
        return hour.hour == 0
    return any(hour <= s.start < hour + HOUR for s in schedule.shifts(hour, hour + HOUR))


def _stops(
    entity_id: str,
    hour: datetime,
    seconds: list[tuple[str | None, float]],
    rng: random.Random,
    kept: list[Stop] | None,
) -> None:
    """The hour's stops, one by one, each somewhere in it; kept unless `kept` is `None`
    (drawn all the same: what comes after is drawn alike)."""
    for reason, length in seconds:
        start = hour + timedelta(seconds=rng.uniform(0, max(0.0, 3600 - length)))
        stop = Stop(
            uuid.UUID(int=rng.getrandbits(128), version=4),
            entity_id,
            start,
            start + timedelta(seconds=length),
            reason,
            "source" if reason is not None else None,
            start if reason is not None else None,
        )
        if kept is not None:
            kept.append(stop)


def _rows(
    entity_id: str,
    kind: str,
    planned: float,
    run: float,
    setup: float,
    stops: list[tuple[str | None, float]],
    ideal: float,
    row: Row,
) -> list[TotalRow]:
    found = row(entity_id, PLANNED, kind, planned) + row(entity_id, RUN, kind, run)
    if setup > 0:
        found += row(entity_id, SETUP, kind, setup)
    by_reason: dict[str | None, float] = {}
    for reason, length in stops:
        by_reason[reason] = by_reason.get(reason, 0.0) + length
    for reason, length in by_reason.items():
        found += row(entity_id, stop_total(reason), kind, length)
    if ideal > 0:
        found += row(entity_id, IDEAL, kind, ideal)
    return found


def bench_hour(
    bench: CrewBench,
    crew: Crew,
    hour: datetime,
    *,
    working: float,
    running: float,
    pieces: int,
    starts: bool,
    rng: random.Random,
    row: Row,
    kept: list[Stop] | None = None,
) -> list[TotalRow]:
    """A bench's hour: `working` of it planned, `running` of it run, `pieces` made."""
    planned = working * 3600
    if planned <= 0:
        return []
    run = min(planned, running * 3600)
    rest = planned - run
    setup = min(rest, SHIFT_SETUP.total_seconds() * rng.uniform(0.7, 1.3)) if starts else 0.0
    rest -= setup
    stops: list[tuple[str | None, float]] = []
    if crew.stop_every is not None and rest > 60:
        stopped = rest * rng.uniform(0.4, 0.8)
        count = rng.choices((0, 1, 2), weights=(0.5, 0.4, 0.1))[0]  # a few a shift
        for share in _split(count, rng):
            unsaid = rng.random() < crew.unexplained or not crew.reasons
            reason = None if unsaid else likelier_first(rng, crew.reasons)
            stops.append((reason, round(stopped * share, 1)))
    _stops(bench.id, hour, stops, rng, kept)
    ideal = pieces * 3600 / bench.rate
    found = _rows(bench.id, BENCH, planned, run, setup, stops, ideal, row)
    if crew.scrap > 0 and pieces > 0:
        found += row(bench.id, "scrap", BENCH, round(pieces * crew.scrap * rng.uniform(0.5, 1.5)))
    return found


def machine_hour(
    machine: EmulatedMachine,
    hour: datetime,
    *,
    working: float,
    starts: bool,
    rng: random.Random,
    row: Row,
    kept: list[Stop] | None = None,
) -> list[TotalRow]:
    """An emulated machine's hour: `working` of it planned."""
    planned = working * 3600
    if planned <= 0:
        return []
    setup = min(planned, machine.setup) if starts else 0.0
    left = planned - setup
    expected = machine.stops * left / 3600
    count = int(expected) + (1 if rng.random() < expected - int(expected) else 0)
    stops: list[tuple[str | None, float]] = []
    for _ in range(count):
        length = min(left * 0.5, rng.expovariate(1 / machine.stop_for))
        stops.append((likelier_first(rng, MACHINE_REASONS), round(length, 1)))
        left -= length
    _stops(machine.id, hour, stops, rng, kept)
    run = max(0.0, left)
    pieces = round(run / machine.cycle * rng.uniform(0.97, 1.03))
    found = _rows(machine.id, MACHINE, planned, run, setup, stops, pieces * machine.ideal, row)
    found += row(machine.id, "pieces", MACHINE, pieces)
    found += row(
        machine.id, "scrap", MACHINE, round(pieces * machine.scrap * rng.uniform(0.5, 1.5))
    )
    return found


def _split(count: int, rng: random.Random) -> list[float]:
    """`count` shares adding up to 1."""
    weights = [rng.uniform(0.5, 1.5) for _ in range(count)]
    total = sum(weights)
    return [w / total for w in weights]

"""A past of hourly totals for a demo (ADR-0048): a year of meters and pieces, made up.

A baseline needs a year, and a demo starts with none. `backfill_totals` makes up
the hourly totals of the simulators' meters and benches (and of emulated meters)
for the hours before their first real one, from the site's shifts, rather than
by running the simulators for a year:

- in a shift, a bench runs most of the time (its operator away now and then), in a
  planned stop it is paused, out of shifts it is off; the plant shuts for two weeks
  in August, and works less between Christmas and Epiphany;
- a bench makes pieces at its rate while running; a meter uses its base load and
  what its benches draw by what they do, and its branches' (`connectors.meters`).
  Base loads do not follow the seasons: a baseline's model knows production only
  (no degree days), and the demo's saving would be off by a third;
- a month ago (`intervention_days`) the plant started switching machines off between
  shifts, idling them less and changed its lighting: the saving a baseline shows. By
  how much is each simulator's and emulator's `intervention`, which they also draw
  live: the days after the past made up go on as it ended (ADR-0051).

Rows say their hours were measured whole, with no last reading: a restart carries on
from the real ones only.
"""

import random
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from floormesh.connectors.crew import Crew
from floormesh.connectors.meters import UNCHANGED, Intervention, Meters, SimulatedMeter
from floormesh.core.shifts import Schedule
from floormesh.oee.backfill import EmulatedMachine, bench_hour, machine_hour, shift_starts
from floormesh.oee.names import PLANNED
from floormesh.oee.stops import Stop, StopsSink
from floormesh.widgets.totals import HOUR, TotalRow, TotalsSink, hour_of

METER_TOTAL = "energy"
"""The total of the example meters' widgets: their counter."""

BENCH_TOTAL = "pieces"
"""The total of the example workbench's widget."""

READINGS = 360
"""As if read every 10 seconds."""


INTERVENTION_DAYS = 30.0
"""When the loads changed, days before the end of the past made up."""


@dataclass(frozen=True, slots=True)
class Fractions:
    """How an hour went for a plant: in a shift (working), in a stop, out of shifts."""

    working: float
    stopped: float
    off: float


def _closed(at: datetime) -> bool:
    """The plant's holidays: two weeks in August."""
    return at.month == 8 and 8 <= at.day <= 21


def _slow(at: datetime) -> bool:
    return (at.month == 12 and at.day >= 24) or (at.month == 1 and at.day <= 6)


def fractions(schedule: Schedule | None, hour: datetime) -> Fractions:
    """An hour, minute by 5 minutes, by the site's calendar (always working without one)."""
    if _closed(hour):
        return Fractions(0.0, 0.0, 1.0)
    counts = [0, 0, 0]
    for slice_ in range(12):
        at = hour + timedelta(minutes=5 * slice_ + 2.5)
        if schedule is None:
            counts[0] += 1
        elif schedule.shift_at(at) is None:
            counts[2] += 1
        elif schedule.stop_at(at) is not None:
            counts[1] += 1
        else:
            counts[0] += 1
    return Fractions(counts[0] / 12, counts[1] / 12, counts[2] / 12)


@dataclass(frozen=True, slots=True)
class EmulatedLoad:
    """A meter whose load follows the shifts alone (`emulators.modbus`)."""

    id: str
    base: float
    running: float
    paused: float
    off: float
    intervention: Intervention | None = None


def backfill_rows(
    simulators: Sequence[tuple[Crew | None, Meters | None]],
    emulated: Sequence[EmulatedLoad],
    schedule: Schedule | None,
    *,
    since: datetime,
    until: datetime,
    firsts: dict[tuple[str, str], datetime],
    intervention_days: float = INTERVENTION_DAYS,
    seed: int = 0,
    machines: Sequence[EmulatedMachine] = (),
    stops: list[Stop] | None = None,
) -> Iterator[list[TotalRow]]:
    """The rows of `[since, until)`, a day at a time, for the counters' hours before their
    first real one (`firsts`). The loads change `intervention_days` before `until`, by each
    simulator's or emulator's `intervention`. With them, the benches' and the emulated
    `machines`' OEE (ADR-0055), their stops added to `stops`."""
    rng = random.Random(seed)  # noqa: S311 (a demo's past)
    oee = random.Random(seed + 1)  # noqa: S311 (drawn apart: the pieces and loads as before)
    changed = until - timedelta(days=intervention_days)
    hour = hour_of(since)
    batch: list[TotalRow] = []

    def row(entity_id: str, total: str, kind: str, value: float) -> list[TotalRow]:
        return _row(entity_id, total, kind, hour, value, firsts, _cutoff(total))

    def kept(entity_id: str) -> list[Stop] | None:
        first = firsts.get((entity_id, PLANNED))
        return stops if first is None or hour < first else None

    while hour < until:
        share = fractions(schedule, hour)
        after = hour >= changed
        starts = shift_starts(schedule, hour)
        utilisation = max(0.4, min(0.95, rng.gauss(0.8 if not _slow(hour) else 0.45, 0.06)))
        for crew, meters in simulators:
            phases = _benches(crew, share, utilisation, rng)
            if crew is not None:
                for bench in crew.benches:
                    running = phases.get(bench.id, (0.0, 0.0, 1.0))[0]
                    pieces = round(bench.rate * running * rng.uniform(0.85, 0.98))
                    batch += _row(bench.id, BENCH_TOTAL, "workbench", hour, pieces, firsts)
                    batch += bench_hour(
                        bench, crew, hour, working=share.working, running=running,
                        pieces=pieces, starts=starts, rng=oee, row=row, kept=kept(bench.id),
                    )  # fmt: skip
            if meters is not None:
                change = (meters.intervention or UNCHANGED) if after else UNCHANGED
                for meter in meters.meters:
                    used = _meter(meter, meters, phases, change, rng)
                    batch += _row(meter.id, METER_TOTAL, "meter", hour, used, firsts)
        for machine in machines:
            batch += machine_hour(
                machine, hour, working=share.working, starts=starts, rng=oee, row=row,
                kept=kept(machine.id),
            )  # fmt: skip
        for load in emulated:
            change = (load.intervention or UNCHANGED) if after else UNCHANGED
            off = load.off * change.off
            paused = load.paused * change.paused
            base = load.base * change.base
            used = base + share.working * load.running + share.stopped * paused + share.off * off
            used *= rng.uniform(0.97, 1.03)
            batch += _row(load.id, METER_TOTAL, "meter", hour, used, firsts)
        hour += HOUR
        if hour.hour == 0 or hour >= until:
            yield batch
            batch = []


def _benches(
    crew: Crew | None, share: Fractions, utilisation: float, rng: random.Random
) -> dict[str, tuple[float, float, float]]:
    """Each bench's hour: running, paused, off."""
    if crew is None:
        return {}
    found = {}
    for bench in crew.benches:
        running = share.working * max(0.0, min(1.0, utilisation + rng.gauss(0, 0.05)))
        found[bench.id] = (running, share.working - running + share.stopped, share.off)
    return found


def _meter(
    meter: SimulatedMeter,
    meters: Meters,
    phases: dict[str, tuple[float, float, float]],
    change: Intervention,
    rng: random.Random,
) -> float:
    """What a meter used in an hour: its own loads and its branches'."""
    own = meter.base * change.base
    for load in meter.benches:
        running, paused, off = phases.get(load.bench, (0.0, 0.0, 1.0))
        own += running * load.running
        own += paused * load.paused * change.paused
        own += off * load.off * change.off
    branches = sum(
        _meter(child, meters, phases, change, rng)
        for child in meters.meters
        if child.parent == meter.id
    )
    return own * rng.uniform(0.98, 1.02) + branches


def _cutoff(total: str) -> str:
    """The total whose first real hour ends the past made up of `total`: an entity's OEE
    goes on from its time planned, its scrap from its pieces."""
    if total.startswith("oee."):
        return PLANNED
    return BENCH_TOTAL if total == "scrap" else total


def _row(
    entity_id: str,
    total: str,
    kind: str,
    hour: datetime,
    growth: float,
    firsts: dict[tuple[str, str], datetime],
    cutoff: str | None = None,
) -> list[TotalRow]:
    first = firsts.get((entity_id, cutoff or total))
    if first is not None and hour >= first:
        return []
    return [
        TotalRow(entity_id, total, hour, kind, round(growth, 4), READINGS, HOUR.total_seconds())
    ]


def counters(simulators: Iterable[tuple[Crew | None, Meters | None]]) -> set[str]:
    """The entities a backfill makes rows for."""
    found = set()
    for crew, meters in simulators:
        found |= {b.id for b in crew.benches} if crew is not None else set()
        found |= {m.id for m in meters.meters} if meters is not None else set()
    return found


async def backfill_totals(
    sink: TotalsSink,
    simulators: Sequence[tuple[Crew | None, Meters | None]],
    emulated: Sequence[EmulatedLoad],
    schedule: Schedule | None,
    *,
    since: datetime,
    until: datetime,
    intervention_days: float = INTERVENTION_DAYS,
    machines: Sequence[EmulatedMachine] = (),
    stops_sink: StopsSink | None = None,
) -> int:
    """Make up the counters' hours of `[since, until)` before their first real one, with
    the OEE of the benches and `machines` and their stops (into `stops_sink`); how many
    rows were written."""
    firsts = await sink.firsts()
    written = 0
    stops: list[Stop] = []
    for batch in backfill_rows(
        simulators,
        emulated,
        schedule,
        since=since,
        until=until,
        firsts=firsts,
        intervention_days=intervention_days,
        machines=machines,
        stops=stops if stops_sink is not None else None,
    ):
        if batch:
            await sink.add(batch)
            written += len(batch)
        if stops_sink is not None and stops:
            await stops_sink.add(stops)
            stops.clear()
    return written

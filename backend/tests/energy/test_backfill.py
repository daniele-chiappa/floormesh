"""A demo's past of hourly totals (ADR-0048): made up from shifts, benches and meters."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from floormesh.connectors.crew import Crew
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.meters import Intervention, Meters
from floormesh.connectors.simulator import SimulatorConfig
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.energy.backfill import (
    EmulatedLoad,
    backfill_rows,
    backfill_totals,
    fractions,
)
from floormesh.energy.baselines import fit, savings
from floormesh.energy.indicators import EnergyFile
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.widgets.totals import InMemoryTotals, TotalRow
from floormesh.yamlio import load_yaml
from tests.connectors.test_crew import CREW

SCHEDULE = ShiftCalendar(
    ShiftsFile.model_validate(
        {
            "timezone": "UTC",
            "calendars": [
                {
                    "id": "plant",
                    "shifts": [{"id": "day", "start": "06:00", "end": "14:00"}],
                    "stops": [{"id": "break", "start": "10:00", "end": "10:15"}],
                }
            ],
        }
    )
).schedule(())
CREW_2 = Crew.model_validate(
    {
        **CREW,
        "benches": [
            {"id": "wb-1", "at": [1, 1], "counter": "C1", "terminal": "T1", "rate": 60},
            {"id": "wb-2", "at": [2, 1], "counter": "C2", "terminal": "T2", "rate": 60},
        ],
    }
)
METERS = Meters.model_validate(
    {
        "meters": [
            {"id": "M-HALL", "at": [0, 0], "base": 5},
            {"id": "M-LINE", "at": [0, 1], "parent": "M-HALL", "base": 1,
             "benches": [{"bench": "wb-1", "running": 10, "paused": 3, "off": 2},
                         {"bench": "wb-2", "running": 10, "paused": 3, "off": 2}]},
        ],
        "intervention": {"base": 0.85, "paused": 0.7, "off": 0.3},
    }
)  # fmt: skip
UNTIL = datetime(2026, 10, 7, 0, 0, tzinfo=UTC)


def rows(days: float, **options: object) -> list[TotalRow]:
    found = []
    for batch in backfill_rows(
        [(CREW_2, METERS)],
        [EmulatedLoad("M-GAS", 1, 5, 2, 0)],
        SCHEDULE,
        since=UNTIL - timedelta(days=days),
        until=UNTIL,
        firsts=options.pop("firsts", {}),  # type: ignore[arg-type]
        **options,  # type: ignore[arg-type]
    ):
        found += batch
    return [r for r in found if r.total in ("pieces", "energy")]  # the OEE's apart


def test_an_hour_by_the_shifts() -> None:
    at = datetime(2026, 10, 6, tzinfo=UTC)
    assert fractions(SCHEDULE, at.replace(hour=8)).working == 1
    stop = fractions(SCHEDULE, at.replace(hour=10))
    assert (stop.working, stop.stopped) == (0.75, 0.25)
    assert fractions(SCHEDULE, at.replace(hour=20)).off == 1
    assert fractions(SCHEDULE, datetime(2026, 8, 12, 8, tzinfo=UTC)).off == 1  # holidays
    assert fractions(None, at.replace(hour=20)).working == 1


def test_meters_and_pieces_hour_by_hour() -> None:
    found = rows(2)
    by = {(r.entity_id, r.ts): r for r in found}
    assert {r.entity_id for r in found} == {"wb-1", "wb-2", "M-HALL", "M-LINE", "M-GAS"}
    assert len(found) == 5 * 48
    night, day = UNTIL - timedelta(hours=3), UNTIL - timedelta(hours=16)  # 21:00, 08:00
    assert by[("wb-1", night)].growth == 0
    assert 30 <= by[("wb-1", day)].growth <= 60
    for hour in (night, day):
        line, hall = by[("M-LINE", hour)].growth, by[("M-HALL", hour)].growth
        assert hall > line  # the hall reads its line and its own base
    # At night, after the intervention: its base (less) and two benches off, switched
    # off now.
    assert by[("M-LINE", night)].growth == pytest.approx(0.85 + 2 * 2 * 0.3, rel=0.03)
    assert all((r.readings, r.covered, r.last_at) == (360, 3600, None) for r in found)


def test_only_the_hours_before_the_first_real_one() -> None:
    first = UNTIL - timedelta(hours=5)
    found = rows(1, firsts={("M-LINE", "energy"): first})
    line = [r.ts for r in found if r.entity_id == "M-LINE"]
    assert max(line) == first - timedelta(hours=1)
    assert len([r for r in found if r.entity_id == "M-HALL"]) == 24


def test_the_intervention_saves_energy_per_piece() -> None:
    found = rows(60, intervention_days=30)
    middle = UNTIL - timedelta(days=30)

    def per_piece(before: bool) -> float:
        def chosen(r: TotalRow) -> bool:
            return (r.ts < middle) == before

        energy = sum(r.growth for r in found if r.entity_id == "M-HALL" and chosen(r))
        pieces = sum(r.growth for r in found if r.entity_id.startswith("wb-") and chosen(r))
        return energy / pieces

    assert per_piece(before=False) < 0.9 * per_piece(before=True)


async def test_written_once() -> None:
    sink = InMemoryTotals()
    since = UNTIL - timedelta(days=1)
    simulators = [(CREW_2, METERS)]
    made = await backfill_totals(sink, simulators, (), SCHEDULE, since=since, until=UNTIL)
    assert made == 96 + 50  # pieces and meters; the benches' OEE in their 8 hours planned
    assert await backfill_totals(sink, simulators, (), SCHEDULE, since=since, until=UNTIL) == 0


async def test_a_fresh_site_starts_with_a_past_of_hourly_totals(tmp_path: Path) -> None:
    runtime = Runtime(
        settings=Settings.model_construct(history_totals_backfill=timedelta(days=2)),
        assets=FilesystemAssetStorage(tmp_path),
    )
    config = {"floor": "A1", "crew": CREW_2.model_dump(), "meters": METERS.model_dump()}
    runtime.connectors.configure(
        ConnectorsFile.model_validate(
            {"connectors": [{"id": "sim", "type": "simulator", "config": config}]}
        )
    )
    await runtime.start()
    try:
        made_up = next(t for t in runtime._tasks if t.get_name() == "totals-backfill")
        await made_up
    finally:
        await runtime.stop()

    sink = runtime.totals.sink
    assert isinstance(sink, InMemoryTotals)
    made = [r for r in sink.rows.values() if r.last_at is None]
    assert {r.entity_id for r in made} == {"wb-1", "wb-2", "M-HALL", "M-LINE"}
    assert len({r.ts for r in made}) == 48


def test_the_loads_change_by_the_config_s_intervention_or_not_at_all() -> None:
    """The factors are the simulator's and the emulator's, which they draw live too
    (ADR-0051); without one, the past keeps its loads."""
    night = UNTIL - timedelta(hours=3)  # 21:00, after the intervention
    plain = METERS.model_copy(update={"intervention": None})
    found = []
    for batch in backfill_rows(
        [(CREW_2, plain)],
        [EmulatedLoad("M-GAS", 1, 5, 2, 0.5, Intervention(base=0.5, off=0.2))],
        SCHEDULE,
        since=UNTIL - timedelta(days=1),
        until=UNTIL,
        firsts={},
    ):
        found += batch
    by = {(r.entity_id, r.ts): r.growth for r in found}
    assert by[("M-LINE", night)] == pytest.approx(1 + 2 * 2, rel=0.03)  # as given
    assert by[("M-GAS", night)] == pytest.approx(0.5 + 0.5 * 0.2, rel=0.04)


DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
DEPARTMENTS = {
    "assembly-before-switch-off": ("sim-asm", "M-ASM"),
    "machining-before-switch-off": ("sim-mac", "M-MAC"),
}
"""Each baseline of the demo: the simulator of its department and the department's meter."""


@pytest.mark.parametrize(
    ("until", "within"),
    [
        (datetime(2026, 10, 7, tzinfo=UTC), 0.1),
        (datetime(2026, 6, 1, tzinfo=UTC), 0.1),  # a reference year with last Christmas in it
        (datetime(2026, 8, 25, tzinfo=UTC), 0.2),  # a month with the plant shut for two weeks
        (datetime(2027, 1, 10, tzinfo=UTC), 0.2),  # a month with Christmas's slow weeks
    ],
)
def test_the_demo_s_baselines_find_the_saving_its_past_was_made_with(
    until: datetime, within: float
) -> None:
    """A year's baseline over the month after the intervention says what was saved: the
    same past without the intervention less the past with it, the same draws but for
    the loads it changed, over the days something was made. Within 2 points of what was
    expected, and a tenth of the saving: a season the model cannot see showed as a third
    more (docs/energy.md). The days the plant was shut are in neither the model nor the
    savings (ADR-0050): their energy is told apart. A month unlike the reference's is
    less sure, within about a point still, but on fewer or odder days: with the two weeks
    shut, or Christmas's slow weeks, a fifth of the saving (a point was 2 to 4 before)."""
    simulators = {}
    for instance in load_yaml((DEMO / "connectors.yaml").read_text())["connectors"]:
        if instance["type"] == "simulator" and instance["id"] in ("sim-asm", "sim-mac"):
            config = SimulatorConfig.model_validate(substitute(instance["config"], {}))
            simulators[instance["id"]] = (config.crew, config.meters)
    shifts = ShiftsFile.load(DEMO / "shifts.yaml")
    zone = ZoneInfo(shifts.timezone)
    schedule = ShiftCalendar(shifts).schedule(())

    def by_day(intervention: bool) -> dict[tuple[str, date], float]:
        chosen = [
            (crew, meters if intervention or meters is None
             else meters.model_copy(update={"intervention": None}))
            for crew, meters in simulators.values()
        ]  # fmt: skip
        days: dict[tuple[str, date], float] = defaultdict(float)
        for batch in backfill_rows(
            chosen, (), schedule, since=until - timedelta(days=396), until=until, firsts={}
        ):
            for row in batch:
                if row.total in ("pieces", "energy"):  # not the OEE's
                    days[row.entity_id, row.ts.astimezone(zone).date()] += row.growth
        return days

    past = by_day(intervention=True)
    without = by_day(intervention=False)
    today = until.astimezone(zone).date()
    start = (until - timedelta(days=396)).astimezone(zone).date()  # the totals' first day
    changed = (until - timedelta(days=30)).astimezone(zone).date()
    after = [today - timedelta(days=n) for n in range(29, 0, -1)]  # whole days since
    for baseline in EnergyFile.load(DEMO / "energy.yaml").baselines:
        simulator, meter = DEPARTMENTS[baseline.id]
        crew = simulators[simulator][0]
        assert crew is not None

        def made(day: date, crew: Crew = crew) -> float:
            return sum(past[bench.id, day] for bench in crew.benches)

        first, last = baseline.period(today, start)
        assert last == changed  # the reference is the year before the intervention
        reference = [first + timedelta(days=n) for n in range((last - first).days)]
        model = fit(
            baseline.model, [past[meter, d] for d in reference], [made(d) for d in reference]
        )
        found = savings(model, [past[meter, d] for d in after], [made(d) for d in after],
                        [0] * len(after), 1)  # fmt: skip
        saved, expected = found.saving[0], found.expected[0]
        assert saved is not None
        assert expected is not None
        worked = [d for d in after if made(d) > 0]
        would_have = sum(without[meter, d] for d in worked)
        held = would_have - sum(past[meter, d] for d in worked)
        shut = [d for d in after if d not in worked]
        assert model.days >= 365 - 14  # the year but the two weeks shut in August
        assert saved / expected == pytest.approx(held / would_have, abs=0.02), baseline.id
        assert saved == pytest.approx(held, rel=within), baseline.id
        assert (found.idle[0] or 0) == pytest.approx(sum(past[meter, d] for d in shut))

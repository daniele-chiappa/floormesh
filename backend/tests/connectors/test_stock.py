"""A simulated warehouse system's stock (ADR-0040): its first states, its tasks, and the
AGVs heading for them."""

import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.connectors.stock import StockSimulation, WarehouseStock
from floormesh.core.locations import LocationState, LocationStateEntry
from tests.connectors.support import make_context
from tests.support import FakeClock

T0 = datetime(2026, 10, 4, 8, tzinfo=UTC)
CODES = [f"A-{n:03d}" for n in range(1, 201)]


class Warehouse:
    """A location service that keeps what it is told, at once."""

    def __init__(self, codes: Sequence[str] = CODES, map_slug: str = "wh") -> None:
        self.map_slug = map_slug
        self.locations = list(codes)
        self.kept: dict[str, LocationState] = {}
        self.writes: list[list[str]] = []

    def known(self, map_slug: str, code: str) -> bool:
        return map_slug == self.map_slug and code in self.locations

    def codes(self, map_slug: str) -> list[str]:
        return list(self.locations) if map_slug == self.map_slug else []

    def state(self, map_slug: str, code: str) -> LocationState | None:
        return self.kept.get(code)

    def submit(
        self, map_slug: str, entries: Sequence[LocationStateEntry], source: str
    ) -> str | None:
        self.writes.append([entry.code for entry in entries])
        for entry in entries:
            fields = entry.model_dump(exclude={"at"})
            self.kept[entry.code] = LocationState(**fields, updated_at=T0, source=source)
        return None

    def submit_clear(self, map_slug: str, code: str, source: str) -> str | None:
        return None


def stock(warehouse: Warehouse | None, **config: object) -> StockSimulation:
    settings = WarehouseStock.model_validate({"map": "wh", **config})
    return StockSimulation(
        settings,
        random.Random(3),  # noqa: S311 - a simulation
        seed=1,
        source="sim",
        sink=lambda: warehouse,
    )


def test_locations_without_a_state_get_one_at_first() -> None:
    warehouse = Warehouse()
    warehouse.kept["A-001"] = LocationState(
        code="A-001", occupancy="full", updated_at=T0, source="wms"
    )
    simulation = stock(warehouse, fill=0.6, blocked=0.05)

    assert simulation.ready(timedelta(0))
    (filled,) = warehouse.writes
    assert filled == CODES[1:]  # A-001 keeps the state it had
    assert warehouse.kept["A-001"].source == "wms"
    told = Counter(state.occupancy for state in warehouse.kept.values())
    assert 90 < told["full"] + told["partial"] < 150
    assert 0 < told["blocked"] < 25
    held = next(s for s in warehouse.kept.values() if s.items)
    assert held.items[0].article.startswith("SKU-")
    assert held.items[0].lot
    # The same seed and code give the same first state, whoever asks.
    assert stock(None).first_state("A-123") == simulation.first_state("A-123")
    # Read again a minute later: nothing new to fill.
    assert simulation.ready(timedelta(minutes=1))
    assert len(warehouse.writes) == 1


def test_a_group_of_locations_fills_alike() -> None:
    columns = [f"{column:02}-{level}" for column in range(1, 41) for level in "ABCDEF"]
    warehouse = Warehouse(columns)
    assert stock(warehouse, fill=0.6, group=3, blocked=0).ready(timedelta(0))
    held = Counter(code[:3] for code, state in warehouse.kept.items() if state.items)
    alike = [column for column in {c[:3] for c in columns} if held[column] in (0, 1, 5, 6)]
    assert len(alike) > 25  # most columns are (nearly) all full or all empty
    assert 0.3 < sum(held.values()) / len(columns) < 0.8


def test_without_locations_or_a_database_there_is_no_stock() -> None:
    assert not stock(None).ready(timedelta(0))
    assert not stock(Warehouse(codes=[])).ready(timedelta(0))


def test_tasks_put_pallets_away_and_pick_from_them() -> None:
    simulation = stock(Warehouse(), every="3s")
    assert [simulation.due(timedelta(seconds=s)) for s in (2, 3, 10)] == [0, 1, 2]

    put = simulation.after_task("A-010", None)  # an empty location: a whole pallet
    pallets = {article.code: article.pallet for article in simulation.articles}
    assert put.occupancy == "full"
    assert put.items[0].qty == pallets[put.items[0].article]
    state = LocationState(**put.model_dump(exclude={"at"}), updated_at=T0, source="sim")
    picked = simulation.after_task("A-010", state)
    assert picked.items[0].article == put.items[0].article
    assert (picked.items[0].qty or 0) < (put.items[0].qty or 0)
    last = LocationState(
        code="A-010",
        occupancy="partial",
        items=({"article": put.items[0].article, "qty": 1},),  # type: ignore[arg-type]
        updated_at=T0,
        source="sim",
    )
    assert simulation.after_task("A-010", last).occupancy == "empty"
    blocked = LocationState(
        code="A-010", occupancy="blocked", attributes={"reason": "x"}, updated_at=T0, source="s"
    )
    assert simulation.after_task("A-010", blocked).occupancy == "blocked"


def test_agvs_head_for_their_tasks_locations(clock: FakeClock) -> None:
    warehouse = Warehouse()
    settings = SimulatorConfig.model_validate(
        {
            "floor": "W1",
            "seed": 4,
            "agvs": {"count": 2, "route": [[0, 0], [20, 0], [20, 10], [0, 10]]},
            "stock": {"map": "wh", "every": "1s", "blocked": 0},
        }
    )
    context = replace(make_context(clock), locations=warehouse)
    sim = SimulatorConnector("sim-wh", settings, context, type_name="simulator")

    targets = []
    for _ in range(4):  # four tasks, a second apart
        patches = {p.id: p for p in sim.step(timedelta(seconds=1))}
        targets.append(tuple((patches[a].attributes or {})["target"] for a in ("agv-01", "agv-02")))
    first, second = targets[0][0], targets[1][1]
    assert targets[0] == (first, None)
    assert targets[1] == (first, second)
    assert targets[2][0] != first  # agv-01's next task: its first one is done
    assert [first] in warehouse.writes
    assert [second] in warehouse.writes
    assert all(code in CODES for pair in targets for code in pair if code)

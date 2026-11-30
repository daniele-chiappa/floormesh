"""Simulated meters (ADR-0048): loads by what benches do, branches read by their parent."""

import random
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.meters import Meters, MeterSimulation
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from tests.connectors.support import make_context
from tests.connectors.test_crew import CREW
from tests.support import FakeClock


def meters(*items: dict[str, Any], every: str = "10s") -> Meters:
    return Meters.model_validate({"meters": list(items), "every": every})


HALL = {"id": "M-HALL", "at": [1, 1], "base": 5, "noise": 0}
LINE = {
    "id": "M-LINE",
    "at": [2, 1],
    "parent": "M-HALL",
    "measures": "line-1",
    "base": 2,
    "noise": 0,
    "benches": [{"bench": "wb-1", "running": 10, "paused": 3, "off": 1}],
}


def test_a_parent_reads_its_branches_and_benches_draw_by_what_they_do() -> None:
    phase: dict[str, str | None] = {"wb-1": "running"}
    rng = random.Random(0)  # noqa: S311 (a simulation)
    simulation = MeterSimulation(meters(HALL, LINE), rng, doing=phase.get)

    readings = {r.entity_id: r.attributes for r in simulation.step(10)}

    assert readings["M-LINE"] == {
        "carrier": "electricity",
        "energy": pytest.approx(12 * 10 / 3600, abs=1e-3),
        "power": 12.0,
        "parent_meter": "M-HALL",
        "measures": "line-1",
    }
    assert readings["M-HALL"]["power"] == 17.0  # its own 5 and its branch's 12
    phase["wb-1"] = "paused"
    assert simulation.step(5) == []  # not yet `every`
    readings = {r.entity_id: r.attributes for r in simulation.step(5)}
    assert readings["M-LINE"]["power"] == 5.0  # paused: 2 and 3
    phase["wb-1"] = None
    readings = {r.entity_id: r.attributes for r in simulation.step(10)}
    assert readings["M-HALL"]["power"] == 8.0  # off: 5, 2 and 1
    # The counter grew by what was used: 12, then 5, then 3 an hour, 10 s each.
    assert readings["M-LINE"]["energy"] == pytest.approx((12 + 5 + 3) * 10 / 3600, abs=1e-3)


def test_after_an_intervention_loads_draw_their_share_but_running() -> None:
    """The demo's intervention (ADR-0051), live: the base and idle loads draw less, a
    running bench as much as before."""
    phase: dict[str, str | None] = {"wb-1": "running"}
    config = Meters.model_validate(
        {"meters": [HALL, LINE], "intervention": {"base": 0.5, "paused": 0.5, "off": 0.0}}
    )
    rng = random.Random(0)  # noqa: S311 (a simulation)
    simulation = MeterSimulation(config, rng, doing=phase.get)

    readings = {r.entity_id: r.attributes for r in simulation.step(10)}
    assert readings["M-LINE"]["power"] == 11.0  # its base 2 by half, and 10 running
    phase["wb-1"] = "paused"
    readings = {r.entity_id: r.attributes for r in simulation.step(10)}
    assert readings["M-LINE"]["power"] == 2.5  # 1 and 3 by half
    phase["wb-1"] = None
    readings = {r.entity_id: r.attributes for r in simulation.step(10)}
    assert readings["M-HALL"]["power"] == 3.5  # 2.5 and 1, the bench switched off


def test_meters_make_a_tree() -> None:
    with pytest.raises(ValidationError, match="no meter 'M-X' to be a branch of"):
        meters({**LINE, "parent": "M-X"})
    with pytest.raises(ValidationError, match="measures electricity"):
        meters(HALL, {**LINE, "carrier": "gas"})
    with pytest.raises(ValidationError, match="its branches make a loop"):
        meters({**HALL, "parent": "M-LINE"}, LINE)
    with pytest.raises(ValidationError, match="meter ids must be unique"):
        meters(HALL, HALL)


def test_the_simulator_reports_its_meters_with_its_crew() -> None:
    clock = FakeClock()
    config = SimulatorConfig.model_validate(
        {
            "floor": "A1",
            "crew": CREW,
            "meters": {"meters": [HALL, {**LINE, "noise": 0.05}], "every": "1s"},
        }
    )
    simulator = SimulatorConnector("sim", config, make_context(clock), type_name="simulator")
    for _ in range(10):
        for patch in simulator.step(timedelta(seconds=0.5)):
            simulator.emit(patch)

    line = simulator.context.ingestor.store.get("M-LINE")
    assert line is not None
    assert line.kind == "meter"
    assert line.position is not None
    assert (line.position.x, line.position.y, line.position.floor) == (2, 1, "A1")
    energy, power = line.attributes["energy"], line.attributes["power"]
    assert isinstance(energy, float)
    assert isinstance(power, float)
    assert energy > 0
    assert 0.95 * 3 <= power <= 1.05 * 12  # between off and running

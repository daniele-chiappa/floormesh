"""`floormesh history measure`: a simulated site's history, written and weighed."""

from datetime import timedelta
from itertools import pairwise

from floormesh.storage.volume import Scenario, measure, report, simulate


def test_the_simulated_site_follows_the_recording_rules() -> None:
    scenario = Scenario(entities=10, seconds=300)
    seconds = list(simulate(scenario))

    positions = sum(len(s.positions) for s in seconds)
    keyframes = sum(1 for s in seconds for row in s.states if row["op"] == "full")
    # Two vehicles and three walking people every second; the others every 5 minutes.
    assert positions == 5 * 300 + 5
    assert keyframes == 10  # a full state of each every 5 minutes
    agv = [row for s in seconds for row in s.states if row["entity_id"] == "agv-0000"]
    assert all(b["ts"] - a["ts"] >= timedelta(seconds=10) for a, b in pairwise(agv))
    events = [e for s in seconds for e in s.events]
    assert {e["type"] for e in events} == {"zone.entered", "zone.exited"}


async def test_it_writes_into_a_database_of_its_own_and_weighs_it(admin_database_url: str) -> None:
    result = await measure(admin_database_url, Scenario(entities=20, seconds=20))

    rows = {t.table: t.rows for t in result.tables}
    assert rows["position_history"] == 20 * 10 + 10  # ten moving every second, ten once
    assert rows["entity_history"] > 0
    assert all(t.bytes > 0 for t in result.tables)
    # 4 vehicles and 6 walking people every second, the 6 others and 4 sensors once.
    assert result.tables[0].kinds == {"agv": 80, "person": 126, "sensor": 4}
    assert len(result.write_ms) == 20
    # A day of hourly totals for the 4 sensors' counters: a row an hour each, not extrapolated.
    totals = next(t for t in result.tables if t.table == "hourly_totals")
    assert (totals.rows, totals.rows_per_day) == (4 * 24, 4 * 24)

    text = report(
        result,
        {"position_history": 30, "entity_history": 90, "event_history": 90},
        {"person": 7},
    )
    assert "position_history" in text
    assert "with person kept 7d" in text
    # People's positions go after 7 days: less is kept than 30 days of everything.
    positions = result.tables[0]
    assert positions.kept(30, {"person": 7}) < positions.bytes_per_day * 30

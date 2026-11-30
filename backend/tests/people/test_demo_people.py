"""The demo's registry of people (ADR-0041): everyone its simulators track is in it, by
badge, with a few people who are not tracked."""

from pathlib import Path

from floormesh.connectors.manager import ConnectorsFile
from floormesh.people.imports import plan_import, read_csv

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


def tracked_badges() -> set[str]:
    """The badges of the people the demo's simulators move."""
    badges: set[str] = set()
    for instance in ConnectorsFile.load(DEMO / "connectors.yaml").connectors:
        config = instance.config
        if instance.type != "simulator":
            continue
        if people := config.get("people"):
            badges |= {f"B-{1000 + n}" for n in range(1, people["count"] + 1)}
        if crew := config.get("crew"):
            prefix = crew.get("badge_prefix", "B-2")
            badges |= {f"{prefix}{n:03d}" for n in range(1, len(crew["benches"]) + 1)}
            if crew.get("leader"):
                badges.add(f"{prefix}999")  # the team leader
    return badges


def test_everyone_the_simulators_track_is_in_the_registry_once() -> None:
    read = read_csv((DEMO / "people.csv").read_bytes())
    plan = plan_import(read, [], deactivate_missing=False)
    assert plan.problems == []
    badges = {write.badge for write in plan.creates if write.badge is not None}
    tracked = tracked_badges()
    assert len(tracked) == 29  # no two simulated people share a badge
    assert tracked <= badges
    assert len(badges - tracked) == 4  # people who are not tracked

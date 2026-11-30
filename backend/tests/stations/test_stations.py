"""Stations (ADR-0025): fixtures of station widgets as live entities fed by their devices."""

from pathlib import Path
from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.mapping.primitives import ModelPrimitive
from floormesh.stations.service import StationService, parse_sources
from floormesh.widgets.registry import WidgetRegistry
from tests.support import FakeClock, pos

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"


def fixture(id: str, widget: str, x: float, **properties: Any) -> ModelPrimitive:
    return ModelPrimitive.model_validate(
        {
            "id": id,
            "floor": "A1",
            "layer": "fixtures",
            "kind": "fixture",
            "ref": f"widget:{widget}",
            "transform": {"translation": [x, 5, 0], "theta": 0.5},
            "properties": {"widget": widget, **properties},
        }
    )


def service(clock: FakeClock) -> tuple[StationService, Ingestor]:
    store = EntityStore()
    bus = EventBus()
    ingestor = Ingestor(store=store, bus=bus, clock=clock)
    return StationService(ingestor, bus, WidgetRegistry.load([EXAMPLES]), clock=clock), ingestor


def device(ingestor: Ingestor, id: str, kind: str, **fields: Any) -> None:
    patch = {"id": id, "source": "mes", "kind": kind, "position": pos(1, 1), **fields}
    ingestor.ingest(EntityPatch.model_validate(patch))


def test_sources_by_role() -> None:
    assert parse_sources("counter:CNT-1, badge: BDG-1 ,junk, :x") == {
        "counter": "CNT-1",
        "badge": "BDG-1",
    }
    assert parse_sources(None) == {}


def test_a_workbench_fixture_is_an_entity_fed_by_its_devices(clock: FakeClock) -> None:
    stations, ingestor = service(clock)
    removed = stations.set_fixtures(
        [
            fixture("wb-1", "workbench", 5, sources="counter:CNT-1, badge:BDG-1"),
            fixture("ext-1", "extinguisher", 8),  # a fixture, not a station
        ]
    )
    assert removed == []
    bench = ingestor.store.get("wb-1")
    assert bench is not None
    assert (bench.kind, bench.source, bench.status) == ("workbench", "map", "offline")
    assert bench.position is not None
    assert (bench.position.x, bench.position.y, bench.position.theta) == (5, 5, 0.5)
    assert ingestor.store.get("ext-1") is None

    device(ingestor, "CNT-1", "counter", status="running", attributes={"count": 12, "scrap": 1})
    device(ingestor, "BDG-1", "badge_reader", attributes={"badge": "badge-17"})
    stations.step()
    bench = ingestor.store.get("wb-1")
    assert bench is not None
    assert bench.status == "running"
    assert bench.attributes == {"pieces": 12, "scrap": 1, "operator": "badge-17"}
    counter = stations.device("wb-1", "counter")
    assert counter is not None and counter.id == "CNT-1"  # noqa: PT018
    assert stations.device("wb-1", None) == counter  # the first role by default
    assert stations.device("wb-1", "terminal") is None

    # An operator's own attribute (the phase, set from the window) stays.
    ingestor.ingest(EntityPatch(id="wb-1", source="map", attributes={"phase": "running"}))
    device(ingestor, "CNT-1", "counter", attributes={"count": 13})
    stations.step()
    bench = ingestor.store.get("wb-1")
    assert bench is not None
    assert (bench.attributes["pieces"], bench.attributes["phase"]) == (13, "running")

    # Gone from the map: gone.
    assert stations.set_fixtures([]) == ["wb-1"]
    assert ingestor.store.get("wb-1") is None


def test_each_reading_counts_even_when_the_next_follows_at_once(clock: FakeClock) -> None:
    stations, ingestor = service(clock)
    stations.set_fixtures([fixture("tc-1", "time-clock", 2, sources="reader:RDR-1")])
    seen = ingestor.bus.subscribe(name="test")
    for badge in ("a", "b", "c"):  # three badges before the stations are read again
        device(ingestor, "RDR-1", "badge_reader", attributes={"badge": badge, "at": badge})
    stations.step()
    readings = [
        e.entity.attributes.get("last_person")  # type: ignore[attr-defined]
        for e in seen.drain()
        if getattr(e, "type", "") == "entity.updated" and e.entity.id == "tc-1"  # type: ignore[attr-defined]
    ]
    assert readings == ["a", "b", "c"]


def test_a_fixture_s_asset_is_its_station_s(clock: FakeClock) -> None:
    stations, ingestor = service(clock)
    stations.set_fixtures(
        [
            fixture("wb-1", "workbench", 5, sources="counter:CNT-1", asset_id=" urn:asset:mc-1 "),
            fixture("wb-2", "workbench", 9, sources="counter:CNT-2", asset_id=""),
        ]
    )
    first, second = ingestor.store.get("wb-1"), ingestor.store.get("wb-2")
    assert first is not None and second is not None  # noqa: PT018
    assert first.attributes == {"asset_id": "urn:asset:mc-1"}
    assert second.attributes == {}

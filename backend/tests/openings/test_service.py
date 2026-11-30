"""Openings of the published maps as entities, their state and events (ADR-0022)."""

from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import DoorEvent, DoorFault
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.mapping.primitives import OpeningPrimitive
from floormesh.openings.service import OpeningService
from tests.support import FakeClock


def gate(**fields: Any) -> OpeningPrimitive:
    return OpeningPrimitive.model_validate(
        {
            "id": "gate-1",
            "floor": "A1",
            "layer": "openings",
            "kind": "gate",
            "center": [10, 0],
            "width": 4,
            "head": 2,
            "motion": "slide",
            "sources": [
                {"entity": "GATE-CONTACT", "role": "contact"},
                {"entity": "GATE-RX", "role": "command"},
            ],
            "timeout": 20,
            **fields,
        }
    )


class Site:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.bus = EventBus()
        self.store = EntityStore()
        self.ingestor = Ingestor(
            store=self.store, bus=self.bus, zones=ZoneEngine(), clock=self.clock
        )
        self.events = self.bus.subscribe(DoorEvent, name="test")
        self.service = OpeningService(self.ingestor, self.bus, clock=self.clock)

    def device(self, entity_id: str, kind: str, **attributes: Any) -> None:
        patch = EntityPatch.model_validate(
            {"id": entity_id, "source": "sim", "kind": kind, "attributes": attributes}
        )
        assert self.ingestor.ingest(patch).outcome != "rejected"

    def door_events(self) -> list[tuple[str, str | None]]:
        return [(e.type, e.previous) for e in self.events.drain() if isinstance(e, DoorEvent)]


def test_openings_become_entities_of_the_map_and_go_with_it() -> None:
    site = Site()
    site.service.set_openings([gate(sources=[])])

    entity = site.store.get("gate-1")
    assert entity is not None
    assert (entity.source, entity.kind, entity.status) == ("map", "gate", None)
    assert entity.position is not None
    assert (entity.position.x, entity.position.y, entity.position.floor) == (10, 0, "A1")
    assert entity.attributes == {"width": 4, "head": 2}

    assert site.service.set_openings([]) == ["gate-1"]
    assert site.store.get("gate-1") is None


def test_its_devices_open_it_and_its_events_follow() -> None:
    site = Site()
    site.device("GATE-CONTACT", "contact", contact="closed")
    site.device("GATE-RX", "receiver", command="close")
    site.service.set_openings([gate()])
    assert site.store.get("gate-1").status == "closed"  # type: ignore[union-attr]
    site.door_events()

    site.device("GATE-RX", "receiver", command="open")
    site.device("GATE-CONTACT", "contact", contact="open")
    site.service.step()
    opened = site.store.get("gate-1")
    assert opened is not None
    assert (opened.status, opened.attributes["openness"], opened.attributes["commanded"]) == (
        "open",
        1,
        "open",
    )
    assert "GATE-RX" not in str(opened.attributes)  # readings, never the devices
    assert site.door_events() == [("door.opened", "closed")]

    # Closed on command, then opened again without one: forced.
    site.device("GATE-RX", "receiver", command="close")
    site.device("GATE-CONTACT", "contact", contact="closed")
    site.service.step()
    site.device("GATE-CONTACT", "contact", contact="open")
    site.service.step()
    assert site.store.get("gate-1").status == "forced"  # type: ignore[union-attr]
    assert site.door_events() == [("door.closed", "open"), ("door.forced", "closed")]


def test_a_command_not_carried_out_in_time_is_a_fault() -> None:
    site = Site()
    site.device("GATE-CONTACT", "contact", contact="closed")
    site.device("GATE-RX", "receiver", command="close")
    site.service.set_openings([gate()])
    site.device("GATE-RX", "receiver", command="open")
    site.service.step()
    assert site.store.get("gate-1").status == "closed"  # type: ignore[union-attr]
    site.clock.advance(10)
    site.service.step()
    assert site.store.get("gate-1").status == "closed"  # type: ignore[union-attr]
    site.clock.advance(15)  # 25 s: past its 20 s, and nothing changed meanwhile
    site.service.step()
    assert site.store.get("gate-1").status == "fault"  # type: ignore[union-attr]
    assert [type(e) for e in site.events.drain() if isinstance(e, DoorEvent)][-1] is DoorFault

    site.device("GATE-CONTACT", "contact", contact="open")  # at last
    site.service.step()
    assert site.store.get("gate-1").status == "open"  # type: ignore[union-attr]


def test_a_device_gone_puts_it_offline() -> None:
    site = Site()
    site.device("GATE-CONTACT", "contact", contact="closed")
    site.service.set_openings([gate(sources=[{"entity": "GATE-CONTACT", "role": "contact"}])])
    site.ingestor.remove("GATE-CONTACT", source="sim")
    site.service.step()
    assert site.store.get("gate-1").status == "offline"  # type: ignore[union-attr]


def test_one_stops_moving_when_its_actuator_goes_quiet() -> None:
    site = Site()
    site.device("BAY-PISTON", "actuator", position=0.5)
    site.service.set_openings([gate(sources=[{"entity": "BAY-PISTON", "role": "actuator"}])])
    site.device("BAY-PISTON", "actuator", position=0.0)  # its last report, then silence
    site.service.step()
    assert site.store.get("gate-1").status == "closing"  # type: ignore[union-attr]
    site.service.step()  # nothing new: it has stopped, closed
    assert site.store.get("gate-1").status == "closed"  # type: ignore[union-attr]


def test_of_two_openings_of_the_same_id_on_two_floors_the_first_is_live() -> None:
    site = Site()
    site.service.set_openings([gate(sources=[]), gate(sources=[], floor="A2", center=[3, 3])])

    entity = site.store.get("gate-1")
    assert entity is not None
    assert entity.position is not None
    assert (entity.position.x, entity.position.floor) == (10, "A1")

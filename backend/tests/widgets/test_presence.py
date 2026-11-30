"""Presence (ADR-0037): entities silent past their widget's `offline_after` go offline, and
get their status back when their source speaks again."""

from datetime import datetime, timedelta
from typing import cast

import pytest
from pydantic import ValidationError

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.ingest import Ingestor
from floormesh.core.shifts import Schedule
from floormesh.core.state import EntityStore
from floormesh.widgets.models import PresenceSpec
from floormesh.widgets.presence import PresenceWatcher
from tests.support import FakeClock


class Closed:
    """A calendar without shifts: nobody works."""

    def shift_at(self, at: datetime) -> None:
        return None

    def stop_at(self, at: datetime) -> None:
        return None


class Site:
    def __init__(self, clock: FakeClock, spec: PresenceSpec | None, working: bool = True) -> None:
        self.clock = clock
        self.store = EntityStore()
        self.ingestor = Ingestor(store=self.store, bus=EventBus(), clock=clock)
        self.spec = spec
        self.working = working
        self.watcher = PresenceWatcher(
            self.store,
            self.ingestor,
            lambda entity: self.spec if entity.kind == "sensor" else None,
            lambda _: None if self.working else cast(Schedule, Closed()),
            clock=clock,
        )

    def report(self, entity_id: str, **fields: object) -> None:
        patch = {"id": entity_id, "source": "sim", "kind": "sensor", **fields}
        self.ingestor.ingest(EntityPatch.model_validate(patch))

    def get(self, entity_id: str) -> Entity:
        entity = self.store.get(entity_id)
        assert entity is not None
        return entity


def presence(**fields: object) -> PresenceSpec:
    return PresenceSpec.model_validate({"offline_after": "30s", **fields})


def test_a_silent_entity_goes_offline_and_comes_back_as_it_was(clock: FakeClock) -> None:
    site = Site(clock, presence(expected="always"))
    site.report("sensor-04", status="ok", attributes={"temperature": 21})
    site.report("sensor-05", status="ok")
    site.report("door-1", kind="door", status="open")  # its widget does not watch it

    clock.advance(20)
    site.report("sensor-05", status="ok")  # the same again: still a sign of life
    assert site.watcher.check() == ["sensor-04", "sensor-05"]  # expected, both
    clock.advance(15)
    assert site.watcher.check() == ["sensor-04"]
    gone = site.get("sensor-04")
    assert gone.status == "offline"
    assert gone.presence is not None
    assert (gone.presence.offline_since, gone.presence.status_before) == (clock.now, "ok")
    assert site.get("sensor-05").status == "ok"
    assert site.get("door-1").presence is None

    clock.advance(60)
    site.report("sensor-04", attributes={"temperature": 22})  # no status: the one it had
    back = site.get("sensor-04")
    assert back.status == "ok"
    assert back.presence is not None
    assert (back.presence.offline_since, back.presence.expected) == (None, True)
    assert site.watcher.check() == ["sensor-05"]  # silent for 75 s by now

    clock.advance(31)
    site.watcher.check()
    site.report("sensor-04", status="alarm")  # a status of its own wins
    assert site.get("sensor-04").status == "alarm"


def test_expected_follows_the_shifts_and_the_widget(clock: FakeClock) -> None:
    site = Site(clock, presence(expected="in_shift"), working=False)
    site.report("sensor-04", status="ok")
    site.watcher.check()
    assert site.get("sensor-04").presence.expected is False  # type: ignore[union-attr]
    site.working = True
    site.watcher.check()
    assert site.get("sensor-04").presence.expected is True  # type: ignore[union-attr]

    clock.advance(40)
    site.watcher.check()
    assert site.get("sensor-04").status == "offline"
    site.spec = None  # its widget no longer watches it: back as it was
    site.watcher.check()
    assert (site.get("sensor-04").status, site.get("sensor-04").presence) == ("ok", None)


def test_an_entity_not_heard_of_since_the_start_counts_from_then(clock: FakeClock) -> None:
    site = Site(clock, presence())
    site.store.put(Entity(id="sensor-09", kind="sensor", source="sim", status="ok"))
    clock.advance(29)
    site.watcher.check()
    assert site.get("sensor-09").status == "ok"
    clock.advance(1)
    site.watcher.check()
    assert site.get("sensor-09").status == "offline"


def test_offline_after_is_at_least_five_seconds() -> None:
    with pytest.raises(ValidationError, match="at least 5 seconds"):
        presence(offline_after="2s")
    assert presence().offline_after == timedelta(seconds=30)

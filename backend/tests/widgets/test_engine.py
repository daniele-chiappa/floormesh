import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.events import (
    ConnectorLost,
    ConnectorRestored,
    EntityRemoved,
    EntityUpdated,
    ZoneEntered,
    ZoneExited,
    ZoneRef,
)
from floormesh.core.recorders import WidgetEventEnded, WidgetEventStarted
from floormesh.core.state import EntityStore
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.models import Variant
from floormesh.widgets.package import WidgetPackage, build_package
from floormesh.widgets.registry import WidgetRegistry
from tests.support import FakeClock, pos

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"
DANGER = ZoneRef(id="press-area", type="danger", name="Press area")
PICKING = ZoneRef(id="picking-area", type="picking")


@pytest.fixture(scope="module")
def registry() -> WidgetRegistry:
    return WidgetRegistry.load([EXAMPLES])


@pytest.fixture
def store() -> EntityStore:
    return EntityStore()


@pytest.fixture
def engine(registry: WidgetRegistry, store: EntityStore, clock: FakeClock) -> WidgetEngine:
    return WidgetEngine(registry, store, EventBus(), clock=clock)


def agv(store: EntityStore, **fields: Any) -> Entity:
    values: dict[str, Any] = {
        "id": "agv-01",
        "kind": "agv",
        "source": "sim",
        "status": "moving",
        "position": pos(1, 1),
        "attributes": {"battery": 80, "load": False, "lift_height": 0.0},
        **fields,
    }
    entity = Entity.model_validate(values)
    store.put(entity)
    return entity


def test_the_base_look(engine: WidgetEngine, store: EntityStore) -> None:
    resolved = engine.resolve(agv(store))

    assert (resolved.widget, resolved.states, resolved.events) == ("agv-generic", (), ())
    assert resolved.parts == {}
    assert resolved.view2d.model_dump() == {
        "icon": "icon.svg",
        "size": (1.2, 0.8),
        "rotate": True,
        "trail": 30.0,
        "opacity": 1.0,
        "badge": None,
        "route": (),
        "route_floors": (),
    }
    assert resolved.view3d.model == "fallback"
    assert resolved.view3d.bindings == {"nodes.fork.position.y": 0.0}
    assert resolved.templates == {"tooltip": "tooltip.html", "popup": "popup.html"}
    assert resolved.auto_open is None


def test_a_vehicle_s_own_size_and_route(engine: WidgetEngine, store: EntityStore) -> None:
    # ADR-0047: a VDA 5050 factsheet's size and the order's released nodes, as attributes.
    attributes = {"battery": 80, "size": [2.1, 0.9, 1.4], "route": [[3, 4], [5.5, 4], "?", [6]]}
    resolved = engine.resolve(agv(store, attributes=attributes))
    odd = engine.resolve(agv(store, attributes={"size": [0, 1], "route": "nowhere"}))

    assert resolved.view2d.size == (2.1, 0.9)
    assert resolved.view2d.route == ((3.0, 4.0), (5.5, 4.0))  # what is not a point is skipped
    assert resolved.view2d.route_floors == ()  # no point says its floor
    assert (odd.view2d.size, odd.view2d.route) == ((1.2, 0.8), ())  # the widget's own


def test_a_route_through_an_elevator_says_its_points_floors(
    engine: WidgetEngine, store: EntityStore
) -> None:
    # Iteration 21: an order from one map to another, its points with their floors.
    route = [[3, 4, "A1"], [5, 4, "A1"], [5, 4, "B1"], [6, 4], [7, 4, "not a floor"], "?"]
    resolved = engine.resolve(agv(store, attributes={"route": route}))

    assert resolved.view2d.route == ((3, 4), (5, 4), (5, 4), (6, 4), (7, 4))
    # One floor a point; those that say none (or no floor) are on the vehicle's.
    assert resolved.view2d.route_floors == ("A1", "A1", "B1", None, None)


def test_low_battery_recolours_only_the_battery(engine: WidgetEngine, store: EntityStore) -> None:
    """Acceptance criterion 4 (first half)."""
    resolved = engine.resolve(agv(store, attributes={"battery": 15.5, "load": False}))

    assert resolved.states == ("low-battery",)
    assert resolved.parts.keys() == {"battery"}
    assert resolved.parts["battery"].color == "#ef9f27"


def test_an_agv_in_error_blinks_its_beacon_and_has_its_own_popup(
    engine: WidgetEngine, store: EntityStore
) -> None:
    """Acceptance criterion 4 (second half); states combine when they touch different keys."""
    resolved = engine.resolve(agv(store, status="error", attributes={"battery": 10, "load": True}))

    assert resolved.states == ("error", "low-battery", "loaded")  # highest priority first
    assert resolved.parts["beacon"].model_dump() == {"color": "#e24b4a", "effect": "blink"}
    assert resolved.parts["body"].color == "#791f1f"
    assert resolved.parts["battery"].color == "#ef9f27"
    assert resolved.parts["fork"].color == "#3b7dd8"
    assert resolved.templates["popup"] == "popup-error.html"


def test_entering_a_danger_zone_pulses_for_ten_seconds(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    """Acceptance criterion 6 (widget side)."""
    entity = agv(store)
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))

    resolved = engine.resolve(entity)
    assert resolved.events == ("danger-zone",)
    assert resolved.parts["beacon"].model_dump() == {"color": "#e24b4a", "effect": "pulse"}
    assert resolved.templates["popup"] == "popup-danger.html"
    assert resolved.auto_open is not None
    assert resolved.auto_open.template == "popup"
    assert engine.drain_changed() == {"agv-01"}

    clock.advance(9)
    assert engine.resolve(entity).auto_open == resolved.auto_open  # same occurrence: open once
    assert engine.drain_changed() == set()
    clock.advance(1.5)
    assert engine.drain_changed() == {"agv-01"}  # expiry is a change clients must hear about
    assert engine.resolve(entity).events == ()


def test_views_with_the_same_overrides_share_a_look(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    # Each view's feed resolves each update: those that would resolve the same
    # thing get the look the first one made.
    entity = agv(store)
    red = {"agv-generic": Variant.model_validate({"parts": {"body": {"color": "#ff0000"}}})}

    first = engine.resolve(entity)
    assert engine.resolve(entity) is first
    assert engine.resolve(entity, overrides=red) is not first
    assert engine.resolve(entity, overrides=red) == engine.resolve(entity, overrides=dict(red))

    updated = agv(store, attributes={"battery": 10, "load": False})
    assert engine.resolve(updated).states == ("low-battery",)  # a new entity: worked out again
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    assert engine.resolve(updated).events == ("danger-zone",)  # an event under way: again
    clock.advance(11)
    assert engine.resolve(updated).events == ()  # and once it is over

    # A replay's events are its own: they never take a live look's place.
    assert engine.resolve(entity, events=[]) is not first
    assert engine.resolve(entity) is first


def test_events_override_states(engine: WidgetEngine, store: EntityStore, clock: FakeClock) -> None:
    entity = agv(store, status="error")
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))

    assert engine.resolve(entity).parts["beacon"].effect == "pulse"


def test_event_conditions_are_checked(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    entity = agv(store)
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=PICKING))

    assert engine.resolve(entity).events == ()
    assert engine.drain_changed() == set()


def test_repeated_events_restart_their_occurrence(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    entity = agv(store)
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    first = engine.resolve(entity).auto_open
    clock.advance(8)
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    clock.advance(8)

    resolved = engine.resolve(entity)
    assert resolved.events == ("danger-zone",)
    assert resolved.auto_open != first


def test_connector_loss_dims_every_entity_of_the_source_until_restored(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    entity = agv(store)
    sensor = Entity(id="s-1", kind="sensor", source="sim")
    store.put(sensor)
    other = Entity(id="s-2", kind="sensor", source="elsewhere")
    store.put(other)

    told: list[object] = []
    engine.listeners.append(told.append)
    engine.handle(ConnectorLost(ts=clock.now, source="sim"))
    clock.advance(3600)

    # One occurrence for each widget of the source's entities (not for every widget).
    assert sorted(e.widget for e in told) == sorted(  # type: ignore[attr-defined]
        {engine.registry.match(entity).id, engine.registry.match(sensor).id}
    )
    assert engine.drain_changed() == {"agv-01", "s-1"}
    dimmed = engine.resolve(entity)
    assert (dimmed.view2d.opacity, dimmed.view2d.badge, dimmed.events) == (
        0.4,
        "offline.svg",
        ("offline",),
    )
    assert engine.resolve(sensor).view2d.opacity == 0.4
    assert engine.resolve(other).view2d.opacity == 1.0

    engine.handle(ConnectorRestored(ts=clock.now, source="sim"))
    assert engine.resolve(entity).view2d.opacity == 1.0
    assert engine.drain_changed() == {"agv-01", "s-1"}


def test_until_cleared_zone_events_end_on_zone_exited(
    registry: WidgetRegistry, store: EntityStore, clock: FakeClock
) -> None:
    agv_package = registry.get("agv-generic")
    assert agv_package is not None
    rule = agv_package.spec.events[0].model_copy(
        update={"duration": "until_cleared", "until": None}
    )
    spec = agv_package.spec.model_copy(update={"events": (rule,)})
    package = WidgetPackage(
        spec=spec, meshes=agv_package.meshes, files=agv_package.files, layers={**agv_package.layers}
    )
    generic = registry.get("generic")
    assert generic is not None
    engine = WidgetEngine(WidgetRegistry([package, generic]), store, EventBus(), clock=clock)
    told: list[WidgetEventStarted | WidgetEventEnded] = []
    engine.listeners.append(told.append)
    entity = agv(store)

    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    clock.advance(3600)
    assert engine.resolve(entity).events == ("danger-zone",)
    engine.handle(ZoneExited(ts=clock.now, entity_id="agv-01", zone=PICKING))  # another zone
    assert engine.resolve(entity).events == ("danger-zone",)
    engine.handle(ZoneExited(ts=clock.now, entity_id="agv-01", zone=DANGER))
    assert engine.resolve(entity).events == ()

    # The history hears of both ends of it (ADR-0023), under one instance.
    started, ended = told
    assert isinstance(started, WidgetEventStarted)
    assert (started.rule, started.index, started.entity_id, started.expires) == (
        "danger-zone",
        0,
        "agv-01",
        None,
    )
    assert isinstance(ended, WidgetEventEnded)
    assert (ended.instance, ended.ts) == (started.instance, clock.now)


def test_removed_entities_forget_their_events(
    engine: WidgetEngine, store: EntityStore, clock: FakeClock
) -> None:
    entity = agv(store)
    engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    engine.drain_changed()

    told: list[WidgetEventStarted | WidgetEventEnded] = []
    engine.listeners.append(told.append)
    engine.handle(EntityRemoved(ts=clock.now, entity=entity))

    assert engine.drain_changed() == {"agv-01"}
    assert engine.resolve(entity).events == ()
    assert [type(t).__name__ for t in told] == ["WidgetEventEnded"]  # gone before its 10 s


def test_view_overrides_and_bindings(engine: WidgetEngine, store: EntityStore) -> None:
    entity = agv(store, attributes={"battery": 80, "load": True, "lift_height": 0.1})
    override = Variant.model_validate(
        {"view2d": {"trail": "60s"}, "parts": {"body": {"color": "#000000"}}}
    )

    resolved = engine.resolve(entity, overrides={"agv-generic": override, "sensor": Variant()})

    assert resolved.view2d.trail == 60.0
    assert resolved.parts["body"].color == "#000000"
    assert resolved.view3d.bindings == {"nodes.fork.position.y": 0.1}


def test_unknown_kinds_use_the_generic_widget(engine: WidgetEngine, store: EntityStore) -> None:
    robot = Entity(id="r", kind="robot", source="sim", status="error")

    resolved = engine.resolve(robot)

    assert resolved.widget == "generic"
    assert resolved.parts["body"].effect == "blink"
    assert resolved.view3d.model == "fallback"  # a small box, in 3D


async def test_the_engine_follows_the_bus(
    registry: WidgetRegistry, store: EntityStore, clock: FakeClock
) -> None:

    bus = EventBus()
    engine = WidgetEngine(registry, store, bus, clock=clock)
    entity = agv(store)
    await engine.start()
    bus.publish(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
    await asyncio.sleep(0.01)
    await engine.stop()

    assert engine.resolve(entity).events == ("danger-zone",)


def test_resolving_never_changes_the_package(
    engine: WidgetEngine, registry: WidgetRegistry, store: EntityStore
) -> None:
    """Regression: merged results once aliased the package's layers, so one entity's
    state leaked into the next entity resolved."""
    package = registry.get("agv-generic")
    assert package is not None
    layers = copy.deepcopy(package.layers)

    engine.resolve(agv(store, status="error", attributes={"battery": 5, "load": True}))
    healthy = engine.resolve(agv(store, id="agv-02"))

    assert package.layers == layers
    assert healthy.parts == {}


def _with_events(package: WidgetPackage, events: list[dict[str, Any]]) -> WidgetPackage:
    """A copy of the package whose event rules are replaced (as if it were republished)."""
    document = {**package.document, "events": events}
    return build_package(document, package.sources, label=package.id, system=False)


async def test_a_new_registry_keeps_valid_occurrences_and_redraws_everything(
    registry: WidgetRegistry, store: EntityStore, clock: FakeClock
) -> None:
    bus = EventBus()
    engine = WidgetEngine(registry, store, bus, clock=clock)
    await engine.start()
    try:
        entity = agv(store)
        store.put(Entity.model_validate({"id": "s-1", "kind": "sensor", "source": "sim"}))
        engine.handle(ZoneEntered(ts=clock.now, entity_id="agv-01", zone=DANGER))
        assert engine.resolve(entity).events == ("danger-zone",)
        engine.drain_changed()

        # Republished unchanged: the occurrence goes on, and every entity is redrawn.
        agv_widget = registry.get("agv-generic")
        assert agv_widget is not None
        same = WidgetRegistry.layered(
            registry.packages(), [_with_events(agv_widget, list(agv_widget.document["events"]))]
        )
        engine.set_registry(same)
        assert engine.resolve(entity).events == ("danger-zone",)
        assert engine.drain_changed() == {"agv-01", "s-1"}

        # Its rule is gone: the occurrence ends. A rule on an event nobody listened to
        # before is heard from the bus at once.
        changed = WidgetRegistry.layered(
            registry.packages(),
            [_with_events(agv_widget, [{"id": "moved", "on": "entity.updated", "duration": "5s"}])],
        )
        engine.set_registry(changed)
        assert engine.resolve(entity).events == ()
        assert engine.registry is changed
        bus.publish(EntityUpdated(ts=clock.now, entity=entity, previous=None, changed=("status",)))
        for _ in range(5):
            await asyncio.sleep(0)
        assert engine.resolve(entity).events == ("moved",)
    finally:
        await engine.stop()


def test_layered_registries_replace_system_widgets_by_id(registry: WidgetRegistry) -> None:
    cart = registry.get("cart")
    assert cart is not None
    custom = build_package(
        {**cart.document, "name": "Trolley"}, cart.sources, label="cart", system=False
    )

    layered = WidgetRegistry.layered(registry.packages(), [custom])

    assert layered.ids == registry.ids
    replaced = layered.get("cart")
    assert replaced is not None
    assert replaced.system is False
    assert replaced.spec.name == "Trolley"
    assert layered.checksum != registry.checksum
    assert WidgetRegistry.layered(registry.packages(), []).checksum == registry.checksum


def test_widgets_read_their_entitys_alarms(engine: WidgetEngine, store: EntityStore) -> None:
    def bench(**fields: Any) -> Entity:
        entity = Entity.model_validate(
            {"id": "wb-1", "kind": "workbench", "source": "map", "position": pos(1, 1),
             "attributes": {"phase": "running"}, **fields}
        )  # fmt: skip
        store.put(entity)
        return entity

    def states(entity: Entity) -> tuple[str, ...]:
        return engine.resolve(entity).states

    alarm = {"priority": "high", "active": True, "acknowledged": False, "count": 1}
    assert "alarm" not in states(bench())
    assert "alarm" in states(bench(alarm=alarm))
    assert "alarm" not in states(bench(alarm={**alarm, "acknowledged": True}))

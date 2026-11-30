"""Stations: shop-floor devices drawn on the maps, as live entities (ADR-0025).

A widget with a `station` makes each of its fixtures on the published maps an
entity of source `map`, of the station's kind, standing where the fixture is
and turned as it is: a workbench, a time clock, a siren. The fixture names its
devices by role (`sources: "counter:CNT-7, badge:BDG-7"`); the widget says what
each role gives the station (`pieces: attributes.count`, the status). The
station's attributes and status are read again whenever one of its devices
changes. A fixture's `asset_id` is the station's too: its asset, whose
Asset Administration Shell it shows (ADR-0049). Stations gone from the maps
are removed.

Actions of the station's widget work on it as on any entity; their commands
go to one of its devices (`command.role`), through that device's connector.
"""

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import structlog
from pydantic import JsonValue

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity, EntityPatch, Position
from floormesh.core.events import EntityRemoved, EntityUpdated
from floormesh.core.expressions import entity_context
from floormesh.core.ingest import Ingestor
from floormesh.core.types import utc_now
from floormesh.mapping.primitives import ModelPrimitive
from floormesh.widgets.models import StationSpec
from floormesh.widgets.registry import WidgetRegistry

log = structlog.get_logger(__name__)

SOURCE: Final = "map"
"""Stations belong to the maps, as openings do."""


def parse_sources(value: object) -> dict[str, str]:
    """`"counter:CNT-7, badge:BDG-7"` → `{"counter": "CNT-7", "badge": "BDG-7"}`."""
    if not isinstance(value, str):
        return {}
    found: dict[str, str] = {}
    for part in value.split(","):
        role, _, entity = part.strip().partition(":")
        if role.strip() and entity.strip():
            found[role.strip()] = entity.strip()
    return found


@dataclass(frozen=True, slots=True)
class Station:
    id: str
    widget: str
    spec: StationSpec
    position: Position
    devices: dict[str, str]
    """Device id by role."""

    asset_id: str | None = None


class StationService:
    def __init__(
        self,
        ingestor: Ingestor,
        bus: EventBus,
        registry: WidgetRegistry,
        *,
        clock: Callable[[], datetime] = utc_now,
        every: float = 0.5,
    ) -> None:
        self._ingestor = ingestor
        self._store = ingestor.store
        self._bus = bus
        self.registry = registry
        self._clock = clock
        self._every = every
        self._fixtures: list[ModelPrimitive] = []
        self._stations: dict[str, Station] = {}
        self._by_device: dict[str, set[str]] = {}
        self._events: Subscription | None = None

    @property
    def stations(self) -> dict[str, Station]:
        return self._stations

    def set_registry(self, registry: WidgetRegistry) -> list[str]:
        """Widgets changed: a fixture may have become a station, or stopped being one."""
        self.registry = registry
        return self.set_fixtures(self._fixtures)

    def set_fixtures(self, fixtures: Iterable[ModelPrimitive]) -> list[str]:
        """The fixtures of the published maps now: stations made, changed or removed.
        Returns the ids of the entities removed."""
        if self._events is None:
            self._events = self._bus.subscribe(EntityUpdated, EntityRemoved, name="stations")
        self._fixtures = list(fixtures)
        now = self._clock()
        fresh: dict[str, Station] = {}
        for fixture in self._fixtures:
            widget = str(fixture.properties.get("widget", ""))
            package = self.registry.get(widget)
            if package is None or package.spec.station is None:
                continue
            x, y, z = fixture.transform.translation
            position = Position(
                x=x,
                y=y,
                z=z,
                floor=fixture.floor,
                theta=fixture.transform.theta,
                ts_source=now,
                ts_received=now,
            )
            before = self._stations.get(fixture.id)
            if before is not None and _place_of(before.position) == _place_of(position):
                position = before.position  # unmoved: no new position to send
            fresh[fixture.id] = Station(
                id=fixture.id,
                widget=widget,
                spec=package.spec.station,
                position=position,
                devices=parse_sources(fixture.properties.get("sources")),
                asset_id=_asset_of(fixture.properties.get("asset_id")),
            )
        removed = []
        for station_id in sorted(set(self._stations) - set(fresh)):
            result = self._ingestor.remove(station_id, source=SOURCE)
            if result.outcome != "rejected":
                removed.append(station_id)
        self._stations = fresh
        self._by_device = {}
        for station in fresh.values():
            for device in station.devices.values():
                self._by_device.setdefault(device, set()).add(station.id)
        self.evaluate(fresh)
        return removed

    def device(self, station_id: str, role: str | None) -> Entity | None:
        """The station's device of that role (its first by default), if it reports."""
        station = self._stations.get(station_id)
        if station is None:
            return None
        roles = [d.role for d in station.spec.devices if d.role in station.devices]
        wanted = role or (roles[0] if roles else None)
        device_id = station.devices.get(wanted) if wanted else None
        return self._store.get(device_id) if device_id else None

    def evaluate(self, ids: Iterable[str], seen: dict[str, Entity] | None = None) -> None:
        """Read these stations' devices again, and ingest what changed; `seen`: devices as
        an event had them (each reading counts, even when the next follows at once)."""
        for station_id in sorted(set(ids)):
            station = self._stations.get(station_id)
            if station is None:
                continue
            attributes: dict[str, JsonValue] = {}
            status: str | None = None
            for role in station.spec.devices:
                device_id = station.devices.get(role.role)
                device = None
                if device_id:
                    device = (seen or {}).get(device_id) or self._store.get(device_id)
                if device is None:
                    continue
                context = entity_context(device)
                for name, expression in role.attributes.items():
                    attributes[name] = _json(expression.evaluate(context))
                if status is None and role.status is not None:
                    value = role.status.evaluate(context)
                    status = str(value) if value not in (None, "") else None
            has_status = any(
                role.status is not None and role.role in station.devices
                for role in station.spec.devices
            )
            if status is None and has_status:
                status = station.spec.offline
            if station.asset_id is not None:
                attributes["asset_id"] = station.asset_id
            patch: dict[str, Any] = {
                "id": station_id,
                "source": SOURCE,
                "kind": station.spec.kind,
                "position": station.position,
                "attributes": attributes,
            }
            if has_status:
                patch["status"] = status
            result = self._ingestor.ingest(EntityPatch.model_validate(patch))
            if result.outcome == "rejected":
                log.warning("station not ingested", station=station_id, reason=result.reason)

    def step(self) -> None:
        """Read again the stations whose devices changed, one reading after the other."""
        events = self._events.drain() if self._events is not None else []
        for event in events:
            if isinstance(event, EntityUpdated) and event.entity.id in self._by_device:
                self.evaluate(self._by_device[event.entity.id], {event.entity.id: event.entity})
            elif isinstance(event, EntityRemoved) and event.entity.id in self._by_device:
                self.evaluate(self._by_device[event.entity.id])

    async def follow(self) -> None:
        """Keep the stations current until cancelled."""
        while True:
            await asyncio.sleep(self._every)
            try:
                self.step()
            except Exception:
                log.exception("stations not evaluated")


def _asset_of(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _place_of(position: Position) -> tuple[float, float, float, str, float | None]:
    return (position.x, position.y, position.z, position.floor, position.theta)


def _json(value: object) -> JsonValue:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, list):
        return [_json(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    return str(value)

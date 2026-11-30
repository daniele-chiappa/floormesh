"""A view's entities as Asset Administration Shells (ADR-0049): FloorMesh as an AAS server.

Each entity the view shows whose widget exports it (`aas: {export: true}`) is a shell,
`urn:floormesh:aas:<view>:<entity>`, for its asset (the entity's `asset_id`, or
`urn:floormesh:asset:<entity>`), with these submodels:

- the submodels of the entity's own shell, when it has one (imported, or read by a
  connector): its nameplate as its maker wrote it;
- **Operational data** (`urn:floormesh:submodel:operational-data:1`): its status, kind
  and place, the attributes its widget declares, its metrics, as of now;
- **Hourly totals** (`urn:floormesh:submodel:hourly-totals:1`), when its widget keeps
  totals (ADR-0048): each total's last 24 hours and last 31 days (in the site's time
  zone), with how much of each was measured. FloorMesh's own, not IDTA's time series
  template (02008);
- **OEE** (`urn:floormesh:submodel:oee:1`), when its widget has `oee` (ADR-0055): its
  time in each state, in seconds, and its availability, performance, quality and OEE,
  for each of the last 24 hours and 31 days; its stops' time by reason over those days.

What the view shows is what is exported: its filters, its attributes, never people.
Totals are read when a submodel holding them is asked for.
"""

import json
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from floormesh.aas.repository import Json, without_empty
from floormesh.aas.store import StoredShell
from floormesh.live.protocol import LiveEntity
from floormesh.oee.figures import Figures, live
from floormesh.widgets.totals import TotalRow

OPERATIONAL_DATA: Final = "urn:floormesh:submodel:operational-data:1"
HOURLY_TOTALS: Final = "urn:floormesh:submodel:hourly-totals:1"
OEE: Final = "urn:floormesh:submodel:oee:1"
RATIOS: Final = {
    "availability": "Availability",
    "performance": "Performance",
    "quality": "Quality",
    "oee": "OEE",
}
HOURS: Final = 24
DAYS: Final = 31

type Rows = Callable[[datetime, datetime, Collection[str]], Awaitable[list[TotalRow]]]
type DailyRows = Callable[[datetime, datetime, Collection[str], str], Awaitable[list[TotalRow]]]
type Files = Callable[[StoredShell, str], Awaitable[tuple[bytes, str] | None]]


@dataclass(frozen=True, slots=True)
class Exported:
    """An entity the view shows and exports, with what its widget declares."""

    entity: LiveEntity
    declared: tuple[str, ...]
    """The attributes its widget declares (`attributes_schema`), in order, but those of
    type `person`: people are never exported."""

    totals: tuple[tuple[str, str | None], ...]
    """Its widget's totals: id and unit."""

    own: StoredShell | None = None
    """Its own shell, by its `asset_id`."""

    oee: tuple[str, str | None] | None = None
    """When its widget has `oee`: the totals of its pieces and of its scrap."""


_NOT_ID: Final = re.compile(r"[^A-Za-z0-9_]")


def id_short(name: str) -> str:
    """A name as an idShort: letters, digits and `_`, starting with a letter."""
    cleaned = _NOT_ID.sub("_", name)
    return cleaned if cleaned[:1].isalpha() else f"E_{cleaned}"


def _property(name: str, value: Any) -> Json | None:
    if value is None:
        return None
    if isinstance(value, bool):
        kind, text = "xs:boolean", "true" if value else "false"
    elif isinstance(value, int):
        kind, text = "xs:long", str(value)
    elif isinstance(value, float):
        kind, text = "xs:double", repr(value)
    elif isinstance(value, str):
        kind, text = "xs:string", value
    else:
        kind, text = "xs:string", json.dumps(value, separators=(",", ":"), sort_keys=True)
    return {"modelType": "Property", "idShort": name, "valueType": kind, "value": text}


def _collection(name: str, elements: Iterable[Json | None]) -> Json | None:
    """A collection of the elements given, none without one."""
    value = [e for e in elements if e is not None]
    if not value:
        return None
    return {"modelType": "SubmodelElementCollection", "idShort": name, "value": value}


def _semantic(value: str) -> Json:
    return {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": value}]}


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class ViewShells:
    """The view's exported entities as an `AasSource`."""

    def __init__(
        self,
        view: str,
        exported: Sequence[Exported],
        *,
        now: datetime,
        timezone: str,
        hourly: Rows | None = None,
        daily: DailyRows | None = None,
        files: Files | None = None,
    ) -> None:
        self.view = view
        self._exported = {e.entity.id: e for e in sorted(exported, key=lambda e: e.entity.id)}
        self._now = now
        self._zone = timezone
        self._hourly = hourly
        self._daily = daily
        self._files = files

    def _keeps_totals(self, item: Exported) -> bool:
        return bool(item.totals) and self._hourly is not None and self._daily is not None

    def _keeps_oee(self, item: Exported) -> bool:
        return item.oee is not None and self._hourly is not None and self._daily is not None

    def _base(self, entity_id: str) -> str:
        return f"urn:floormesh:sm:{self.view}:{entity_id}"

    def _ids(self, item: Exported) -> list[str]:
        ids = [s["id"] for s in self._own(item)]
        ids.append(f"{self._base(item.entity.id)}:operational-data")
        if self._keeps_totals(item):
            ids.append(f"{self._base(item.entity.id)}:hourly-totals")
        if self._keeps_oee(item):
            ids.append(f"{self._base(item.entity.id)}:oee")
        return ids

    async def shells(self) -> list[Json]:
        found = []
        for item in self._exported.values():
            entity = item.entity
            asset = entity.attributes.get("asset_id")
            found.append(
                {
                    "modelType": "AssetAdministrationShell",
                    "id": f"urn:floormesh:aas:{self.view}:{entity.id}",
                    "idShort": id_short(entity.id),
                    "displayName": [{"language": "en", "text": entity.id}],
                    "assetInformation": {
                        "assetKind": "Instance",
                        "globalAssetId": asset
                        if isinstance(asset, str) and asset
                        else f"urn:floormesh:asset:{entity.id}",
                        "assetType": entity.kind,
                    },
                    "submodels": [
                        {"type": "ModelReference", "keys": [{"type": "Submodel", "value": i}]}
                        for i in self._ids(item)
                    ],
                }
            )
        return [without_empty(s) for s in found]

    async def submodels(self) -> list[Json]:
        found: list[Json] = []
        seen: set[str] = set()
        for item in self._exported.values():
            for submodel in self._own(item):
                if submodel["id"] not in seen:
                    seen.add(submodel["id"])
                    found.append(submodel)
            found.append(self._operational(item))
        with_totals = [i for i in self._exported.values() if self._keeps_totals(i)]
        with_oee = [i for i in self._exported.values() if self._keeps_oee(i)]
        if with_totals or with_oee:
            window = await self._window([*with_totals, *with_oee])
            found += self._totals(with_totals, window)
            found += self._oee(with_oee, window)
        return [without_empty(s) for s in found]

    async def submodel(self, submodel_id: str) -> Json | None:
        for item in self._exported.values():
            base = self._base(item.entity.id)
            if submodel_id == f"{base}:operational-data":
                return without_empty(self._operational(item))
            if submodel_id == f"{base}:hourly-totals" and self._keeps_totals(item):
                [found] = self._totals([item], await self._window([item]))
                return without_empty(found)
            if submodel_id == f"{base}:oee" and self._keeps_oee(item):
                [found] = self._oee([item], await self._window([item]))
                return without_empty(found)
            for submodel in self._own(item):
                if submodel["id"] == submodel_id:
                    return submodel
        return None

    async def attachment(self, submodel_id: str, path: str) -> tuple[bytes, str] | None:
        """A file of an entity's own shell (the others have none)."""
        for item in self._exported.values():
            if item.own is not None and any(s["id"] == submodel_id for s in self._own(item)):
                return await self._files(item.own, path) if self._files is not None else None
        return None

    @staticmethod
    def _own(item: Exported) -> list[Json]:
        if item.own is None:
            return []
        return [
            s
            for s in item.own.environment.get("submodels") or []
            if isinstance(s, dict) and isinstance(s.get("id"), str)
        ]

    def _operational(self, item: Exported) -> Json:
        entity = item.entity
        position = entity.position
        attributes = [
            _property(id_short(name), entity.attributes.get(name))
            for name in item.declared
            if name in entity.attributes
        ]
        metrics = [_property(id_short(k), v) for k, v in sorted(entity.metrics.items())]
        return {
            "modelType": "Submodel",
            "id": f"{self._base(entity.id)}:operational-data",
            "idShort": "OperationalData",
            "kind": "Instance",
            "semanticId": _semantic(OPERATIONAL_DATA),
            "description": [
                {"language": "en", "text": "FloorMesh: the entity's state as of AsOf."}
            ],
            "submodelElements": [
                e
                for e in (
                    {
                        "modelType": "Property",
                        "idShort": "AsOf",
                        "valueType": "xs:dateTime",
                        "value": _instant(self._now),
                    },
                    _property("Kind", entity.kind),
                    _property("Status", entity.status),
                    _collection(
                        "Position",
                        [
                            _property("Floor", position.floor),
                            _property("X", float(position.x)),
                            _property("Y", float(position.y)),
                        ],
                    ),
                    _collection("Attributes", attributes),
                    _collection("Metrics", metrics),
                )
                if e is not None
            ],
        }

    async def _window(self, items: Sequence[Exported]) -> "_Window":
        """The rows of the last 24 hours and of the last 31 days of these entities."""
        ids = sorted({i.entity.id for i in items})
        hour = self._now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        hours_from = hour - timedelta(hours=HOURS - 1)
        zone = ZoneInfo(self._zone)
        today = self._now.astimezone(zone).date()
        first_day = today - timedelta(days=DAYS - 1)
        days_from = _midnight(first_day, zone)
        window = _Window(hours_from, first_day, zone)
        if self._hourly is None or self._daily is None:
            return window
        hourly = await self._hourly(hours_from, hour + timedelta(hours=1), ids)
        daily = await self._daily(days_from, hour + timedelta(hours=1), ids, self._zone)
        for row in hourly:
            window.by_hour.setdefault((row.entity_id, row.total), {})[row.ts] = row
        for row in daily:
            window.by_day.setdefault((row.entity_id, row.total), {})[row.ts] = row
        return window

    def _totals(self, items: Sequence[Exported], window: "_Window") -> list[Json]:
        hours_from, first_day, zone = window.hours_from, window.first_day, window.zone
        by_hour, by_day = window.by_hour, window.by_day
        found = []
        for item in items:
            totals = []
            for total, unit in item.totals:
                key = (item.entity.id, total)
                hours = []
                for n in range(HOURS):
                    start = hours_from + timedelta(hours=n)
                    in_hour = by_hour.get(key, {}).get(start)
                    hours.append(_record("Start", _instant(start), "xs:dateTime", in_hour, 3600))
                days = []
                for n in range(DAYS):
                    day = first_day + timedelta(days=n)
                    start = _midnight(day, zone)
                    # 23 or 25 hours on the days clocks change (in UTC: the same zone's
                    # datetimes subtract as wall clocks do)
                    length = (_midnight(day + timedelta(days=1), zone) - start).total_seconds()
                    in_day = by_day.get(key, {}).get(start)
                    days.append(_record("Day", day.isoformat(), "xs:date", in_day, length))
                elements = [_property("Unit", unit), _list("LastHours", hours)]
                totals.append(
                    {
                        "modelType": "SubmodelElementCollection",
                        "idShort": id_short(total),
                        "value": [*(e for e in elements if e), _list("LastDays", days)],
                    }
                )
            found.append(
                {
                    "modelType": "Submodel",
                    "id": f"{self._base(item.entity.id)}:hourly-totals",
                    "idShort": "HourlyTotals",
                    "kind": "Instance",
                    "semanticId": _semantic(HOURLY_TOTALS),
                    "description": [
                        {
                            "language": "en",
                            "text": "FloorMesh's hourly totals (not IDTA 02008): each"
                            " total's growth by hour and by day, and the share measured.",
                        }
                    ],
                    "submodelElements": totals,
                }
            )
        return found

    def _oee(self, items: Sequence[Exported], window: "_Window") -> list[Json]:
        found = []
        for item in items:
            if item.oee is None:
                continue
            pieces, scrap = item.oee
            hours = []
            for n in range(HOURS):
                start = window.hours_from + timedelta(hours=n)
                figures = window.figures(item.entity.id, start, pieces, scrap, daily=False)
                hours.append(_period("Start", _instant(start), "xs:dateTime", figures))
            days = []
            stops = Figures()
            for n in range(DAYS):
                day = window.first_day + timedelta(days=n)
                start = _midnight(day, window.zone)
                figures = window.figures(item.entity.id, start, pieces, scrap, daily=True)
                stops.add(figures)
                days.append(_period("Day", day.isoformat(), "xs:date", figures))
            reasons = [
                _property(id_short(reason or "unspecified"), round(seconds, 1))
                for reason, seconds in sorted(stops.stops.items(), key=lambda r: r[0] or "")
            ]
            found.append(
                {
                    "modelType": "Submodel",
                    "id": f"{self._base(item.entity.id)}:oee",
                    "idShort": "OEE",
                    "kind": "Instance",
                    "semanticId": _semantic(OEE),
                    "description": [
                        {
                            "language": "en",
                            "text": "FloorMesh's OEE (ISO 22400-2): the time in each state in"
                            " seconds, and the ratios, by hour and by day; the stops' time by"
                            " reason over the days.",
                        }
                    ],
                    "submodelElements": [
                        e
                        for e in (
                            _list("LastHours", hours),
                            _list("LastDays", days),
                            _collection("StoppedByReason", reasons),
                        )
                        if e
                    ],
                }
            )
        return found


@dataclass(slots=True)
class _Window:
    """The rows of the last hours and days, by entity and total, by start."""

    hours_from: datetime
    first_day: date
    zone: ZoneInfo
    by_hour: dict[tuple[str, str], dict[datetime, TotalRow]] = field(default_factory=dict)
    by_day: dict[tuple[str, str], dict[datetime, TotalRow]] = field(default_factory=dict)

    def figures(
        self, entity_id: str, start: datetime, pieces: str, scrap: str | None, *, daily: bool
    ) -> Figures:
        """An entity's OEE sums of the hour, or of the day, starting at `start`."""
        found = Figures()
        for (entity, total), rows in (self.by_day if daily else self.by_hour).items():
            if entity == entity_id and (row := rows.get(start)) is not None:
                found.take(total, row.growth, pieces, scrap)
        return found


def _period(name: str, when: str, kind: str, figures: Figures) -> Json:
    """A period of an OEE: when, the seconds in each state, the ratios."""
    elements: list[Json | None] = [
        {"modelType": "Property", "idShort": name, "valueType": kind, "value": when}
    ]
    if figures.planned or figures.run:
        elements += [
            _property("Planned", round(figures.planned, 1)),
            _property("Run", round(figures.run, 1)),
            _property("Setup", round(figures.setup, 1)),
            _property("Stopped", round(figures.stopped, 1)),
            _property("ShortStops", round(figures.micro, 1)),
            _property("Unaccounted", round(figures.unaccounted, 1)),
            _property("Pieces", figures.pieces),
            _property("Scrap", figures.scrap),
            *(_property(RATIOS[n], v) for n, v in live(figures).items()),
        ]
    return {"modelType": "SubmodelElementCollection", "value": [e for e in elements if e]}


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    """A day's start in a time zone, in UTC."""
    return datetime.combine(day, time(), zone).astimezone(UTC)


def _record(name: str, when: str, kind: str, row: TotalRow | None, length: float) -> Json:
    """A period: when, and when it was measured, how much and how much of it was."""
    elements: list[Json | None] = [
        {"modelType": "Property", "idShort": name, "valueType": kind, "value": when}
    ]
    if row is not None:
        elements += [
            _property("Value", round(row.growth, 6)),
            _property("Coverage", round(min(1.0, row.covered / length), 4)),
        ]
    return {"modelType": "SubmodelElementCollection", "value": [e for e in elements if e]}


def _list(name: str, items: list[Json]) -> Json:
    return {
        "modelType": "SubmodelElementList",
        "idShort": name,
        "orderRelevant": True,
        "typeValueListElement": "SubmodelElementCollection",
        "value": items,
    }


def owner_index(shells: Iterable[StoredShell]) -> Mapping[str, StoredShell]:
    """Shells by their asset's id, the latest when two say the same."""
    found: dict[str, StoredShell] = {}
    for shell in sorted(shells, key=lambda s: s.updated_at):
        if shell.global_asset_id:
            found[shell.global_asset_id] = shell
    return found

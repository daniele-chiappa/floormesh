"""Analyses of a view's past (ADR-0023): stays in zones, roaming between access points,
doors and gates.

Over a range of at most a day, and through the view as a replay: its events
of the entities it showed then (people under today's privacy), and their
states for the access points they were on.

- **Stays** come from `zone.exited`, which says since when the entity was
  inside (`since`), and from `zone.entered` not left yet at the end of the
  range. A stay counts whole, even when it began before the range. Entering
  again without leaving (the server restarted meanwhile) continues the stay.
- **Roaming**: each change of access point (`ap`), by pair of access points;
  a *ping-pong* is going back to the one just left within 30 s.
- **Openings**: how many times each door or gate opened (`door.opened`, and
  `door.forced` for those opened without a command), how long it stayed open
  (until `door.closed`, or the end of the range), and its faults.
- **Alarms** (ADR-0027), by rule, of those raised in the range about what the
  view showed: how many, how many were taken in charge and how long that took,
  how long they were active (until they returned, or the end of the range),
  escalated and shelved; and how many times sirens did not answer.
"""

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from floormesh.core.model import ContractModel
from floormesh.core.timeline import HistoryReader
from floormesh.core.types import UtcDatetime
from floormesh.live.heatmap import timelines_of
from floormesh.live.replay import Replayer, ReplayEvent
from floormesh.live.view import LiveView

LONGEST_RANGE: Final = timedelta(hours=24)
PING_PONG: Final = timedelta(seconds=30)
MAX_EVENTS: Final = 100_000
ZONE_EVENTS: Final = ("zone.entered", "zone.exited")
DOOR_EVENTS: Final = ("door.opened", "door.closed", "door.forced", "door.fault")
ALARM_EVENTS: Final = (
    "alarm.raised",
    "alarm.acknowledged",
    "alarm.returned",
    "alarm.reactivated",
    "alarm.escalated",
    "alarm.shelved",
    "siren.fault",
)


class AnalysisError(ValueError):
    pass


class Stay(ContractModel):
    """An entity's stay in a zone."""

    zone: str
    entity_id: str
    """As the view showed it (people: their pseudonym)."""

    entered: UtcDatetime | None
    """`null`: unknown (the server restarted meanwhile)."""

    left: UtcDatetime | None
    """`null`: still inside at the end of the range."""

    seconds: float | None


class ZoneStays(ContractModel):
    zone: str
    name: str | None
    type: str | None
    stays: int
    entities: int
    total: float
    """Seconds, all stays of known length together."""

    mean: float | None
    median: float | None
    longest: float | None


class RoamingPair(ContractModel):
    """Two access points an entity went between, in either direction."""

    a: str
    b: str
    roams: int
    ping_pongs: int
    """Back to the one just left within `ping_pong` seconds."""

    entities: int


class OpeningStats(ContractModel):
    opening: str
    kind: str | None
    opened: int
    """Every opening, forced ones included."""

    forced: int
    faults: int
    open_seconds: float
    longest_open: float | None
    mean_open: float | None


class AlarmStats(ContractModel):
    rule: str
    title: str | None
    priority: str
    raised: int
    """Raised in the range."""

    acknowledged: int
    """Of those, taken in charge in the range."""

    mean_to_acknowledge: float | None
    """Seconds from raised to taken in charge."""

    longest_to_acknowledge: float | None
    active: float
    """Seconds they were active, in all (until they returned, or the end of the range)."""

    escalated: int
    shelved: int
    subjects: int
    """How many entities or places they were about."""


class Analysis(ContractModel):
    since: UtcDatetime
    until: UtcDatetime
    zones: tuple[ZoneStays, ...]
    """Busiest first."""

    stays: tuple[Stay, ...]
    """By the time they ended (those still going last)."""

    roaming: tuple[RoamingPair, ...]
    """Most ping-pongs first."""

    ping_pong: float
    """The window of a ping-pong, in seconds."""

    openings: tuple[OpeningStats, ...]
    alarms: tuple[AlarmStats, ...] = ()
    """By rule, most raised first."""

    siren_faults: int = 0
    """Times a siren did not do what it was told."""

    truncated: bool
    """More events than one answer takes: the numbers are partial, ask for a shorter range."""


@dataclass(slots=True)
class _Zone:
    name: str | None = None
    type: str | None = None
    lengths: list[float] = field(default_factory=list)
    stays: int = 0
    entities: set[str] = field(default_factory=set)


@dataclass(slots=True)
class _Opening:
    kind: str | None = None
    opened: int = 0
    forced: int = 0
    faults: int = 0
    since: datetime | None = None
    lengths: list[float] = field(default_factory=list)


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _round(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


class Analyses:
    def __init__(self, history: HistoryReader, *, ping_pong: timedelta = PING_PONG) -> None:
        self._history = history
        self.ping_pong = ping_pong

    async def compute(
        self, view: LiveView, replayer: Replayer, since: datetime, until: datetime
    ) -> Analysis:
        if until < since:
            raise AnalysisError("the range ends before it starts")
        if until - since > LONGEST_RANGE:
            raise AnalysisError(f"at most {LONGEST_RANGE.total_seconds() / 3600:g} hours at a time")
        found = await replayer.events(
            since,
            until,
            [*ZONE_EVENTS, *DOOR_EVENTS, *ALARM_EVENTS],
            limit=MAX_EVENTS,
            positions=False,
        )
        zones, stays = self._stays(found.events, until)
        return Analysis(
            since=since,
            until=until,
            zones=zones,
            stays=stays,
            roaming=await self._roaming(view, since, until),
            ping_pong=self.ping_pong.total_seconds(),
            openings=self._openings(found.events, until),
            alarms=self._alarms(found.events, until),
            siren_faults=sum(1 for e in found.events if e.type == "siren.fault"),
            truncated=found.truncated,
        )

    @staticmethod
    def _alarms(events: tuple[ReplayEvent, ...], until: datetime) -> tuple[AlarmStats, ...]:
        raised: dict[str, tuple[str, datetime]] = {}  # occurrence → (rule, when)
        about: dict[str, dict[str, Any]] = {}
        active_since: dict[str, datetime] = {}
        waits: dict[str, list[float]] = defaultdict(list)
        active: dict[str, float] = defaultdict(float)
        counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        subjects: dict[str, set[str]] = defaultdict(set)
        for event in events:
            occurrence = str(event.data.get("occurrence"))
            if not event.type.startswith("alarm."):
                continue
            if event.type == "alarm.raised":
                rule = str(event.data.get("rule"))
                raised[occurrence] = (rule, event.ts)
                about[rule] = event.data
                active_since[occurrence] = event.ts
                counts[rule]["raised"] += 1
                subjects[rule].add(str(event.entity_id or event.data.get("subject")))
                continue
            if occurrence not in raised:
                continue  # raised before the range
            rule, at = raised[occurrence]
            if event.type == "alarm.acknowledged" and event.data.get("acknowledged"):
                counts[rule]["acknowledged"] += 1
                waits[rule].append((event.ts - at).total_seconds())
            elif event.type == "alarm.returned" and occurrence in active_since:
                active[rule] += (event.ts - active_since.pop(occurrence)).total_seconds()
            elif event.type == "alarm.reactivated":
                active_since.setdefault(occurrence, event.ts)
            elif event.type in ("alarm.escalated", "alarm.shelved"):
                counts[rule][event.type.removeprefix("alarm.")] += 1
        for occurrence, started in active_since.items():
            active[raised[occurrence][0]] += (until - started).total_seconds()
        stats = [
            AlarmStats(
                rule=rule,
                title=about[rule].get("title"),
                priority=str(about[rule].get("priority")),
                raised=counts[rule]["raised"],
                acknowledged=counts[rule]["acknowledged"],
                mean_to_acknowledge=_round(statistics.fmean(waits[rule])) if waits[rule] else None,
                longest_to_acknowledge=_round(max(waits[rule])) if waits[rule] else None,
                active=round(active[rule], 1),
                escalated=counts[rule]["escalated"],
                shelved=counts[rule]["shelved"],
                subjects=len(subjects[rule]),
            )
            for rule in about
        ]
        stats.sort(key=lambda s: (-s.raised, s.rule))
        return tuple(stats)

    @staticmethod
    def _stays(
        events: tuple[ReplayEvent, ...], until: datetime
    ) -> tuple[tuple[ZoneStays, ...], tuple[Stay, ...]]:
        zones: dict[str, _Zone] = defaultdict(_Zone)
        inside: dict[tuple[str, str], datetime] = {}
        stays: list[Stay] = []
        for event in events:
            if event.type not in ZONE_EVENTS or event.entity_id is None or event.subject is None:
                continue
            key = (event.subject, event.entity_id)
            about = event.data.get("zone") or {}
            zone = zones[event.subject]
            zone.name = about.get("name", zone.name)
            zone.type = about.get("type", zone.type)
            if event.type == "zone.entered":
                # Entering again without leaving: the server restarted, the stay goes on.
                inside.setdefault(key, event.ts)
                continue
            # The stay began at the first entering seen, if before what the server says.
            known = [t for t in (inside.pop(key, None), _time(event.data.get("since"))) if t]
            entered = min(known) if known else None
            seconds = (event.ts - entered).total_seconds() if entered else None
            stays.append(
                Stay(
                    zone=key[0],
                    entity_id=key[1],
                    entered=entered,
                    left=event.ts,
                    seconds=_round(seconds),
                )
            )
        for (zone_id, entity_id), entered in inside.items():
            seconds = (until - entered).total_seconds()
            stays.append(
                Stay(
                    zone=zone_id,
                    entity_id=entity_id,
                    entered=entered,
                    left=None,
                    seconds=_round(seconds),
                )
            )
        for stay in stays:
            zone = zones[stay.zone]
            zone.stays += 1
            zone.entities.add(stay.entity_id)
            if stay.seconds is not None:
                zone.lengths.append(stay.seconds)
        summary = [
            ZoneStays(
                zone=zone_id,
                name=zone.name,
                type=zone.type,
                stays=zone.stays,
                entities=len(zone.entities),
                total=round(sum(zone.lengths), 1),
                mean=_round(statistics.fmean(zone.lengths)) if zone.lengths else None,
                median=_round(statistics.median(zone.lengths)) if zone.lengths else None,
                longest=max(zone.lengths) if zone.lengths else None,
            )
            for zone_id, zone in zones.items()
            if zone.stays
        ]
        summary.sort(key=lambda z: (-z.stays, z.zone))
        stays.sort(key=lambda s: (s.left is None, s.left or until, s.zone, s.entity_id))
        return tuple(summary), tuple(stays)

    async def _roaming(
        self, view: LiveView, since: datetime, until: datetime
    ) -> tuple[RoamingPair, ...]:
        window = self.ping_pong.total_seconds()
        roams: dict[tuple[str, str], int] = defaultdict(int)
        ping_pongs: dict[tuple[str, str], int] = defaultdict(int)
        entities: dict[tuple[str, str], set[str]] = defaultdict(set)
        for entity_id, timeline in (await timelines_of(self._history, view, since, until)).items():
            if timeline.person:
                continue  # which access point a person's phone was on is not analysed
            previous = None
            for roam in timeline.roams:
                pair = tuple(sorted((str(roam.source), str(roam.target))))
                key = (pair[0], pair[1])
                roams[key] += 1
                entities[key].add(entity_id)
                if (
                    previous is not None
                    and previous.source == roam.target
                    and previous.target == roam.source
                    and roam.t - previous.t <= window
                ):
                    ping_pongs[key] += 1
                previous = roam
        pairs = [
            RoamingPair(
                a=a, b=b, roams=count, ping_pongs=ping_pongs[(a, b)], entities=len(entities[(a, b)])
            )
            for (a, b), count in roams.items()
        ]
        pairs.sort(key=lambda p: (-p.ping_pongs, -p.roams, p.a, p.b))
        return tuple(pairs)

    @staticmethod
    def _openings(events: tuple[ReplayEvent, ...], until: datetime) -> tuple[OpeningStats, ...]:
        openings: dict[str, _Opening] = defaultdict(_Opening)
        for event in events:
            if event.type not in DOOR_EVENTS or event.entity_id is None:
                continue
            opening = openings[event.entity_id]
            opening.kind = event.data.get("kind", opening.kind)
            if event.type in ("door.opened", "door.forced"):
                opening.forced += event.type == "door.forced"
                if opening.since is None:
                    opening.opened += 1
                    opening.since = event.ts
            elif event.type == "door.closed":
                if opening.since is not None:
                    opening.lengths.append((event.ts - opening.since).total_seconds())
                opening.since = None
            else:
                opening.faults += 1
        stats = []
        for opening_id, opening in openings.items():
            lengths = list(opening.lengths)
            if opening.since is not None:  # still open at the end
                lengths.append((until - opening.since).total_seconds())
            stats.append(
                OpeningStats(
                    opening=opening_id,
                    kind=opening.kind,
                    opened=opening.opened,
                    forced=opening.forced,
                    faults=opening.faults,
                    open_seconds=round(sum(lengths), 1),
                    longest_open=_round(max(lengths)) if lengths else None,
                    mean_open=_round(statistics.fmean(lengths)) if lengths else None,
                )
            )
        stats.sort(key=lambda o: (-o.opened, o.opening))
        return tuple(stats)

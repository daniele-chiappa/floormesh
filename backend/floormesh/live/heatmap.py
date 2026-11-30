"""Heatmaps of a view's past (ADR-0023): where things were, how the WiFi was, where it roamed.

A heatmap is a grid of square cells over a floor (1 m by default) and one
value a cell, over a range of the past (at most a day):

- `occupancy`: seconds spent in the cell (each position counts until the
  next one of its entity, at most 5 minutes);
- `rssi`: the mean signal of the access point the entities were associated
  with (their `ap_rssi`), in dBm, over the time they spent there;
- `dead_zones`: the share of that time with a signal below a threshold
  (-75 dBm), or with none: an entity that was on an access point and hears
  none has lost the WiFi;
- `roaming`: how many times an entity changed access point there.

It counts what the view showed then, as a replay does: its filters on the
data of then (a zone filter keeps the cells in its zones), its floors, and
today's privacy. People count only where at least the view's `min_count` of
them were (3 by default): a cell with fewer shows nothing of them.

At most 720 positions of an entity go in (the first of each stretch: every
5 s over an hour), picked by the database; the sums are done with numpy.
Heatmaps of ranges that are over are kept (the past does not change).
"""

import asyncio
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import ceil, inf, isnan, nan
from typing import Any, Final, Literal, NamedTuple

import numpy as np
import shapely
from pydantic import PositiveFloat

from floormesh.core.entity import Position
from floormesh.core.model import ContractModel
from floormesh.core.places import PlaceTree
from floormesh.core.timeline import FloorSample, HistoryReader, past_entity, rebuild
from floormesh.core.types import FloorId, UtcDatetime
from floormesh.live.privacy import is_person
from floormesh.live.view import LiveView
from floormesh.mapping.scene import Bounds

type HeatmapMetric = Literal["occupancy", "rssi", "dead_zones", "roaming", "energy", "power", "oee"]
"""`energy` and `power` colour places by their electricity (`floormesh.energy.heatmap`),
`oee` places and the entities that produce by their OEE (`floormesh.oee.heatmap`)."""

METRICS: Final[tuple[HeatmapMetric, ...]] = ("occupancy", "rssi", "dead_zones", "roaming")
DEAD_BELOW: Final = -75.0
LONGEST_STAY: Final = timedelta(minutes=5)
"""A position counts until the next one of its entity, at most this long."""

LONGEST_RANGE: Final = timedelta(hours=24)
SAMPLES_EACH: Final = 720
"""At most this many positions of an entity go in (the first of each stretch of the range)."""

MIN_EVERY: Final = timedelta(seconds=1)
MAX_CELLS: Final = 250_000
RSSI_ATTRIBUTE: Final = "ap_rssi"
AP_ATTRIBUTE: Final = "ap"
UNITS: Final[dict[HeatmapMetric, str]] = {
    "occupancy": "s",
    "rssi": "dBm",
    "dead_zones": "share",
    "roaming": "count",
}


class HeatmapError(ValueError):
    pass


class Heatmap(ContractModel):
    floor: FloorId
    metric: HeatmapMetric
    since: UtcDatetime
    until: UtcDatetime
    origin: tuple[float, float]
    """The corner of the first cell: the lowest x and y, in metres."""

    cell: PositiveFloat
    columns: int
    rows: int
    values: tuple[float | None, ...]
    """Row by row from the origin (x first, then y up); `null`: nothing there."""

    low: float | None
    high: float | None
    unit: str
    threshold: float | None = None
    """`dead_zones`: the signal below which a place is dead, in dBm."""

    positions: int
    """How many positions went in."""


class Roam(NamedTuple):
    t: float
    """Epoch seconds."""

    source: Any
    target: Any


@dataclass(slots=True)
class Timeline:
    """One entity over a range: from each of its rows on, whether the view showed it and
    the signal it had; when it roamed, from which access point to which."""

    person: bool = False
    times: Any = field(default_factory=list)
    shown: Any = field(default_factory=list)
    rssi: Any = field(default_factory=list)
    lost: Any = field(default_factory=list)
    """On no access point, having been on one: out of reach."""

    roams: list[Roam] = field(default_factory=list)
    ap: Any = None
    wifi: bool = False

    def seal(self) -> None:
        # Its first row holds from the start: a keyframe is written just after the position
        # that came with it (source time), not before.
        self.times = np.asarray([-inf, *self.times[1:]], dtype=np.float64)
        self.shown = np.asarray(self.shown, dtype=bool)
        self.rssi = np.asarray(self.rssi, dtype=np.float64)
        self.lost = np.asarray(self.lost, dtype=bool)

    def rows_at(self, ts: Any) -> Any:
        """For each instant, the row it falls in (-1: before the first)."""
        return np.searchsorted(self.times, ts, side="right") - 1


def _signal(attributes: dict[str, Any]) -> float:
    rssi = attributes.get(RSSI_ATTRIBUTE)
    if isinstance(rssi, int | float) and not isinstance(rssi, bool):
        return float(rssi)
    return nan


async def timelines_of(
    history: HistoryReader,
    view: LiveView,
    since: datetime,
    until: datetime,
    floor_id: str | None = None,
) -> dict[str, Timeline]:
    """Every entity the view may have shown on the range, when it did. On `floor_id`
    when given (a heatmap's floor), else where its keyframes put it."""
    rows = [*(await history.states_at(since)), *(await history.states_between(since, until))]
    rows.sort(key=lambda r: (r.entity_id, r.ts))
    somewhere = (
        Position(x=0.0, y=0.0, floor=floor_id, ts_source=since) if floor_id is not None else None
    )
    zones = frozenset(view.spec.filters.zones)  # where it was: checked cell by cell
    by_attributes = view.spec.filters.where is not None
    timelines: dict[str, Timeline] = {}
    states: dict[str, dict[str, Any] | None] = {}
    for count, row in enumerate(rows):
        if count % 500 == 499:
            await asyncio.sleep(0)
        timeline = timelines.setdefault(row.entity_id, Timeline())
        state = states.get(row.entity_id)
        attributes: dict[str, Any]
        if (
            state is not None
            and timeline.shown
            and row.op == "change"
            and not by_attributes
            and row.data.keys() <= {"attributes"}
        ):
            # Only attributes changed: the same answer. The state is a copy of ours
            # (`rebuild` copies), updated in place.
            attributes = state.setdefault("attributes", {})
            for name, value in row.data.get("attributes", {}).items():
                if value is None:
                    attributes.pop(name, None)
                else:
                    attributes[name] = value
            shown = timeline.shown[-1]
        else:
            state = rebuild(state, row)
            states[row.entity_id] = state
            attributes, shown = {}, False
            if state is not None:
                attributes = state.get("attributes") or {}
                entity = past_entity(row.entity_id, row.kind, state, somewhere)
                subject = view.subject(entity)
                timeline.person = is_person(entity)
                shown = subject is not None and view.admits(subject, zones)
        ap = attributes.get(AP_ATTRIBUTE)
        if shown and row.ts >= since and None not in (ap, timeline.ap) and ap != timeline.ap:
            timeline.roams.append(Roam(row.ts.timestamp(), timeline.ap, ap))
        timeline.ap = ap
        timeline.wifi = timeline.wifi or ap is not None
        timeline.times.append(max(row.ts, since).timestamp())
        timeline.shown.append(shown)
        timeline.rssi.append(_signal(attributes))
        timeline.lost.append(timeline.wifi and ap is None and state is not None)
    kept = {i: t for i, t in timelines.items() if any(t.shown)}
    for timeline in kept.values():
        timeline.seal()
    return kept


class Grid:
    def __init__(self, bounds: Bounds, cell: float) -> None:
        self.cell = cell
        self.x0, self.y0 = bounds.min
        self.columns = max(1, ceil((bounds.max[0] - self.x0) / cell))
        self.rows = max(1, ceil((bounds.max[1] - self.y0) / cell))
        if self.columns * self.rows > MAX_CELLS:
            raise HeatmapError(f"too many cells: make them larger than {cell:g} m")

    @property
    def size(self) -> int:
        return self.columns * self.rows

    def indexes(self, x: Any, y: Any) -> Any:
        """The cell of each point (-1: off the grid)."""
        column = np.floor((x - self.x0) / self.cell).astype(np.int64)
        row = np.floor((y - self.y0) / self.cell).astype(np.int64)
        inside = (column >= 0) & (column < self.columns) & (row >= 0) & (row < self.rows)
        return np.where(inside, row * self.columns + column, -1)

    def centre(self, index: int) -> tuple[float, float]:
        row, column = divmod(index, self.columns)
        return self.x0 + (column + 0.5) * self.cell, self.y0 + (row + 0.5) * self.cell


class _Parts:
    """Columns gathered entity by entity, joined at the end."""

    INTEGERS: Final = frozenset({"cell", "who", "roam", "roamer"})

    def __init__(self) -> None:
        self._parts: dict[str, list[Any]] = defaultdict(list)

    def add(self, **columns: Any) -> None:
        for name, column in columns.items():
            self._parts[name].append(column)

    def __getitem__(self, name: str) -> Any:
        parts = self._parts.get(name)
        if not parts:
            return np.zeros(0, dtype=np.int64 if name in self.INTEGERS else np.float64)
        return np.concatenate(parts)


class Heatmaps:
    """Computes heatmaps from the history, and keeps those of ranges that are over."""

    def __init__(
        self,
        history: HistoryReader,
        *,
        now: Callable[[], datetime],
        cache_size: int = 64,
    ) -> None:
        self._history = history
        self._now = now
        self._cache: OrderedDict[tuple[Any, ...], Heatmap] = OrderedDict()
        self._cache_size = cache_size

    async def compute(
        self,
        view: LiveView,
        floor_id: str,
        bounds: Bounds,
        metric: HeatmapMetric,
        since: datetime,
        until: datetime,
        *,
        cell: float = 1.0,
        locate: Callable[[Position], frozenset[str]],
        threshold: float = DEAD_BELOW,
    ) -> Heatmap:
        if metric not in METRICS:
            raise HeatmapError(f"unknown metric {metric!r}; available: {', '.join(METRICS)}")
        if floor_id not in view.floors:
            raise HeatmapError(f"floor {floor_id!r} is not part of this view")
        if until < since:
            raise HeatmapError("the range ends before it starts")
        if until - since > LONGEST_RANGE:
            raise HeatmapError(f"at most {LONGEST_RANGE.total_seconds() / 3600:g} hours at a time")
        key = (
            view.view_id,
            view.persons,
            view.spec.model_dump_json(),
            floor_id,
            metric,
            since,
            until,
            cell,
            threshold,
        )
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        grid = Grid(bounds, cell)
        timelines = await timelines_of(self._history, view, since, until, floor_id)
        every = (until - since) / SAMPLES_EACH
        samples = await self._history.floor_samples(
            floor_id, since, until, list(timelines), every if every > MIN_EVERY else timedelta(0)
        )
        allowed = self._cells(view, grid, floor_id, locate, since)
        sums = await self._sums(grid, timelines, samples, allowed, until, threshold, view.min_count)
        heatmap = _heatmap(metric, grid, sums, since, until, floor_id, threshold)
        if until < self._now() - timedelta(minutes=1):  # over: it will not change
            self._cache[key] = heatmap
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return heatmap

    @staticmethod
    def _cells(
        view: LiveView,
        grid: Grid,
        floor_id: str,
        locate: Callable[[Position], frozenset[str]],
        since: datetime,
    ) -> Any:
        """Whether each cell is kept by the zone filter (`None`: every one is)."""
        zones = frozenset(view.spec.filters.zones)
        if not zones:
            return None
        kept = np.zeros(grid.size, dtype=bool)
        for index in range(grid.size):
            x, y = grid.centre(index)
            kept[index] = bool(zones & locate(Position(x=x, y=y, floor=floor_id, ts_source=since)))
        return kept

    async def _sums(
        self,
        grid: Grid,
        timelines: dict[str, Timeline],
        samples: Sequence[FloorSample],
        allowed: Any,
        until: datetime,
        threshold: float,
        min_count: int,
    ) -> dict[str, Any]:
        """Per cell: the time spent, with a signal, below the threshold; the roams."""
        total = len(samples)
        ts = np.fromiter((s.ts.timestamp() for s in samples), np.float64, total)
        cells = grid.indexes(
            np.fromiter((s.x for s in samples), np.float64, total),
            np.fromiter((s.y for s in samples), np.float64, total),
        )
        if allowed is not None:
            cells = np.where((cells >= 0) & allowed[np.maximum(cells, 0)], cells, -1)
        starts = [0]
        starts += [i for i in range(1, total) if samples[i].entity_id != samples[i - 1].entity_id]
        parts = _Parts()
        end = until.timestamp()
        longest = LONGEST_STAY.total_seconds()
        for number, (a, b) in enumerate(zip(starts, [*starts[1:], total], strict=True)):
            if a == b:
                continue
            if number % 50 == 49:
                await asyncio.sleep(0)
            timeline = timelines[samples[a].entity_id]
            t, where = ts[a:b], cells[a:b]
            stay = np.minimum(np.append(t[1:], end) - t, longest)
            rows = timeline.rows_at(t)
            row = np.maximum(rows, 0)
            ok = (rows >= 0) & (where >= 0) & timeline.shown[row]
            who = number if timeline.person else -1  # people: counted apart
            parts.add(
                cell=where[ok],
                stay=stay[ok],
                rssi=timeline.rssi[row][ok],
                lost=timeline.lost[row][ok].astype(np.float64),
                who=np.full(int(ok.sum()), who, dtype=np.int64),
            )
            # Where it roamed: at its last position before (its first, when none).
            when = [roam.t for roam in timeline.roams]
            roamed = np.clip(np.searchsorted(t, when, side="right") - 1, 0, None)
            roams = where[roamed]
            roams = roams[roams >= 0]
            parts.add(roam=roams, roamer=np.full(roams.size, who, dtype=np.int64))
        cell, stay, rssi, who = parts["cell"], parts["stay"], parts["rssi"], parts["who"]
        lost = parts["lost"] > 0
        roam, roamer = parts["roam"], parts["roamer"]
        # People: only where enough of them were; nothing of them elsewhere.
        people = who >= 0
        span = len(starts) + 1
        pairs = np.unique(cell[people] * span + who[people])
        crowd = np.bincount(pairs // span, minlength=grid.size) >= min_count
        keep = ~people | crowd[cell]
        cell, stay, rssi, lost = cell[keep], stay[keep], rssi[keep], lost[keep]
        roam = roam[(roamer < 0) | crowd[roam]]
        heard = ~np.isnan(rssi)
        dead = (heard & (rssi < threshold)) | lost
        measured = heard | lost

        def total_of(at: Any, weights: Any = None) -> Any:
            return np.bincount(at, weights=weights, minlength=grid.size).astype(np.float64)

        return {
            "time": total_of(cell, stay),
            "signal": total_of(cell[heard], (rssi * stay)[heard]),
            "heard": total_of(cell[heard], stay[heard]),
            "dead": total_of(cell[dead], stay[dead]),
            "measured": total_of(cell[measured], stay[measured]),
            "roams": total_of(roam),
            "positions": int(keep.sum()),
        }


def _heatmap(
    metric: HeatmapMetric,
    grid: Grid,
    sums: dict[str, Any],
    since: datetime,
    until: datetime,
    floor_id: str,
    threshold: float,
) -> Heatmap:
    heard = sums["heard"]
    with np.errstate(divide="ignore", invalid="ignore"):
        if metric == "occupancy":
            raw = np.where(sums["time"] > 0, np.round(sums["time"], 1), nan)
        elif metric == "rssi":
            raw = np.where(heard > 0, np.round(sums["signal"] / heard, 1), nan)
        elif metric == "dead_zones":
            measured = sums["measured"]
            raw = np.where(measured > 0, np.round(sums["dead"] / measured, 3), nan)
        else:
            raw = np.where(sums["roams"] > 0, sums["roams"], nan)
    present = raw[~np.isnan(raw)]
    return Heatmap(
        floor=floor_id,
        metric=metric,
        since=since,
        until=until,
        origin=(grid.x0, grid.y0),
        cell=grid.cell,
        columns=grid.columns,
        rows=grid.rows,
        values=tuple(None if isnan(v) else v for v in raw.tolist()),
        low=float(present.min()) if present.size else None,
        high=float(present.max()) if present.size else None,
        unit=UNITS[metric],
        threshold=threshold if metric == "dead_zones" else None,
        positions=sums["positions"],
    )


class Spot(NamedTuple):
    """A disc of the map with its own value, over the places: an entity where it stands."""

    x: float
    y: float
    radius: float
    value: float


def places_heatmap(
    metric: HeatmapMetric,
    unit: str,
    floor: str,
    bounds: Bounds,
    since: datetime,
    until: datetime,
    values: Mapping[str, float],
    places: PlaceTree,
    *,
    cell: float = 1.0,
    spots: Sequence[Spot] = (),
) -> Heatmap:
    """The floor's grid, each cell the value of the deepest place holding it that has one,
    or of a spot over it (the cell a spot is in at least, however small the spot)."""
    grid = Grid(bounds, cell)
    index = np.arange(grid.size)
    xs = grid.x0 + (index % grid.columns + 0.5) * grid.cell
    ys = grid.y0 + (index // grid.columns + 0.5) * grid.cell
    raw = np.full(grid.size, np.nan)
    depth = np.full(grid.size, -1)
    for place, value in values.items():
        polygon = shapely.Polygon(places.zone(place).shape)
        level = len(places.ancestors(place))
        inside = shapely.contains_xy(polygon, xs, ys) & (depth < level)
        raw[inside] = round(value, 4)
        depth[inside] = level
    for spot in spots:
        inside = (xs - spot.x) ** 2 + (ys - spot.y) ** 2 <= spot.radius**2
        column = int((spot.x - grid.x0) // grid.cell)
        row = int((spot.y - grid.y0) // grid.cell)
        if 0 <= column < grid.columns and 0 <= row < grid.rows:
            inside[row * grid.columns + column] = True
        raw[inside] = round(spot.value, 4)
    present = raw[~np.isnan(raw)]
    return Heatmap(
        floor=floor,
        metric=metric,
        since=since,
        until=until,
        origin=(grid.x0, grid.y0),
        cell=grid.cell,
        columns=grid.columns,
        rows=grid.rows,
        values=tuple(None if np.isnan(v) else float(v) for v in raw),
        low=float(present.min()) if present.size else None,
        high=float(present.max()) if present.size else None,
        unit=unit,
        positions=0,
    )

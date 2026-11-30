"""Energy on the map (ADR-0048): the places of a floor coloured by what they use.

Two heatmap metrics colour places rather than where entities went:

- `energy`: kWh per m² over the range, from the hourly totals of the hours the
  range touches;
- `power`: W per m² now, from the meters' rates.

Each place of the floor gets its electricity (the meters counting for it, a branch
of one there counted once) over its area, so that a cell and the hall around it read
on one scale; each cell of the grid takes the value of the deepest place holding it
that has one. Cells in no such place stay clear.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final

import shapely

from floormesh.core.places import PlaceTree
from floormesh.energy.indicators import PlacedMeter, counting
from floormesh.energy.meters import MeterTree
from floormesh.live.heatmap import Heatmap, HeatmapMetric, places_heatmap
from floormesh.mapping.scene import Bounds
from floormesh.widgets.totals import TotalRow

CARRIER: Final = "electricity"
ENERGY_METRICS: Final[frozenset[str]] = frozenset({"energy", "power"})
UNITS: Final[dict[str, str]] = {"energy": "kWh/m²", "power": "W/m²"}


def place_values(
    meters: Sequence[PlacedMeter],
    tree: MeterTree,
    places: PlaceTree,
    floor: str,
    *,
    rows: Sequence[TotalRow] | None = None,
) -> dict[str, float]:
    """Each place of the floor's electricity per m²: kWh over the `rows` given, or else W
    from its meters' rates now."""
    used: dict[str, float] = {}
    by_meter: dict[str, float] = {}
    for row in rows or ():
        by_meter[row.entity_id] = by_meter.get(row.entity_id, 0.0) + row.growth
    for place in places.places:
        zone = places.zone(place)
        if zone.floor != floor:
            continue
        chosen = [m for m in counting(meters, tree, place) if m.meter.carrier == CARRIER]
        values: list[float] = []
        for m in chosen:
            if rows is not None:
                if m.meter.id in by_meter:
                    values.append(by_meter[m.meter.id])
            elif m.meter.rate is not None:
                rate = m.metrics.get(m.meter.rate)
                if isinstance(rate, int | float):
                    values.append(rate * 1000)  # kW → W
        area = shapely.Polygon(zone.shape).area
        if values and area > 0:
            used[place] = sum(values) / area
    return used


def energy_heatmap(
    metric: HeatmapMetric,
    floor: str,
    bounds: Bounds,
    since: datetime,
    until: datetime,
    values: Mapping[str, float],
    places: PlaceTree,
    *,
    cell: float = 1.0,
) -> Heatmap:
    """The floor's grid, each cell the value of the deepest place holding it that has one."""
    return places_heatmap(
        metric, UNITS[metric], floor, bounds, since, until, values, places, cell=cell
    )

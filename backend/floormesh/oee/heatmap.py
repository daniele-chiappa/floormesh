"""OEE on the map (ADR-0055): places and the entities that produce coloured by their OEE.

The `oee` heatmap metric colours each place of a floor by the OEE of the entities that
produce in it and in the places under it (the ratio of their sums, as everywhere), and
each of those entities, a disc where it stands, by its own, over its place's colour:
both over the hours the range touches. A place or an entity with no time planned then
stays clear.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Final

from floormesh.core.places import PlaceTree
from floormesh.live.heatmap import Heatmap, Spot, places_heatmap
from floormesh.mapping.scene import Bounds
from floormesh.oee.figures import Figures
from floormesh.oee.report import Producer
from floormesh.widgets.totals import TotalRow

SPOT: Final = 1.2
"""An entity's disc: its radius, in metres."""

UNIT: Final = "share"


def figures_of(rows: Iterable[TotalRow], producers: Sequence[Producer]) -> dict[str, Figures]:
    """Each entity's sums over the rows."""
    known = {p.id: p for p in producers}
    found = {p.id: Figures() for p in producers}
    for row in rows:
        producer = known.get(row.entity_id)
        if producer is not None:
            found[producer.id].take(row.total, row.growth, producer.pieces, producer.scrap)
    return found


def oee_heatmap(
    floor: str,
    bounds: Bounds,
    since: datetime,
    until: datetime,
    producers: Sequence[Producer],
    figures: Mapping[str, Figures],
    positions: Mapping[str, tuple[float, float]],
    places: PlaceTree,
    *,
    cell: float = 1.0,
) -> Heatmap:
    """The floor's places by the OEE of the entities in them, and those entities where
    they stand (`positions`: those on the floor) by their own."""
    values: dict[str, float] = {}
    for place in places.places:
        if places.zone(place).floor != floor:
            continue
        inside = [p for p in producers if place in p.places]
        summed = Figures()
        for producer in inside:
            summed.add(figures[producer.id])
        if inside and summed.oee is not None:
            values[place] = summed.oee
    spots = []
    for producer in producers:
        at = positions.get(producer.id)
        value = figures[producer.id].oee
        if at is not None and value is not None:
            spots.append(Spot(at[0], at[1], SPOT, value))
    return places_heatmap(
        "oee", UNIT, floor, bounds, since, until, values, places, cell=cell, spots=spots
    )

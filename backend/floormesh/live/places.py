"""A view's places (ADR-0025): the tree of the places it shows, and what is in each.

What a place holds is what the view shows there, through the same pipeline
as the WebSocket (filters, privacy), counted by kind and summed up the tree.
People are a head count apart: none when the view hides them, and none for a
place with fewer of them than the view's `min_count` (unless the view shows
people as they are).
"""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime

from pydantic import Field

from floormesh.core.entity import Entity
from floormesh.core.model import ContractModel
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import ShiftCalendar
from floormesh.core.types import FloorId, Identifier, Kind
from floormesh.energy.indicators import (
    EnergyFile,
    IndicatorValue,
    PlacedMeter,
    PlaceEnergy,
    counts_for,
    indicator_value,
    place_energy,
)
from floormesh.energy.meters import MeterTree, meter_of
from floormesh.live.privacy import PERSON_KINDS
from floormesh.live.view import Counted, LiveView
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.metrics import PlaceValue, aggregate, place_values


class PlaceSummary(ContractModel):
    id: Identifier
    name: str | None
    level: Kind | None
    type: Kind
    floor: FloorId
    parent: Identifier | None
    """Its parent among the places listed."""

    depth: int
    entities: dict[Kind, int]
    """What the view shows in it and in the places under it, by kind (people apart)."""

    people: int | None
    """Its head count, as the view may tell it."""

    metrics: dict[str, float | None] = Field(default_factory=dict)
    """Its entities' metrics (ADR-0026), in it and under it: rates, sums and counts added
    up, a ratio of two of them the ratio of their sums (ADR-0048), means, shares and other
    ratios averaged."""

    shift: str | None = None
    """The shift it works now, by its calendar (none out of shifts, or without one)."""

    stop: str | None = None
    """The stop planned now in that shift (a break), if any."""

    present: int | None = None
    """How many people clocked in at its time clocks and those under it, and not out
    (ADR-0025), as the view may tell it; `None` without time clocks."""

    assigned: tuple[str, ...] | None = None
    """Who is assigned to it now (ADR-0041), as the view shows people: names, or
    pseudonyms; `None` when it shows none."""

    energy: tuple[PlaceEnergy, ...] = ()
    """What it uses now, by carrier: the rates of the meters counting for it, branches of
    one another counted once (ADR-0048). Meters' metrics are not in `metrics`."""

    indicators: tuple[IndicatorValue, ...] = ()
    """The energy indicators declared for it (`energy.yaml`), live."""


class ViewPlaces(ContractModel):
    places: tuple[PlaceSummary, ...]
    """Root first, each followed by the places under it."""


def view_places(
    view: LiveView,
    tree: PlaceTree,
    entities: Iterable[Entity],
    membership: Callable[[str], frozenset[str]],
    widgets: WidgetEngine,
    placed: Callable[[Entity], Entity | None] | None = None,
    shifts: ShiftCalendar | None = None,
    now: datetime | None = None,
    present: dict[str, int] | None = None,
    assigned: Mapping[str, tuple[str, ...]] | None = None,
    energy: EnergyFile | None = None,
) -> ViewPlaces:
    shown = [
        p
        for p in tree.places
        if tree.zone(p).floor in view.floors
        and (not view.spec.filters.zones or p in view.zone_filter)
    ]
    wanted = frozenset(shown)
    kinds: dict[str, Counter[str]] = {p: Counter() for p in wanted}
    people: Counter[str] = Counter()
    metrics: dict[str, dict[str, list[PlaceValue]]] = {p: {} for p in wanted}
    meters: list[PlacedMeter] = []
    produced: dict[str, list[tuple[str, Mapping[str, float | None]]]] = {p: [] for p in wanted}
    for entity in entities:
        container = placed(entity) if placed is not None and entity.position is None else None
        where = container or entity
        zones = membership(where.id)
        outcome = view.evaluate(
            entity, zones, widgets, container.position if container is not None else None
        )
        if outcome is None:
            continue
        holding = tree.holding(zones) & wanted
        if isinstance(outcome, Counted) or outcome.kind in PERSON_KINDS:
            people.update(holding)
        else:
            package = widgets.registry.get(outcome.widget.widget)
            meter = meter_of(entity, package.spec) if package is not None else None
            if meter is not None:
                where_counted = counts_for(meter, zones, tree, membership)
                meters.append(PlacedMeter(meter, outcome.metrics, where_counted))
            values = (
                place_values(package.spec.metrics, outcome.metrics)
                if package is not None and meter is None
                else {}
            )
            for place in holding:
                kinds[place][outcome.kind] += 1
                produced[place].append((outcome.kind, outcome.metrics))
                for name, value in values.items():
                    metrics[place].setdefault(name, []).append(value)
    counts_people = view.persons != "hidden"
    exact = view.persons == "full"

    def head_count(place: str, counts: Counter[str] | dict[str, int] = people) -> int | None:
        n = counts.get(place, 0)
        if not counts_people or (not exact and 0 < n < view.min_count):
            return None
        return n

    meter_tree = MeterTree(m.meter for m in meters)
    indicators = energy.indicators if energy is not None else ()
    summaries = []
    for place, depth in tree.depth_first(wanted):
        zone = tree.zone(place)
        parent = tree.parent(place)
        schedule = shifts.schedule([place, *tree.ancestors(place)]) if shifts else None
        shift = schedule.shift_at(now) if schedule is not None and now is not None else None
        stop = schedule.stop_at(now) if shift is not None and schedule and now else None
        summaries.append(
            PlaceSummary(
                id=zone.id,
                name=zone.name,
                level=zone.level,
                type=zone.type,
                floor=zone.floor,
                parent=parent if parent in wanted else None,
                depth=depth,
                entities=dict(sorted(kinds[place].items())),
                people=head_count(place),
                metrics={
                    name: aggregate(values) for name, values in sorted(metrics[place].items())
                },
                shift=shift.id if shift is not None else None,
                stop=stop.id if stop is not None else None,
                present=(
                    head_count(place, present) if present is not None and place in present else None
                ),
                assigned=_assigned(view, (assigned or {}).get(place, ())),
                energy=tuple(place_energy(meters, meter_tree, place)),
                indicators=tuple(
                    indicator_value(
                        spec,
                        meters,
                        meter_tree,
                        [m for kind, m in produced[place] if kind in spec.per.kinds],
                    )
                    for spec in indicators
                    if spec.place == place
                ),
            )
        )
    return ViewPlaces(places=tuple(summaries))


def _assigned(view: LiveView, people: tuple[str, ...]) -> tuple[str, ...] | None:
    shown = view.assigned(people)
    return tuple(shown) if shown is not None else None

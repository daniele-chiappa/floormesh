"""Meters and what they measure (ADR-0048).

A meter is an entity drawn by a widget that says it is one (`meter:`): what it
measures (`carrier`) and which of the widget's totals is its reading, in which
unit. Its attributes say what it measures (`measures`: an entity or a place)
and which meter it is a branch of (`parent_meter`). A branch is a meter of the
same carrier; one that would make a loop, or names something else, is left out
of the tree and said so.

A meter with branches has an unmetered share: its own energy less its
branches'. It can be negative when meters disagree, and it says so rather than
hiding it.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from floormesh.core.entity import Entity
from floormesh.widgets.models import Carrier, WidgetSpec


@dataclass(frozen=True, slots=True)
class Meter:
    id: str
    carrier: Carrier
    total: str
    """Which of its widget's totals is its reading."""

    unit: str
    rate: str | None = None
    """The metric that is its rate (a power, a flow), when its widget has one."""

    measures: str | None = None
    """An entity's id or a place's."""

    parent: str | None = None
    """The meter it is a branch of, as its attribute says (checked by the tree)."""


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def meter_of(entity: Entity, spec: WidgetSpec) -> Meter | None:
    """The meter an entity is, when its widget makes it one."""
    if spec.meter is None:
        return None
    unit = next((t.unit for t in spec.totals if t.id == spec.meter.total), None) or ""
    return Meter(
        entity.id,
        spec.meter.carrier,
        spec.meter.total,
        unit,
        rate=spec.meter.rate,
        measures=_id(entity.attributes.get("measures")),
        parent=_id(entity.attributes.get("parent_meter")),
    )


class MeterTree:
    """Meters, and which is a branch of which."""

    def __init__(self, meters: Iterable[Meter]) -> None:
        self.meters = {meter.id: meter for meter in meters}
        self.problems: dict[str, str] = {}
        """Meters whose `parent_meter` was left out, and why."""
        self._parent: dict[str, str] = {}
        for meter in self.meters.values():
            if meter.parent is None:
                continue
            parent = self.meters.get(meter.parent)
            if parent is None:
                self.problems[meter.id] = f"{meter.parent!r} is not a meter"
            elif parent.carrier != meter.carrier:
                self.problems[meter.id] = f"{meter.parent!r} measures {parent.carrier}"
            else:
                self._parent[meter.id] = parent.id
        looping: set[str] = set()
        for meter_id in self._parent:
            path: list[str] = []
            at: str | None = meter_id
            while at is not None and at not in path:
                path.append(at)
                at = self._parent.get(at)
            if at is not None:  # back to `at`: the loop runs from there
                looping.update(path[path.index(at) :])
        for meter_id in looping:  # all of a loop, not the link found first
            self.problems[meter_id] = "its branches make a loop"
            del self._parent[meter_id]
        self._children: dict[str, list[str]] = {}
        for child, parent_id in self._parent.items():
            self._children.setdefault(parent_id, []).append(child)

    def parent(self, meter_id: str) -> Meter | None:
        parent = self._parent.get(meter_id)
        return self.meters[parent] if parent is not None else None

    def children(self, meter_id: str) -> list[Meter]:
        return [self.meters[child] for child in sorted(self._children.get(meter_id, ()))]

    def roots(self) -> list[Meter]:
        """Meters that are no branch: what a site takes in, by carrier."""
        return [
            m for m in sorted(self.meters.values(), key=lambda m: m.id) if m.id not in self._parent
        ]

    def unmetered(self, meter_id: str, values: Mapping[str, float | None]) -> float | None:
        """A meter's value less its branches': `None` without branches, or when one of
        them is not known."""
        children = self._children.get(meter_id)
        own = values.get(meter_id)
        if not children or own is None:
            return None
        branches = [values.get(child) for child in children]
        if any(value is None for value in branches):
            return None
        return own - sum(value for value in branches if value is not None)


def meter_tree(entities: Iterable[Entity], spec_of: Callable[[Entity], WidgetSpec]) -> MeterTree:
    """The meters among these entities, as their widgets make them."""
    found = (meter_of(entity, spec_of(entity)) for entity in entities)
    return MeterTree(meter for meter in found if meter is not None)

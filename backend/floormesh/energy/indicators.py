"""A site's energy file and what places use, live (ADR-0048).

`energy.yaml` (`FLOORMESH_ENERGY_FILE`) declares indicators: a place, its energy
(the meters of a carrier that count for it, or meters named) and what the energy
is per (a metric of its entities of some kinds, such as pieces made in the shift).
An indicator is a ratio of sums: the place's energy over its production.

A meter counts for the places it measures: the place it names in `measures`, or
the places of the entity it names, or else its own; and the places above them.
Of the meters counting for a place, only those whose parent does not count for it
too are added up, so that a hall's main meter and its lines are not counted twice.
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from floormesh.core.model import ContractModel
from floormesh.core.places import PlaceTree
from floormesh.core.types import Identifier, Kind
from floormesh.energy.meters import Meter, MeterTree
from floormesh.widgets.metrics import round_metric
from floormesh.widgets.models import Carrier, PartName
from floormesh.yamlio import load_yaml

Unit = Annotated[str, StringConstraints(min_length=1, max_length=24, strip_whitespace=True)]


class EnergySource(ContractModel):
    """Which meters an indicator adds up: those of a carrier that count for its place, or
    those named."""

    carrier: Carrier | None = None
    meters: tuple[Identifier, ...] = ()
    metric: PartName = "shift"
    """The meters' metric added up live: what they used in the shift, by default."""

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.carrier is None) == (not self.meters):
            raise ValueError("an energy source takes a `carrier` or `meters`, one of them")
        return self


class Less(ContractModel):
    """What of the production does not count: the pieces scrapped, for energy per good
    piece (ADR-0055)."""

    metric: PartName
    total: PartName


class Production(ContractModel):
    """What energy is per: a metric of the place's entities of some kinds, live, and the
    total they keep by the hour, for the past; less what does not count."""

    kinds: tuple[Kind, ...] = Field(min_length=1)
    metric: PartName
    total: PartName
    less: Less | None = None


class IndicatorSpec(ContractModel):
    id: Identifier
    name: str | None = None
    place: Identifier
    energy: EnergySource
    per: Production
    unit: Unit | None = None
    """How people read it: `kWh/piece`."""


type BaselineModel = Literal["ratio", "regression"]

DaysAgo = Annotated[str, StringConstraints(pattern=r"^-\d{1,4}d$")]
"""`-30d`: that many days before today, in the site's time (for demos)."""

AfterFirst = Annotated[str, StringConstraints(pattern=r"^first(\+\d{1,4}d)?$")]
"""`first`, `first+365d`: that many days after the first day its indicator's meters have
hourly totals, in the site's time: a reference that stays put as days go by (ADR-0051)."""

_DAYS_AGO = re.compile(r"^-(\d+)d$")
_AFTER_FIRST = re.compile(r"^first(?:\+(\d+)d)?$")


def _day(value: date | str, today: date, first: date) -> date:
    if isinstance(value, date):
        return value
    if (match := _DAYS_AGO.match(value)) is not None:
        return today - timedelta(days=int(match[1]))
    if (match := _AFTER_FIRST.match(value)) is not None:
        return first + timedelta(days=int(match[1] or 0))
    raise ValueError(f"not a day: {value!r}")


def _form(value: date | str) -> str:
    """How a day is given: a date, days ago, or days after the first."""
    if isinstance(value, date):
        return "date"
    return "ago" if value.startswith("-") else "first"


class BaselineSpec(ContractModel):
    id: Identifier
    name: str | None = None
    indicator: Identifier
    """Its place, energy and production."""

    since: date | DaysAgo | AfterFirst = Field(alias="from")
    until: date | DaysAgo | AfterFirst = Field(alias="to")
    """The reference period: `from` included, `to` not; a date, `-30d` (days ago), or
    `first+365d` (days after the first day of its meters' hourly totals)."""

    model: BaselineModel = "regression"

    @property
    def from_first(self) -> bool:
        """Whether its period counts from the first day of its meters' totals."""
        return "first" in (_form(self.since), _form(self.until))

    def period(self, today: date, first: date | None = None) -> tuple[date, date]:
        """The reference period's days; `first`, the first day of its meters' hourly totals
        (none yet: today, which leaves the period with nothing measured)."""
        start = first or today
        since, until = _day(self.since, today, start), _day(self.until, today, start)
        if until <= since:
            raise ValueError(f"baseline {self.id!r}: `to` is not after `from`")
        return since, until

    @model_validator(mode="after")
    def _a_period(self) -> Self:
        # Days given the same way compare now; given two ways, only when used.
        if _form(self.since) == _form(self.until):
            self.period(date(2000, 1, 1), date(2000, 1, 1))
        return self


class Factor(ContractModel):
    """What a unit of a carrier is in CO2e and in primary energy, as the site sets it with
    its source: FloorMesh ships none, as a wrong or old factor is worse than none."""

    carrier: Carrier
    co2e: float | None = Field(default=None, ge=0)
    """kg of CO2 equivalent a unit (a kWh, an Sm3)."""

    toe: float | None = Field(default=None, ge=0)
    """Tonnes of oil equivalent a unit: primary energy."""

    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    """Where the factor comes from, and of when: it is shown with it."""


class EnergyFile(ContractModel):
    """A site's `energy.yaml`."""

    indicators: tuple[IndicatorSpec, ...] = ()
    baselines: tuple[BaselineSpec, ...] = ()
    factors: tuple[Factor, ...] = ()

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [indicator.id for indicator in self.indicators]
        if len(set(ids)) != len(ids):
            raise ValueError("indicator ids must be unique")
        baselines = [baseline.id for baseline in self.baselines]
        if len(set(baselines)) != len(baselines):
            raise ValueError("baseline ids must be unique")
        carriers = [factor.carrier for factor in self.factors]
        if len(set(carriers)) != len(carriers):
            raise ValueError("one factor a carrier")
        for baseline in self.baselines:
            if baseline.indicator not in ids:
                raise ValueError(f"baseline {baseline.id!r}: no indicator {baseline.indicator!r}")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})


class PlaceEnergy(ContractModel):
    """What a place uses now, by carrier: its meters' rates added up (ADR-0048)."""

    carrier: Carrier
    unit: str
    """The meters' unit; their rate is that unit an hour."""

    rate: float | None
    """The meters' rates added up (their widget's `meter.rate`): kW for electricity."""

    meters: int


class IndicatorValue(ContractModel):
    id: Identifier
    name: str | None
    unit: str | None
    value: float | None
    energy: float | None
    per: float | None


@dataclass(frozen=True, slots=True)
class PlacedMeter:
    meter: Meter
    metrics: Mapping[str, float | None]
    places: frozenset[str]
    """The places it counts for, those above them included."""


def counts_for(
    meter: Meter,
    zones: frozenset[str],
    tree: PlaceTree,
    membership: Callable[[str], frozenset[str]],
) -> frozenset[str]:
    """The places a meter counts for: the place it measures and those above it, or the
    places of the entity it measures; else those it stands in (its `zones`)."""
    if meter.measures is not None:
        if meter.measures in tree.places:
            return frozenset({meter.measures, *tree.ancestors(meter.measures)})
        measured = tree.holding(membership(meter.measures))
        if measured:
            return measured
    return tree.holding(zones)


def counting(meters: Iterable[PlacedMeter], tree: MeterTree, place: str) -> list[PlacedMeter]:
    """The meters counting for a place, but those whose parent counts for it too."""
    here = {m.meter.id: m for m in meters if place in m.places}
    return [
        m
        for m in here.values()
        if (parent := tree.parent(m.meter.id)) is None or parent.id not in here
    ]


def _sum(values: Iterable[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def place_energy(meters: Sequence[PlacedMeter], tree: MeterTree, place: str) -> list[PlaceEnergy]:
    """A place's energy now, a line per carrier (and unit): its meters' rates added up."""
    by_carrier: dict[tuple[str, str], list[PlacedMeter]] = {}
    for m in counting(meters, tree, place):
        by_carrier.setdefault((m.meter.carrier, m.meter.unit), []).append(m)
    return [
        PlaceEnergy(
            carrier=found[0].meter.carrier,
            unit=unit,
            rate=round_metric(_sum(m.metrics.get(m.meter.rate) for m in found if m.meter.rate)),
            meters=len(found),
        )
        for (_, unit), found in sorted(by_carrier.items())
    ]


def indicator_value(
    spec: IndicatorSpec,
    meters: Sequence[PlacedMeter],
    tree: MeterTree,
    production: Iterable[Mapping[str, float | None]],
) -> IndicatorValue:
    """An indicator now: `production`, the metrics of the place's entities of its kinds."""
    if spec.energy.meters:
        named = set(spec.energy.meters)
        chosen = [m for m in meters if m.meter.id in named]
    else:
        chosen = [
            m for m in counting(meters, tree, spec.place) if m.meter.carrier == spec.energy.carrier
        ]
    energy = _sum(m.metrics.get(spec.energy.metric) for m in chosen)
    rows = list(production)
    per = _sum(values.get(spec.per.metric) for values in rows)
    if per is not None and spec.per.less is not None:
        per -= _sum(values.get(spec.per.less.metric) for values in rows) or 0.0
    value = energy / per if energy is not None and per else None
    return IndicatorValue(
        id=spec.id,
        name=spec.name,
        unit=spec.unit,
        value=round_metric(value),
        energy=round_metric(energy),
        per=round_metric(per),
    )

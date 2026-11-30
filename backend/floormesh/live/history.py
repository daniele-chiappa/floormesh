"""Position history through a view (`View.history` in GraphQL): never more than the
view shows.

These are the trails of the entities the view shows **now**: its filters are not
evaluated on the past, which the replay of the view as it was does instead
(`floormesh.live.replay`, ADR-0023). Of those trails only the samples on the view's
floors are given, and inside its zones when it filters by zone. People have a trail
only in views showing them as they are (`full`): where someone went is not shown
under a pseudonym (ADR-0023).
"""

from collections.abc import Callable, Collection, Iterable
from datetime import datetime, timedelta
from itertools import groupby
from typing import Final

from floormesh.core.entity import Entity, Position
from floormesh.core.history import HistorySink
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, FloorId, Kind, UtcDatetime
from floormesh.live.privacy import PERSON_KINDS
from floormesh.live.view import LiveView
from floormesh.widgets.engine import WidgetEngine

MAX_RANGE: Final = timedelta(hours=24)
MAX_SAMPLES: Final = 20_000


class ReplayError(ValueError):
    pass


class TrailPoint(ContractModel):
    ts: UtcDatetime
    x: float
    y: float
    z: float
    theta: float | None
    floor: FloorId


class Trail(ContractModel):
    entity_id: EntityId
    """As the view shows it (a pseudonym for anonymized people)."""

    kind: Kind
    points: tuple[TrailPoint, ...]


class Replay(ContractModel):
    since: UtcDatetime
    until: UtcDatetime
    trails: tuple[Trail, ...]
    truncated: bool
    """More samples matched than one replay returns: ask for a shorter range."""


async def replay(
    view: LiveView,
    *,
    entities: Iterable[Entity],
    membership: Callable[[str], frozenset[str]],
    locate: Callable[[Position], frozenset[str]],
    widgets: WidgetEngine,
    history: HistorySink,
    since: datetime,
    until: datetime,
    entity_ids: Collection[str] | None = None,
    max_range: timedelta = MAX_RANGE,
    max_samples: int = MAX_SAMPLES,
) -> Replay:
    """Trails in `[since, until]` of what the view shows now (optionally only `entity_ids`,
    as the view names them)."""
    if until < since:
        raise ReplayError("until is before since")
    if until - since > max_range:
        raise ReplayError(f"a replay covers at most {max_range.total_seconds() / 3600:g} h")
    shown = view.snapshot(entities, membership, widgets).entities
    presented = {
        original: payload.id
        for original, payload in shown.items()
        if view.persons == "full" or payload.kind not in PERSON_KINDS
    }
    if entity_ids is not None:
        wanted = set(entity_ids)
        presented = {o: p for o, p in presented.items() if p in wanted}
    samples = await history.query_many(list(presented), since, until, limit=max_samples + 1)
    truncated = len(samples) > max_samples
    zones = frozenset(view.spec.filters.zones)
    trails = []
    for original, group in groupby(samples[:max_samples], key=lambda s: s.entity_id):
        rows = list(group)
        points = tuple(
            TrailPoint(
                ts=s.position.ts_source,
                x=s.position.x,
                y=s.position.y,
                z=s.position.z,
                theta=s.position.theta,
                floor=s.position.floor,
            )
            for s in rows
            if s.position.floor in view.floors and (not zones or zones & locate(s.position))
        )
        if points:
            trails.append(Trail(entity_id=presented[original], kind=rows[0].kind, points=points))
    return Replay(since=since, until=until, trails=tuple(trails), truncated=truncated)

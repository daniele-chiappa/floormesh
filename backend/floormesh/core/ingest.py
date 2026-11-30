"""Ingestion: turn connector patches into state changes and bus events.

For every patch the pipeline:

1. enforces ownership: an entity belongs to the source that created it, and
   patches from any other source are rejected;
2. reconciles the position: stamps `ts_received`, and ignores a position that
   is older than the current one (out-of-order delivery) or identical to it
   (duplicate delivery), after the server placed it (`places`: an elevator's car in
   its shaft, ADR-0064, and who rides it, ADR-0068);
3. applies the patch and stores the result;
4. publishes `entity.updated`, then `zone.exited` / `zone.entered` for the zones
   the entity left and entered, in that order;
5. offers the new position to the history recorder, and the entity to the state
   recorder (ADR-0023).

It also notes when each entity's source last spoke of it, changed or not (`last_seen`),
and an entity its presence had marked `offline` (ADR-0037) is back with its next
patch: the status it had before, unless the patch says another.

Everything is synchronous: a patch is fully processed, events included, before
the next one starts.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import JsonValue

from floormesh.core.bus import EventBus
from floormesh.core.containment import PERSON_KINDS, containment_problem
from floormesh.core.entity import (
    Entity,
    EntityAlarm,
    EntityPatch,
    EntityPresence,
    PatchError,
    Position,
    apply_patch,
)
from floormesh.core.events import EntityRemoved, EntityUpdated, ZoneEntered, ZoneExited
from floormesh.core.history import HistoryRecorder
from floormesh.core.recorders import StateRecorder
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.core.zones import ZoneEngine, ZoneTransition

type Outcome = Literal["created", "updated", "unchanged", "removed", "rejected"]


@dataclass(frozen=True, slots=True)
class IngestResult:
    outcome: Outcome
    entity: Entity | None
    """The entity after the operation (before it, for rejections and removals)."""

    reason: str | None = None
    """Why a patch was rejected, had no effect, or was partly ignored."""


class Ingestor:
    def __init__(
        self,
        *,
        store: EntityStore,
        bus: EventBus,
        zones: ZoneEngine | None = None,
        history: HistoryRecorder | None = None,
        states: StateRecorder | None = None,
        clock: Callable[[], datetime] = utc_now,
        places: Callable[[Entity, bool], Entity] | None = None,
    ) -> None:
        """`places` makes of an entity what the server keeps of it, before it is stored;
        it is told whether the patch said where the entity is (`True`) or not."""
        self.store = store
        self.places = places
        self.bus = bus
        self.zones = zones or ZoneEngine()
        self.history = history
        self.states = states
        self._clock = clock
        self._private: set[str] = set()
        """People in a privacy zone now: kept without a position, nothing of them recorded."""

        self.last_seen: dict[str, datetime] = {}
        """When each entity's source last spoke of it, even to say nothing new (ADR-0037)."""

    def ingest(self, patch: EntityPatch) -> IngestResult:
        now = self._clock()
        current = self.store.get(patch.id)
        if current is not None and current.source != patch.source:
            return IngestResult(
                "rejected",
                current,
                f"entity {patch.id!r} is owned by source {current.source!r}",
            )

        try:
            entity = apply_patch(current, patch)
        except PatchError as error:
            return IngestResult("rejected", current, str(error))
        self.last_seen[patch.id] = now
        if current is not None and current.presence and current.presence.offline_since:
            back: dict[str, object] = {
                "presence": current.presence.model_copy(
                    update={"offline_since": None, "status_before": None}
                )
            }
            if "status" not in patch.model_fields_set:
                back["status"] = current.presence.status_before
            entity = entity.model_copy(update=back)
        parent = entity.parent
        moved_in = parent is not None and (current is None or current.parent != parent)
        if moved_in and (problem := containment_problem(self.store, entity)):
            return IngestResult("rejected", current, problem)

        if self.places is not None:
            entity = self.places(entity, "position" in patch.model_fields_set)
        entity, ignored = self._reconcile_position(current, entity, patch, now)
        reported = entity.position
        was_private = entity.id in self._private
        private = (
            entity.kind in PERSON_KINDS
            and "position" in patch.model_fields_set
            and self.zones.private_at(reported)
        ) or (was_private and "position" not in patch.model_fields_set)
        if private:  # in a privacy zone: where they are is nobody's business (ADR-0028)
            entity = entity.model_copy(update={"position": None})
        if entity == current:
            return IngestResult("unchanged", current, ignored)

        self.store.put(entity)
        changed = _changed_fields(current, entity)
        self.bus.publish(EntityUpdated(ts=now, entity=entity, previous=current, changed=changed))
        if private:
            self._private.add(entity.id)
            if not was_private:
                self._went_private(entity, reported, now)
            return IngestResult("created" if current is None else "updated", entity, ignored)
        if was_private:
            self._private.discard(entity.id)
        if "position" in changed:
            ts = entity.position.ts_source if entity.position is not None else now
            self._publish_zone_events(entity.id, self.zones.update(entity.id, entity.position), ts)
            if self.history is not None:
                self.history.offer(entity)
        if self.states is not None and (changed != ("position",) or was_private):
            self.states.offer(entity, now)  # back from a privacy zone: a keyframe again
        return IngestResult("created" if current is None else "updated", entity, ignored)

    def _went_private(self, entity: Entity, reported: Position | None, now: datetime) -> None:
        """A person just stepped into a privacy zone: gone from the history until they are
        out (a removal for the replays), still in their zones (they leave them when out)."""
        ts = reported.ts_source if reported is not None else now
        transition = self.zones.update(entity.id, reported)
        self._publish_zone_events(entity.id, transition, ts)
        if self.history is not None:
            self.history.forget(entity.id)
        if self.states is not None:
            self.states.remove(entity, now)

    def set_metrics(self, entity_id: str, metrics: dict[str, float | None]) -> IngestResult:
        """Set an entity's derived metrics (ADR-0026): the server's, whatever its source."""
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("rejected", None, f"no entity {entity_id!r}")
        if current.metrics == metrics:
            return IngestResult("unchanged", current)
        now = self._clock()
        entity = current.model_copy(update={"metrics": dict(metrics)})
        self.store.put(entity)
        self.bus.publish(
            EntityUpdated(ts=now, entity=entity, previous=current, changed=("metrics",))
        )
        if self.states is not None:
            self.states.offer(entity, now)
        return IngestResult("updated", entity)

    def set_alarm(self, entity_id: str, alarm: EntityAlarm | None) -> IngestResult:
        """Set what an entity's open alarms are (ADR-0027), for widgets and views to show.
        Not a state for the history: the alarms' own events are kept there."""
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("rejected", None, f"no entity {entity_id!r}")
        if current.alarm == alarm:
            return IngestResult("unchanged", current)
        entity = current.model_copy(update={"alarm": alarm})
        self.store.put(entity)
        self.bus.publish(
            EntityUpdated(ts=self._clock(), entity=entity, previous=current, changed=("alarm",))
        )
        return IngestResult("updated", entity)

    def set_attribute(self, entity_id: str, name: str, value: JsonValue | None) -> IngestResult:
        """Set an attribute the server works out (`assigned`, ADR-0041), whatever the
        entity's source; `None` removes it. Not a state for the history."""
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("rejected", None, f"no entity {entity_id!r}")
        if current.attributes.get(name) == value:
            return IngestResult("unchanged", current)
        attributes = {k: v for k, v in current.attributes.items() if k != name}
        if value is not None:
            attributes[name] = value
        entity = current.model_copy(update={"attributes": attributes})
        self.store.put(entity)
        self.bus.publish(
            EntityUpdated(
                ts=self._clock(), entity=entity, previous=current, changed=("attributes",)
            )
        )
        return IngestResult("updated", entity)

    def set_values(self, entity_id: str, values: dict[str, JsonValue]) -> IngestResult:
        """Set what a card shows (ADR-0038): the server's, from its sources."""
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("rejected", None, f"no entity {entity_id!r}")
        if current.values == values:
            return IngestResult("unchanged", current)
        entity = current.model_copy(update={"values": dict(values)})
        self.store.put(entity)
        self.bus.publish(
            EntityUpdated(ts=self._clock(), entity=entity, previous=current, changed=("values",))
        )
        return IngestResult("updated", entity)

    def set_presence(
        self,
        entity_id: str,
        presence: EntityPresence | None,
        *,
        offline: bool = False,
        back: bool = False,
    ) -> IngestResult:
        """Set whether an entity is heard from as its widget expects (ADR-0037): the server's.
        `offline`: it went silent, its status becomes `offline` (`presence.status_before`
        keeps the one to give back); `back`: it gets that status back, if it was offline."""
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("rejected", None, f"no entity {entity_id!r}")
        update: dict[str, object] = {"presence": presence}
        if offline:
            update["status"] = "offline"
        elif back and current.presence is not None and current.presence.offline_since:
            update["status"] = current.presence.status_before
        entity = current.model_copy(update=update)
        if entity == current:
            return IngestResult("unchanged", current)
        now = self._clock()
        self.store.put(entity)
        changed = _changed_fields(current, entity)
        self.bus.publish(EntityUpdated(ts=now, entity=entity, previous=current, changed=changed))
        if self.states is not None and "status" in changed:
            self.states.offer(entity, now)
        return IngestResult("updated", entity)

    def remove(self, entity_id: str, *, source: str) -> IngestResult:
        now = self._clock()
        current = self.store.get(entity_id)
        if current is None:
            return IngestResult("unchanged", None, f"unknown entity {entity_id!r}")
        if current.source != source:
            return IngestResult(
                "rejected", current, f"entity {entity_id!r} is owned by source {current.source!r}"
            )
        self.store.remove(entity_id)
        self.last_seen.pop(entity_id, None)
        self._private.discard(entity_id)
        self._publish_zone_events(entity_id, self.zones.forget(entity_id), now, current.kind)
        if self.history is not None:
            self.history.forget(entity_id)
        if self.states is not None:
            self.states.remove(current, now)
        self.bus.publish(EntityRemoved(ts=now, entity=current))
        return IngestResult("removed", current)

    def _reconcile_position(
        self, current: Entity | None, entity: Entity, patch: EntityPatch, now: datetime
    ) -> tuple[Entity, str | None]:
        reported = entity.position
        if "position" not in patch.model_fields_set or reported is None:
            return entity, None
        known = current.position if current is not None else None
        if known is not None and reported.ts_source < known.ts_source:
            return entity.model_copy(update={"position": known}), "stale position ignored"
        if known is not None and _same_report(reported, known):
            return entity.model_copy(update={"position": known}), "duplicate position ignored"
        stamped = reported.model_copy(update={"ts_received": now})
        return entity.model_copy(update={"position": stamped}), None

    def _publish_zone_events(
        self, entity_id: str, transition: ZoneTransition, ts: datetime, kind: str | None = None
    ) -> None:
        if kind is None and (entity := self.store.get(entity_id)) is not None:
            kind = entity.kind
        if kind in PERSON_KINDS:
            # Coming into or out of a privacy zone tells where someone is: no event.
            transition = ZoneTransition(
                entered=tuple(z for z in transition.entered if not z.private),
                exited=tuple(z for z in transition.exited if not z.private),
                since=transition.since,
            )
        for zone in transition.exited:
            since = transition.since.get(zone.id)
            self.bus.publish(ZoneExited(ts=ts, entity_id=entity_id, zone=zone.ref(), since=since))
        for zone in transition.entered:
            # After a `min_dwell`, at the time it came in.
            at = transition.since.get(zone.id, ts)
            self.bus.publish(ZoneEntered(ts=at, entity_id=entity_id, zone=zone.ref()))

    def confirm_zones(self) -> int:
        """Publish the zone entries due by now (zones with a `min_dwell`); how many."""
        entered = 0
        for entity_id, transition in self.zones.confirm(self._clock()).items():
            self._publish_zone_events(entity_id, transition, self._clock())
            entered += len(transition.entered)
        return entered


def _same_report(a: Position, b: Position) -> bool:
    return a.model_dump(exclude={"ts_received"}) == b.model_dump(exclude={"ts_received"})


def _changed_fields(before: Entity | None, after: Entity) -> tuple[str, ...]:
    if before is None:
        return tuple(sorted(Entity.model_fields))
    return tuple(
        sorted(
            name for name in Entity.model_fields if getattr(before, name) != getattr(after, name)
        )
    )

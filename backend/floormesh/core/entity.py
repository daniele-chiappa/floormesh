"""The single entity model every connector translates into (spec §6)."""

from typing import Any, Final, Literal, Self

from pydantic import Field, JsonValue, field_validator, model_validator

from floormesh.core.geometry import Quaternion, normalize_angle
from floormesh.core.model import ContractModel
from floormesh.core.types import (
    EntityId,
    FloorId,
    Kind,
    SourceId,
    Status,
    Tag,
    UtcDatetime,
    utc_now,
)

ASSIGNED: Final = "assigned"
"""The attribute saying who is assigned to an entity now (ADR-0041): the server's, the
registry's ids of the people, sorted. Views show it as they show people; the history
never keeps it."""


class Position(ContractModel):
    """Where an entity is, in the site frame of ADR-0002."""

    x: float
    """Meters along the site `x` axis."""

    y: float
    """Meters along the site `y` axis."""

    z: float = 0.0
    """Meters above the elevation of `floor` (`0` means on the floor)."""

    theta: float | None = None
    """Yaw in radians, counter-clockwise from `+x`, in `(-pi, pi]`.

    Derived from `orientation` when that is present.
    """

    orientation: Quaternion | None = None
    """Optional full 3D attitude; authoritative over `theta` when present."""

    floor: FloorId
    """Floor id from the site manifest."""

    ts_source: UtcDatetime
    """When the source measured the position."""

    ts_received: UtcDatetime = Field(default_factory=utc_now)
    """When FloorMesh ingested the position; stamped by the ingestion pipeline."""

    @model_validator(mode="before")
    @classmethod
    def _theta_from_orientation(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("orientation") is not None:
            orientation = Quaternion.model_validate(data["orientation"])
            return {**data, "orientation": orientation, "theta": orientation.yaw()}
        return data

    @field_validator("theta")
    @classmethod
    def _normalize_theta(cls, theta: float | None) -> float | None:
        return None if theta is None else normalize_angle(theta)


class EntityPresence(ContractModel):
    """Whether an entity is heard from as its widget's `presence` expects (ADR-0037)."""

    offline_since: UtcDatetime | None = None
    """When it was found silent past its widget's `offline_after`: its status is `offline`
    from then until its source speaks again."""

    expected: bool = False
    """It should be heard from now: always, or during its place's shifts."""

    status_before: Status | None = None
    """Its status before it went offline, given back when its source speaks again without
    saying another."""


class EntityAlarm(ContractModel):
    """The open alarms about an entity (ADR-0027), as its widget reads them (`alarm.*`)."""

    priority: Literal["urgent", "high", "medium", "low"]
    """The most pressing one's."""

    active: bool
    """One of them is active (its condition holds)."""

    acknowledged: bool
    """All of them were taken in charge."""

    count: int


class Entity(ContractModel):
    """Anything shown on the map: a vehicle, a person, a sensor, a machine..."""

    id: EntityId
    """Globally unique id, e.g. `agv-07`."""

    kind: Kind
    """Entity category, e.g. `agv`, `forklift`, `person`, `sensor`."""

    source: SourceId
    """Id of the connector instance that owns the entity."""

    position: Position | None = None
    """Last known position, or `null` when unknown."""

    status: Status | None = None
    """Free-form status reported by the source, e.g. `idle` or `error`."""

    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """Free-form values, validated by the widget's attribute schema when there is one."""

    tags: tuple[Tag, ...] = ()
    """Labels used by view filters; duplicates are removed, order is preserved."""

    parent: EntityId | None = None
    """The entity containing this one (a switch in its cabinet, ADR-0021): without a
    position of its own, it is where its parent is (`core.containment`)."""

    metrics: dict[str, float | None] = Field(default_factory=dict)
    """Derived by the server from its data over time, as its widget says (ADR-0026):
    pieces an hour over 15 minutes, the share of an hour it ran. Never from a source."""

    alarm: EntityAlarm | None = None
    """Its open alarms, not shelved (ADR-0027): the server's, never from a source."""

    presence: EntityPresence | None = None
    """Whether it is heard from as its widget expects (ADR-0037): the server's, never from
    a source; `null` when its widget does not watch it."""

    values: dict[str, JsonValue] = Field(default_factory=dict)
    """What a card shows, worked out by the server from its sources (ADR-0038): the
    server's, never from a source."""

    @field_validator("tags")
    @classmethod
    def _dedupe_tags(cls, tags: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(tags))

    @model_validator(mode="after")
    def _not_its_own_parent(self) -> Self:
        if self.parent is not None and self.parent == self.id:
            raise ValueError("an entity cannot contain itself")
        return self


class PatchError(ValueError):
    """A patch cannot be applied to the entity it targets."""


class EntityPatch(ContractModel):
    """Partial update emitted by inbound connectors.

    Only the fields that are explicitly set are applied (`exclude_unset`
    semantics), so `null` is different from "absent": `"status": null`
    clears the status, while omitting `status` keeps it. `attributes` is
    merged key by key like a JSON Merge Patch (RFC 7396): a `null` value
    removes that key. `tags` replaces the whole list.
    """

    id: EntityId
    source: SourceId
    kind: Kind | None = None
    """Required when the patch creates the entity; cannot be cleared."""

    position: Position | None = None
    status: Status | None = None
    attributes: dict[str, JsonValue] | None = None
    tags: tuple[Tag, ...] | None = None
    parent: EntityId | None = None
    """`null` takes the entity out of its container."""

    @model_validator(mode="after")
    def _kind_cannot_be_cleared(self) -> Self:
        if "kind" in self.model_fields_set and self.kind is None:
            raise ValueError("kind cannot be cleared")
        return self

    @field_validator("tags")
    @classmethod
    def _dedupe_tags(cls, tags: tuple[str, ...] | None) -> tuple[str, ...] | None:
        return None if tags is None else tuple(dict.fromkeys(tags))


def apply_patch(current: Entity | None, patch: EntityPatch) -> Entity:
    """Return the entity that results from applying `patch` to `current`.

    `current` is `None` when the entity does not exist yet. The function is
    pure: `current` and `patch` are left untouched. Ownership rules (which
    source may update which id) belong to the ingestion pipeline; here a patch
    from a different source is simply refused.
    """
    if current is None:
        if patch.kind is None:
            raise PatchError(f"cannot create entity {patch.id!r}: kind is missing")
        return Entity(
            id=patch.id,
            kind=patch.kind,
            source=patch.source,
            position=patch.position,
            status=patch.status,
            attributes=_merge_attributes({}, patch.attributes),
            tags=patch.tags or (),
            parent=patch.parent,
        )

    if patch.id != current.id:
        raise PatchError(f"patch for {patch.id!r} applied to entity {current.id!r}")
    if patch.source != current.source:
        raise PatchError(
            f"entity {current.id!r} is owned by source {current.source!r}, not {patch.source!r}"
        )

    fields_set = patch.model_fields_set
    changes: dict[str, Any] = {}
    for name in ("kind", "position", "status", "parent"):
        if name in fields_set:
            changes[name] = getattr(patch, name)
    if "attributes" in fields_set:
        changes["attributes"] = _merge_attributes(current.attributes, patch.attributes)
    if "tags" in fields_set:
        changes["tags"] = patch.tags or ()
    return current.model_copy(update=changes) if changes else current


def _merge_attributes(
    current: dict[str, JsonValue], patch: dict[str, JsonValue] | None
) -> dict[str, JsonValue]:
    if patch is None:  # "attributes": null clears them all (RFC 7396)
        return {}
    merged = dict(current)
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged

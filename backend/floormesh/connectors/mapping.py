"""Declarative mapping of external messages to entity patches, or to the state of
storage locations (`LocationMapping`, ADR-0040).

Each entity field says where its value comes from:

- a JSONPath into the message, `$.pos.x` (RFC 9535; the first match is used);
- a template with `{placeholders}`: topic captures, `topic`, or a JSONPath
  (`badge-{badge}`, `{$.device.id}`);
- a constant: `person`, `A1`, `12`;
- or, in full, `{path | template | value, unit, scale, offset, default}`.

Strings starting with `$` are JSONPaths, strings with braces are templates,
anything else is a constant; use `{value: ...}` for a literal `$` or brace.

A field whose source finds nothing is left out of the patch, so the entity
keeps its current value. An explicit `null` clears it (for attributes: removes
the key). Numbers are converted as `value * unit * scale + offset`.
"""

import functools
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal, Self

from jsonpath import JSONPath, JSONPathEnvironment, JSONPathError
from pydantic import AfterValidator, Field, JsonValue, ValidationError, model_validator

from floormesh.connectors.base import AssignmentEntry, ConnectorConfig
from floormesh.connectors.templates import MISSING, TemplateError, placeholders, render
from floormesh.core.entity import EntityPatch
from floormesh.core.events import MESSAGE_SEVERITIES
from floormesh.core.locations import LocationStateEntry, Occupancy

LENGTH_UNITS: Final = {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0, "in": 0.0254, "ft": 0.3048}
ANGLE_UNITS: Final = {"deg": math.pi / 180, "rad": 1.0}
TIME_UNITS: Final = {"s": 1.0, "ms": 1e-3, "us": 1e-6, "ns": 1e-9}
UNITS: Final = {**LENGTH_UNITS, **ANGLE_UNITS, **TIME_UNITS}

type Unit = Literal["mm", "cm", "m", "km", "in", "ft", "deg", "rad", "s", "ms", "us", "ns"]

_JSONPATH: Final = JSONPathEnvironment(strict=True)


class MappingError(ValueError):
    """A message could not be turned into a patch."""


@functools.lru_cache(maxsize=1024)
def compile_path(path: str) -> JSONPath:
    compiled = _JSONPATH.compile(path)
    if not isinstance(compiled, JSONPath):  # pragma: no cover - strict mode has no unions
        raise ValueError(f"{path!r} is not a single JSONPath query")
    return compiled


def _check_path(path: str) -> str:
    try:
        compile_path(path)
    except JSONPathError as error:
        raise ValueError(f"invalid JSONPath {path!r}: {error}") from None
    return path


JsonPathStr = Annotated[str, AfterValidator(_check_path)]


@dataclass(frozen=True, slots=True)
class MessageContext:
    """What a source can read: the message (or one item of it), topic captures, the topic."""

    data: Any
    captures: Mapping[str, str]
    topic: str

    def lookup(self, name: str) -> Any:
        if name.startswith("$"):
            matches = compile_path(name).findall(self.data)
            return matches[0] if matches else MISSING
        if name == "topic":
            return self.topic
        return self.captures.get(name, MISSING)


class Source(ConnectorConfig):
    """Where one value comes from, and how to convert it."""

    path: JsonPathStr | None = None
    template: str | None = None
    value: JsonValue = None
    unit: Unit | None = None
    scale: float = 1.0
    offset: float = 0.0
    default: JsonValue = None
    """Used when the source finds nothing, or `null`."""

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, str):
            if data.startswith("$"):
                return {"path": data}
            if "{" in data or "}" in data:
                return {"template": data}
            return {"value": data}
        if data is None or isinstance(data, bool | int | float):
            return {"value": data}
        return data

    @model_validator(mode="after")
    def _one_origin(self) -> Self:
        origins = [name for name in ("path", "template", "value") if name in self.model_fields_set]
        if len(origins) > 1:
            raise ValueError(f"give one of path, template and value, not {' and '.join(origins)}")
        if self.template is not None:
            try:
                for name in placeholders(self.template):
                    if name.startswith("$"):
                        _check_path(name)
            except TemplateError as error:
                raise ValueError(str(error)) from None
        return self

    def captures(self) -> list[str]:
        """Topic captures the template uses."""
        if self.template is None:
            return []
        return [n for n in placeholders(self.template) if not n.startswith("$") and n != "topic"]

    def raw(self, context: MessageContext) -> Any:
        """The value before conversion; `MISSING` when nothing was found."""
        if self.path is not None:
            value = context.lookup(self.path)
        elif self.template is not None:
            value = render(self.template, context.lookup)
        else:
            value = self.value
        if (value is MISSING or value is None) and self.default is not None:
            return self.default
        return value

    def resolve(self, context: MessageContext) -> Any:
        value = self.raw(context)
        if value is MISSING or value is None or not self._converts:
            return value
        number = _number(value)
        factor = UNITS[self.unit] if self.unit else 1.0
        return number * factor * self.scale + self.offset

    @property
    def _converts(self) -> bool:
        return self.unit is not None or self.scale != 1.0 or self.offset != 0.0


def _number(value: Any) -> float:
    if isinstance(value, bool):
        raise MappingError(f"expected a number, got {value!r}")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    raise MappingError(f"expected a number, got {value!r}")


def _units(source: Source | None, allowed: Mapping[str, float], what: str) -> None:
    if source is not None and source.unit is not None and source.unit not in allowed:
        raise ValueError(f"{what} takes a unit among {', '.join(allowed)}, not {source.unit!r}")


class PositionMapping(ConnectorConfig):
    x: Source
    y: Source
    z: Source | None = None
    theta: Source | None = None
    """Radians counter-clockwise from +x; `unit: deg` for degrees."""

    floor: Source
    ts_source: Source | None = None
    """When the position was measured: ISO 8601, or a number of seconds since the
    epoch (`unit: ms` for milliseconds). Defaults to the time the message arrived."""

    @model_validator(mode="after")
    def _right_units(self) -> Self:
        for name in ("x", "y", "z"):
            _units(getattr(self, name), LENGTH_UNITS, name)
        _units(self.theta, ANGLE_UNITS, "theta")
        _units(self.ts_source, TIME_UNITS, "ts_source")
        return self

    def sources(self) -> list[Source]:
        return [s for s in (self.x, self.y, self.z, self.theta, self.floor, self.ts_source) if s]

    def build(self, context: MessageContext, now: datetime) -> dict[str, Any] | None:
        x, y = self.x.resolve(context), self.y.resolve(context)
        if x is MISSING or y is MISSING or x is None or y is None:
            return None  # no position in this message: keep the current one
        floor = self.floor.resolve(context)
        if floor is MISSING or floor is None:
            raise MappingError("the position has no floor")
        position: dict[str, Any] = {"x": x, "y": y, "floor": str(floor)}
        for name in ("z", "theta"):
            source = getattr(self, name)
            value = source.resolve(context) if source is not None else MISSING
            if value is not MISSING and value is not None:
                position[name] = value
        position["ts_source"] = self._timestamp(context, now)
        return position

    def _timestamp(self, context: MessageContext, now: datetime) -> Any:
        if self.ts_source is None:
            return now
        value = _instant(self.ts_source, context)
        return now if value is MISSING else value


def _instant(source: Source, context: MessageContext) -> Any:
    """A time: ISO 8601 (checked by the model it goes to), or a number of seconds since the
    epoch, in the source's unit; `MISSING` when the message has none."""
    value = source.raw(context)
    if value is MISSING or value is None:
        return MISSING
    if isinstance(value, int | float) and not isinstance(value, bool):
        seconds = value * TIME_UNITS[source.unit or "s"] * source.scale
        return datetime.fromtimestamp(seconds + source.offset, tz=UTC)
    return value


class MessageMapping(ConnectorConfig):
    """A message about the entity, from the same MQTT message (iteration 11, DN4): its
    device's errors and warnings, kept in its journal. None when `text` finds nothing."""

    text: Source
    severity: Source = Source(value="info")
    """`info`, `warning`, `error` or `critical`; a template can make it from a code."""

    code: Source | None = None
    data: dict[str, Source] = Field(default_factory=dict)

    def sources(self) -> list[Source]:
        found = [self.text, self.severity, *(s for s in (self.code,) if s is not None)]
        return found + list(self.data.values())

    def build(self, context: MessageContext) -> dict[str, Any] | None:
        """The message's fields, or `None` when the MQTT message says nothing to tell."""
        text = self.text.resolve(context)
        if text is MISSING or text is None or text == "":
            return None
        severity = self.severity.resolve(context)
        severity = "info" if severity is MISSING or severity is None else str(severity).lower()
        if severity not in MESSAGE_SEVERITIES:
            known = ", ".join(MESSAGE_SEVERITIES)
            raise MappingError(f"severity {severity!r} is not one of {known}")
        code = self.code.resolve(context) if self.code is not None else None
        return {
            "text": text if isinstance(text, str) else json.dumps(text),
            "severity": severity,
            "code": None if code is MISSING or code is None else str(code),
            "data": {
                name: value
                for name, source in self.data.items()
                if (value := source.resolve(context)) is not MISSING
            },
        }


class EntityMapping(ConnectorConfig):
    id: Source
    kind: Source | None = None
    """Needed when a message creates the entity."""

    position: PositionMapping | None = None
    status: Source | None = None
    attributes: dict[str, Source] = Field(default_factory=dict)
    tags: Source | tuple[Source, ...] | None = None
    """A source yielding a list, or one source per tag."""

    def sources(self) -> list[Source]:
        found = [self.id, *(s for s in (self.kind, self.status) if s is not None)]
        found += list(self.attributes.values())
        if self.position is not None:
            found += self.position.sources()
        if isinstance(self.tags, Source):
            found.append(self.tags)
        elif self.tags is not None:
            found += list(self.tags)
        return found

    def entity_id(self, context: MessageContext) -> str:
        value = self.id.resolve(context)
        if value is MISSING or value is None or value == "":
            raise MappingError("the message has no entity id")
        return value if isinstance(value, str) else json.dumps(value)

    def patch(self, context: MessageContext, *, source: str, now: datetime) -> EntityPatch:
        fields: dict[str, Any] = {"id": self.entity_id(context), "source": source}
        if self.kind is not None:
            kind = self.kind.resolve(context)
            if kind is not MISSING and kind is not None:
                fields["kind"] = str(kind)
        if self.position is not None:
            position = self.position.build(context, now)
            if position is not None:
                fields["position"] = position
        if self.status is not None:
            status = self.status.resolve(context)
            if status is not MISSING:
                fields["status"] = None if status is None else str(status)
        attributes = {
            name: value
            for name, source in self.attributes.items()
            if (value := source.resolve(context)) is not MISSING
        }
        if attributes:
            fields["attributes"] = attributes
        tags = self._tags(context)
        if tags is not None:
            fields["tags"] = tags
        try:
            return EntityPatch.model_validate(fields)
        except ValidationError as error:
            raise MappingError(_summary(error)) from None

    def _tags(self, context: MessageContext) -> list[str] | None:
        if self.tags is None:
            return None
        if isinstance(self.tags, Source):
            value = self.tags.resolve(context)
            if value is MISSING or value is None:
                return None
            values = value if isinstance(value, list) else [value]
        else:
            values = [v for s in self.tags if (v := s.resolve(context)) not in (MISSING, None)]
        return [v if isinstance(v, str) else json.dumps(v) for v in values]


class ItemsMapping(ConnectorConfig):
    """The items a location holds: one for each match of `each` (e.g. `$.stock[*]`), whose
    fields' paths are relative to that match."""

    each: JsonPathStr
    article: Source
    description: Source | None = None
    qty: Source | None = None
    unit: Source | None = None
    lot: Source | None = None

    def sources(self) -> list[Source]:
        optional = (self.description, self.qty, self.unit, self.lot)
        return [self.article, *(s for s in optional if s is not None)]

    def build(self, context: MessageContext) -> list[dict[str, Any]]:
        items = []
        for match in compile_path(self.each).findall(context.data):
            inner = MessageContext(match, context.captures, context.topic)
            item = {
                name: value
                for name in ("article", "description", "qty", "unit", "lot")
                if (source := getattr(self, name)) is not None
                and (value := source.resolve(inner)) is not MISSING
                and value is not None
            }
            if "article" in item and not isinstance(item["article"], str):
                item["article"] = json.dumps(item["article"])
            items.append(item)
        return items


class LocationMapping(ConnectorConfig):
    """The state of a storage location (ADR-0040), in place of an entity's patch. A message
    says the location's whole state, as a write of the API does: what it leaves out (items,
    attributes) is no longer so."""

    map: Source
    """The map's slug: mostly a constant."""

    code: Source
    occupancy: Source | None = None
    occupancy_values: dict[str, Occupancy] = Field(default_factory=dict)
    """What the message's own values mean, e.g. `{"0": empty, "1": full}`; the others must
    be occupancies already (`empty`, `partial`, `full`, `blocked`)."""

    items: ItemsMapping | Source | None = None
    """The items as FloorMesh takes them (`$.items`: `[{article, description, qty, unit,
    lot}]`), or made from each match of a path."""

    attributes: dict[str, Source] = Field(default_factory=dict)
    at: Source | None = None
    """When it was so: ISO 8601, or a number of seconds since the epoch (`unit: ms` for
    milliseconds). Older than the state kept, the message is dropped; without it, the
    message is as of when it arrives."""

    def sources(self) -> list[Source]:
        found = [self.map, self.code, *(s for s in (self.occupancy, self.at) if s is not None)]
        if isinstance(self.items, ItemsMapping):
            found += self.items.sources()
        elif self.items is not None:
            found.append(self.items)
        return found + list(self.attributes.values())

    def map_of(self, context: MessageContext) -> str:
        return self._text(self.map, context, "the message has no map")

    def code_of(self, context: MessageContext) -> str:
        return self._text(self.code, context, "the message has no location code")

    @staticmethod
    def _text(source: Source, context: MessageContext, missing: str) -> str:
        value = source.resolve(context)
        if value is MISSING or value is None or value == "":
            raise MappingError(missing)
        return value if isinstance(value, str) else json.dumps(value)

    def build(self, context: MessageContext) -> tuple[str, LocationStateEntry]:
        """The map, and the location's state as the message says it."""
        fields: dict[str, Any] = {"code": self.code_of(context)}
        if self.occupancy is not None:
            value = self.occupancy.resolve(context)
            if value is not MISSING and value is not None:
                said = value if isinstance(value, str) else json.dumps(value)
                fields["occupancy"] = self.occupancy_values.get(said, said)
        if isinstance(self.items, ItemsMapping):
            fields["items"] = self.items.build(context)
        elif self.items is not None:
            items = self.items.resolve(context)
            if items is not MISSING and items is not None:
                fields["items"] = items
        fields["attributes"] = {
            name: value
            for name, source in self.attributes.items()
            if (value := source.resolve(context)) is not MISSING and value is not None
        }
        if self.at is not None and (at := _instant(self.at, context)) is not MISSING:
            fields["at"] = at
        try:
            entry = LocationStateEntry.model_validate(fields)
        except ValidationError as error:
            raise MappingError(_summary(error)) from None
        return self.map_of(context), entry

    @model_validator(mode="after")
    def _right_units(self) -> Self:
        _units(self.at, TIME_UNITS, "at")
        return self


class AssignmentMapping(ConnectorConfig):
    """An assignment of a person to an entity or a place (ADR-0041), in place of an
    entity's patch: written as its system's (the connector's id is its source), found by
    its `external_id`. A message says the whole assignment, as a write of the API does;
    `ended` (true) ends it."""

    external_id: Source
    """The system's own id for the assignment."""

    person: Source
    """The person's id in the personnel system (their `external_id` in the registry)."""

    target: Source | None = None
    """An entity's id, or a place's (`target_kind: place`)."""

    target_kind: Source = Source(value="entity")
    shift: Source | None = None
    date: Source | None = None
    """The day the shift starts, ISO 8601 (`2026-10-05`)."""

    start: Source | None = None
    end: Source | None = None
    """ISO 8601, or seconds since the epoch (`unit: ms` for milliseconds)."""

    ended: Source | None = None
    """True when the system says the assignment ended (cancelled): it is removed."""

    def sources(self) -> list[Source]:
        optional = (self.target, self.shift, self.date, self.start, self.end, self.ended)
        return [self.external_id, self.person, self.target_kind] + [
            s for s in optional if s is not None
        ]

    def build(self, context: MessageContext) -> AssignmentEntry:
        external_id = LocationMapping._text(self.external_id, context, "no assignment id")
        if self.ended is not None and self.ended.resolve(context) in (True, "true", 1):
            return AssignmentEntry(external_id, {}, ended=True)
        if self.target is None:
            raise MappingError("no target")
        fields: dict[str, Any] = {
            "person_external_id": LocationMapping._text(self.person, context, "no person"),
            "target": {
                "kind": self.target_kind.resolve(context),
                "id": LocationMapping._text(self.target, context, "no target"),
            },
        }
        for name in ("shift", "date"):
            source = getattr(self, name)
            value = source.resolve(context) if source is not None else MISSING
            if value is not MISSING and value is not None:
                fields[name] = value if isinstance(value, str) else json.dumps(value)
        for name in ("start", "end"):
            source = getattr(self, name)
            if source is not None and (at := _instant(source, context)) is not MISSING:
                fields[name] = at
        return AssignmentEntry(external_id, fields)

    @model_validator(mode="after")
    def _right_units(self) -> Self:
        _units(self.start, TIME_UNITS, "start")
        _units(self.end, TIME_UNITS, "end")
        return self


def decode(payload: bytes, format: Literal["json", "text"]) -> Any:
    try:
        text = payload.decode()
    except UnicodeDecodeError:
        raise MappingError("the payload is not UTF-8") from None
    if format == "text":
        return text
    try:
        return json.loads(text)
    except ValueError:
        raise MappingError("the payload is not JSON") from None


def _summary(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(p) for p in e['loc']) or 'patch'}: {e['msg']}"
        for e in error.errors(include_url=False, include_input=False)
    ]
    return "; ".join(problems)[:300]

"""How people appear in a view: hidden, anonymized, aggregated or in full (spec §10.2).

- `hidden`: people are not sent at all;
- `anonymized`: each person gets a pseudonym, stable within the view but
  different in every other view (an HMAC keyed by a server secret), and loses
  its attributes and tags, which may identify it;
- `aggregated`: no individual people; counts per floor and per zone instead;
- `full`: people as they are. On a public view (which an administrator
  confirmed) for everyone; otherwise only for users holding `persons:full`,
  and `anonymized` for the others.
"""

import hashlib
import hmac
import uuid
from collections import Counter
from collections.abc import Iterable
from typing import Final

from pydantic import JsonValue

from floormesh.core.entity import Entity
from floormesh.live.protocol import PersonCount
from floormesh.views.models import PersonsPrivacy

PERSON_KINDS: Final = frozenset({"person"})


def is_person(entity: Entity) -> bool:
    return entity.kind in PERSON_KINDS


def pseudonym_key(secret: bytes) -> bytes:
    """A key for pseudonyms only, derived from the server secret."""
    return hmac.new(secret, b"floormesh:pseudonym:v1", hashlib.sha256).digest()


def pseudonym(key: bytes, view_id: uuid.UUID, entity_id: str) -> str:
    digest = hmac.new(key, f"{view_id}:{entity_id}".encode(), hashlib.sha256).hexdigest()
    return f"person-{digest[:16]}"


def anonymize(entity: Entity, key: bytes, view_id: uuid.UUID) -> Entity:
    """The person under its pseudonym, without attributes and tags."""
    return entity.model_copy(
        update={"id": pseudonym(key, view_id, entity.id), "attributes": {}, "tags": ()}
    )


def people_in_attributes(
    attributes: dict[str, JsonValue],
    names: Iterable[str],
    persons: PersonsPrivacy,
    key: bytes,
    view_id: uuid.UUID,
) -> dict[str, JsonValue]:
    """Attributes naming people, as the view shows people: as they are (`full`),
    under their pseudonyms (`anonymized`: the ids their entities have in the view), or not
    at all."""
    names = [n for n in names if n in attributes]
    if not names or persons == "full":
        return attributes
    if persons != "anonymized":
        return {k: v for k, v in attributes.items() if k not in names}

    def hide(value: JsonValue) -> JsonValue:
        if isinstance(value, list):
            return [hide(v) for v in value]
        if value is None or value == "" or isinstance(value, dict):
            return None
        return pseudonym(key, view_id, str(value))

    return {k: (hide(v) if k in names else v) for k, v in attributes.items()}


def count_people(
    people: Iterable[tuple[str, frozenset[str]]], min_count: int = 1
) -> tuple[PersonCount, ...]:
    """Head counts per floor and per zone, from each person's floor and zones. A zone with
    fewer than `min_count` people is left out; floors always count."""
    per_floor: Counter[str] = Counter()
    per_zone: Counter[tuple[str, str]] = Counter()
    for floor, zones in people:
        per_floor[floor] += 1
        for zone in zones:
            per_zone[(floor, zone)] += 1
    counts = [PersonCount(floor=floor, zone=None, count=n) for floor, n in per_floor.items()]
    counts += [
        PersonCount(floor=floor, zone=zone, count=n)
        for (floor, zone), n in per_zone.items()
        if n >= min_count
    ]
    return tuple(sorted(counts, key=lambda c: (c.floor, c.zone or "")))


def effective_privacy(requested: PersonsPrivacy, *, may_see_people: bool) -> PersonsPrivacy:
    """What a subscriber actually gets: `full` needs the right to see people."""
    if requested == "full" and not may_see_people:
        return "anonymized"
    return requested

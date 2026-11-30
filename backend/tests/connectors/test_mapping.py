import math
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.mapping import (
    EntityMapping,
    LocationMapping,
    MappingError,
    MessageContext,
    Source,
    decode,
)
from floormesh.connectors.templates import MISSING
from tests.support import T0

MESSAGE = {
    "id": "4711",
    "pos": {"x": 12500, "y": 3000, "heading": 90},
    "ts": 1790000000000,
    "battery": 0.42,
    "state": "moving",
    "name": None,
    "labels": ["visitor", "line-3"],
    "readings": [{"id": "t1", "v": 21.5}, {"id": "t2", "v": 22.0}],
}


def context(data: Any = None, **captures: str) -> MessageContext:
    return MessageContext(
        MESSAGE if data is None else data, captures or {"badge": "4711"}, "rtls/badge/4711"
    )


def source(value: Any) -> Source:
    return Source.model_validate(value)


# --- sources ---------------------------------------------------------------------------------


def test_shorthands() -> None:
    assert source("$.pos.x").path == "$.pos.x"
    assert source("badge-{badge}").template == "badge-{badge}"
    assert source("person").value == "person"
    assert source(12).value == 12
    assert source({"value": "$literal"}).resolve(context()) == "$literal"


def test_values() -> None:
    assert source("$.pos.x").resolve(context()) == 12500
    assert source("$.name").resolve(context()) is None  # explicit null
    assert source("$.nope").resolve(context()) is MISSING
    assert source("$.labels[1]").resolve(context()) == "line-3"
    assert source("badge-{badge}").resolve(context()) == "badge-4711"
    assert source("{$.state} on {topic}").resolve(context()) == "moving on rtls/badge/4711"
    assert source("{nope}").resolve(context()) is MISSING
    assert source("A1").resolve(context()) == "A1"


def test_defaults_fill_missing_and_null_values() -> None:
    assert source({"path": "$.nope", "default": "A1"}).resolve(context()) == "A1"
    assert source({"path": "$.name", "default": "anonymous"}).resolve(context()) == "anonymous"


def test_units_scale_and_offset() -> None:
    assert source({"path": "$.pos.x", "unit": "mm"}).resolve(context()) == pytest.approx(12.5)
    assert source({"path": "$.pos.heading", "unit": "deg"}).resolve(context()) == pytest.approx(
        math.pi / 2
    )
    assert source({"path": "$.battery", "scale": 100}).resolve(context()) == pytest.approx(42)
    assert source({"path": "$.pos.y", "unit": "mm", "offset": -1}).resolve(context()) == 2.0
    assert source({"value": "3.5", "scale": 2}).resolve(context()) == 7.0
    with pytest.raises(MappingError, match="expected a number"):
        source({"path": "$.state", "scale": 2}).resolve(context())


@pytest.mark.parametrize(
    "bad",
    [
        {"path": "$.a", "value": 1},
        {"path": "$[?"},
        {"template": "{$.a[}"},
        {"template": "{a"},
        {"unit": "furlong"},
        {"wat": 1},
    ],
)
def test_bad_sources_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Source.model_validate(bad)


# --- entity mapping --------------------------------------------------------------------------

BADGE = {
    "id": "badge-{badge}",
    "kind": "person",
    "position": {
        "x": {"path": "$.pos.x", "unit": "mm"},
        "y": {"path": "$.pos.y", "unit": "mm"},
        "theta": {"path": "$.pos.heading", "unit": "deg"},
        "floor": "A1",
        "ts_source": {"path": "$.ts", "unit": "ms"},
    },
    "status": "$.state",
    "attributes": {"battery": {"path": "$.battery", "scale": 100}, "name": "$.name", "x": "$.no"},
    "tags": "$.labels",
}


def test_a_message_becomes_a_patch() -> None:
    patch = EntityMapping.model_validate(BADGE).patch(context(), source="rtls", now=T0)

    assert (patch.id, patch.source, patch.kind, patch.status) == (
        "badge-4711",
        "rtls",
        "person",
        "moving",
    )
    assert patch.position is not None
    assert (patch.position.x, patch.position.y) == pytest.approx((12.5, 3.0))
    assert patch.position.theta == pytest.approx(math.pi / 2)
    assert patch.position.ts_source == datetime.fromtimestamp(1790000000, tz=UTC)
    assert patch.attributes == {"battery": pytest.approx(42), "name": None}  # null removes
    assert patch.tags == ("visitor", "line-3")


def test_what_a_message_lacks_is_left_unchanged() -> None:
    mapping = EntityMapping.model_validate(BADGE)

    patch = mapping.patch(context({"state": "idle"}), source="rtls", now=T0)

    assert patch.model_dump(exclude_unset=True) == {
        "id": "badge-4711",
        "source": "rtls",
        "kind": "person",
        "status": "idle",
    }


def test_positions_default_to_the_arrival_time() -> None:
    mapping = EntityMapping.model_validate(
        {"id": "{badge}", "position": {"x": "$.x", "y": "$.y", "floor": "A1"}}
    )

    patch = mapping.patch(context({"x": 1, "y": 2}), source="rtls", now=T0)

    assert patch.position is not None
    assert patch.position.ts_source == T0


def test_iso_timestamps_and_tags_from_several_sources() -> None:
    mapping = EntityMapping.model_validate(
        {
            "id": "{badge}",
            "position": {"x": "$.x", "y": "$.y", "floor": "$.f", "ts_source": "$.t"},
            "tags": ["fixed", "$.zone", "$.missing"],
        }
    )

    patch = mapping.patch(
        context({"x": 1, "y": 2, "f": "B1", "t": "2026-09-26T12:00:00Z", "zone": "north"}),
        source="rtls",
        now=T0,
    )

    assert patch.position is not None
    assert (patch.position.floor, patch.position.ts_source) == ("B1", T0)
    assert patch.tags == ("fixed", "north")


@pytest.mark.parametrize(
    ("mapping", "data", "message"),
    [
        ({"id": "$.nope"}, {}, "no entity id"),
        (
            {"id": "x", "position": {"x": "$.x", "y": "$.y", "floor": "$.f"}},
            {"x": 1, "y": 1},
            "no floor",
        ),
        ({"id": "not/valid"}, {}, "id"),
        (
            {"id": "x", "position": {"x": "$.x", "y": "$.y", "floor": "A1", "ts_source": "$.t"}},
            {"x": 1, "y": 1, "t": "yesterday"},
            "ts_source",
        ),
    ],
)
def test_messages_that_cannot_become_patches(
    mapping: dict[str, Any], data: dict[str, Any], message: str
) -> None:
    with pytest.raises(MappingError, match=message):
        EntityMapping.model_validate(mapping).patch(context(data), source="rtls", now=T0)


def test_units_must_fit_the_field() -> None:
    with pytest.raises(ValidationError, match="theta takes a unit"):
        EntityMapping.model_validate(
            {
                "id": "x",
                "position": {
                    "x": "$.x",
                    "y": "$.y",
                    "floor": "A1",
                    "theta": {"path": "$.t", "unit": "mm"},
                },
            }
        )


def test_decoding() -> None:
    assert decode(b'{"a": 1}', "json") == {"a": 1}
    assert decode(b"21.5", "text") == "21.5"
    with pytest.raises(MappingError, match="not JSON"):
        decode(b"{nope", "json")
    with pytest.raises(MappingError, match="UTF-8"):
        decode(b"\xff", "text")


# --- storage locations (ADR-0040) ------------------------------------------------------------

STOCK = {
    "slot": "A-03-07-2",
    "status": "2",
    "updated": 1790000000000,
    "stock": [
        {"sku": "SKU-7", "desc": "Bolts M8", "q": "12", "um": "pc", "lot": "L42"},
        {"sku": 1001, "q": 3},
    ],
    "weight": 410.5,
}


def test_a_message_becomes_a_location_s_whole_state() -> None:
    mapping = LocationMapping.model_validate(
        {
            "map": "{site}",
            "code": "$.slot",
            "occupancy": "$.status",
            "occupancy_values": {"0": "empty", "1": "partial", "2": "full"},
            "items": {
                "each": "$.stock[*]",
                "article": "$.sku",
                "description": "$.desc",
                "qty": "$.q",
                "unit": "$.um",
                "lot": "$.lot",
            },
            "attributes": {"weight": "$.weight", "zone": "$.zone"},
            "at": {"path": "$.updated", "unit": "ms"},
        }
    )
    site, entry = mapping.build(context(STOCK, site="wh-1"))
    assert site == "wh-1"
    assert entry.model_dump(exclude_none=True) == {
        "code": "A-03-07-2",
        "occupancy": "full",
        "items": (
            {"article": "SKU-7", "description": "Bolts M8", "qty": 12, "unit": "pc", "lot": "L42"},
            {"article": "1001", "qty": 3},
        ),
        "attributes": {"weight": 410.5},  # what the message lacks is not said
        "at": datetime.fromtimestamp(1790000000, tz=UTC),
    }


def test_items_as_floormesh_takes_them_and_occupancies_said_as_they_are() -> None:
    mapping = LocationMapping.model_validate(
        {"map": "wh", "code": "{slot}", "occupancy": "$.occupancy", "items": "$.items"}
    )
    message = {"occupancy": "blocked", "items": [{"article": "SKU-1", "qty": 2}]}
    _, entry = mapping.build(context(message, slot="B-1"))
    assert (entry.code, entry.occupancy, entry.items[0].article) == ("B-1", "blocked", "SKU-1")
    assert entry.at is None  # as of when it arrives

    _, empty = mapping.build(context({}, slot="B-1"))
    assert (empty.occupancy, empty.items, empty.attributes) == (None, (), {})


@pytest.mark.parametrize(
    ("message", "problem"),
    [
        ({"occupancy": "full"}, "no location code"),
        ({"code": "B-1", "occupancy": "3"}, "occupancy"),
        ({"code": "B-1", "items": "none"}, "items"),
    ],
)
def test_messages_that_cannot_become_a_location_s_state(
    message: dict[str, Any], problem: str
) -> None:
    mapping = LocationMapping.model_validate(
        {"map": "wh", "code": "$.code", "occupancy": "$.occupancy", "items": "$.items"}
    )
    with pytest.raises(MappingError, match=problem):
        mapping.build(context(message))


def test_a_location_s_time_takes_a_unit_of_time() -> None:
    with pytest.raises(ValidationError, match="at takes a unit among"):
        LocationMapping.model_validate(
            {"map": "wh", "code": "$.c", "at": {"path": "$.t", "unit": "m"}}
        )

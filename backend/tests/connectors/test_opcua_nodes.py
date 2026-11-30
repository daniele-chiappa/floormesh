"""Nodes as an `opcua` instance names them, and values as attributes hold them
(ADR-0054)."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum

import pytest
from asyncua import ua

from floormesh.connectors.opcua.config import NodeSpec
from floormesh.connectors.opcua.follow import value_of
from floormesh.connectors.opcua.nodes import NodeNotFoundError, json_value, node_id

NAMESPACES = ["http://opcfoundation.org/UA/", "urn:server", "urn:maker:plc"]


def test_a_node_ids_namespace_uri_becomes_the_servers_index() -> None:
    assert node_id("nsu=urn:maker:plc;s=Press.Count", NAMESPACES) == ua.NodeId.from_string(
        "ns=2;s=Press.Count"
    )
    assert node_id("ns=5;i=1001", NAMESPACES) == ua.NodeId.from_string("ns=5;i=1001")
    assert node_id("i=2258", NAMESPACES) == ua.NodeId.from_string("i=2258")
    with pytest.raises(NodeNotFoundError, match="no namespace 'urn:other'"):
        node_id("nsu=urn:other;i=1", NAMESPACES)


class Mode(IntEnum):
    SETUP = 2


@dataclass
class Reading:
    value: float
    unit: ua.LocalizedText
    raw: bytes


def test_values_as_attributes_hold_them() -> None:
    assert json_value(3) == 3
    assert json_value(2.5) == 2.5
    assert json_value(math.nan) is None
    assert json_value(True) is True
    assert json_value("P-100") == "P-100"
    assert json_value(datetime(2026, 10, 11, 8, tzinfo=UTC)) == "2026-10-11T08:00:00+00:00"
    assert json_value(ua.LocalizedText("Executing", "en")) == "Executing"
    assert json_value(ua.QualifiedName("Press", 2)) == "Press"
    assert json_value(ua.NodeId.from_string("ns=2;s=Press")) == "ns=2;s=Press"
    assert json_value(Mode.SETUP) == 2
    assert json_value(b"\x00\x01") is None
    assert json_value([1, 2.5, "x"]) == [1, 2.5, "x"]
    assert json_value(Reading(1.5, ua.LocalizedText("bar"), b"x")) == {
        "value": 1.5,
        "unit": "bar",
        "raw": None,
    }
    assert json_value([[[[[1]]]]]) == [[[[None]]]]  # four levels, at most


def test_scales_and_enumerations() -> None:
    energy = NodeSpec(attribute="energy", path="E", scale=0.001)
    state = NodeSpec(attribute="state", path="S", values={0: "idle", 1: "running"})  # type: ignore[dict-item]
    on = NodeSpec(attribute="on", path="O", values={True: "on"})  # type: ignore[dict-item]
    assert value_of(energy, 1500, True) == pytest.approx(1.5)
    assert value_of(energy, "n/a", True) == "n/a"
    assert value_of(energy, 1500, False) is None  # not good: removed
    assert value_of(state, 1, True) == "running"
    assert value_of(state, 7, True) == 7  # not listed: as read
    assert value_of(on, True, True) == "on"

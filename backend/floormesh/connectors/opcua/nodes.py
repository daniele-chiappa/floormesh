"""Nodes named as an `opcua` instance writes them, found on the server, and their values
as JSON (ADR-0054).

A node is named by its NodeId with its namespace's URI, `nsu=urn:maker:plc;s=Press.Count`
(or its index, `ns=2;s=Press.Count`, which a server may change from one start to the
next), or by a path of browse names from a node: `Counters/Good`. Values become what
attributes hold: numbers, text, booleans, times (ISO 8601), lists and structures of them.
"""

import math
from collections.abc import Sequence
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Final

from asyncua import ua
from asyncua.client.client import Client
from asyncua.ua.object_ids import ObjectIds
from pydantic import JsonValue

from floormesh.connectors.opcua.config import NODE_ID

MAX_ITEMS: Final = 1000
"""Elements of an array kept, at most."""

MAX_DEPTH: Final = 4
MAX_TEXT: Final = 4096


class NodeNotFoundError(LookupError):
    """A node the instance names is not on the server: the reason, in words."""


def node_id(text: str, namespaces: Sequence[str]) -> ua.NodeId:
    """The NodeId on this server, its namespace's URI made an index."""
    found = NODE_ID.match(text)
    if found is None:
        raise NodeNotFoundError(f"{text!r} is not a NodeId")
    rest = found["id"]
    if found["uri"] is not None:
        try:
            index = list(namespaces).index(found["uri"])
        except ValueError:
            raise NodeNotFoundError(
                f"the server has no namespace {found['uri']!r} (for {text!r})"
            ) from None
        return ua.NodeId.from_string(f"ns={index};{rest}")
    if found["index"] is not None:
        return ua.NodeId.from_string(f"ns={found['index']};{rest}")
    return ua.NodeId.from_string(rest)


class Resolver:
    """Finds the nodes an instance names on one server, remembering what it browsed."""

    def __init__(self, client: Client) -> None:
        self._client = client
        self._namespaces: list[str] | None = None
        self._children: dict[tuple[ua.NodeId, str], ua.NodeId] = {}

    async def namespaces(self) -> list[str]:
        if self._namespaces is None:
            self._namespaces = list(await self._client.get_namespace_array())
        return self._namespaces

    async def node(self, written: str) -> ua.NodeId:
        return node_id(written, await self.namespaces())

    async def path(self, root: ua.NodeId | None, path: str) -> ua.NodeId:
        """The node at the end of a path of browse names from `root` (the Objects folder
        by default); each name matches a child's browse name, whatever its namespace."""
        at = root if root is not None else ua.NodeId.from_string(f"i={ObjectIds.ObjectsFolder}")
        for name in (part for part in path.split("/") if part):
            key = (at, name)
            if key not in self._children:
                self._children.update(await self._browse(at))
            if key not in self._children:
                raise NodeNotFoundError(f"no {name!r} under {at.to_string()} (path {path!r})")
            at = self._children[key]
        return at

    async def _browse(self, parent: ua.NodeId) -> dict[tuple[ua.NodeId, str], ua.NodeId]:
        found: dict[tuple[ua.NodeId, str], ua.NodeId] = {}
        node = self._client.get_node(parent)
        for reference in await node.get_references(
            refs=ObjectIds.HierarchicalReferences, direction=ua.BrowseDirection.Forward
        ):
            found.setdefault((parent, reference.BrowseName.Name), reference.NodeId)
        return found


def json_value(value: Any, depth: int = 0) -> JsonValue:
    """A node's value as an attribute holds it; `None` for what has no JSON form."""
    if value is None or isinstance(value, bool | str):
        return value[:MAX_TEXT] if isinstance(value, str) else value
    if isinstance(value, Enum):
        return json_value(value.value, depth)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, ua.LocalizedText):
        return value.Text
    if isinstance(value, ua.QualifiedName):
        return value.Name
    if isinstance(value, ua.NodeId):
        return value.to_string()
    if isinstance(value, bytes | bytearray):
        return None
    if depth >= MAX_DEPTH:
        return None
    if isinstance(value, list | tuple):
        return [json_value(item, depth + 1) for item in value[:MAX_ITEMS]]
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: json_value(getattr(value, f.name), depth + 1) for f in fields(value)}
    return str(value)[:MAX_TEXT]

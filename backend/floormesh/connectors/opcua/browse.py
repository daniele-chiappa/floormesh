"""Browsing an OPC UA server's address space, for an administrator choosing nodes
(ADR-0054).

A browse opens a session as the instance would (its security, its user, the servers it
trusts), lists the children of one node (the Objects folder by default) and closes it.
Each child comes with its NodeId as an instance writes it, with its namespace's URI;
variables with their data type, their value now, and whether they may be written;
methods as they are. At most `MAX_CHILDREN` children.
"""

from typing import Any, Final, Literal

from asyncua import ua
from asyncua.client.client import Client
from asyncua.ua.attribute_ids import AttributeIds
from asyncua.ua.object_ids import ObjectIdNames, ObjectIds
from pydantic import JsonValue

from floormesh.connectors.opcua.certificates import CertificateStore
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.follow import good
from floormesh.connectors.opcua.nodes import Resolver, json_value
from floormesh.connectors.opcua.session import open_session
from floormesh.core.model import ContractModel

MAX_CHILDREN: Final = 500

type NodeClass = Literal[
    "Object",
    "Variable",
    "Method",
    "ObjectType",
    "VariableType",
    "ReferenceType",
    "DataType",
    "View",
]


class BrowsedNode(ContractModel):
    """A node found browsing: what an administrator needs to choose it. A variable's
    `value` is its value now, as an attribute would hold it (`null` for other nodes: a
    description beside a reference would make the generated type an object)."""

    node: str
    """Its NodeId as an instance writes it: `nsu=<namespace URI>;s=…`."""

    browse_name: str
    display_name: str
    node_class: NodeClass
    data_type: str | None = None
    """A variable's: `Double`, `Int32`, `LocalizedText`…"""

    value: JsonValue

    writable: bool = False
    """A variable FloorMesh's user may write."""


class OpcUaBrowse(ContractModel):
    """The children of a node of an OPC UA server."""

    node: str
    children: tuple[BrowsedNode, ...]
    truncated: bool = False
    """More children than were listed."""


def written(node: ua.NodeId, namespaces: list[str]) -> str:
    """A NodeId as an instance writes it: with its namespace's URI, but for OPC UA's own."""
    text = node.to_string()
    if node.NamespaceIndex == 0:
        return text
    _, _, rest = text.partition(";")
    uri = namespaces[node.NamespaceIndex] if node.NamespaceIndex < len(namespaces) else None
    return f"nsu={uri};{rest}" if uri is not None else text


async def browse(
    config: OpcUaConfig, certificates: CertificateStore, node: str | None
) -> OpcUaBrowse:
    """The children of `node` (the Objects folder without one) on the instance's server."""
    opened = await open_session(config, certificates, name="browse")
    try:
        return await _children(opened.client, node)
    finally:
        await opened.client.disconnect()


async def _children(client: Client, node: str | None) -> OpcUaBrowse:
    resolver = Resolver(client)
    namespaces = await resolver.namespaces()
    parent = (
        await resolver.node(node)
        if node is not None
        else ua.NodeId.from_string(f"i={ObjectIds.ObjectsFolder}")
    )
    references = await client.get_node(parent).get_references(
        refs=ObjectIds.HierarchicalReferences, direction=ua.BrowseDirection.Forward
    )
    listed = references[:MAX_CHILDREN]
    variables = [r.NodeId for r in listed if r.NodeClass == ua.NodeClass.Variable]
    details = await _variables(client, variables)
    children = tuple(
        BrowsedNode(
            node=written(reference.NodeId, namespaces),
            browse_name=str(reference.BrowseName.Name),
            display_name=str(reference.DisplayName.Text or reference.BrowseName.Name),
            node_class=CLASSES.get(reference.NodeClass, "Object"),
            **({"value": None} | details.get(reference.NodeId.to_string(), {})),
        )
        for reference in listed
    )
    return OpcUaBrowse(
        node=written(parent, namespaces), children=children, truncated=len(references) > len(listed)
    )


async def _variables(client: Client, nodes: list[ua.NodeId]) -> dict[str, dict[str, Any]]:
    """Each variable's data type, value and whether it may be written: three requests for
    them all."""
    if not nodes:
        return {}
    variables = [client.get_node(node) for node in nodes]
    values = await client.read_attributes(variables, AttributeIds.Value)
    types = await client.read_attributes(variables, AttributeIds.DataType)
    access = await client.read_attributes(variables, AttributeIds.UserAccessLevel)
    found: dict[str, dict[str, Any]] = {}
    for node, value, data_type, level in zip(nodes, values, types, access, strict=True):
        details: dict[str, Any] = {}
        if good(value.StatusCode) and value.Value is not None:
            details["value"] = json_value(value.Value.Value)
        if good(data_type.StatusCode) and data_type.Value is not None:
            details["data_type"] = type_name(data_type.Value.Value)
        if good(level.StatusCode) and level.Value is not None:
            details["writable"] = bool(int(level.Value.Value) & (1 << ua.AccessLevel.CurrentWrite))
        found[node.to_string()] = details
    return found


def type_name(data_type: Any) -> str | None:
    """A data type's name, for OPC UA's own (`Double`), else its NodeId."""
    if not isinstance(data_type, ua.NodeId):
        return None
    if data_type.NamespaceIndex == 0 and isinstance(data_type.Identifier, int):
        return ObjectIdNames.get(data_type.Identifier, data_type.to_string())
    return data_type.to_string()


CLASSES: Final[dict[ua.NodeClass, NodeClass]] = {
    ua.NodeClass.Object: "Object",
    ua.NodeClass.Variable: "Variable",
    ua.NodeClass.Method: "Method",
    ua.NodeClass.ObjectType: "ObjectType",
    ua.NodeClass.VariableType: "VariableType",
    ua.NodeClass.ReferenceType: "ReferenceType",
    ua.NodeClass.DataType: "DataType",
    ua.NodeClass.View: "View",
}

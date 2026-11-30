"""Machines found as OPC 40001-1 Machinery has them (ADR-0054).

Under `Machines` (at its standard NodeId in the Machinery namespace) each machine is
an object with its `Identification` (OPC 10000-100's nameplate) and, in its
`MachineryBuildingBlocks` (or straight under it), the state machines
`MachineryItemState` and `MachineryOperationMode`. Each machine found becomes a device:
its identification read once, as attributes (`asset_id` from `ProductInstanceUri`,
which links it to its Asset Administration Shell), its item state followed as its
status and its operation mode as its `phase`, and the nodes the instance names for
every machine (paths from the machine) followed too.

States are read from `CurrentState`, whose text FloorMesh asks for in English: the
states' names, as the specification has them.
"""

import re
from typing import Any, Final

from asyncua import ua
from asyncua.client.client import Client
from asyncua.ua.object_ids import ObjectIds
from pydantic import JsonValue

from floormesh.connectors.opcua.config import DeviceSpec, MachinerySpec, NodeSpec, ValueSpec
from floormesh.connectors.opcua.nodes import NodeNotFoundError, Resolver, json_value

MACHINERY: Final = "http://opcfoundation.org/UA/Machinery/"
MACHINES: Final = 1001
"""`Machines`' NodeId in the Machinery namespace (OPC 40001-1, 9.2)."""

ITEM_STATES: Final[dict[str, JsonValue]] = {
    "NotAvailable": "not_available",
    "OutOfService": "out_of_service",
    "NotExecuting": "not_executing",
    "Executing": "executing",
}
"""`MachineryItemState`'s states as statuses."""

OPERATION_MODES: Final[dict[str, JsonValue]] = {
    "None": "none",
    "Maintenance": "maintenance",
    "Setup": "setup",
    "Processing": "processing",
}
"""`MachineryOperationMode`'s states as the `phase` attribute."""

IDENTIFICATION: Final = {
    "ProductInstanceUri": "asset_id",
    "Manufacturer": "manufacturer",
    "Model": "model",
    "SerialNumber": "serial_number",
    "YearOfConstruction": "year_of_construction",
    "ProductCode": "product_code",
}
"""The nameplate's properties read, and the attributes they become."""

BLOCKS: Final = "MachineryBuildingBlocks"
_NOT_IN_IDS: Final = re.compile(r"[^A-Za-z0-9._:-]+")


def entity_id(prefix: str, name: str) -> str:
    """A machine's entity id: its browse name, with what ids cannot hold made `-`."""
    cleaned = _NOT_IN_IDS.sub("-", name).strip("-._:") or "machine"
    return f"{prefix}{cleaned}"[:128]


async def machines(client: Client, resolver: Resolver) -> list[tuple[str, ua.NodeId]]:
    """The machines under `Machines`: their browse names and nodes."""
    namespaces = await resolver.namespaces()
    if MACHINERY not in namespaces:
        raise NodeNotFoundError("the server has no Machinery namespace (OPC 40001-1)")
    folder = client.get_node(f"ns={namespaces.index(MACHINERY)};i={MACHINES}")
    found = []
    for reference in await folder.get_references(
        refs=ObjectIds.HierarchicalReferences, direction=ua.BrowseDirection.Forward
    ):
        if reference.NodeClass == ua.NodeClass.Object:
            found.append((str(reference.BrowseName.Name), reference.NodeId))
    return found


async def identification(client: Client, resolver: Resolver, machine: ua.NodeId) -> dict[str, Any]:
    """A machine's nameplate, as attributes; `{}` when it has none."""
    try:
        plate = await resolver.path(machine, "Identification")
    except NodeNotFoundError:
        return {}
    attributes: dict[str, Any] = {}
    for reference in await client.get_node(plate).get_references(
        refs=ObjectIds.HasProperty, direction=ua.BrowseDirection.Forward
    ):
        name = IDENTIFICATION.get(str(reference.BrowseName.Name))
        if name is None:
            continue
        value = json_value(await client.get_node(reference.NodeId).read_value())
        if value not in (None, ""):
            attributes[name] = value
    return attributes


async def state_path(resolver: Resolver, machine: ua.NodeId, state: str) -> str | None:
    """Where a machine's state machine's `CurrentState` is: in its building blocks, or
    straight under it; `None` without one."""
    for path in (f"{BLOCKS}/{state}/CurrentState", f"{state}/CurrentState"):
        try:
            await resolver.path(machine, path)
        except NodeNotFoundError:
            continue
        return path
    return None


async def devices(client: Client, resolver: Resolver, spec: MachinerySpec) -> list[DeviceSpec]:
    """A device for each machine found, as the instance's `machinery` says."""
    found = []
    for name, node in await machines(client, resolver):
        plate = await identification(client, resolver, node)
        item = await state_path(resolver, node, "MachineryItemState")
        mode = await state_path(resolver, node, "MachineryOperationMode")
        nodes: list[NodeSpec] = list(spec.nodes)
        if mode is not None:
            nodes.append(NodeSpec(attribute="phase", path=mode, values=OPERATION_MODES))
        status = ValueSpec(path=item, values=ITEM_STATES) if item is not None else None
        position = spec.positions.get(name)
        found.append(
            DeviceSpec.model_construct(  # made of what the server says: nothing to check
                id=entity_id(spec.prefix, name),
                kind=spec.kind,
                root=node.to_string(),
                nodes=tuple(nodes),
                status=status,
                attributes={**plate, **spec.attributes},
                commands=spec.commands,
                floor=position.floor if position is not None else None,
                at=position.at if position is not None else None,
            )
        )
    return found

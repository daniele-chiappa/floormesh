"""What an `opcua` instance follows: its devices' nodes, by subscription or read every
`every`, turned into patches (ADR-0054).

The nodes are found once a session is open (`resolve`). One subscription holds them
all: the server samples each node as often as its `sampling` says (an absolute
`deadband` for numbers) and sends what changed every `publishing`. With `every`, the
nodes are read that often instead; a server that refuses subscriptions is read every 10
seconds. Changes are gathered while they come and patched in one patch a device, as soon
as none is waiting.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final

from asyncua import ua
from asyncua.client.client import Client
from asyncua.common.subscription import DataChangeEvent, StatusChangeEvent
from asyncua.ua.attribute_ids import AttributeIds
from asyncua.ua.uaerrors import UaStatusCodeError
from pydantic import JsonValue

from floormesh.connectors.opcua import machinery
from floormesh.connectors.opcua.config import DeviceSpec, OpcUaConfig, ValueSpec
from floormesh.connectors.opcua.nodes import NodeNotFoundError, Resolver, json_value

CHUNK: Final = 500
"""Monitored items created, or values read, in one request."""

FALLBACK_EVERY: Final = timedelta(seconds=10)
"""How often a server that refuses subscriptions is read."""


@dataclass(frozen=True, slots=True)
class Followed:
    """A node found, and where its value goes: an attribute, or the status (`None`)."""

    device: DeviceSpec
    attribute: str | None
    spec: ValueSpec
    node: ua.NodeId


def good(status: ua.StatusCode | None) -> bool:
    """A value without a status is good, as OPC UA has it."""
    return status is None or status.is_good()


def value_of(spec: ValueSpec, raw: Any, usable: bool) -> JsonValue:
    """What an attribute gets from a node's value: `None` (the attribute removed) when
    the server says the value is not good."""
    if not usable:
        return None
    value = json_value(raw)
    if spec.values is not None and isinstance(value, bool | int | float | str):
        key = str(value).lower() if isinstance(value, bool) else str(value)
        return spec.values.get(key, value)
    if spec.scale is not None and isinstance(value, int | float) and not isinstance(value, bool):
        return value * spec.scale
    return value


async def resolve(
    client: Client, config: OpcUaConfig, warn: Callable[..., None]
) -> tuple[list[DeviceSpec], list[Followed]]:
    """The devices, those written and the machines found (`machinery`), and their nodes
    found on the server; the nodes that are not are told of, and left out."""
    resolver = Resolver(client)
    devices = list(config.devices)
    if config.machinery is not None:
        written = {device.id for device in devices}
        try:
            for machine in await machinery.devices(client, resolver, config.machinery):
                if machine.id in written:
                    warn("a machine has the id of a device written: left out", device=machine.id)
                    continue
                devices.append(machine)
        except NodeNotFoundError as error:
            warn("no machines found", why=str(error))
    found: list[Followed] = []
    for device in devices:
        root = None
        if device.root is not None:
            try:
                root = await resolver.node(device.root)
            except NodeNotFoundError as error:
                warn(
                    "device's root not found: its nodes are not read",
                    device=device.id,
                    why=str(error),
                )
                continue
        named: list[tuple[str | None, ValueSpec]] = [(v.attribute, v) for v in device.nodes]
        if device.status is not None:
            named.append((None, device.status))
        for attribute, spec in named:
            try:
                if spec.node is not None:
                    node = await resolver.node(spec.node)
                else:  # a path, the config says
                    node = await resolver.path(root, spec.path or "")
            except NodeNotFoundError as error:
                warn(
                    "node not found",
                    device=device.id,
                    attribute=attribute or "status",
                    why=str(error),
                )
                continue
            found.append(Followed(device, attribute, spec, node))
    return devices, found


class Gathered:
    """Changes waiting to be patched, by device."""

    def __init__(self) -> None:
        self.attributes: dict[str, dict[str, JsonValue]] = {}
        self.status: dict[str, str | None] = {}

    def take(self, followed: Followed, raw: Any, usable: bool) -> None:
        value = value_of(followed.spec, raw, usable)
        device = followed.device.id
        if followed.attribute is None:
            self.status[device] = None if value is None else str(value)[:64]
        else:
            self.attributes.setdefault(device, {})[followed.attribute] = value

    def drain(self) -> list[tuple[str, dict[str, Any]]]:
        """Each device's patch fields, and nothing left waiting."""
        devices = list(dict.fromkeys([*self.attributes, *self.status]))
        fields = []
        for device in devices:
            patch: dict[str, Any] = {}
            if device in self.attributes:
                patch["attributes"] = self.attributes[device]
            if device in self.status:
                patch["status"] = self.status[device]
            fields.append((device, patch))
        self.attributes, self.status = {}, {}
        return fields


def monitored_item(
    followed: Followed, handle: int, config: OpcUaConfig
) -> ua.MonitoredItemCreateRequest:
    target = ua.ReadValueId()
    target.NodeId = followed.node
    target.AttributeId = AttributeIds.Value
    parameters = ua.MonitoringParameters()
    parameters.ClientHandle = handle
    sampling = followed.spec.sampling or config.sampling
    parameters.SamplingInterval = sampling.total_seconds() * 1000
    parameters.QueueSize = 1
    parameters.DiscardOldest = True
    if followed.spec.deadband is not None:
        change = ua.DataChangeFilter()
        change.Trigger = ua.DataChangeTrigger.StatusValue
        change.DeadbandType = 1  # absolute
        change.DeadbandValue = followed.spec.deadband
        parameters.Filter = change
    request = ua.MonitoredItemCreateRequest()
    request.ItemToMonitor = target
    request.MonitoringMode = ua.MonitoringMode.Reporting
    request.RequestedParameters = parameters
    return request


class SubscriptionRefusedError(Exception):
    """The server takes no subscription: its values are read instead."""


async def subscribe(
    client: Client,
    config: OpcUaConfig,
    followed: Sequence[Followed],
    gathered: Gathered,
    flush: Callable[[], None],
    warn: Callable[..., None],
) -> None:
    """Follow the nodes by subscription until the connection ends (or the server ends the
    subscription: `ConnectionError`). `SubscriptionRefusedError` when there is none."""
    try:
        subscription = await client.create_subscription(
            config.publishing.total_seconds() * 1000, handler=None, queue_maxsize=10_000
        )
    except UaStatusCodeError as error:
        raise SubscriptionRefusedError(type(error).__name__) from error
    by_handle = {handle: item for handle, item in enumerate(followed, start=1)}
    requests = [monitored_item(item, handle, config) for handle, item in by_handle.items()]
    for start in range(0, len(requests), CHUNK):
        results = await subscription.create_monitored_items(requests[start : start + CHUNK])
        for request, result in zip(requests[start : start + CHUNK], results, strict=True):
            if isinstance(result, ua.StatusCode):
                item = by_handle[request.RequestedParameters.ClientHandle]
                warn(
                    "node not followed",
                    device=item.device.id,
                    attribute=item.attribute or "status",
                    why=result.name,
                )
    loop = asyncio.get_running_loop()
    waiting = False

    def flushed() -> None:
        nonlocal waiting
        waiting = False
        flush()

    async for event in subscription:
        if isinstance(event, DataChangeEvent):
            handle = event.data.subscription_data.client_handle
            changed = by_handle.get(handle) if handle is not None else None
            if changed is None:
                continue
            value = event.data.monitored_item.Value
            gathered.take(changed, event.value, value is None or good(value.StatusCode))
            if not waiting:  # once the queue is empty: every change waiting in one patch
                waiting = True
                loop.call_soon(flushed)
        elif isinstance(event, StatusChangeEvent) and not event.notification.Status.is_good():
            raise ConnectionError(
                f"the server ended the subscription ({event.notification.Status.name})"
            )


async def read_every(
    client: Client,
    every: timedelta,
    followed: Sequence[Followed],
    gathered: Gathered,
    flush: Callable[[], None],
    clock: Callable[[], Any],
) -> None:
    """Read the nodes every `every`, until the connection ends."""
    nodes = [client.get_node(item.node) for item in followed]
    while True:
        began = clock()
        for start in range(0, len(nodes), CHUNK):
            values = await client.read_attributes(nodes[start : start + CHUNK])
            for item, value in zip(followed[start : start + CHUNK], values, strict=True):
                raw = value.Value.Value if value.Value is not None else None
                gathered.take(item, raw, good(value.StatusCode))
        flush()
        spent = (clock() - began).total_seconds()
        await asyncio.sleep(max(0.0, every.total_seconds() - spent))

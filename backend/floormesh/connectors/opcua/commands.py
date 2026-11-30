"""Commands to an OPC UA server's devices: the methods an instance declares, called, and
the variables it declares, written (ADR-0054, ADR-0025).

A command is declared by name on a device (or on every machine, with `machinery`): a
method by its path from the device's root (`Program/Load`: the method `Load` of the
object `Program`), with the action's arguments it takes, in order; or a variable by its
path, with the action's argument written into it. Arguments and values take the data
types the server declares for them. Nothing an instance does not declare is called or
written.
"""

from typing import Any, Final

from asyncua import ua
from asyncua.client.client import Client
from pydantic import JsonValue

from floormesh.connectors.base import CommandOutcome
from floormesh.connectors.opcua.config import CommandSpec
from floormesh.connectors.opcua.nodes import NodeNotFoundError, Resolver, json_value

MAX_TOLD: Final = 200
"""Characters of what a method gave back, told with its outcome."""

INTEGERS: Final = frozenset(
    {
        ua.VariantType.SByte,
        ua.VariantType.Byte,
        ua.VariantType.Int16,
        ua.VariantType.UInt16,
        ua.VariantType.Int32,
        ua.VariantType.UInt32,
        ua.VariantType.Int64,
        ua.VariantType.UInt64,
    }
)


def variant_type(data_type: Any) -> ua.VariantType | None:
    """The variant type of one of OPC UA's built-in data types (`i=1` to `i=25`)."""
    if (
        isinstance(data_type, ua.NodeId)
        and data_type.NamespaceIndex == 0
        and isinstance(data_type.Identifier, int)
        and 1 <= data_type.Identifier <= 25
    ):
        return ua.VariantType(data_type.Identifier)
    return None


def variant(value: JsonValue, kind: ua.VariantType | None) -> ua.Variant:
    """A value as the server's data type has it: whole numbers for integers, numbers for
    floats, text for strings."""
    if kind is None:
        return ua.Variant(value)
    if kind in INTEGERS and isinstance(value, float) and value.is_integer():
        value = int(value)
    elif kind in (ua.VariantType.Float, ua.VariantType.Double) and isinstance(value, int):
        value = float(value)
    elif kind == ua.VariantType.String and value is not None and not isinstance(value, str):
        value = str(value)
    elif kind == ua.VariantType.LocalizedText and isinstance(value, str):
        return ua.Variant(ua.LocalizedText(value), kind)
    return ua.Variant(value, kind)


async def carry_out(
    client: Client,
    resolver: Resolver,
    root: ua.NodeId | None,
    spec: CommandSpec,
    args: dict[str, JsonValue],
) -> tuple[CommandOutcome, str | None]:
    """Call the method, or write the variable, the command declares; raise
    `NodeNotFoundError` (or the server's status) when it cannot be."""
    if spec.method is not None:
        return await _call(client, resolver, root, spec.method, spec.args, args)
    if spec.write is None:
        return "refused", f"the command {spec.name!r} neither calls nor writes"
    variable = client.get_node(await resolver.path(root, spec.write))
    kind = variant_type(await variable.read_data_type())
    await variable.write_value(ua.DataValue(variant(args.get(spec.value), kind)))
    return "done", None


async def _call(
    client: Client,
    resolver: Resolver,
    root: ua.NodeId | None,
    path: str,
    fields: tuple[str, ...],
    args: dict[str, JsonValue],
) -> tuple[CommandOutcome, str | None]:
    owner_path, _, name = path.rpartition("/")
    owner = await resolver.path(root, owner_path) if owner_path else root
    if owner is None:
        raise NodeNotFoundError(f"the method {path!r} needs an object: a path to it")
    method = await resolver.path(owner, name)
    try:
        inputs = await resolver.path(method, "InputArguments")
    except NodeNotFoundError:
        declared: list[Any] = []
    else:
        declared = list(await client.get_node(inputs).read_value() or [])
    values = [args.get(field) for field in fields]
    if len(values) != len(declared):
        return "refused", f"the method takes {len(declared)} argument(s), {len(values)} given"
    variants = [
        variant(value, variant_type(argument.DataType))
        for value, argument in zip(values, declared, strict=True)
    ]
    given = await client.get_node(owner).call_method(method, *variants)
    if given is None or given == []:
        return "done", None
    return "done", str(json_value(given))[:MAX_TOLD]

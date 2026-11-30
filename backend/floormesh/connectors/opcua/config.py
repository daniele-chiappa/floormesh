"""An `opcua` instance's config: one server, how to reach it and whom to trust, and the
devices whose nodes it follows (ADR-0054)."""

import math
import re
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    JsonValue,
    SecretStr,
    field_validator,
    model_validator,
)

from floormesh.connectors.base import ConnectorConfig
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, FloorId, Identifier, Kind

type SecurityMode = Literal["none", "sign", "sign_and_encrypt"]
type PolicyName = Literal["Aes256_Sha256_RsaPss", "Aes128_Sha256_RsaOaep", "Basic256Sha256"]

POLICIES: Final[tuple[PolicyName, ...]] = (
    "Aes256_Sha256_RsaPss",
    "Aes128_Sha256_RsaOaep",
    "Basic256Sha256",
)
"""The current security policies, strongest first; the deprecated ones are refused."""

_HEX: Final = re.compile(r"^[0-9A-F]{64}$")
NODE_ID: Final = re.compile(
    r"^(?:nsu=(?P<uri>[^;]+);|ns=(?P<index>\d+);)?(?P<id>i=\d+|s=.+|g=[0-9A-Fa-f-]{36}|b=.+)$"
)
"""A NodeId as an instance writes it: its namespace's URI (or index), then its id."""


def _thumbprint(value: object) -> object:
    """`ab:cd:…`, `ABCD…`, `sha256:…`: as `AB:CD:…`."""
    if not isinstance(value, str):
        return value
    text = value.strip().upper().removeprefix("SHA256:").replace(":", "").replace(" ", "")
    if not _HEX.match(text):
        raise ValueError("a SHA-256 thumbprint is 64 hexadecimal digits (`AB:CD:…`)")
    return ":".join(text[i : i + 2] for i in range(0, len(text), 2))


def _node_id(text: str) -> str:
    text = text.strip()
    if not NODE_ID.match(text):
        raise ValueError(
            f"{text!r} is not a NodeId: `nsu=<namespace URI>;s=<name>` (or `i=`, `g=`, `b=`)"
        )
    return text


def _keys_as_text(value: object) -> object:
    """YAML's `0:` and `true:` keys as text: values read are looked up as text."""
    if isinstance(value, dict):
        return {(str(k).lower() if isinstance(k, bool) else str(k)): v for k, v in value.items()}
    return value


Thumbprint = Annotated[str, BeforeValidator(_thumbprint)]
NodeIdText = Annotated[str, AfterValidator(_node_id)]


class ValueSpec(ConnectorConfig):
    """Where a value is on the server, and how it is read."""

    node: NodeIdText | None = None
    """Its NodeId, with its namespace's URI: `nsu=urn:maker:plc;s=Press.Count`."""

    path: str | None = Field(default=None, min_length=1, max_length=1024)
    """Browse names from the device's `root` (the Objects folder by default), whatever
    their namespace: `Counters/Good`."""

    scale: float | None = None
    """What a number read is multiplied by (`0.001` for Wh read as kWh)."""

    values: Annotated[dict[str, JsonValue] | None, BeforeValidator(_keys_as_text)] = None
    """What each value read means: `{0: idle, 1: running}`. One not listed is kept."""

    deadband: float | None = Field(default=None, gt=0)
    """A number that changes by less is not sent again (absolute)."""

    sampling: Duration | None = None
    """How often the server samples it; the instance's `sampling` by default."""

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if (self.node is None) == (self.path is None):
            raise ValueError("a value is at a `node` or at a `path`, one of them")
        if self.scale is not None and (not math.isfinite(self.scale) or self.scale == 0):
            raise ValueError("`scale` is a number other than 0")
        if self.scale is not None and self.values is not None:
            raise ValueError("`scale` or `values`, not both")
        return self


class CommandSpec(ConnectorConfig):
    """A command a widget's action may send to a device (ADR-0025): a method called, or a
    variable written. Nothing else is called or written."""

    name: Identifier
    """As the action says it: `command: {name: reset}`."""

    method: str | None = Field(default=None, min_length=1, max_length=1024)
    """The method's path from the device's root: `ResetCounters`, `Program/Load` (the
    method `Load` of the object `Program`)."""

    args: tuple[Identifier, ...] = Field(default=(), max_length=20)
    """The action's arguments the method takes, in its order."""

    write: str | None = Field(default=None, min_length=1, max_length=1024)
    """The variable's path from the device's root."""

    value: Identifier = "value"
    """The action's argument written into the variable."""

    timeout: float = Field(default=10.0, gt=0, le=120)
    """Seconds before the command is `timed_out`."""

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.method is None) == (self.write is None):
            raise ValueError(f"command {self.name!r} calls a `method` or does a `write`, one")
        if self.write is not None and self.args:
            raise ValueError(f"command {self.name!r}: `args` are a method's; a write has `value`")
        return self


def _unique_commands(commands: tuple["CommandSpec", ...], whose: str) -> None:
    names = [command.name for command in commands]
    if len(set(names)) != len(names):
        raise ValueError(f"{whose}: commands with the same name")


class NodeSpec(ValueSpec):
    """A value that becomes an attribute."""

    attribute: Identifier


class DeviceSpec(ConnectorConfig):
    id: Identifier
    """Its entity's id."""

    kind: Kind = "machine"
    root: NodeIdText | None = None
    """The node its `path`s start from; the Objects folder by default."""

    nodes: tuple[NodeSpec, ...] = Field(default=(), max_length=500)
    status: ValueSpec | None = None
    """The node its status is read from; `ok` while connected, without one."""

    commands: tuple[CommandSpec, ...] = Field(default=(), max_length=50)
    """What widgets' actions may have it do."""

    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """Set as they are: `asset_id`, what it measures."""

    floor: FloorId | None = None
    at: Vec2 | None = None
    """Where it is on `floor`; without it, people place it (`manual_positions`)."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.nodes and self.status is None:
            raise ValueError(f"device {self.id!r} reads nothing: `nodes` or `status`")
        names = [node.attribute for node in self.nodes]
        if len(set(names)) != len(names):
            raise ValueError(f"device {self.id!r}: attributes read twice")
        if (self.at is None) != (self.floor is None):
            raise ValueError(f"device {self.id!r}: `at` and `floor` go together")
        _unique_commands(self.commands, f"device {self.id!r}")
        return self


class Placed(ConnectorConfig):
    floor: FloorId
    at: Vec2


def _switched_on(value: object) -> object:
    """`machinery: true` is `machinery: {}`; `false`, none."""
    if value is True:
        return {}
    return None if value is False else value


class MachinerySpec(ConnectorConfig):
    """The machines a server has as OPC 40001-1 Machinery has them, each an entity."""

    kind: Kind = "machine"
    prefix: str = Field(default="", max_length=32, pattern=r"^[A-Za-z0-9._:-]*$")
    """Before each machine's browse name, in its entity's id."""

    nodes: tuple[NodeSpec, ...] = Field(default=(), max_length=200)
    """More nodes of every machine, by paths from it: `Counters/Pieces`."""

    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """Set on every machine, as they are."""

    positions: dict[str, Placed] = Field(default_factory=dict)
    """Where machines are, by their browse names; people place the others."""

    commands: tuple[CommandSpec, ...] = Field(default=(), max_length=50)
    """What widgets' actions may have every machine do: paths from the machine."""

    @model_validator(mode="after")
    def _paths(self) -> Self:
        if any(node.node is not None for node in self.nodes):
            raise ValueError("a machine's `nodes` are paths from it, not NodeIds")
        names = [node.attribute for node in self.nodes]
        if len(set(names)) != len(names):
            raise ValueError("machinery: attributes read twice")
        _unique_commands(self.commands, "machinery")
        return self


class OpcUaConfig(ConnectorConfig):
    endpoint: str = Field(min_length=1, max_length=2048)
    """The server's endpoint URL: `opc.tcp://host:4840/path`."""

    security: SecurityMode = "sign_and_encrypt"
    """`none` only for a server that cannot do better: the health says so."""

    policy: PolicyName | None = None
    """The security policy; by default the strongest the server offers."""

    trusted: tuple[Thumbprint, ...] = ()
    """The SHA-256 thumbprints of the server certificates accepted. A server whose
    certificate is not here (nor in `trusted_files`) is not connected to (with security)."""

    trusted_files: tuple[Path, ...] = Field(default=(), max_length=100)
    """Server certificates accepted as files (DER or PEM): a trust list an administrator
    keeps on disk. Read at each connection; a file missing or unreadable accepts nothing."""

    username: str | None = Field(default=None, min_length=1, max_length=256)
    password: SecretStr | None = None
    user_certificate_file: Path | None = None
    """A user certificate (PEM or DER), with `user_key_file`: the user is the certificate."""

    user_key_file: Path | None = None

    certificate_file: Path | None = None
    """FloorMesh's own certificate for this instance, with `key_file`, when the site
    issues them; otherwise the one the server makes and keeps."""

    key_file: Path | None = None

    timeout: float = Field(default=5.0, gt=0, le=60)
    """Seconds to connect, and for each request."""

    devices: tuple[DeviceSpec, ...] = Field(default=(), max_length=2000)
    sampling: Duration = timedelta(seconds=1)
    """How often the server samples each node, unless the node says otherwise."""

    publishing: Duration = timedelta(seconds=1)
    """How often the server sends what changed."""

    every: Duration | None = None
    """Read the nodes this often instead of subscribing to them; servers that refuse
    subscriptions are read every 10 s without it."""

    machinery: Annotated[MachinerySpec | None, BeforeValidator(_switched_on)] = None
    """The server's machines, found under `Machines` (OPC 40001-1): `true`, or how."""

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, endpoint: str) -> str:
        parts = urlsplit(endpoint)
        if parts.scheme != "opc.tcp" or not parts.hostname:
            raise ValueError("an endpoint is `opc.tcp://host:port/path`")
        if "@" in parts.netloc:
            raise ValueError(
                "no user in the endpoint: `username` and `password` (a secret reference)"
            )
        return endpoint

    @field_validator("publishing")
    @classmethod
    def _publishing(cls, publishing: timedelta) -> timedelta:
        if publishing < timedelta(milliseconds=100):
            raise ValueError("`publishing` is 100 ms at least")
        return publishing

    @field_validator("every")
    @classmethod
    def _every(cls, every: timedelta | None) -> timedelta | None:
        if every is not None and every < timedelta(seconds=1):
            raise ValueError("`every` is a second at least")
        return every

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.security == "none" and self.policy is not None:
            raise ValueError("`policy` needs `security` other than none")
        if (self.username is None) != (self.password is None):
            raise ValueError("`username` and `password` go together")
        if (self.user_certificate_file is None) != (self.user_key_file is None):
            raise ValueError("`user_certificate_file` and `user_key_file` go together")
        if self.username is not None and self.user_certificate_file is not None:
            raise ValueError("the user is a name and a password or a certificate, not both")
        if self.user_certificate_file is not None and self.security == "none":
            raise ValueError("a user certificate needs security")
        if (self.certificate_file is None) != (self.key_file is None):
            raise ValueError("`certificate_file` and `key_file` go together")
        ids = [device.id for device in self.devices]
        if len(set(ids)) != len(ids):
            raise ValueError("device ids must be unique")
        return self

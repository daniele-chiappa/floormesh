"""An OPC UA server for tests (asyncua's): its security policies, its users, the
client certificates it refuses, and presses in a plant's namespace."""

import socket
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache
from typing import Any, Final

from asyncua import ua
from asyncua.common.node import Node
from asyncua.common.utils import ServiceError
from asyncua.crypto import cert_gen
from asyncua.crypto.permission_rules import User, UserRole
from asyncua.server.server import Server
from asyncua.server.user_managers import UserManager
from asyncua.ua.status_codes import StatusCodes
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

from floormesh.connectors.opcua.certificates import thumbprint
from floormesh.core.types import utc_now

SERVER_URI: Final = "urn:floormesh:test-server"
ALL_POLICIES: Final = (
    ua.SecurityPolicyType.NoSecurity,
    ua.SecurityPolicyType.Basic256Sha256_Sign,
    ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt,
    ua.SecurityPolicyType.Aes128Sha256RsaOaep_SignAndEncrypt,
)


@dataclass(frozen=True, slots=True)
class ServerKey:
    certificate: bytes
    """DER."""

    key: bytes
    """PEM."""

    @property
    def sha256(self) -> str:
        return thumbprint(self.certificate)


@cache
def server_key(name: str = "test") -> ServerKey:
    """A server certificate, made once a run (RSA keys take a while)."""
    key = cert_gen.generate_private_key()
    certificate = cert_gen.generate_self_signed_app_certificate(
        key,
        f"FloorMesh {name} server",
        {},
        [x509.UniformResourceIdentifier(SERVER_URI), x509.DNSName("localhost")],
        [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH],
        days=30,
    )
    return ServerKey(
        certificate.public_bytes(serialization.Encoding.DER),
        cert_gen.dump_private_key_as_pem(key),
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@dataclass
class UaServer:
    server: Server
    endpoint: str
    key: ServerKey
    refused: set[str] = field(default_factory=set)
    """SHA-256 thumbprints of the client certificates the server does not trust."""

    clients: list[str] = field(default_factory=list)
    """The application URIs of the clients that opened a session."""


class _Users(UserManager):
    def __init__(self, users: dict[str, str], anonymous: bool) -> None:
        self._users = users
        self._anonymous = anonymous

    def get_user(
        self,
        iserver: Any,
        username: str | None = None,
        password: str | None = None,
        certificate: Any = None,
    ) -> User | None:
        del iserver
        if username is not None:  # a name first: `certificate` is the client's, then
            ok = self._users.get(username) == password
            return User(role=UserRole.User, name=username) if ok else None
        if certificate is not None:
            return User(role=UserRole.User, name="certificate")
        return User(role=UserRole.Anonymous) if self._anonymous else None


@asynccontextmanager
async def opcua_server(
    *,
    policies: Sequence[ua.SecurityPolicyType] = ALL_POLICIES,
    users: dict[str, str] | None = None,
    anonymous: bool = True,
    key: ServerKey | None = None,
    port: int | None = None,
) -> AsyncIterator[UaServer]:
    key = key or server_key()
    server = Server(user_manager=_Users(users or {}, anonymous))
    await server.init()
    endpoint = f"opc.tcp://127.0.0.1:{port or free_port()}/floormesh-test/"
    server.set_endpoint(endpoint)
    server.set_server_name("FloorMesh test server")
    await server.set_application_uri(SERVER_URI)
    await server.load_certificate(key.certificate, format="der")
    await server.load_private_key(key.key, format="pem")
    server.set_security_policy(list(policies))
    tokens: list[type] = [ua.UserNameIdentityToken, ua.X509IdentityToken]
    server.set_identity_tokens([ua.AnonymousIdentityToken, *tokens] if anonymous else tokens)
    test = UaServer(server, endpoint, key)

    async def validate(certificate: x509.Certificate, app: ua.ApplicationDescription) -> None:
        der = certificate.public_bytes(serialization.Encoding.DER)
        if thumbprint(der) in test.refused:
            raise ServiceError(StatusCodes.BadCertificateUntrusted)
        if certificate.not_valid_before_utc > utc_now() + timedelta(minutes=1):
            raise ServiceError(StatusCodes.BadCertificateTimeInvalid)
        test.clients.append(app.ApplicationUri)

    server.set_certificate_validator(validate)
    await server.start()
    try:
        yield test
    finally:
        await server.stop()


PLANT_NS: Final = "urn:floormesh:test:plant"


@dataclass
class Press:
    """A press on the test server: its variables, to change from a test."""

    pieces: Node
    temperature: Node
    energy: Node
    program: Node
    state: Node

    async def reset(self) -> None:
        await self.pieces.write_value(ua.Variant(0, ua.VariantType.Int32))
        await self.temperature.write_value(20.0)
        await self.energy.write_value(1500.0)
        await self.program.write_value("P-100")
        await self.state.write_value(ua.Variant(0, ua.VariantType.Int32))


async def add_press(test: UaServer, name: str) -> Press:
    """A press under the Objects folder, in the plant's namespace: `<name>.Pieces` (Int32),
    `Temperature` (°C), `Energy` (Wh), `Program` and `State` (0 idle, 1 running, 2 fault)."""
    index = await test.server.register_namespace(PLANT_NS)
    objects = test.server.get_objects_node()
    machine = await objects.add_object(f"ns={index};s={name}", f"{index}:{name}")

    async def variable(part: str, value: Any, kind: ua.VariantType) -> Node:
        node = await machine.add_variable(
            f"ns={index};s={name}.{part}", f"{index}:{part}", ua.Variant(value, kind)
        )
        await node.set_writable()
        return node

    return Press(
        pieces=await variable("Pieces", 0, ua.VariantType.Int32),
        temperature=await variable("Temperature", 20.0, ua.VariantType.Double),
        energy=await variable("Energy", 1500.0, ua.VariantType.Double),
        program=await variable("Program", "P-100", ua.VariantType.String),
        state=await variable("State", 0, ua.VariantType.Int32),
    )

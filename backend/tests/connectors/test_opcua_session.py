"""The `opcua` connector's sessions (ADR-0054): security, whom it trusts, who refuses it,
against asyncua's server."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.definitions import build_config
from floormesh.connectors.opcua.certificates import MemoryCertificates, make_certificate
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.connectors.opcua.session import OpcUaError, UntrustedServerError, open_session
from floormesh.connectors.probe import probe
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.core.bus import EventBus
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from tests.connectors.opcua_support import UaServer, free_port, opcua_server

pytestmark = pytest.mark.asyncio(loop_scope="module")

CERTIFICATES = MemoryCertificates("floormesh-test")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def server() -> AsyncIterator[UaServer]:
    async with opcua_server(users={"operator": "s3cret"}) as running:
        yield running


def config(server: UaServer, **fields: Any) -> OpcUaConfig:
    return OpcUaConfig.model_validate({"endpoint": server.endpoint, **fields})


def trusting(server: UaServer, **fields: Any) -> OpcUaConfig:
    return config(server, trusted=[server.key.sha256], **fields)


def context() -> ConnectorContext:
    bus = EventBus()
    return ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now),
        bus=bus,
        clock=utc_now,
        certificates=CERTIFICATES,
    )


async def opened_security(cfg: OpcUaConfig) -> str:
    opened = await open_session(cfg, CERTIFICATES, name="test")
    try:
        return opened.security
    finally:
        await opened.client.disconnect()


async def test_without_security_nothing_is_trusted_nor_refused(server: UaServer) -> None:
    assert await opened_security(config(server, security="none")) == "none"


async def test_a_server_not_trusted_is_not_connected_to(server: UaServer) -> None:
    sessions = len(server.clients)
    with pytest.raises(UntrustedServerError) as caught:
        await open_session(config(server), CERTIFICATES, name="test")
    assert caught.value.sha256 == server.key.sha256
    assert server.key.sha256 in str(caught.value)
    assert "FloorMesh test server" in str(caught.value)
    assert "add it to `trusted`" in str(caught.value)
    assert len(server.clients) == sessions  # no session asked


async def test_trusted_as_files(server: UaServer, tmp_path: Path) -> None:
    """A trust list kept on disk: DER or PEM, read at each connection; a file missing, or
    not a certificate, accepts nothing."""
    der = tmp_path / "server.der"
    der.write_bytes(server.key.certificate)
    pem = tmp_path / "server.pem"
    pem.write_bytes(
        x509.load_der_x509_certificate(server.key.certificate).public_bytes(
            serialization.Encoding.PEM
        )
    )
    junk = tmp_path / "junk.der"
    junk.write_bytes(b"not a certificate")
    assert (await opened_security(config(server, trusted_files=[der]))).startswith("sign_and")
    both = config(server, trusted_files=[tmp_path / "gone.der", junk, pem])
    assert (await opened_security(both)).startswith("sign_and_encrypt")
    with pytest.raises(UntrustedServerError):
        await open_session(config(server, trusted_files=[tmp_path / "gone.der", junk]),
                           CERTIFICATES, name="test")  # fmt: skip


async def test_trusted_with_the_strongest_policy_the_server_offers(server: UaServer) -> None:
    assert await opened_security(trusting(server)) == "sign_and_encrypt Aes128_Sha256_RsaOaep"
    own = await CERTIFICATES.certificate()
    assert server.clients[-1] == own.application_uri
    named = trusting(server, policy="Basic256Sha256")
    assert await opened_security(named) == "sign_and_encrypt Basic256Sha256"
    assert await opened_security(trusting(server, security="sign")) == "sign Basic256Sha256"


async def test_a_policy_the_server_does_not_offer(server: UaServer) -> None:
    with pytest.raises(OpcUaError) as caught:
        await opened_security(trusting(server, policy="Aes256_Sha256_RsaPss"))
    message = str(caught.value)
    assert "no endpoint in sign_and_encrypt with Aes256_Sha256_RsaPss" in message
    assert "sign_and_encrypt Basic256Sha256" in message
    assert "none None" in message


async def test_a_server_that_does_not_trust_floormesh(server: UaServer) -> None:
    own = await CERTIFICATES.certificate()
    server.refused.add(own.info(kept=False).sha256)
    try:
        with pytest.raises(OpcUaError) as caught:
            await opened_security(trusting(server))
    finally:
        server.refused.clear()
    assert "the server refused FloorMesh's certificate (BadCertificateUntrusted)" in str(
        caught.value
    )
    assert "Download it from the Connectors page" in str(caught.value)


async def test_users(server: UaServer) -> None:
    written = trusting(server, username="operator", password="env:OPCUA_PASSWORD")
    definition = written.model_dump(mode="json") | {"password": "env:OPCUA_PASSWORD"}
    registry = ConnectorRegistry.discover()
    right = build_config("opcua", definition, registry, {"OPCUA_PASSWORD": "s3cret"})
    assert isinstance(right, OpcUaConfig)
    assert await opened_security(right) == "sign_and_encrypt Aes128_Sha256_RsaOaep"
    wrong = build_config("opcua", definition, registry, {"OPCUA_PASSWORD": "wrong"})
    assert isinstance(wrong, OpcUaConfig)
    with pytest.raises(OpcUaError, match=r"the server refused the user \(BadUserAccessDenied\)"):
        await opened_security(wrong)


async def test_floormeshs_certificate_from_files(server: UaServer, tmp_path: Path) -> None:
    issued = make_certificate("issued-by-the-site", utc_now())
    (tmp_path / "floormesh.der").write_bytes(issued.certificate)
    (tmp_path / "floormesh.pem").write_bytes(issued.private_key)
    cfg = trusting(
        server,
        certificate_file=str(tmp_path / "floormesh.der"),
        key_file=str(tmp_path / "floormesh.pem"),
    )
    assert await opened_security(cfg) == "sign_and_encrypt Aes128_Sha256_RsaOaep"
    assert server.clients[-1] == issued.application_uri


async def test_a_certificate_file_without_an_application_uri(
    server: UaServer, tmp_path: Path
) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "bare")])
    now = utc_now()
    bare = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now.replace(year=now.year + 1))
        .sign(key, hashes.SHA256())
    )
    (tmp_path / "c.pem").write_bytes(bare.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "k.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    cfg = trusting(
        server, certificate_file=str(tmp_path / "c.pem"), key_file=str(tmp_path / "k.pem")
    )
    with pytest.raises(OpcUaError, match="has no application URI"):
        await opened_security(cfg)


async def test_the_probe_says_what_it_reached(server: UaServer) -> None:
    reached = await probe(OpcUaConnector, trusting(server), context())
    assert reached.ok, reached.message
    assert reached.message.endswith(
        "FreeOpcUa Python Server 1.0pre, running, security sign_and_encrypt Aes128_Sha256_RsaOaep"
    )
    refused = await probe(OpcUaConnector, config(server), context())
    assert not refused.ok
    assert refused.message.startswith("UntrustedServerError: the server's certificate is not")


async def test_an_unreachable_server() -> None:
    cfg = OpcUaConfig(endpoint=f"opc.tcp://127.0.0.1:{free_port()}/", security="none")
    with pytest.raises(OpcUaError, match="refused the connection"):
        await open_session(cfg, CERTIFICATES, name="test")


async def test_a_connection_lost_is_made_again() -> None:
    port = free_port()
    connector: OpcUaConnector | None = None
    try:
        async with opcua_server(port=port) as first:
            connector = OpcUaConnector(
                "plc", config(first, security="none"), context(), type_name="opcua"
            )
            connector.restart_delay = 0.05
            await connector.start()
            await _until(lambda: connector is not None and connector.health.state == "connected")
        await _until(lambda: _noted(connector, "the connection to the server was lost"))
        async with opcua_server(port=port):
            await _until(lambda: connector is not None and connector.health.state == "connected")
    finally:
        if connector is not None:
            await connector.stop()


def _noted(connector: OpcUaConnector | None, text: str) -> bool:
    return connector is not None and any(text in entry.message for entry in connector.health.log)


async def _until(condition: Any, seconds: float = 15) -> None:
    for _ in range(int(seconds / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not in time")

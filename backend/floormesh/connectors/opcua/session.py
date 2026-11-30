"""Opening a session with an OPC UA server, with the instance's security (ADR-0054).

With security, the server's certificate is read from its endpoints first, without a
session: one whose SHA-256 thumbprint the instance does not list is not trusted, and
nothing more is sent (`UntrustedServerError`, with what an administrator needs to
decide). The secure channel then uses that certificate, and asyncua refuses a session
whose server shows another. What goes wrong is said in words: who refused what.
"""

import contextlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from asyncua import ua
from asyncua.client.client import Client
from asyncua.crypto import security_policies, uacrypto
from asyncua.ua import uaerrors
from asyncua.ua.uaerrors import UaStatusCodeError
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from floormesh.connectors.opcua.certificates import (
    ApplicationCertificate,
    CertificateStore,
    thumbprint,
)
from floormesh.connectors.opcua.config import POLICIES, OpcUaConfig, PolicyName
from floormesh.connectors.probe import ServerCertificate

logging.getLogger("asyncua").setLevel(logging.WARNING)  # a line for each request otherwise

PRODUCT_URI: Final = "urn:floormesh"
SESSION_TIMEOUT: Final = 60_000
"""How long, in ms, a server keeps a session FloorMesh left without closing it."""

POLICY_CLASSES: Final[dict[PolicyName, type[security_policies.SecurityPolicy]]] = {
    "Aes256_Sha256_RsaPss": security_policies.SecurityPolicyAes256Sha256RsaPss,
    "Aes128_Sha256_RsaOaep": security_policies.SecurityPolicyAes128Sha256RsaOaep,
    "Basic256Sha256": security_policies.SecurityPolicyBasic256Sha256,
}
MODES: Final = {
    "none": ua.MessageSecurityMode.None_,
    "sign": ua.MessageSecurityMode.Sign,
    "sign_and_encrypt": ua.MessageSecurityMode.SignAndEncrypt,
}
NOT_TRUSTED_BY_SERVER: Final = (
    uaerrors.BadCertificateUntrusted,
    uaerrors.BadCertificateInvalid,
    uaerrors.BadCertificateUriInvalid,
    uaerrors.BadCertificateTimeInvalid,
    uaerrors.BadCertificateIssuerTimeInvalid,
    uaerrors.BadCertificateRevocationUnknown,
    uaerrors.BadCertificateUseNotAllowed,
    uaerrors.BadSecurityChecksFailed,
)
USER_REFUSED: Final = (
    uaerrors.BadIdentityTokenInvalid,
    uaerrors.BadIdentityTokenRejected,
    uaerrors.BadUserAccessDenied,
)


class OpcUaError(ConnectionError):
    """The server could not be connected to; the message says why, in words."""


class UntrustedServerError(OpcUaError):
    """The server's certificate is not among the instance's `trusted` ones."""

    def __init__(self, certificate: x509.Certificate, der: bytes) -> None:
        self.sha256 = thumbprint(der)
        self.subject = certificate.subject.rfc4514_string()
        self.not_after = certificate.not_valid_after_utc
        self.certificate = ServerCertificate(
            sha256=self.sha256,
            sha1=thumbprint(der, "sha1"),
            subject=self.subject,
            not_after=self.not_after,
        )
        super().__init__(
            f"the server's certificate is not trusted: SHA-256 {self.sha256} "
            f"(SHA-1 {thumbprint(der, 'sha1')}), {self.subject}, valid until "
            f"{self.not_after:%Y-%m-%d}. If it is the server's, accept it: add it to `trusted`"
        )


@dataclass(frozen=True, slots=True)
class Opened:
    """A connected client, and how it is connected."""

    client: Client
    security: str
    """`none`, or the mode and the policy: `sign_and_encrypt Basic256Sha256`."""

    own: ApplicationCertificate | None
    """FloorMesh's certificate used, with security."""

    server_certificate_ends: datetime | None = None


async def open_session(config: OpcUaConfig, certificates: CertificateStore, *, name: str) -> Opened:
    """A client with a session on the server, connected as the instance says; raise
    `OpcUaError` saying why not."""
    client = Client(config.endpoint, timeout=config.timeout)
    client.set_locale(["en"])  # Machinery's state names, as the specification has them
    client.name = client.description = f"FloorMesh {name}"
    client.product_uri = PRODUCT_URI
    client.session_timeout = SESSION_TIMEOUT
    try:
        return await _open(client, config, certificates)
    except OpcUaError:
        await _quietly_close(client)
        raise
    except Exception as error:
        await _quietly_close(client)
        raise OpcUaError(explain(error, config)) from error


def trusted(config: OpcUaConfig) -> set[str]:
    """The thumbprints of the server certificates the instance accepts: listed, and those
    of its files."""
    found = set(config.trusted)
    for path in config.trusted_files:
        try:
            data = path.read_bytes()
            if data.lstrip().startswith(b"-----BEGIN"):
                data = x509.load_pem_x509_certificate(data).public_bytes(serialization.Encoding.DER)
            else:
                x509.load_der_x509_certificate(data)
        except (OSError, ValueError):
            continue  # missing or not a certificate: it accepts nothing
        found.add(thumbprint(data))
    return found


async def _open(client: Client, config: OpcUaConfig, certificates: CertificateStore) -> Opened:
    own: ApplicationCertificate | None = None
    security = "none"
    ends: datetime | None = None
    if config.security != "none":
        own = await own_certificate(config, certificates)
        client.application_uri = own.application_uri
        endpoints = await client.connect_and_get_server_endpoints()
        endpoint, policy = choose_endpoint(endpoints, config)
        if not endpoint.ServerCertificate:
            raise OpcUaError("the server's endpoint has no certificate")
        server = first_certificate(endpoint.ServerCertificate)
        der = server.public_bytes(serialization.Encoding.DER)
        if thumbprint(der) not in trusted(config):
            raise UntrustedServerError(server, der)
        ends = server.not_valid_after_utc
        own_x509 = own.x509
        key = await uacrypto.load_private_key(own.private_key, extension="pem")
        chosen = POLICY_CLASSES[policy](server, own_x509, key, MODES[config.security])
        # As Client.set_security, without its check of this machine's name in the
        # certificate: the server's container may have another name than the one it made.
        client.security_policy = chosen  # type: ignore[assignment]  # typed as its default
        client.uaclient.set_security(chosen)
        security = f"{config.security} {policy}"
    if config.username is not None and config.password is not None:
        client.set_user(config.username)
        client.set_password(config.password.get_secret_value())
    if config.user_certificate_file is not None and config.user_key_file is not None:
        await client.load_client_certificate(str(config.user_certificate_file))
        await client.load_private_key(config.user_key_file)
    await client.connect()
    return Opened(client, security, own, ends)


def first_certificate(der: bytes) -> x509.Certificate:
    """The first certificate of a chain: OPC UA sends them end to end, in DER."""
    if len(der) > 4 and der[1] == 0x82:  # a length in two bytes, as any certificate's
        der = der[: int.from_bytes(der[2:4], "big") + 4]
    return x509.load_der_x509_certificate(der)


async def own_certificate(
    config: OpcUaConfig, certificates: CertificateStore
) -> ApplicationCertificate:
    """The instance's certificate from its files, or the one the server keeps."""
    if config.certificate_file is None or config.key_file is None:
        return await certificates.certificate()
    certificate = await uacrypto.load_certificate(str(config.certificate_file))
    key = await uacrypto.load_private_key(config.key_file)
    try:
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        uris = names.value.get_values_for_type(x509.UniformResourceIdentifier)
    except x509.ExtensionNotFound:
        uris = []
    if not uris:
        raise OpcUaError(
            f"{config.certificate_file} has no application URI (a URI in its subject's "
            "alternative names), which OPC UA needs"
        )
    return ApplicationCertificate(
        application_uri=uris[0],
        certificate=certificate.public_bytes(serialization.Encoding.DER),
        private_key=key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def choose_endpoint(
    endpoints: list[ua.EndpointDescription], config: OpcUaConfig
) -> tuple[ua.EndpointDescription, PolicyName]:
    """The server's endpoint in the instance's mode, with its policy or the strongest one;
    raise saying what the server offers when there is none."""
    mode = MODES[config.security]
    offered = {
        (endpoint.SecurityMode, endpoint.SecurityPolicyUri): endpoint
        for endpoint in endpoints
        if endpoint.EndpointUrl.startswith(ua.OPC_TCP_SCHEME)
    }
    wanted = [config.policy] if config.policy is not None else list(POLICIES)
    for policy in wanted:
        endpoint = offered.get((mode, POLICY_CLASSES[policy].URI))
        if endpoint is not None:
            return endpoint, policy
    shown = sorted(f"{_mode_name(mode_)} {uri.rpartition('#')[2]}" for mode_, uri in offered)
    raise OpcUaError(
        f"the server offers no endpoint in {config.security}"
        + (f" with {config.policy}" if config.policy else " with a current policy")
        + f"; it offers: {', '.join(shown) or 'none'}"
    )


def _mode_name(mode: ua.MessageSecurityMode) -> str:
    for name, value in MODES.items():
        if value == mode:
            return name
    return str(mode)


def explain(error: BaseException, config: OpcUaConfig) -> str:
    """What went wrong, for the instance's health and the probe."""
    if isinstance(error, NOT_TRUSTED_BY_SERVER):
        return (
            f"the server refused FloorMesh's certificate ({type(error).__name__}): it may "
            "not trust it yet. Download it from the Connectors page and trust it on the "
            "server"
        )
    if isinstance(error, USER_REFUSED):
        return f"the server refused the user ({type(error).__name__})"
    if isinstance(error, uaerrors.BadSecurityPolicyRejected):
        return "the server refused the security policy"
    if isinstance(error, ConnectionRefusedError):
        return f"the server refused the connection at {config.endpoint}"
    if isinstance(error, TimeoutError):
        return f"no answer from {config.endpoint} within {config.timeout:g} s"
    if isinstance(error, OSError):
        return f"{config.endpoint} cannot be reached: {error.strerror or error}"
    if isinstance(error, UaStatusCodeError):
        return f"the server answered {type(error).__name__}"
    return f"{type(error).__name__}: {error}"


async def _quietly_close(client: Client) -> None:
    with contextlib.suppress(Exception):
        await client.disconnect()

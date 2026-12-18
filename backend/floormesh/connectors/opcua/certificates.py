"""FloorMesh's own certificate as an OPC UA application (ADR-0054).

An OPC UA client has a certificate of its own, which servers trust by putting it in
their list, and whose application URI it gives when it opens a session. FloorMesh
makes one the first time an instance needs it and keeps it in the database
(`application_certificates`), its private key encrypted with a key derived from the
server's secret key (`FLOORMESH_SECRET_KEY`): a backup alone does not give it away.
Without a database it is made at each start. A key that cannot be read (the secret
key changed) or a certificate that has ended is made again, and said in the log:
servers must then trust the new one.
"""

import asyncio
import hashlib
import os
import secrets
import socket
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal, Protocol
from urllib.parse import urlsplit

import structlog
from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.model import ContractModel
from floormesh.core.types import utc_now
from floormesh.storage.tables import ApplicationCertificateRow

log = structlog.get_logger(__name__)

PURPOSE: Final = "opcua"
VALID_FOR: Final = timedelta(days=5 * 365)
BACKDATED: Final = timedelta(days=1)
"""How far back a new certificate is valid from: machines' clocks are often behind."""

ENDING: Final = timedelta(days=30)
"""How long before its end the connectors' health warns of it."""

SEALED: Final = 1
"""The version byte of an encrypted key."""


@dataclass(frozen=True, slots=True)
class ApplicationCertificate:
    """A certificate and its key, as OPC UA uses them."""

    application_uri: str
    certificate: bytes
    """DER."""

    private_key: bytes
    """PKCS#8, PEM."""

    @property
    def x509(self) -> x509.Certificate:
        return x509.load_der_x509_certificate(self.certificate)

    def ended(self, now: datetime) -> bool:
        return self.x509.not_valid_after_utc <= now

    def ending(self, now: datetime) -> bool:
        """It ends within a month."""
        return self.x509.not_valid_after_utc - now <= ENDING

    def info(self, *, kept: bool) -> "CertificateInfo":
        certificate = self.x509
        return CertificateInfo(
            application_uri=self.application_uri,
            subject=certificate.subject.rfc4514_string(),
            sha256=thumbprint(self.certificate),
            sha1=thumbprint(self.certificate, "sha1"),
            not_before=certificate.not_valid_before_utc,
            not_after=certificate.not_valid_after_utc,
            pem=certificate.public_bytes(serialization.Encoding.PEM).decode(),
            kept=kept,
        )


class CertificateInfo(ContractModel):
    """FloorMesh's certificate as OPC UA servers see it: for their administrators."""

    application_uri: str
    subject: str
    sha256: str
    sha1: str
    """The thumbprint most servers show."""

    not_before: datetime
    not_after: datetime
    pem: str
    kept: bool
    """Kept by the server (in the database); otherwise made for this start only."""


def certificate_host(public_url: str | None) -> str:
    """The host a new certificate names: the public URL's, else this machine's."""
    host = urlsplit(public_url).hostname if public_url else None
    return host or socket.gethostname()


def thumbprint(der: bytes, algorithm: Literal["sha256", "sha1"] = "sha256") -> str:
    """A certificate's thumbprint, as `AB:CD:…`. Trust compares SHA-256 only; SHA-1 is for
    a person to read beside what most servers show."""
    security = algorithm != "sha1"
    digest = hashlib.new(algorithm, der, usedforsecurity=security).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def make_certificate(host: str, now: datetime) -> ApplicationCertificate:
    """A new self-signed application instance certificate (OPC 10000-6 6.2.2) for a
    client, with its key: RSA 2048, valid five years."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    uri = f"urn:floormesh:{host}:{secrets.token_hex(4)}"
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, f"FloorMesh@{host}"[:64]),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "FloorMesh"),
        ]
    )
    public = key.public_key()
    serial = x509.random_serial_number()
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(public)
        .serial_number(serial)
        .not_valid_before(now - BACKDATED)
        .not_valid_after(now + VALID_FOR)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(public), critical=False)
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(uri), x509.DNSName(host)]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=True,
                data_encipherment=True,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    return ApplicationCertificate(
        application_uri=uri,
        certificate=certificate.public_bytes(serialization.Encoding.DER),
        private_key=key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def _cipher(secret: bytes) -> AESGCM:
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"floormesh application keys"
    ).derive(secret)
    return AESGCM(key)


def seal(secret: bytes, key: bytes, purpose: str = PURPOSE) -> bytes:
    """The key encrypted with the secret: a version byte, a nonce, AES-GCM."""
    nonce = os.urandom(12)
    return bytes([SEALED]) + nonce + _cipher(secret).encrypt(nonce, key, purpose.encode())


def unseal(secret: bytes, sealed: bytes, purpose: str = PURPOSE) -> bytes | None:
    """The key, or `None` when this secret does not open it."""
    if len(sealed) < 14 or sealed[0] != SEALED:
        return None
    try:
        return _cipher(secret).decrypt(sealed[1:13], sealed[13:], purpose.encode())
    except InvalidTag:
        return None


class CertificateStore(Protocol):
    kept: bool
    """Kept across starts (in the database)."""

    async def certificate(self) -> ApplicationCertificate:
        """The certificate, made the first time (or when it has ended)."""
        ...

    async def renew(self) -> ApplicationCertificate:
        """A new certificate, in place of the one there was."""
        ...


class MemoryCertificates:
    """Without a database: a certificate made at the first need, until the server
    stops."""

    kept = False

    def __init__(self, host: str, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._host = host
        self._clock = clock
        self._lock = asyncio.Lock()
        self._made: ApplicationCertificate | None = None

    async def certificate(self) -> ApplicationCertificate:
        async with self._lock:
            if self._made is None or self._made.ended(self._clock()):
                self._made = await asyncio.to_thread(make_certificate, self._host, self._clock())
            return self._made

    async def renew(self) -> ApplicationCertificate:
        async with self._lock:
            self._made = await asyncio.to_thread(make_certificate, self._host, self._clock())
            return self._made


class DatabaseCertificates:
    """The certificate kept in the database, its key encrypted with the server's secret."""

    kept = True

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        secret: bytes,
        host: str,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._secret = secret
        self._host = host
        self._clock = clock
        self._lock = asyncio.Lock()
        self._known: ApplicationCertificate | None = None

    async def certificate(self) -> ApplicationCertificate:
        async with self._lock:
            now = self._clock()
            if self._known is not None and not self._known.ended(now):
                return self._known
            async with self._sessions() as session:
                row = await session.get(ApplicationCertificateRow, PURPOSE)
                found = self._read(row) if row is not None else None
            if found is not None and not found.ended(now):
                self._known = found
                return found
            if found is not None:
                log.warning(
                    "FloorMesh's OPC UA certificate has ended: a new one is made, "
                    "and servers must trust it again"
                )
            self._known = await self._make(replace=row is not None)
            return self._known

    async def renew(self) -> ApplicationCertificate:
        async with self._lock:
            self._known = await self._make(replace=True)
            log.info("FloorMesh's OPC UA certificate renewed: servers must trust it again")
            return self._known

    def _read(self, row: ApplicationCertificateRow) -> ApplicationCertificate | None:
        key = unseal(self._secret, row.private_key)
        if key is None:
            log.warning(
                "FloorMesh's OPC UA certificate cannot be read with this "
                "FLOORMESH_SECRET_KEY: a new one is made, and servers must trust it again"
            )
            return None
        return ApplicationCertificate(row.application_uri, row.certificate, key)

    async def _make(self, *, replace: bool) -> ApplicationCertificate:
        made = await asyncio.to_thread(make_certificate, self._host, self._clock())
        values = {
            "purpose": PURPOSE,
            "application_uri": made.application_uri,
            "certificate": made.certificate,
            "private_key": seal(self._secret, made.private_key),
        }
        statement = insert(ApplicationCertificateRow).values(values)
        if replace:
            statement = statement.on_conflict_do_update(
                index_elements=["purpose"],
                set_={key: value for key, value in values.items() if key != "purpose"},
            )
        else:
            statement = statement.on_conflict_do_nothing(index_elements=["purpose"])
        async with self._sessions() as session:
            await session.execute(statement)
            await session.commit()
            if not replace:  # another server of the same database may have made one first
                row = (
                    await session.execute(
                        select(ApplicationCertificateRow).where(
                            ApplicationCertificateRow.purpose == PURPOSE
                        )
                    )
                ).scalar_one()
                kept = self._read(row)
                if kept is not None:
                    return kept
        return made

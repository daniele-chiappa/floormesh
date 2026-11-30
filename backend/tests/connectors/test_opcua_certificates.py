"""FloorMesh's certificate as an OPC UA application (ADR-0054): made once, kept with its
key encrypted, made again when it cannot be read or has ended."""

from datetime import timedelta

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.testing import capture_logs

from floormesh.connectors.opcua.certificates import (
    PURPOSE,
    VALID_FOR,
    DatabaseCertificates,
    MemoryCertificates,
    certificate_host,
    make_certificate,
    seal,
    thumbprint,
    unseal,
)
from floormesh.storage.tables import ApplicationCertificateRow
from tests.support import FakeClock

Sessions = async_sessionmaker[AsyncSession]
ENDED = (VALID_FOR + timedelta(days=2)).total_seconds()


def test_a_certificate_names_its_application_and_host(clock: FakeClock) -> None:
    made = make_certificate("plant.example.com", clock())
    certificate = made.x509
    names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.UniformResourceIdentifier) == [made.application_uri]
    assert names.get_values_for_type(x509.DNSName) == ["plant.example.com"]
    assert made.application_uri.startswith("urn:floormesh:plant.example.com:")
    usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(usage) == [ExtendedKeyUsageOID.CLIENT_AUTH]
    assert certificate.not_valid_before_utc < clock()  # machines' clocks are often behind
    assert certificate.not_valid_after_utc - clock() == VALID_FOR
    key = serialization.load_pem_private_key(made.private_key, password=None)
    assert isinstance(key, rsa.RSAPrivateKey)
    assert key.key_size == 2048
    public = certificate.public_key()
    assert isinstance(public, rsa.RSAPublicKey)
    assert key.public_key().public_numbers() == public.public_numbers()
    assert make_certificate("plant.example.com", clock()).application_uri != made.application_uri


def test_thumbprints_and_what_administrators_see(clock: FakeClock) -> None:
    made = make_certificate("plant", clock())
    info = made.info(kept=True)
    assert len(info.sha256.split(":")) == 32
    assert len(info.sha1.split(":")) == 20
    assert info.sha256 == thumbprint(made.certificate)
    assert info.subject == "O=FloorMesh,CN=FloorMesh@plant"
    assert info.pem.startswith("-----BEGIN CERTIFICATE-----")
    assert info.kept


def test_the_host_is_the_public_urls_or_this_machines() -> None:
    assert certificate_host("https://floormesh.example.com:8443/") == "floormesh.example.com"
    assert certificate_host(None)  # the machine's name


def test_a_key_sealed_opens_with_its_secret_only() -> None:
    sealed = seal(b"the secret", b"the key")
    assert b"the key" not in sealed
    assert unseal(b"the secret", sealed) == b"the key"
    assert unseal(b"another secret", sealed) is None
    assert unseal(b"the secret", sealed, purpose="other") is None
    assert unseal(b"the secret", sealed[:-1] + bytes([sealed[-1] ^ 1])) is None
    assert unseal(b"the secret", b"\x02" + sealed[1:]) is None
    assert unseal(b"the secret", b"") is None


async def test_without_a_database_it_is_made_once_a_start(clock: FakeClock) -> None:
    store = MemoryCertificates("plant", clock=clock)
    first = await store.certificate()
    assert await store.certificate() is first
    assert not store.kept
    renewed = await store.renew()
    assert renewed.application_uri != first.application_uri
    clock.advance(ENDED)
    assert (await store.certificate()).application_uri != renewed.application_uri


async def test_kept_in_the_database_its_key_encrypted(sessions: Sessions, clock: FakeClock) -> None:
    async with sessions() as session:
        await session.execute(delete(ApplicationCertificateRow))
        await session.commit()
    store = DatabaseCertificates(sessions, b"secret one", "plant", clock=clock)
    made = await store.certificate()
    async with sessions() as session:
        row = await session.get(ApplicationCertificateRow, PURPOSE)
        assert row is not None
        assert row.certificate == made.certificate
        assert b"PRIVATE KEY" not in row.private_key
        assert unseal(b"secret one", row.private_key) == made.private_key

    again = DatabaseCertificates(sessions, b"secret one", "plant", clock=clock)
    assert await again.certificate() == made  # another start: the same one

    other = DatabaseCertificates(sessions, b"secret two", "plant", clock=clock)
    with capture_logs() as logs:
        remade = await other.certificate()
    assert remade.application_uri != made.application_uri
    assert "cannot be read with this FLOORMESH_SECRET_KEY" in logs[0]["event"]
    reread = DatabaseCertificates(sessions, b"secret two", "plant", clock=clock)
    assert await reread.certificate() == remade

    renewed = await reread.renew()
    assert renewed != remade
    assert await DatabaseCertificates(sessions, b"secret two", "plant").certificate() == renewed

    clock.advance(ENDED)
    with capture_logs() as logs:
        ended = await reread.certificate()
    assert ended != renewed
    assert "has ended" in logs[0]["event"]

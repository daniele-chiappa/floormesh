"""External issuers' access tokens (ADR 0034): what is checked before anyone is trusted."""

import base64
import json
import time
import warnings
from pathlib import Path
from typing import Any

import pytest
from joserfc.errors import SecurityWarning
from joserfc.jwk import KeySet, OctKey, OKPKey, RSAKey

from floormesh.auth.issuers import (
    IssuerUnavailableError,
    JwtIssuer,
    JwtIssuers,
    TokenRejectedError,
    looks_like_jwt,
    read_keys,
    unverified_issuer,
)
from floormesh.settings import JwtIssuerSettings
from tests.auth.fake_issuer import AUDIENCE, ISSUER, JWKS_URL, FakeIssuer, new_key, sign


def issuer_for(fake: FakeIssuer, **settings: Any) -> JwtIssuer:
    config: dict[str, Any] = {
        "name": "corp",
        "issuer": ISSUER,
        "audiences": [AUDIENCE],
        "jwks_url": JWKS_URL,
    }
    return JwtIssuer(JwtIssuerSettings(**(config | settings)), fake.client())


async def refused(issuer: JwtIssuer, token: str) -> str:
    with pytest.raises(TokenRejectedError) as raised:
        await issuer.verify(token)
    return str(raised.value)


async def test_a_token_of_the_issuer_says_who_and_until_when() -> None:
    fake = FakeIssuer()
    token = fake.token(groups=["floormesh-editors", "everyone"])
    bearer = await issuer_for(fake).verify(token)
    identity = bearer.identity
    assert (identity.provider, identity.subject) == ("corp", "ada")
    assert (identity.display_name, identity.email) == ("Ada Lovelace", "ada@example.com")
    assert identity.groups("groups") == frozenset({"floormesh-editors", "everyone"})
    assert not identity.email_verified  # unless the issuer is said to check addresses
    assert bearer.token_id is not None
    assert int(bearer.expires_at.timestamp()) == json_claims(token)["exp"] + 60


async def test_both_names_of_ed25519_signatures_are_taken() -> None:
    fake = FakeIssuer()
    assert (await issuer_for(fake).verify(fake.token(alg="Ed25519"))).identity.subject == "ada"


async def test_the_claims_holding_the_person_are_configurable() -> None:
    fake = FakeIssuer()
    token = fake.token(display="Ada L.", mail="ada@corp.example", drop=("name", "email"))
    issuer = issuer_for(fake, name_claim="display", email_claim="mail", email_verified=True)
    identity = (await issuer.verify(token)).identity
    assert (identity.display_name, identity.email, identity.email_verified) == (
        "Ada L.", "ada@corp.example", True,
    )  # fmt: skip


async def test_the_audience_must_be_this_server() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake)
    assert "not for this server" in await refused(issuer, fake.token(aud="another-app"))
    assert "not for this server" in await refused(issuer, fake.token(drop=("aud",)))
    assert (await issuer.verify(fake.token(aud=["another-app", AUDIENCE]))).identity


async def test_expiry_and_not_before_with_the_leeway() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake)
    now = int(time.time())
    assert await issuer.verify(fake.token(exp=now - 30))  # within 60 s of leeway
    assert "not valid" in await refused(issuer, fake.token(exp=now - 120))
    assert "not valid" in await refused(issuer, fake.token(nbf=now + 120))
    assert "not valid" in await refused(issuer, fake.token(drop=("exp",)))


async def test_a_token_without_a_proper_subject_is_refused() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake)
    assert "not valid" in await refused(issuer, fake.token(drop=("sub",)))
    assert "subject" in await refused(issuer, fake.token(sub="x" * 256))
    assert "'sub'" in await refused(issuer, fake.token(sub=17))


async def test_only_the_issuers_keys_and_algorithms_sign() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake)
    assert "not valid" in await refused(issuer, fake.token(key=new_key("k1")))  # same kid
    rsa = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    assert "not valid" in await refused(issuer, fake.token(alg="RS256", key=rsa))
    # The public key used as an HMAC secret: the classic confusion, never accepted.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SecurityWarning)  # what makes it an attack
        secret = OctKey.import_key(fake.keys[0].as_pem(private=False))
    forged = sign({"alg": "HS256", "kid": "k1"}, json_claims(fake.token()), secret, "HS256")
    assert "not valid" in await refused(issuer, forged)
    unsigned = ".".join([b64({"alg": "none"}), b64(json_claims(fake.token())), "x"])
    assert "not valid" in await refused(issuer, unsigned)


async def test_algorithms_can_be_narrowed() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake, algorithms=["Ed25519"])
    assert "not valid" in await refused(issuer, fake.token(alg="EdDSA"))
    assert await issuer.verify(fake.token(alg="Ed25519"))


def test_algorithms_are_asymmetric_ones() -> None:
    base: dict[str, Any] = {
        "name": "corp",
        "issuer": ISSUER,
        "audiences": [AUDIENCE],
        "jwks_url": JWKS_URL,
    }
    for algorithms in (["HS256"], ["none"], []):
        with pytest.raises(ValueError, match="must be some of"):
            JwtIssuerSettings.model_validate(base | {"algorithms": algorithms})


async def test_keys_rolled_at_the_issuer_are_read_again_but_not_on_every_token() -> None:
    fake = FakeIssuer()
    issuer = issuer_for(fake)
    assert await issuer.verify(fake.token())
    fake.rotate_keys()
    assert await issuer.verify(fake.token())
    assert fake.jwks_reads() == 2
    stranger = new_key("made-up")
    for _ in range(3):
        assert "not valid" in await refused(issuer, fake.token(key=stranger))
    assert fake.jwks_reads() == 2  # read again a moment ago: not again within a minute


async def test_an_unreachable_issuer_is_said_so() -> None:
    fake = FakeIssuer(down=True)
    with pytest.raises(IssuerUnavailableError):
        await issuer_for(fake).verify(fake.token())


async def test_tokens_go_to_the_issuer_they_name() -> None:
    fake, other = FakeIssuer(), FakeIssuer(issuer="https://other.example.com")
    issuers = JwtIssuers([issuer_for(fake)])
    assert (await issuers.verify(fake.token())).issuer.name == "corp"
    with pytest.raises(TokenRejectedError, match="no trusted issuer"):
        await issuers.verify(other.token())


def test_keys_from_a_file(tmp_path: Path) -> None:
    key = new_key("k1")
    pem = tmp_path / "issuer.pem"
    pem.write_bytes(key.as_pem(private=False))
    assert isinstance(read_keys(pem), OKPKey)
    jwks = tmp_path / "issuer.jwks"
    jwks.write_text(json.dumps({"keys": [key.as_dict(private=False)]}))
    keys = read_keys(jwks)
    assert isinstance(keys, KeySet)
    assert keys.keys[0].kid == "k1"
    private = tmp_path / "private.pem"
    private.write_bytes(key.as_pem(private=True))
    with pytest.raises(ValueError, match="private key"):
        read_keys(private)
    junk = tmp_path / "junk.pem"
    junk.write_text("not a key")
    with pytest.raises(ValueError, match="not a public key"):
        read_keys(junk)


async def test_a_key_from_a_file_needs_no_network(tmp_path: Path) -> None:
    fake = FakeIssuer(down=True)
    pem = tmp_path / "issuer.pem"
    pem.write_bytes(fake.keys[0].as_pem(private=False))
    issuer = issuer_for(fake, jwks_url=None, public_key_file=pem)
    assert (await issuer.verify(fake.token())).identity.subject == "ada"
    assert fake.requests == []


def test_keys_come_from_one_place() -> None:
    base: dict[str, Any] = {"name": "corp", "issuer": ISSUER, "audiences": [AUDIENCE]}
    with pytest.raises(ValueError, match="one of the two"):
        JwtIssuerSettings(**base)
    with pytest.raises(ValueError, match="one of the two"):
        JwtIssuerSettings(**base, jwks_url=JWKS_URL, public_key_file=Path("/k.pem"))


def test_what_looks_like_a_jwt() -> None:
    fake = FakeIssuer()
    assert looks_like_jwt(fake.token())
    assert not looks_like_jwt("fmt_" + "a" * 43)  # an API token
    assert not looks_like_jwt("Zm9vYmFyYmF6cXV4cXV1eA")  # a session token
    assert not looks_like_jwt("eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0.")  # unsigned
    assert unverified_issuer(fake.token()) == ISSUER
    assert unverified_issuer("eyJ.%%%.x") is None


def json_claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    claims: dict[str, Any] = json.loads(
        base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    )
    return claims


def b64(value: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

"""Access tokens of external issuers: JSON Web Tokens checked with the issuer's keys
(ADR 0034).

`JwtIssuers` routes a token to the issuer its `iss` names. That issuer alone checks the
signature, the issuer, the audience and the times, and says who the token stands for.
Who that is in FloorMesh is `AuthService`'s business, as for an OpenID Connect sign-in.
"""

import base64
import binascii
import json
import re
import warnings
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError, SecurityWarning
from joserfc.jwk import Key, KeySet, import_key

from floormesh.auth.oidc import Identity
from floormesh.core.types import utc_now
from floormesh.settings import JwtIssuerSettings

KEYS_REREAD: Final = timedelta(minutes=1)
"""How often, at most, an issuer's keys are read again for a token naming a key they do
not have (a key rolled at the issuer)."""

MAX_TOKEN: Final = 16_384
"""Longer credentials are not taken for tokens (a header line has its limits too)."""

_SHAPE: Final = re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")


def looks_like_jwt(credential: str) -> bool:
    """Three base64url parts, the first a JSON object: a JWT, never a session token nor an
    API token (`fmt_…`)."""
    return len(credential) <= MAX_TOKEN and _SHAPE.match(credential) is not None


class TokenRejectedError(Exception):
    """Not a valid token of a trusted issuer; the message is for the server's log."""


class IssuerUnavailableError(TokenRejectedError):
    """The issuer's keys could not be read."""


@dataclass(frozen=True, slots=True)
class Bearer:
    """Who a checked token stands for, and until when."""

    issuer: "JwtIssuer"
    identity: Identity
    issued_until: datetime
    """The token's `exp`."""

    expires_at: datetime
    """Its `exp` with the issuer's leeway: until when it is taken."""

    token_id: str | None
    """Its `jti`, when it has one."""


class JwtIssuer:
    """One issuer: its keys, read once and kept (or from a file), and its checks."""

    def __init__(
        self,
        settings: JwtIssuerSettings,
        http: httpx.AsyncClient | None,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.settings = settings
        self.name = settings.name
        self._http = http
        self._clock = clock
        self._keys: KeySet | Key | None = None
        self._reread_at: datetime | None = None
        if settings.public_key_file is not None:
            self._keys = read_keys(settings.public_key_file)

    async def verify(self, token: str) -> Bearer:
        settings = self.settings
        try:
            try:
                decoded = self._decode(token, await self._key_set())
            except InvalidKeyIdError:
                decoded = self._decode(token, await self._key_set(reread=True))
            claims = dict(decoded.claims)
            jwt.JWTClaimsRegistry(
                now=lambda: int(self._clock().timestamp()),
                leeway=settings.leeway,
                iss={"essential": True, "value": settings.issuer},
                sub={"essential": True},
                exp={"essential": True},
            ).validate(claims)
        except JoseError as error:
            raise TokenRejectedError(f"the token is not valid: {error}") from None
        audience = claims.get("aud")
        named = [audience] if isinstance(audience, str) else audience
        if not isinstance(named, list) or not set(named) & set(settings.audiences):
            raise TokenRejectedError(f"the token is for {audience!r}, not for this server")
        subject = claims["sub"]
        if not isinstance(subject, str) or not 0 < len(subject) <= 255:
            raise TokenRejectedError("the token's subject is not a string of 1-255 characters")
        token_id = claims.get("jti")
        return Bearer(
            issuer=self,
            identity=Identity(
                provider=self.name,
                subject=subject,
                claims=claims,
                name_claim=settings.name_claim,
                email_claim=settings.email_claim,
                email_trusted=settings.email_verified,
            ),
            issued_until=(until := datetime.fromtimestamp(claims["exp"], UTC)),
            expires_at=until + timedelta(seconds=settings.leeway),
            token_id=token_id if isinstance(token_id, str) else None,
        )

    def _decode(self, token: str, keys: KeySet | Key) -> jwt.Token:
        with warnings.catch_warnings():
            # RFC 9864 deprecates the name `EdDSA` for `Ed25519` and `Ed448`, not the
            # signature: issuers still send it, and it is checked the same way.
            warnings.simplefilter("ignore", SecurityWarning)
            return jwt.decode(token, keys, algorithms=list(self.settings.algorithms))

    async def _key_set(self, *, reread: bool = False) -> KeySet | Key:
        url = self.settings.jwks_url
        http = self._http
        if url is None or http is None:
            if self._keys is None:
                raise IssuerUnavailableError(f"the issuer {self.name!r} has no keys")
            return self._keys
        now = self._clock()
        if reread and self._reread_at is not None and now - self._reread_at < KEYS_REREAD:
            reread = False  # a token naming made-up keys must not make us hammer the issuer
        if self._keys is None or reread:
            self._keys = await self._read_jwks(http, url)
            if reread:
                self._reread_at = now
        return self._keys

    async def _read_jwks(self, http: httpx.AsyncClient, url: str) -> KeySet:
        try:
            response = await http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as error:  # some say nothing but their type
            raise IssuerUnavailableError(f"{url}: {type(error).__name__} {error}") from None
        if response.status_code != httpx.codes.OK:
            raise IssuerUnavailableError(f"{url}: HTTP {response.status_code}")
        try:
            return KeySet.import_key_set(response.json())
        except (JoseError, ValueError, KeyError, TypeError) as error:
            raise IssuerUnavailableError(f"{url}: not a key set ({error})") from None


def read_keys(path: Path) -> KeySet | Key:
    """An issuer's public keys from a file: a PEM key or a JWK, used for every token
    whatever `kid` it names, or a JWKS, where a token's `kid` picks its key. A file that
    holds none is a configuration error (`ValueError`)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"{path}: {error}") from None
    try:
        if text.lstrip().startswith("{"):
            document = json.loads(text)
            if "keys" in document:
                return KeySet.import_key_set(document)
            return import_key(document)
        for key_type in ("OKP", "EC", "RSA"):
            try:
                key = import_key(text, key_type)
            except (JoseError, ValueError, TypeError):
                continue
            if key.is_private:
                raise ValueError(f"{path} holds a private key: give the public one")
            return key
    except (JoseError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path}: not a public key ({error})") from None
    raise ValueError(f"{path}: not a public key (PEM, JWK or JWKS)")


class JwtIssuers:
    """The configured issuers, by their `iss`."""

    def __init__(self, issuers: Sequence[JwtIssuer]) -> None:
        self._by_issuer = {issuer.settings.issuer: issuer for issuer in issuers}

    def __len__(self) -> int:
        return len(self._by_issuer)

    def __iter__(self) -> Iterator[JwtIssuer]:
        return iter(self._by_issuer.values())

    async def verify(self, token: str) -> Bearer:
        """Who the token stands for, checked by the issuer it names."""
        claimed = unverified_issuer(token)
        issuer = self._by_issuer.get(claimed) if claimed is not None else None
        if issuer is None:
            raise TokenRejectedError(f"no trusted issuer is {claimed!r}")
        return await issuer.verify(token)


def unverified_issuer(token: str) -> str | None:
    """The `iss` a token claims, before anything is checked: only to pick the keys."""
    try:
        payload = token.split(".")[1]
        claims: Any = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError, binascii.Error, UnicodeDecodeError):
        return None
    issuer = claims.get("iss") if isinstance(claims, dict) else None
    return issuer if isinstance(issuer, str) else None

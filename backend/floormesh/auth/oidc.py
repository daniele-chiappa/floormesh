"""Signing in through an identity provider with OpenID Connect (ADR 0030).

The Authorization Code flow with PKCE. `SignIns` keeps what a sign-in in progress
needs between the redirect to the provider and its callback; `OidcProvider` reads the
provider's discovery document and keys, exchanges the callback's code and checks the
ID token. Who the token's identity is in FloorMesh is `AuthService`'s business.
"""

import base64
import hashlib
import re
import secrets
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final
from urllib.parse import quote, urlencode

import httpx
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

from floormesh.core.types import utc_now
from floormesh.settings import OidcProviderSettings

SIGN_IN_TTL: Final = timedelta(minutes=10)
MAX_SIGN_INS: Final = 10_000
LEEWAY: Final = 60
"""Seconds of clock difference with the provider accepted on `exp` and `iat`."""

KEYS_REREAD: Final = timedelta(minutes=1)
"""How often, at most, the provider's keys are read again for a token naming a key they
do not have (a key rolled at the provider)."""

ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
"""Signatures accepted on ID tokens: asymmetric ones, never `none` nor HMAC."""


class OidcError(Exception):
    """The sign-in failed; the message is for the server's log."""


class ProviderUnavailableError(OidcError):
    """The provider could not be reached, or did not answer as one."""


def http_client() -> httpx.AsyncClient:
    """How identity providers are reached (the tests put a double in its place)."""
    return httpx.AsyncClient(timeout=10.0)


@dataclass(frozen=True, slots=True)
class SignIn:
    """A sign-in in progress: what its callback is checked against."""

    provider: str
    nonce: str
    verifier: str
    """PKCE: the provider gets its hash with the redirect, the verifier with the code."""

    redirect_uri: str
    next: str
    """Where the browser goes once signed in: a path of this site."""

    expires_at: datetime


class SignIns:
    """Sign-ins in progress by their `state`, each used once, for 10 minutes; past
    `limit`, the oldest are dropped (starting a sign-in needs no account)."""

    def __init__(
        self,
        *,
        ttl: timedelta = SIGN_IN_TTL,
        limit: int = MAX_SIGN_INS,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._pending: OrderedDict[str, SignIn] = OrderedDict()
        self._ttl = ttl
        self._limit = limit
        self._clock = clock

    def __len__(self) -> int:
        return len(self._pending)

    def begin(self, provider: str, redirect_uri: str, next_path: str) -> tuple[str, SignIn]:
        now = self._clock()
        # In the order they expire in: the first ones are the stale ones.
        while self._pending and (
            len(self._pending) >= self._limit
            or next(iter(self._pending.values())).expires_at <= now
        ):
            self._pending.popitem(last=False)
        state = secrets.token_urlsafe(32)
        sign_in = SignIn(
            provider=provider,
            nonce=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(48),
            redirect_uri=redirect_uri,
            next=next_path,
            expires_at=now + self._ttl,
        )
        self._pending[state] = sign_in
        return state, sign_in

    def take(self, state: str) -> SignIn | None:
        """The sign-in the state stands for, once: later calls find nothing."""
        sign_in = self._pending.pop(state, None)
        if sign_in is None or sign_in.expires_at <= self._clock():
            return None
        return sign_in


def code_challenge(verifier: str) -> str:
    """PKCE `S256`: the verifier's SHA-256, base64url without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True, slots=True)
class Identity:
    """Who the provider (or a JWT issuer, ADR 0034) says signed in: its name, the `sub`,
    the token's claims."""

    provider: str
    subject: str
    claims: Mapping[str, Any]
    name_claim: str = "name"
    email_claim: str = "email"
    email_trusted: bool = False
    """The issuer checks the addresses it gives, whatever `email_verified` says."""

    def claim(self, name: str) -> str | None:
        value = self.claims.get(name)
        return value.strip() if isinstance(value, str) and value.strip() else None

    @property
    def display_name(self) -> str | None:
        if name := self.claim(self.name_claim):
            return name
        parts = [self.claim("given_name"), self.claim("family_name")]
        return " ".join(part for part in parts if part) or None

    @property
    def email(self) -> str | None:
        return self.claim(self.email_claim)

    @property
    def email_verified(self) -> bool:
        return self.email_trusted or self.claims.get("email_verified") is True

    def groups(self, claim: str) -> frozenset[str] | None:
        """The person's groups at the provider; `None` when the token has no such claim."""
        value = self.claims.get(claim)
        if value is None:
            return None
        values = [value] if isinstance(value, str) else value
        if not isinstance(values, list):
            return frozenset()
        return frozenset(group for group in values if isinstance(group, str))


def username_for(identity: Identity, claim: str) -> str:
    """A FloorMesh username made from the identity: the claim, else the e-mail address,
    else the subject; its part before an `@`, in ASCII, other characters as `-`."""
    for value in (identity.claim(claim), identity.email, identity.subject):
        if value and (name := _fit_username(value)):
            return name
    return "user"


def _fit_username(value: str) -> str:
    name = unicodedata.normalize("NFKD", value.split("@", 1)[0].lower())
    name = name.encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^a-z0-9._-]+", "-", name)
    return name.lstrip("._-")[:60].rstrip("._-")


class OidcProvider:
    """One identity provider: its discovery document and keys, read once and kept."""

    def __init__(
        self,
        settings: OidcProviderSettings,
        http: httpx.AsyncClient,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.settings = settings
        self.name = settings.name
        self.label = settings.label
        self._http = http
        self._clock = clock
        self._metadata: dict[str, Any] | None = None
        self._keys: KeySet | None = None
        self._reread_at: datetime | None = None

    async def authorization_url(self, state: str, sign_in: SignIn) -> str:
        metadata = await self._discover()
        query = {
            "response_type": "code",
            "client_id": self.settings.client_id,
            "redirect_uri": sign_in.redirect_uri,
            "scope": " ".join(self.settings.scopes),
            "state": state,
            "nonce": sign_in.nonce,
            "code_challenge": code_challenge(sign_in.verifier),
            "code_challenge_method": "S256",
        }
        endpoint: str = metadata["authorization_endpoint"]
        return f"{endpoint}{'&' if '?' in endpoint else '?'}{urlencode(query)}"

    async def complete(self, code: str, sign_in: SignIn) -> Identity:
        """The identity the callback's code stands for, its ID token checked."""
        metadata = await self._discover()
        tokens = await self._exchange(metadata, code, sign_in)
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str):
            raise OidcError("the token response has no ID token")
        claims = await self._verify(metadata, id_token, sign_in.nonce)
        return Identity(provider=self.name, subject=claims["sub"], claims=claims)

    async def _discover(self) -> dict[str, Any]:
        if self._metadata is not None:
            return self._metadata
        issuer = self.settings.issuer
        url = (
            self.settings.discovery_url or f"{issuer.rstrip('/')}/.well-known/openid-configuration"
        )
        metadata = await self._get_json(url)
        if metadata.get("issuer") != issuer:
            raise ProviderUnavailableError(
                f"the discovery document names the issuer {metadata.get('issuer')!r},"
                f" not {issuer!r}"
            )
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not isinstance(metadata.get(key), str):
                raise ProviderUnavailableError(f"the discovery document has no {key}")
        self._metadata = metadata
        return metadata

    async def _exchange(
        self, metadata: dict[str, Any], code: str, sign_in: SignIn
    ) -> dict[str, Any]:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": sign_in.redirect_uri,
            "code_verifier": sign_in.verifier,
        }
        auth: httpx.BasicAuth | None = None
        secret = self.settings.client_secret
        methods = metadata.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if secret is None:
            form["client_id"] = self.settings.client_id
        elif "client_secret_basic" not in methods and "client_secret_post" in methods:
            form |= {
                "client_id": self.settings.client_id,
                "client_secret": secret.get_secret_value(),
            }
        else:
            # RFC 6749 §2.3.1: form-encoded, then Basic.
            auth = httpx.BasicAuth(
                quote(self.settings.client_id, safe=""), quote(secret.get_secret_value(), safe="")
            )
        try:
            response = await self._http.post(
                metadata["token_endpoint"],
                data=form,
                auth=auth or httpx.USE_CLIENT_DEFAULT,
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as error:
            raise ProviderUnavailableError(f"token endpoint: {error}") from None
        body = _json_object(response)
        if response.is_server_error:
            raise ProviderUnavailableError(f"token endpoint: HTTP {response.status_code}")
        if response.status_code != httpx.codes.OK or body is None:
            reason = (body or {}).get("error") or f"HTTP {response.status_code}"
            raise OidcError(f"the provider refused the code: {reason}")
        return body

    async def _verify(self, metadata: dict[str, Any], id_token: str, nonce: str) -> dict[str, Any]:
        advertised = metadata.get("id_token_signing_alg_values_supported") or ["RS256"]
        algorithms = [alg for alg in advertised if alg in ALGORITHMS]
        if not algorithms:
            raise OidcError(f"the provider signs with {advertised}, none of which is accepted")
        try:
            try:
                token = jwt.decode(id_token, await self._key_set(metadata), algorithms=algorithms)
            except InvalidKeyIdError:
                keys = await self._key_set(metadata, reread=True)
                token = jwt.decode(id_token, keys, algorithms=algorithms)
            claims = dict(token.claims)
            jwt.JWTClaimsRegistry(
                now=lambda: int(self._clock().timestamp()),
                leeway=LEEWAY,
                iss={"essential": True, "value": self.settings.issuer},
                aud={"essential": True, "value": self.settings.client_id},
                sub={"essential": True},
                exp={"essential": True},
                iat={"essential": True},
                nonce={"essential": True, "value": nonce},
            ).validate(claims)
        except JoseError as error:
            raise OidcError(f"the ID token is not valid: {error}") from None
        audience = claims["aud"]
        several = isinstance(audience, list) and len(audience) > 1
        if (several or "azp" in claims) and claims.get("azp") != self.settings.client_id:
            raise OidcError("the ID token was issued to another client (azp)")
        subject = claims["sub"]
        if not isinstance(subject, str) or not 0 < len(subject) <= 255:
            raise OidcError("the ID token's subject is not a string of 1-255 characters")
        return claims

    async def _key_set(self, metadata: dict[str, Any], *, reread: bool = False) -> KeySet:
        now = self._clock()
        if reread and self._reread_at is not None and now - self._reread_at < KEYS_REREAD:
            reread = False  # a token naming made-up keys must not make us hammer the provider
        if self._keys is None or reread:
            document = await self._get_json(metadata["jwks_uri"])
            try:
                self._keys = KeySet.import_key_set(document)  # type: ignore[arg-type]
            except (JoseError, ValueError, KeyError, TypeError) as error:
                raise ProviderUnavailableError(f"the provider's keys: {error}") from None
            if reread:
                self._reread_at = now
        return self._keys

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = await self._http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as error:
            raise ProviderUnavailableError(f"{url}: {error}") from None
        body = _json_object(response)
        if response.status_code != httpx.codes.OK or body is None:
            raise ProviderUnavailableError(f"{url}: HTTP {response.status_code}")
        return body


def _json_object(response: httpx.Response) -> dict[str, Any] | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None

"""A test double of a service that signs access tokens (ADR 0034): an Ed25519 key, its
JWKS reached through `httpx.MockTransport`, and tokens made to order."""

import secrets
import time
import warnings
from dataclasses import dataclass, field
from typing import Any

import httpx
from joserfc import jwt
from joserfc.errors import SecurityWarning
from joserfc.jwk import OKPKey

ISSUER = "https://auth.example.com"
AUDIENCE = "floormesh"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"


@dataclass
class FakeIssuer:
    issuer: str = ISSUER
    audience: str = AUDIENCE
    down: bool = False
    requests: list[httpx.Request] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.keys = [new_key("k1")]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    def rotate_keys(self) -> None:
        """A new signing key, the old one no longer published."""
        self.keys = [new_key(f"k{len(self.keys) + 1}-{secrets.token_hex(2)}")]

    def jwks_reads(self) -> int:
        return sum(1 for request in self.requests if str(request.url) == JWKS_URL)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            return httpx.Response(503, text="down")
        if str(request.url) == JWKS_URL:
            return httpx.Response(
                200, json={"keys": [key.as_dict(private=False) for key in self.keys]}
            )
        return httpx.Response(404)

    def token(
        self,
        *,
        alg: str = "EdDSA",
        key: Any = None,
        lifetime: int = 600,
        drop: tuple[str, ...] = (),
        **claims: Any,
    ) -> str:
        """A token as the service signs one; `claims` override or add, `drop` removes."""
        now = int(time.time())
        payload = {
            "iss": self.issuer, "aud": self.audience, "sub": "ada", "name": "Ada Lovelace",
            "email": "ada@example.com", "groups": ["floormesh-editors"],
            "iat": now, "exp": now + lifetime, "jti": secrets.token_hex(8),
        } | claims  # fmt: skip
        for name in drop:
            payload.pop(name, None)
        signing = key or self.keys[-1]
        header = {"alg": alg} | ({"kid": signing.kid} if getattr(signing, "kid", None) else {})
        return sign(header, payload, signing, alg)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def new_key(kid: str) -> OKPKey:
    return OKPKey.generate_key("Ed25519", parameters={"kid": kid})


def sign(header: dict[str, Any], payload: dict[str, Any], key: Any, alg: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SecurityWarning)  # `EdDSA`, deprecated by RFC 9864
        return jwt.encode(header, payload, key, algorithms=[alg])

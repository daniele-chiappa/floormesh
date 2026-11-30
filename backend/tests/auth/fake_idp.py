"""A test double of an OpenID Connect provider, reached through `httpx.MockTransport`.

It answers discovery, its keys and the token endpoint the way Keycloak does, and plays
the browser's part at the provider: `authorize` checks the redirect FloorMesh made and
returns the code and state the provider would send back to the callback.
"""

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
from joserfc import jwt
from joserfc.jwk import OctKey, RSAKey

ISSUER = "https://sso.example.com/realms/plant"
CLIENT_ID = "floormesh"
CLIENT_SECRET = "a client secret"


@dataclass
class Grant:
    """A code the provider gave out, and what it was given for."""

    claims: dict[str, Any]
    nonce: str
    challenge: str
    redirect_uri: str


@dataclass
class FakeIdentityProvider:
    issuer: str = ISSUER
    client_id: str = CLIENT_ID
    client_secret: str | None = CLIENT_SECRET
    auth_methods: list[str] = field(default_factory=lambda: ["client_secret_basic"])
    down: bool = False
    """Every request fails, as when the provider is unreachable."""

    token_overrides: dict[str, Any] = field(default_factory=dict)
    """Claims the next ID tokens get instead of the right ones (`None` drops one)."""

    sign_with: Any = None
    """Another key to sign ID tokens with, e.g. one the JWKS does not publish."""

    algorithm: str = "RS256"
    backchannel: str | None = None
    """Another address the server reaches it by (`http://keycloak:8080/realms/plant`):
    its discovery lists the token endpoint and keys there, and only there."""

    refuse_codes: bool = False
    requests: list[httpx.Request] = field(default_factory=list)
    grants: dict[str, Grant] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.keys = [self._new_key("k1")]

    @property
    def base(self) -> str:
        return self.issuer.rstrip("/")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    def rotate_keys(self) -> None:
        """A new signing key, the old one no longer published: what providers do."""
        self.keys = [self._new_key(f"k{len(self.keys) + 1}-{secrets.token_hex(2)}")]

    def requests_to(self, suffix: str) -> int:
        return sum(1 for request in self.requests if request.url.path.endswith(suffix))

    # --- the browser at the provider -------------------------------------------------

    def authorize(self, location: str, **claims: Any) -> tuple[str, str]:
        """The person signs in at the provider; the code and state for the callback."""
        url = urlsplit(location)
        assert (
            f"{url.scheme}://{url.netloc}{url.path}" == f"{self.base}/protocol/openid-connect/auth"
        )
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        assert query["response_type"] == "code"
        assert query["client_id"] == self.client_id
        assert query["code_challenge_method"] == "S256"
        assert "openid" in query["scope"].split()
        code = secrets.token_urlsafe(16)
        self.grants[code] = Grant(
            claims={"sub": "u-ada", "preferred_username": "ada", "name": "Ada Lovelace",
                    "email": "ada@example.com", "email_verified": True} | claims,
            nonce=query["nonce"],
            challenge=query["code_challenge"],
            redirect_uri=query["redirect_uri"],
        )  # fmt: skip
        return code, query["state"]

    def redirect_uri(self, location: str) -> str:
        return parse_qs(urlsplit(location).query)["redirect_uri"][0]

    # --- what FloorMesh's server reaches ------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            return httpx.Response(503, text="down for maintenance")
        path = request.url.path
        host = request.url.host
        if host not in (urlsplit(self.issuer).hostname, urlsplit(self.backchannel or "").hostname):
            return httpx.Response(404)
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json=self.discovery())
        if self.backchannel is not None and host != urlsplit(self.backchannel).hostname:
            return httpx.Response(404)  # its token endpoint and keys, only where it said
        if path.endswith("/protocol/openid-connect/certs"):
            return httpx.Response(
                200, json={"keys": [key.as_dict(private=False) for key in self.keys]}
            )
        if path.endswith("/protocol/openid-connect/token") and request.method == "POST":
            return self._token(request)
        return httpx.Response(404)

    def discovery(self) -> dict[str, Any]:
        server = (self.backchannel or self.issuer).rstrip("/")
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.base}/protocol/openid-connect/auth",
            "token_endpoint": f"{server}/protocol/openid-connect/token",
            "jwks_uri": f"{server}/protocol/openid-connect/certs",
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["RS256", "HS256", "none"],
            "token_endpoint_auth_methods_supported": self.auth_methods,
            "code_challenge_methods_supported": ["S256"],
        }

    def id_token(self, grant: Grant) -> str:
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": self.client_id, "iat": now, "exp": now + 300,
                  "nonce": grant.nonce, "azp": self.client_id} | grant.claims  # fmt: skip
        for name, value in self.token_overrides.items():
            if value is None:
                claims.pop(name, None)
            else:
                claims[name] = value
        key = self.sign_with or self.keys[-1]
        header = {"alg": self.algorithm}
        if isinstance(key, RSAKey) and key.kid:
            header["kid"] = key.kid
        return jwt.encode(header, claims, key, algorithms=[self.algorithm])

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        if not self._client_authenticated(request, form):
            return httpx.Response(401, json={"error": "invalid_client"})
        grant = self.grants.pop(form.get("code", ""), None)
        if (
            self.refuse_codes
            or grant is None
            or form.get("grant_type") != "authorization_code"
            or form.get("redirect_uri") != grant.redirect_uri
            or _challenge(form.get("code_verifier", "")) != grant.challenge
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(
            200,
            json={"access_token": secrets.token_urlsafe(24), "token_type": "Bearer",
                  "expires_in": 300, "id_token": self.id_token(grant)},
        )  # fmt: skip

    def _client_authenticated(self, request: httpx.Request, form: dict[str, str]) -> bool:
        if self.client_secret is None:  # a public client: PKCE only
            return form.get("client_id") == self.client_id
        if "client_secret_basic" in self.auth_methods:
            header = request.headers.get("authorization", "")
            if not header.startswith("Basic "):
                return False
            user, _, password = base64.b64decode(header[6:]).decode().partition(":")
            return (unquote(user), unquote(password)) == (self.client_id, self.client_secret)
        return (form.get("client_id"), form.get("client_secret")) == (
            self.client_id,
            self.client_secret,
        )

    @staticmethod
    def _new_key(kid: str) -> RSAKey:
        return RSAKey.generate_key(2048, parameters={"kid": kid, "alg": "RS256", "use": "sig"})

    def hmac_key(self) -> OctKey:
        """The client secret as an HMAC key: what an `HS256` forgery would be signed with."""
        return OctKey.import_key((self.client_secret or "x").encode())


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

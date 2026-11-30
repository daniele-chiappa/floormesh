"""A service issuing signed access tokens, as an intranet's identity service does: for
development and tests only (ADR 0034, deploy/dev/token-service/README.md).

It answers like such services commonly do: `POST /auth/login` with a username and a
password gives an access token (a JWT signed with Ed25519, `alg: EdDSA`, ten minutes)
and a refresh token; `POST /auth/refresh` swaps a refresh token, once, for a new pair;
`POST /auth/logout` ends the session; `GET /.well-known/jwks.json` publishes the key.
`POST /oauth/token` answers the OAuth 2.0 password grant too (RFC 6749 §4.3).
`GET /fleet-api/agvs/{agv}/diagnosis` plays a fleet manager, for the demo's probes;
`GET /fleet-api/silent` takes the request and does not answer, for integrations' timeouts.
`POST /webhooks/{name}` plays a system receiving FloorMesh's webhooks (ADR-0042): it
checks their signature with `TOKEN_SERVICE_WEBHOOK_SECRET`, refuses each delivery the
first time when `name` is `flaky`, and `GET /webhooks/{name}` lists the last ones.
Its users are fixed, password `floormesh`. Nothing is kept across restarts: a new key
each start. With `TOKEN_SERVICE_PAGES`, it also serves that folder's pages at `/`, as the
intranet whose pages embed FloorMesh (examples/intranet). Never run it in production.

    python token_service.py   # with the backend's virtual environment (FastAPI, joserfc)
"""

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
import warnings
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import Body, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from joserfc import jwt
from joserfc.errors import JoseError, SecurityWarning
from joserfc.jwk import OKPKey

PASSWORD = "floormesh"  # noqa: S105 (development only)
USERS: dict[str, dict[str, Any]] = {
    "jwt-editor": {"name": "Jo Editor", "groups": ["floormesh-editors"]},
    "jwt-operator": {"name": "Jo Operator", "groups": ["floormesh-operators"]},
    "jwt-viewer": {"name": "Jo Viewer", "groups": ["floormesh-viewers"]},
    "jwt-admin": {"name": "Jo Admin", "groups": ["floormesh-admins"]},
    "jwt-nobody": {"name": "Jo Nobody", "groups": []},
}
FAILURES_PER_USER, FAILURES_PER_CLIENT, FAILURE_WINDOW = 5, 20, 15 * 60
DIAGNOSES = (
    ("Drive motor overcurrent", "Check the left wheel for debris"),
    ("Encoder lost its index", "Recalibrate the wheel encoder"),
    ("Brake temperature high", "Let it cool ten minutes, then check the brake"),
)
SESSION_HOURS = 12
SILENCE = 60.0
"""Seconds `/fleet-api/silent` keeps a request: longer than any integration waits."""
WEBHOOKS_KEPT = 50


@dataclass
class Config:
    issuer: str = os.environ.get("TOKEN_SERVICE_ISSUER", "http://localhost:8190")
    audience: str = os.environ.get("TOKEN_SERVICE_AUDIENCE", "floormesh")
    lifetime: int = int(os.environ.get("TOKEN_SERVICE_LIFETIME", "600"))
    domain: str = os.environ.get("TOKEN_SERVICE_EMAIL_DOMAIN", "example.com")
    pages: str = os.environ.get("TOKEN_SERVICE_PAGES", "")
    """A folder of pages to serve at `/`: the intranet's."""

    webhook_secret: str = os.environ.get("TOKEN_SERVICE_WEBHOOK_SECRET", "dev-webhook-secret")
    """What FloorMesh's webhooks are signed with (the demo's `mes-out`)."""


@dataclass
class Session:
    username: str
    ends_at: float
    refresh_hash: str
    used: set[str] = field(default_factory=set)
    """Refresh tokens already swapped: presenting one again ends the session."""


@dataclass
class State:
    config: Config
    key: OKPKey = field(
        default_factory=lambda: OKPKey.generate_key(
            "Ed25519", parameters={"kid": secrets.token_hex(4)}
        )
    )
    sessions: dict[str, Session] = field(default_factory=dict)
    """By the hash of their current refresh token."""

    failures: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))
    webhooks: dict[str, deque[dict[str, Any]]] = field(
        default_factory=lambda: defaultdict(lambda: deque(maxlen=WEBHOOKS_KEPT))
    )
    tries: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    """Times each delivery came."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(config: Config | None = None) -> FastAPI:
    state = State(config or Config())
    app = FastAPI(title="Development token service", docs_url=None, redoc_url=None)
    app.state.token_service = state

    def access_token(username: str) -> str:
        now = int(time.time())
        user = USERS[username]
        claims = {
            "iss": state.config.issuer,
            "aud": state.config.audience,
            "sub": username,
            "name": user["name"],
            "email": f"{username}@{state.config.domain}",
            "groups": user["groups"],
            "iat": now,
            "exp": now + state.config.lifetime,
            "jti": secrets.token_hex(12),
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SecurityWarning)  # `EdDSA`, as issuers send it
            return jwt.encode(
                {"alg": "EdDSA", "kid": state.key.kid}, claims, state.key, algorithms=["EdDSA"]
            )

    def pair(username: str, session: Session | None = None) -> dict[str, Any]:
        refresh = secrets.token_urlsafe(32)
        if session is None:
            session = Session(username, time.time() + SESSION_HOURS * 3600, _hash(refresh))
        else:
            del state.sessions[session.refresh_hash]
            session.used.add(session.refresh_hash)
            session.refresh_hash = _hash(refresh)
        state.sessions[session.refresh_hash] = session
        return {
            "access_token": access_token(username),
            "token_type": "Bearer",
            "expires_in": state.config.lifetime,
            "refresh_token": refresh,
            "profile": {"username": username, **USERS[username]},
        }

    def throttled(*keys: str) -> bool:
        now = time.time()
        limits = {"user": FAILURES_PER_USER, "client": FAILURES_PER_CLIENT}
        for key in keys:
            failures = state.failures[key]
            while failures and failures[0] <= now - FAILURE_WINDOW:
                failures.popleft()
            if len(failures) >= limits[key.split(":", 1)[0]]:
                return True
        return False

    @app.post("/auth/login")
    async def login(
        request: Request,
        username: Annotated[str, Body()],
        password: Annotated[str, Body()],
    ) -> dict[str, Any]:
        keys = (
            f"user:{username.lower()}",
            f"client:{request.client.host if request.client else '-'}",
        )
        if throttled(*keys):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many attempts")
        if username not in USERS or not secrets.compare_digest(password, PASSWORD):
            for key in keys:
                state.failures[key].append(time.time())
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
        return pair(username)

    @app.post("/oauth/token")
    async def oauth_token(request: Request) -> Any:
        form = {key: values[0] for key, values in parse_qs((await request.body()).decode()).items()}
        if form.get("grant_type") != "password":
            return JSONResponse({"error": "unsupported_grant_type"}, status.HTTP_400_BAD_REQUEST)
        username, password = form.get("username", ""), form.get("password", "")
        keys = (
            f"user:{username.lower()}",
            f"client:{request.client.host if request.client else '-'}",
        )
        if throttled(*keys):
            return JSONResponse({"error": "slow_down"}, status.HTTP_429_TOO_MANY_REQUESTS)
        if username not in USERS or not secrets.compare_digest(password, PASSWORD):
            for key in keys:
                state.failures[key].append(time.time())
            return JSONResponse({"error": "invalid_grant"}, status.HTTP_400_BAD_REQUEST)
        return pair(username)

    @app.post("/auth/refresh")
    async def refresh(refresh_token: Annotated[str, Body(embed=True)]) -> dict[str, Any]:
        key = _hash(refresh_token)
        session = state.sessions.get(key)
        if session is None:
            for other in list(state.sessions.values()):
                if key in other.used:  # a used one again: whoever holds it, the session ends
                    del state.sessions[other.refresh_hash]
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token")
        if session.ends_at <= time.time():
            del state.sessions[key]
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "the session has ended")
        return pair(session.username, session)

    @app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
    async def logout(refresh_token: Annotated[str, Body(embed=True)]) -> None:
        state.sessions.pop(_hash(refresh_token), None)

    @app.get("/auth/me")
    async def me(authorization: Annotated[str, Header()] = "") -> dict[str, Any]:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer":
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "send the token as a bearer")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SecurityWarning)
                decoded = jwt.decode(token, state.key, algorithms=["EdDSA"])
            jwt.JWTClaimsRegistry(exp={"essential": True}).validate(decoded.claims)
        except JoseError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from None
        return dict(decoded.claims)

    @app.get("/.well-known/jwks.json")
    async def jwks() -> dict[str, Any]:
        return {"keys": [state.key.as_dict(private=False) | {"use": "sig", "alg": "EdDSA"}]}

    @app.get("/fleet-api/agvs/{agv}/diagnosis")
    async def diagnosis(agv: str) -> dict[str, Any]:
        """A fleet manager's diagnosis of a vehicle, as an intranet's system would answer:
        what FloorMesh's demo probe `diagnose` asks when an AGV stops in error."""
        cause, advice = DIAGNOSES[int(hashlib.sha256(agv.encode()).hexdigest(), 16) % 3]
        return {"agv": agv, "cause": cause, "advice": advice, "severity": "warning"}

    @app.get("/fleet-api/silent")
    async def silent() -> None:
        """A system that takes the request and never answers in time: what an
        integration's `timeout` is tried against."""
        await asyncio.sleep(SILENCE)

    @app.post("/webhooks/{name}")
    async def webhook(name: str, request: Request) -> JSONResponse:
        """A system receiving FloorMesh's webhooks: a request not signed with the secret,
        or not recent, is refused; `flaky` refuses each delivery the first time, so that
        FloorMesh tries it again."""
        body = await request.body()
        timestamp = request.headers.get("x-floormesh-timestamp", "")
        digest = hmac.new(
            state.config.webhook_secret.encode(), timestamp.encode() + b"." + body, "sha256"
        )
        signed = hmac.compare_digest(
            request.headers.get("x-floormesh-signature", ""), f"sha256={digest.hexdigest()}"
        )
        recent = timestamp.isdigit() and abs(time.time() - int(timestamp)) < 300
        if not (signed and recent):
            return JSONResponse({"detail": "not signed, or too old"}, status_code=401)
        delivery = request.headers.get("x-floormesh-delivery", "")
        state.tries[delivery] += 1
        if name == "flaky" and state.tries[delivery] == 1:
            return JSONResponse({"detail": "busy: try again"}, status_code=503)
        try:
            payload: Any = json.loads(body)
        except ValueError:
            payload = body.decode(errors="replace")
        state.webhooks[name].append(
            {
                "delivery": delivery,
                "event": request.headers.get("x-floormesh-event"),
                "tries": state.tries[delivery],
                "received_at": time.time(),
                "body": payload,
            }
        )
        return JSONResponse({"received": delivery})

    @app.get("/webhooks/{name}")
    async def webhooks(name: str) -> list[dict[str, Any]]:
        """The last requests `name` took, the latest last."""
        return list(state.webhooks[name])

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if state.config.pages and Path(state.config.pages).is_dir():
        app.mount("/", StaticFiles(directory=state.config.pages, html=True), name="pages")
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))  # noqa: S104

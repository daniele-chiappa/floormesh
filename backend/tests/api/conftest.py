from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.api.app import create_app
from floormesh.api.deps import CSRF_HEADER
from floormesh.auth import oidc
from floormesh.settings import JwtIssuerSettings, Settings
from tests.auth.fake_issuer import AUDIENCE, ISSUER, JWKS_URL, FakeIssuer


class Api:
    """HTTP client on a running app, sending the CSRF header like the web client does."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client

    async def get(self, url: str, **kwargs: Any) -> Response:
        return await self.client.get(url, **kwargs)

    async def post(self, url: str, json: Any = None, **kwargs: Any) -> Response:
        return await self.client.post(url, json=json, headers={CSRF_HEADER: "1"}, **kwargs)

    async def patch(self, url: str, json: Any = None) -> Response:
        return await self.client.patch(url, json=json, headers={CSRF_HEADER: "1"})

    async def put(self, url: str, json: Any = None) -> Response:
        return await self.client.put(url, json=json, headers={CSRF_HEADER: "1"})

    async def delete(self, url: str) -> Response:
        return await self.client.delete(url, headers={CSRF_HEADER: "1"})

    async def put_bytes(self, url: str, data: bytes, content_type: str) -> Response:
        headers = {CSRF_HEADER: "1", "content-type": content_type}
        return await self.client.put(url, content=data, headers=headers)

    async def send(
        self, method: str, url: str, text: str, content_type: str, **headers: str
    ) -> Response:
        all_headers = {CSRF_HEADER: "1", "content-type": content_type, **headers}
        return await self.client.request(method, url, content=text.encode(), headers=all_headers)

    async def as_user(self, username: str, password: str = "segreta") -> None:
        await self.logout()
        await self.login(username, password)

    async def sign_in_as(self, username: str, password: str = "segreta") -> None:
        """Someone else, as if at another browser: the current session is left alone
        (signing out would end its live views at once)."""
        self.client.cookies.clear()
        await self.login(username, password)

    async def create_outsider(self, username: str = "outsider") -> None:
        """A signed-in user in no team: only what is shared with the workspace is visible."""
        await self.as_user("admin")
        response = await self.post(
            "/api/users", {"username": username, "password": "outsider-pass"}
        )
        assert response.status_code == 201, response.text

    async def login(self, identifier: str, password: str = "segreta") -> Response:
        response = await self.post(
            "/api/auth/login", {"identifier": identifier, "password": password}
        )
        assert response.status_code == 200, response.text
        return response

    async def logout(self) -> None:
        await self.post("/api/auth/logout")


AppFactory = Callable[..., AbstractAsyncContextManager[Api]]


@pytest.fixture
def running_app(database_url: str, engine: AsyncEngine, tmp_path: Path) -> AppFactory:
    """Start the real app on the test database; `engine` empties the tables afterwards."""

    @asynccontextmanager
    async def start(**overrides: Any) -> AsyncIterator[Api]:
        defaults: dict[str, Any] = {
            "database_url": SecretStr(database_url),
            "assets_backend": "filesystem",
            "assets_path": tmp_path / "assets",
            "cookie_secure": False,
            "demo_seed": True,
        }
        settings = Settings(**(defaults | overrides))
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                yield Api(client)

    return start


@pytest.fixture
async def api(running_app: AppFactory) -> AsyncIterator[Api]:
    async with running_app() as api:
        yield api


@pytest.fixture
def issuer(monkeypatch: pytest.MonkeyPatch) -> FakeIssuer:
    """A service signing access tokens, reached instead of the network (ADR 0034)."""
    fake = FakeIssuer()
    monkeypatch.setattr(oidc, "http_client", fake.client)
    return fake


@pytest.fixture
def trusting(running_app: AppFactory, issuer: FakeIssuer) -> Any:
    """The app trusting `issuer` as `corp`: `**settings` change the issuer's settings,
    `app` the app's."""

    @asynccontextmanager
    async def start(app: dict[str, Any] | None = None, **settings: Any) -> AsyncIterator[Api]:
        config = {"name": "corp", "issuer": ISSUER, "audiences": [AUDIENCE], "jwks_url": JWKS_URL,
                  "group_teams": {"floormesh-editors": "Editors"}} | settings  # fmt: skip
        async with running_app(jwt_issuers=(JwtIssuerSettings(**config),), **(app or {})) as api:
            yield api

    return start

"""Signing in on FloorMesh's form with an issuer's accounts (ADR 0034), the development
token service standing in for the intranet's."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs

from floormesh.auth import oidc
from tests.api.conftest import Api, AppFactory
from tests.auth.dev_service import LOGIN_URL, TOKEN_URL, client_of, dev_jwt_issuer, new_service

INTRANET: dict[str, Any] = {"url": LOGIN_URL, "label": "Intranet"}


async def attempt(api: Api, identifier: str, password: str = "segreta") -> httpx.Response:
    """The sign-in form's request, whatever the answer."""
    return await api.post("/api/auth/login", {"identifier": identifier, "password": password})


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Any:
    service = new_service()
    monkeypatch.setattr(oidc, "http_client", lambda: client_of(service))
    return service


@pytest.fixture
def delegating(running_app: AppFactory, upstream: Any) -> Any:
    """The app with `dev-jwt`'s accounts on its form (`**login` changes the login)."""

    @asynccontextmanager
    async def start(app: dict[str, Any] | None = None, **login: Any) -> AsyncIterator[Api]:
        issuer = dev_jwt_issuer(login=INTRANET | login)
        async with running_app(jwt_issuers=(issuer,), **(app or {})) as api:
            yield api

    return start


async def test_an_intranet_account_signs_in_on_the_form(delegating: Any) -> None:
    async with delegating() as api:
        config = (await api.get("/api/auth/config")).json()
        assert config["providers"] == ["local", "dev-jwt"]
        assert config["password_delegates"] == [{"name": "dev-jwt", "label": "Intranet"}]

        response = await attempt(api, "jwt-editor", "floormesh")
        assert response.status_code == 200, response.text
        user = response.json()
        assert (user["username"], user["has_password"]) == ("jwt-editor", False)
        assert [team["name"] for team in user["teams"]] == ["Editors"]
        assert (await api.get("/api/auth/me")).json()["username"] == "jwt-editor"


async def test_local_accounts_still_come_first(delegating: Any) -> None:
    async with delegating() as api:
        assert (await attempt(api, "admin")).json()["username"] == "admin"


async def test_a_wrong_password_is_refused_and_counted(delegating: Any) -> None:
    async with delegating() as api:
        assert (await attempt(api, "jwt-editor", "wrong")).status_code == 401
        assert (await api.get("/api/auth/me")).status_code == 401


async def test_the_issuers_own_limit_is_told_as_such(delegating: Any, upstream: Any) -> None:
    async with delegating(app={"login_max_failures": 50}) as api:
        for _ in range(5):
            assert (await attempt(api, "jwt-viewer", "wrong")).status_code == 401
        throttled = await attempt(api, "jwt-viewer", "floormesh")
        assert throttled.status_code == 429
        assert int(throttled.headers["retry-after"]) >= 1


async def test_an_unreachable_issuer_is_unavailable_not_a_wrong_password(
    running_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host", request=request)

    monkeypatch.setattr(
        oidc, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(down))
    )
    issuer = dev_jwt_issuer(login=INTRANET)
    async with running_app(jwt_issuers=(issuer,), login_max_failures=1) as api:
        with capture_logs() as logs:
            assert (await attempt(api, "jwt-editor", "floormesh")).status_code == 503
        assert any(entry["event"] == "delegated sign-in unavailable" for entry in logs)
        assert (await attempt(api, "jwt-editor", "floormesh")).status_code == 503  # not throttled


async def test_a_token_this_server_does_not_take_is_a_misconfiguration(
    running_app: AppFactory, upstream: Any
) -> None:
    issuer = dev_jwt_issuer(audiences=("another-app",), login=INTRANET)
    async with running_app(jwt_issuers=(issuer,)) as api:
        with capture_logs() as logs:
            assert (await attempt(api, "jwt-editor", "floormesh")).status_code == 503
        [entry] = [e for e in logs if e["event"] == "delegated sign-in unavailable"]
        assert "not valid here" in entry["error"]


async def test_the_oauth2_password_grant(delegating: Any) -> None:
    async with delegating(url=TOKEN_URL, format="oauth2-password", client_id="floormesh") as api:
        assert (await attempt(api, "jwt-operator", "floormesh")).json()[
            "username"
        ] == "jwt-operator"
        assert (await attempt(api, "jwt-operator", "wrong")).status_code == 401


async def test_such_a_session_lasts_the_issuers_max_age(
    delegating: Any, engine: AsyncEngine
) -> None:
    async with delegating(max_age=600) as api:
        assert (await attempt(api, "jwt-editor", "floormesh")).status_code == 200
        async with engine.connect() as connection:
            lifetime = await connection.scalar(
                text("SELECT EXTRACT(EPOCH FROM expires_at - created_at) FROM sessions")
            )
    assert lifetime == pytest.approx(600, abs=1)


def test_administrators_only_on_passwords_needs_an_issuers_login_or_a_provider() -> None:
    from floormesh.settings import Settings

    with pytest.raises(ValueError, match="needs an identity provider"):
        Settings(auth_local_sign_in="administrators", jwt_issuers=(dev_jwt_issuer(),))
    Settings(auth_local_sign_in="administrators", jwt_issuers=(dev_jwt_issuer(login=INTRANET),))

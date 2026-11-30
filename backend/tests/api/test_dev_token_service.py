"""The development token service (deploy/dev/token-service/) answers as an intranet's
identity service does, and FloorMesh takes its tokens as scripts/dev-jwt.sh sets it up."""

import asyncio
from typing import Any

import httpx
import pytest

from floormesh.auth import oidc
from tests.api.conftest import AppFactory
from tests.auth.dev_service import (
    ISSUER,
    SERVICE,
    client_of,
    dev_jwt_issuer,
    load_service,
    new_service,
)
from tests.auth.fake_issuer import bearer


@pytest.fixture
def service() -> Any:
    return new_service()


async def login(app: Any, username: str, password: str = "floormesh") -> httpx.Response:
    async with client_of(app) as client:
        return await client.post("/auth/login", json={"username": username, "password": password})


async def test_a_login_gives_a_pair_and_the_profile(service: Any) -> None:
    response = await login(service, "jwt-editor")
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 600
    assert body["profile"]["groups"] == ["floormesh-editors"]
    async with client_of(service) as client:
        me = (await client.get("/auth/me", headers=bearer(body["access_token"]))).json()
        assert (me["sub"], me["iss"], me["aud"]) == ("jwt-editor", ISSUER, "floormesh")
        keys = (await client.get("/.well-known/jwks.json")).json()["keys"]
    assert keys[0]["crv"] == "Ed25519"


async def test_wrong_passwords_are_counted_and_then_throttled(service: Any) -> None:
    for _ in range(5):
        assert (await login(service, "jwt-viewer", "wrong")).status_code == 401
    assert (await login(service, "jwt-viewer")).status_code == 429


async def test_a_refresh_token_is_good_once_and_its_reuse_ends_the_session(service: Any) -> None:
    first = (await login(service, "jwt-operator")).json()["refresh_token"]
    async with client_of(service) as client:
        second = await client.post("/auth/refresh", json={"refresh_token": first})
        assert second.status_code == 200
        latest = second.json()["refresh_token"]
        assert (
            await client.post("/auth/refresh", json={"refresh_token": first})
        ).status_code == 401
        # The reuse ended the session: the latest token is no good either.
        assert (
            await client.post("/auth/refresh", json={"refresh_token": latest})
        ).status_code == 401


async def test_logging_out_ends_the_session(service: Any) -> None:
    refresh = (await login(service, "jwt-admin")).json()["refresh_token"]
    async with client_of(service) as client:
        assert (
            await client.post("/auth/logout", json={"refresh_token": refresh})
        ).status_code == 204
        assert (
            await client.post("/auth/refresh", json={"refresh_token": refresh})
        ).status_code == 401


@pytest.mark.parametrize(
    ("username", "teams", "is_admin"),
    [
        ("jwt-editor", ["Editors"], False),
        ("jwt-operator", ["Operators"], False),
        ("jwt-viewer", ["Viewers"], False),
        ("jwt-admin", [], True),
        ("jwt-nobody", [], False),
    ],
)
async def test_floormesh_takes_its_tokens_as_scripts_dev_jwt_sets_it_up(
    service: Any,
    running_app: AppFactory,
    monkeypatch: pytest.MonkeyPatch,
    username: str,
    teams: list[str],
    is_admin: bool,
) -> None:
    monkeypatch.setattr(oidc, "http_client", lambda: client_of(service))
    token = (await login(service, username)).json()["access_token"]
    async with running_app(jwt_issuers=(dev_jwt_issuer(),)) as api:
        me = (await api.get("/api/auth/me", headers=bearer(token))).json()
    assert (me["username"], me["is_admin"]) == (username, is_admin)
    assert [team["name"] for team in me["teams"]] == teams
    assert me["email"] == f"{username}@example.com"


async def test_it_serves_the_example_intranet_when_asked() -> None:
    """scripts/dev-jwt.sh: the intranet whose page embeds FloorMesh (docs/embedding.md)."""
    module = load_service()
    pages = SERVICE.parents[3] / "examples" / "intranet"
    app = module.create_app(module.Config(issuer=ISSUER, pages=str(pages)))
    async with client_of(app) as client:
        page = await client.get("/")
        script = await client.get("/intranet.js")
        health = await client.get("/healthz")  # its own routes come first
    assert page.status_code == 200
    assert "<floormesh-map" in page.text
    assert "embed/v1/floormesh.js" in script.text
    assert health.json() == {"status": "ok"}
    async with client_of(new_service()) as client:  # no pages unless asked
        assert (await client.get("/")).status_code == 404


async def test_its_silent_endpoint_takes_a_request_and_does_not_answer(service: Any) -> None:
    """What the acceptance suite tries an integration's timeout against (i11)."""
    async with client_of(service) as client:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.2):
                await client.get("/fleet-api/silent")

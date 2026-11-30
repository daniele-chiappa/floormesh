"""The intranet's pages call the API with the person's session: CORS for the trusted
origins, and for them only (ADR-0035)."""

from pathlib import Path

from httpx import ASGITransport, AsyncClient, Response

from floormesh.api.app import create_app
from floormesh.settings import Settings

INTRANET = "https://intranet.example.com"


async def request(app: object, method: str, path: str, **headers: str) -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        return await client.request(method, path, headers=headers)


def trusting(tmp_path: Path) -> object:
    return create_app(Settings(assets_path=tmp_path, allowed_origins=INTRANET))  # type: ignore[arg-type]


async def test_a_trusted_origin_may_call_the_api_with_the_session(tmp_path: Path) -> None:
    app = trusting(tmp_path)
    preflight = await request(
        app,
        "OPTIONS",
        "/api/auth/me",
        origin=INTRANET,
        **{
            "access-control-request-method": "POST",
            "access-control-request-headers": "x-floormesh-request, authorization",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == INTRANET  # echoed, never *
    assert preflight.headers["access-control-allow-credentials"] == "true"
    assert "x-floormesh-request" in preflight.headers["access-control-allow-headers"].lower()
    answer = await request(app, "GET", "/api/auth/config", origin=INTRANET)
    assert answer.headers["access-control-allow-origin"] == INTRANET
    assert "origin" in answer.headers["vary"].lower()
    graphql = await request(
        app, "OPTIONS", "/graphql", origin=INTRANET, **{"access-control-request-method": "POST"}
    )
    assert graphql.headers["access-control-allow-origin"] == INTRANET


async def test_any_other_origin_gets_nothing(tmp_path: Path) -> None:
    app = trusting(tmp_path)
    preflight = await request(
        app,
        "OPTIONS",
        "/api/auth/me",
        origin="https://evil.example",
        **{"access-control-request-method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers
    answer = await request(app, "GET", "/api/auth/config", origin="https://evil.example")
    assert "access-control-allow-origin" not in answer.headers


async def test_only_the_api_and_only_when_origins_are_trusted(tmp_path: Path) -> None:
    health = await request(trusting(tmp_path), "GET", "/health", origin=INTRANET)
    assert "access-control-allow-origin" not in health.headers
    plain = create_app(Settings(assets_path=tmp_path))
    answer = await request(plain, "GET", "/api/auth/config", origin=INTRANET)
    assert "access-control-allow-origin" not in answer.headers

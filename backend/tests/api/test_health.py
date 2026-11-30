from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from floormesh import __version__
from floormesh.api.app import create_app
from floormesh.settings import Settings


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=create_app(Settings(assets_path=tmp_path)))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_health_reports_ok_and_version(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


async def test_without_a_database_sign_in_is_unavailable(client: AsyncClient) -> None:
    response = await client.get("/api/auth/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "sign-in needs a database"}

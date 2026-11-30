"""The web client served by the backend (`FLOORMESH_WEB_DIR`), `/ready` and `floormesh serve`."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from floormesh import cli
from floormesh.api.app import create_app
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.storage.migrate import head_revision
from tests.api.conftest import AppFactory


@pytest.fixture
def web(tmp_path: Path) -> Path:
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>FloorMesh</title>")
    (root / "assets" / "index-3f2a1b.js").write_text("console.log('app')")
    (root / "favicon.svg").write_text("<svg/>")
    (root / "embed" / "v1").mkdir(parents=True)
    (root / "embed" / "v1" / "floormesh.js").write_text("export const FloorMesh = {}")
    (tmp_path / "secret.txt").write_text("not for anyone")
    return root


@pytest.fixture
async def client(tmp_path: Path, web: Path) -> AsyncIterator[AsyncClient]:
    app = create_app(Settings(assets_path=tmp_path / "assets", web_dir=web))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_pages_of_the_client_get_its_index(client: AsyncClient) -> None:
    for path in ("/", "/v/logistics-agv", "/maps/demo-plant/edit", "/alarms"):
        response = await client.get(path)
        assert response.status_code == 200, path
        assert response.text.startswith("<!doctype html>")
        assert response.headers["content-type"].startswith("text/html")
        assert response.headers["cache-control"] == "no-cache"  # a new version, at once


async def test_built_files_are_served_and_hashed_ones_cached_for_good(client: AsyncClient) -> None:
    script = await client.get("/assets/index-3f2a1b.js")
    assert script.status_code == 200
    assert script.text == "console.log('app')"
    assert "javascript" in script.headers["content-type"]
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    icon = await client.get("/favicon.svg")
    assert icon.headers["cache-control"] == "no-cache"
    head = await client.head("/assets/index-3f2a1b.js")  # what caches and proxies ask
    assert (head.status_code, head.text) == (200, "")


async def test_any_page_may_load_the_web_components(client: AsyncClient) -> None:
    """A module script from another origin needs CORS (ADR-0035); the app's files do not."""
    intranet = {"Origin": "https://intranet.example.com"}
    module = await client.get("/embed/v1/floormesh.js", headers=intranet)
    assert module.status_code == 200
    assert "javascript" in module.headers["content-type"]
    assert module.headers["access-control-allow-origin"] == "*"
    assert module.headers["cache-control"] == "no-cache"  # the same name for each release
    app = await client.get("/assets/index-3f2a1b.js", headers=intranet)
    assert "access-control-allow-origin" not in app.headers


async def test_the_api_is_never_answered_with_the_client(client: AsyncClient) -> None:
    assert (await client.get("/health")).json()["status"] == "ok"
    for path in ("/api/nothing-here", "/api/", "/metrics", "/ws/x"):
        response = await client.get(path)
        assert response.status_code == 404, path
        assert "detail" in response.json(), path  # the API's answer, not the client


async def test_missing_files_and_paths_out_of_the_client_are_not_found(
    client: AsyncClient,
) -> None:
    for path in ("/assets/index-old.js", "/..%2Fsecret.txt", "/assets/..%2F..%2Fsecret.txt"):
        response = await client.get(path)
        assert response.status_code == 404, path
        assert "not for anyone" not in response.text


def test_a_web_dir_without_the_built_client_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"index\.html not found"):
        create_app(Settings(assets_path=tmp_path, web_dir=tmp_path))


# --- /ready ----------------------------------------------------------------------------


async def test_ready_once_started_with_its_database_at_head(running_app: AppFactory) -> None:
    async with running_app() as api:
        response = await api.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert {c["name"]: c["ok"] for c in body["checks"]} == {
        "runtime": True,
        "database": True,
        "schema": True,
        "assets": True,
    }
    assert next(c for c in body["checks"] if c["name"] == "schema")["detail"] == head_revision()


class Unreachable(FilesystemAssetStorage):
    async def exists(self, key: str) -> bool:
        raise ConnectionError("the storage does not answer")


async def test_not_ready_until_started_nor_while_its_storage_fails(tmp_path: Path) -> None:
    runtime = Runtime(settings=Settings(assets_path=tmp_path), assets=Unreachable(tmp_path))
    transport = ASGITransport(app=create_app(runtime=runtime))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/ready")
        assert response.status_code == 503
        checks = {c["name"]: c for c in response.json()["checks"]}
        assert (checks["runtime"]["ok"], checks["runtime"]["detail"]) == (False, "starting")
        assert checks["database"]["ok"]  # none: in memory
        assert checks["assets"] == {
            "name": "assets",
            "ok": False,
            "detail": "ConnectionError: the storage does not answer",
        }
        runtime.started = True
        assert (await client.get("/ready")).status_code == 503  # the storage still fails


# --- floormesh serve -------------------------------------------------------------------


def test_serve_migrates_then_runs_one_process_behind_the_trusted_proxies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uvicorn

    done: list[Any] = []

    async def migrate(url: str, command: str, revision: str | None) -> int:
        done.append(("db", url, command))
        return 0

    monkeypatch.setattr(cli, "_db", migrate)
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: done.append((app, options)))
    monkeypatch.setenv("FLOORMESH_DATABASE_URL", "postgresql+asyncpg://u:p@db/floormesh")
    monkeypatch.setenv("FLOORMESH_TRUSTED_PROXIES", "10.0.0.2")

    assert cli.main(["serve", "--migrate", "--port", "8080"]) == 0
    assert done[0] == ("db", "postgresql+asyncpg://u:p@db/floormesh", "upgrade")
    app, options = done[1]
    assert app == "floormesh.api.app:create_app"
    assert options["factory"] is True
    assert (options["port"], options["forwarded_allow_ips"]) == (8080, "10.0.0.2")
    assert options["proxy_headers"] is True
    assert "workers" not in options  # one process: the state lives in it (ADR-0005)

"""The production profile at start, and the security headers of every response."""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from floormesh import runtime, settings
from floormesh.api.app import create_app
from floormesh.runtime import UnsafeSettingsError
from floormesh.settings import Settings
from tests.api.conftest import AppFactory


async def get(app: object, path: str) -> dict[str, str]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        return dict((await client.get(path)).headers)


async def test_every_response_says_nosniff_and_keeps_its_paths_to_itself(tmp_path: Path) -> None:
    headers = await get(create_app(Settings(assets_path=tmp_path)), "/health")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "same-origin"
    assert "strict-transport-security" not in headers  # development


async def test_hsts_in_production_behind_https(tmp_path: Path) -> None:
    settings = Settings(assets_path=tmp_path, env="production", public_url="https://fm.example.com")
    headers = await get(create_app(settings), "/health")
    assert headers["strict-transport-security"] == "max-age=31536000"


@pytest.fixture
def web(tmp_path: Path) -> Path:
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html>")
    (root / "assets" / "app-1.js").write_text("")
    return root


async def test_pages_carry_their_policy_and_only_share_links_may_be_framed(
    tmp_path: Path, web: Path
) -> None:
    app = create_app(
        Settings(assets_path=tmp_path, web_dir=web, embed_origins="https://intranet.example.com")  # type: ignore[arg-type]
    )
    page = (await get(app, "/v/logistics-agv"))["content-security-policy"]
    assert "script-src 'self';" in page  # nothing inline, no eval
    assert page.endswith("frame-ancestors 'self'")
    shared = (await get(app, "/s/0123456789abcdef"))["content-security-policy"]
    assert shared.endswith("frame-ancestors 'self' https://intranet.example.com")
    assert "content-security-policy" not in await get(app, "/assets/app-1.js")


async def test_the_trusted_origins_frame_every_page(tmp_path: Path, web: Path) -> None:
    app = create_app(
        Settings(assets_path=tmp_path, web_dir=web, allowed_origins="https://intranet.example.com")  # type: ignore[arg-type]
    )
    page = (await get(app, "/v/logistics-agv?embed=1"))["content-security-policy"]
    assert page.endswith("frame-ancestors 'self' https://intranet.example.com")


async def test_share_links_may_be_framed_anywhere_by_default(tmp_path: Path, web: Path) -> None:
    app = create_app(Settings(assets_path=tmp_path, web_dir=web))
    shared = (await get(app, "/s/0123456789abcdef"))["content-security-policy"]
    assert shared.endswith("frame-ancestors 'self' *")


async def test_a_production_server_does_not_start_with_unsafe_settings(tmp_path: Path) -> None:
    app = create_app(Settings(assets_path=tmp_path, env="production"))
    with pytest.raises(UnsafeSettingsError, match="FLOORMESH_PUBLIC_URL is not set"):
        async with app.router.lifespan_context(app):
            pass


SAFE = {
    "env": "production",
    "public_url": "https://fm.example.com",
    "secret_key": SecretStr("k" * 32),
    "demo_seed": False,
}


@pytest.fixture
def test_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test database's password is the development stack's own: let it pass."""
    allowed = settings.DEVELOPMENT_SECRETS - {"floormesh"}
    monkeypatch.setattr(settings, "DEVELOPMENT_SECRETS", allowed)
    monkeypatch.setattr(runtime, "DEVELOPMENT_SECRETS", allowed)


@pytest.mark.usefixtures("test_database")
async def test_the_first_administrator_never_gets_a_development_password(
    running_app: AppFactory,
) -> None:
    with pytest.raises(UnsafeSettingsError, match="FLOORMESH_BOOTSTRAP_ADMIN_PASSWORD"):
        async with running_app(**SAFE):
            pass


@pytest.mark.usefixtures("test_database")
async def test_a_production_server_starts_with_safe_settings(running_app: AppFactory) -> None:
    safe = SAFE | {"bootstrap_admin_password": SecretStr("a-long-random-password-9")}
    async with running_app(**safe) as api:
        assert (await api.get("/ready")).status_code == 200
        assert (await api.login("admin", "a-long-random-password-9")).status_code == 200
        # Once there are users, the bootstrap password is not used any more.
    async with running_app(**SAFE) as api:
        assert (await api.get("/ready")).status_code == 200

"""A password someone else chose is changed before anything else."""

import pytest
from pydantic import SecretStr

from floormesh import runtime, settings
from floormesh.auth.directory import Directory
from floormesh.storage.database import session_factory
from tests.api.conftest import Api, AppFactory


async def viewer_reset_by_the_admin(api: Api) -> str:
    await api.login("admin")
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    reset = await api.put(
        f"/api/users/{users['viewer']['id']}/password", {"password": "chosen for you"}
    )
    assert reset.status_code == 204
    listed = {u["username"]: u for u in (await api.get("/api/users")).json()}
    assert listed["viewer"]["password_change_required"] is True
    await api.logout()
    return str(users["viewer"]["id"])


async def test_a_reset_password_is_good_for_choosing_a_new_one_only(api: Api) -> None:
    await viewer_reset_by_the_admin(api)
    signed_in = await api.post(
        "/api/auth/login", {"identifier": "viewer", "password": "chosen for you"}
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["password_change_required"] is True
    me = await api.get("/api/auth/me")
    assert (me.status_code, me.json()["password_change_required"]) == (200, True)
    refused = await api.get("/api/views")
    assert refused.status_code == 403
    assert "choose a new password first" in refused.json()["detail"]
    graphql = await api.post("/graphql", {"query": "{ views { slug } }"})
    assert not (graphql.json().get("data") or {}).get("views")  # as signed out
    assert (await api.post("/api/auth/refresh")).status_code == 200  # the session lives on

    changed = await api.post(
        "/api/auth/password",
        {"current_password": "chosen for you", "new_password": "one of my own choosing"},
    )
    assert changed.status_code == 204
    assert (await api.get("/api/auth/me")).json()["password_change_required"] is False
    assert (await api.get("/api/views")).status_code == 200


async def test_an_administrator_resetting_their_own_password_keeps_it(api: Api) -> None:
    await api.login("admin")
    me = (await api.get("/api/auth/me")).json()
    assert (
        await api.put(f"/api/users/{me['id']}/password", {"password": "my own new one"})
    ).status_code == 204
    await api.logout()
    await api.login("admin", "my own new one")
    assert (await api.get("/api/views")).status_code == 200


async def test_live_views_refuse_a_session_that_must_choose_its_password(api: Api) -> None:
    await viewer_reset_by_the_admin(api)
    await api.login("viewer", "chosen for you")
    live = await api.post(
        "/graphql",
        {"query": 'query { view(slug: "logistics-agv") { live { entities { id } } } }'},
    )
    assert (live.json().get("data") or {}).get("view") is None


async def test_the_command_line_can_ask_for_a_new_password(
    running_app: AppFactory, database_url: str
) -> None:
    from floormesh.storage.database import create_engine

    async with running_app() as api:
        engine = create_engine(database_url)
        try:
            directory = Directory(session_factory(engine))
            viewer = await directory.find_login("viewer", "username")
            assert viewer is not None
            await directory.set_password(
                viewer.id, "from the console", actor=None, must_change=True
            )
        finally:
            await engine.dispose()
        body = (
            await api.post(
                "/api/auth/login", {"identifier": "viewer", "password": "from the console"}
            )
        ).json()
        assert body["password_change_required"] is True


@pytest.fixture
def test_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test database's password is the development stack's own: let it pass."""
    allowed = settings.DEVELOPMENT_SECRETS - {"floormesh"}
    monkeypatch.setattr(settings, "DEVELOPMENT_SECRETS", allowed)
    monkeypatch.setattr(runtime, "DEVELOPMENT_SECRETS", allowed)


@pytest.mark.usefixtures("test_database")
async def test_in_production_the_first_administrator_chooses_its_own_password(
    running_app: AppFactory,
) -> None:
    production = {
        "env": "production",
        "public_url": "https://fm.example.com",
        "secret_key": SecretStr("k" * 32),
        "demo_seed": False,
        "bootstrap_admin_password": SecretStr("written-into-a-secret-file"),
    }
    async with running_app(**production) as api:
        body = (
            await api.post(
                "/api/auth/login", {"identifier": "admin", "password": "written-into-a-secret-file"}
            )
        ).json()
        assert body["password_change_required"] is True
        assert (await api.get("/api/users")).status_code == 403

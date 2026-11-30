from datetime import timedelta

from httpx import AsyncClient

from tests.api.conftest import Api, AppFactory


async def test_auth_config_is_public(api: Api) -> None:
    response = await api.get("/api/auth/config")

    assert response.json() == {
        "login_field": "username",
        "providers": ["local"],
        "password_delegates": [],
        "identity_providers": [],
        "local_sign_in": "everyone",
        "trusted_origins": [],
    }


async def test_default_admin_signs_in_with_a_session_cookie(api: Api) -> None:
    response = await api.login("admin", "segreta")

    assert response.json()["username"] == "admin"
    assert response.json()["is_admin"] is True
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("floormesh_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Secure" not in cookie  # disabled for these plain-HTTP tests

    me = await api.get("/api/auth/me")
    assert me.status_code == 200
    assert (me.json()["can_create_maps"], me.json()["can_create_views"]) == (True, True)


async def test_me_needs_a_session(api: Api) -> None:
    response = await api.get("/api/auth/me")

    assert (response.status_code, response.json()) == (401, {"detail": "not signed in"})


async def test_the_session_says_who_is_signed_in_or_no_one_without_an_error(api: Api) -> None:
    """What the web client asks when a page opens: no 401 in a browser without a session."""
    nobody = await api.get("/api/auth/session")
    assert (nobody.status_code, nobody.json()) == (200, {"user": None})

    await api.login("admin")
    someone = await api.get("/api/auth/session")
    assert someone.status_code == 200
    assert someone.json()["user"] == (await api.get("/api/auth/me")).json()


async def test_the_language_a_person_chooses_follows_them_and_null_gives_it_back(
    api: Api,
) -> None:
    await api.login("editor", "segreta")
    assert (await api.get("/api/auth/me")).json()["locale"] is None  # the browser's

    chosen = await api.put("/api/auth/me/locale", json={"locale": "it"})
    assert chosen.status_code == 204, chosen.text
    assert (await api.get("/api/auth/me")).json()["locale"] == "it"
    await api.post("/api/auth/logout")
    await api.login("editor", "segreta")  # another device, another session
    assert (await api.get("/api/auth/me")).json()["locale"] == "it"

    for wrong in ("italiano", "IT", "it_IT", ""):
        refused = await api.put("/api/auth/me/locale", json={"locale": wrong})
        assert refused.status_code == 422, wrong
    assert (await api.put("/api/auth/me/locale", json={"locale": None})).status_code == 204
    assert (await api.get("/api/auth/me")).json()["locale"] is None


async def test_the_session_says_whether_the_instance_runs_the_agent(api: Api) -> None:
    signed_in = await api.login("editor", "segreta")
    assert signed_in.json()["agent"] is False  # no agent service in these tests
    assert (await api.get("/api/auth/me")).json()["agent"] is False


async def test_choosing_a_language_needs_a_session(api: Api) -> None:
    response = await api.put("/api/auth/me/locale", json={"locale": "it"})

    assert response.status_code == 401


async def test_wrong_credentials_do_not_say_which_part_was_wrong(api: Api) -> None:
    unknown = await api.post("/api/auth/login", {"identifier": "nobody", "password": "x"})
    wrong = await api.post("/api/auth/login", {"identifier": "admin", "password": "x"})

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json() == {"detail": "invalid credentials"}


async def test_state_changing_requests_need_the_csrf_header(api: Api) -> None:
    client: AsyncClient = api.client

    response = await client.post(
        "/api/auth/login", json={"identifier": "admin", "password": "segreta"}
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "missing X-FloorMesh-Request header"}


async def test_logout_ends_the_session(api: Api) -> None:
    await api.login("admin")
    token = api.client.cookies["floormesh_session"]

    await api.logout()

    assert (await api.get("/api/auth/me")).status_code == 401
    api.client.cookies.set("floormesh_session", token)  # replaying the old cookie
    assert (await api.get("/api/auth/me")).status_code == 401


async def test_refresh_rotates_the_token(api: Api) -> None:
    await api.login("viewer")
    old = api.client.cookies["floormesh_session"]

    response = await api.post("/api/auth/refresh")

    assert response.status_code == 200
    new = api.client.cookies["floormesh_session"]
    assert new != old
    api.client.cookies.set("floormesh_session", old)
    assert (await api.get("/api/auth/me")).status_code == 401


async def test_too_many_failures_are_throttled(running_app: AppFactory) -> None:
    async with running_app(login_max_failures=3, login_failure_window=timedelta(minutes=5)) as api:
        for _ in range(3):
            await api.post("/api/auth/login", {"identifier": "admin", "password": "wrong"})

        response = await api.post("/api/auth/login", {"identifier": "admin", "password": "segreta"})

    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0


async def test_email_login_when_the_server_is_configured_for_it(
    running_app: AppFactory,
) -> None:
    async with running_app(auth_login_field="email") as api:
        assert (await api.get("/api/auth/config")).json()["login_field"] == "email"
        rejected = await api.post("/api/auth/login", {"identifier": "admin", "password": "segreta"})
        response = await api.login("admin@floormesh.local")

    assert rejected.status_code == 401
    assert response.json()["username"] == "admin"


async def test_changing_your_password_signs_out_other_sessions(
    running_app: AppFactory,
) -> None:
    async with running_app() as api, running_app() as other_browser:
        await other_browser.login("viewer")
        await api.login("viewer")

        wrong = await api.post(
            "/api/auth/password",
            {"current_password": "nope", "new_password": "a much longer one"},
        )
        weak = await api.post(
            "/api/auth/password", {"current_password": "segreta", "new_password": "short"}
        )
        changed = await api.post(
            "/api/auth/password",
            {"current_password": "segreta", "new_password": "a much longer one"},
        )

        assert (wrong.status_code, weak.status_code, changed.status_code) == (403, 422, 204)
        assert (await api.get("/api/auth/me")).status_code == 200
        assert (await other_browser.get("/api/auth/me")).status_code == 401
        await api.logout()
        await api.login("viewer", "a much longer one")

import uuid

from tests.api.conftest import Api


async def test_user_administration_is_for_administrators(api: Api) -> None:
    assert (await api.get("/api/users")).status_code == 401
    await api.login("editor")
    assert (await api.get("/api/users")).status_code == 403
    assert (await api.post("/api/teams", {"name": "x", "access": "read"})).status_code == 403


async def test_admins_create_and_manage_users(api: Api) -> None:
    await api.login("admin")

    created = await api.post(
        "/api/users",
        {"username": "Ada", "password": "correct horse", "email": "ada@example.com"},
    )
    assert created.status_code == 201
    ada = created.json()
    assert (ada["username"], ada["is_admin"], ada["teams"]) == ("ada", False, [])

    duplicate = await api.post("/api/users", {"username": "ada", "password": "correct horse"})
    weak = await api.post("/api/users", {"username": "bob", "password": "short"})
    invalid = await api.post("/api/users", {"username": "bad name"})
    assert (duplicate.status_code, weak.status_code, invalid.status_code) == (409, 422, 422)

    renamed = await api.patch(f"/api/users/{ada['id']}", {"display_name": "Ada L.", "email": None})
    assert renamed.status_code == 200
    assert (renamed.json()["display_name"], renamed.json()["email"]) == ("Ada L.", None)
    assert (await api.patch(f"/api/users/{ada['id']}", {"is_admin": None})).status_code == 422

    users = [u["username"] for u in (await api.get("/api/users")).json()]
    assert users == [
        "ada", "admin", "designer", "editor", "netadmin", "operator", "planner", "viewer"
    ]  # fmt: skip
    assert (await api.patch(f"/api/users/{uuid.uuid4()}", {"is_active": False})).status_code == 404


async def test_deactivating_or_resetting_signs_the_user_out(api: Api, running_app: object) -> None:
    await api.login("admin")
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    viewer_id = users["viewer"]["id"]

    reset = await api.put(f"/api/users/{viewer_id}/password", {"password": "brand new secret"})
    assert reset.status_code == 204
    await api.logout()
    await api.login("viewer", "brand new secret")
    await api.logout()

    await api.login("admin")
    await api.patch(f"/api/users/{viewer_id}", {"is_active": False})
    await api.logout()
    refused = await api.post(
        "/api/auth/login", {"identifier": "viewer", "password": "brand new secret"}
    )
    assert refused.status_code == 401


async def test_teams_and_their_effect_on_me(api: Api) -> None:
    await api.login("admin")
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    team = (
        await api.post(
            "/api/teams",
            {"name": "Safety", "access": "read", "permissions": ["persons:full"]},
        )
    ).json()
    view_id = str(uuid.uuid4())

    added = await api.put(f"/api/teams/{team['id']}/members/{users['viewer']['id']}")
    resource = await api.put(f"/api/teams/{team['id']}/resources/view/{view_id}")
    updated = await api.patch(f"/api/teams/{team['id']}", {"permissions": ["views:create"]})

    assert [m["username"] for m in added.json()["members"]] == ["viewer"]
    assert resource.json()["resources"] == [{"type": "view", "id": view_id}]
    assert updated.json()["permissions"] == ["views:create"]
    names = [t["name"] for t in (await api.get("/api/teams")).json()]
    assert names == [
        "Designers",
        "Editors",
        "Network",
        "Operators",
        "Planners",
        "Safety",
        "Viewers",
    ]

    await api.logout()
    await api.login("viewer")
    me = (await api.get("/api/auth/me")).json()
    assert [t["name"] for t in me["teams"]] == ["Safety", "Viewers"]
    assert (me["can_create_maps"], me["can_create_views"]) == (False, True)

    await api.logout()
    await api.login("admin")
    assert (await api.delete(f"/api/teams/{team['id']}")).status_code == 204
    assert (await api.delete(f"/api/teams/{team['id']}")).status_code == 404

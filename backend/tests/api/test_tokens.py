"""API tokens for machines (ADR 0031): REST, GraphQL and the WebSocket (criterion 7)."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from httpx import Response
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.core.types import utc_now
from floormesh.storage.tables import ApiToken
from tests.api.conftest import Api, AppFactory
from tests.api.test_ws_api import runtime_of
from tests.api.wsclient import WsClient

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


async def new_token(api: Api, **fields: Any) -> dict[str, Any]:
    """As the administrator: a token, and its secret."""
    await api.as_user("admin")
    created = await api.post("/api/tokens", {"name": "Wallboard hall A"} | fields)
    assert created.status_code == 201, created.text
    await api.logout()
    body: dict[str, Any] = created.json()
    return body


async def view_id(api: Api, slug: str) -> str:
    await api.as_user("admin")
    found = (await api.get(f"/api/views/{slug}")).json()
    await api.logout()
    return str(found["id"])


def bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


async def as_token(api: Api, secret: str, method: str, url: str, **kwargs: Any) -> Response:
    return await api.client.request(method, url, headers=bearer(secret), **kwargs)


async def test_a_token_on_one_view_reads_that_view_and_nothing_else(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        agv = await view_id(api, "logistics-agv")
        created = await new_token(api, resources=[{"type": "view", "id": agv}])
        secret = created["secret"]
        assert secret.startswith("fmt_")
        assert len(secret) > 40
        assert created["token"]["prefix"] == secret[:12]

        views = (await as_token(api, secret, "GET", "/api/views")).json()
        assert [v["slug"] for v in views] == ["logistics-agv"]
        assert (await as_token(api, secret, "GET", "/api/views/logistics-agv")).status_code == 200
        scene = await as_token(api, secret, "GET", "/api/views/logistics-agv/floors/A1/scene.json")
        assert scene.status_code == 200  # what the view shows of its map
        assert (await as_token(api, secret, "GET", "/api/maps")).json() == []
        # Shared with the workspace, not with a service account.
        assert (await as_token(api, secret, "GET", "/api/views/production")).status_code == 404
        assert (await as_token(api, secret, "GET", "/api/users")).status_code == 403
        assert (await as_token(api, secret, "GET", "/api/tokens")).status_code == 403
        me = (await as_token(api, secret, "GET", "/api/auth/me")).json()
        assert (me["username"], me["is_admin"], me["has_password"]) == (
            "token-wallboard-hall-a", False, False,
        )  # fmt: skip

        # GraphQL, and no CSRF header: a bearer token is no ambient credential.
        query = {"query": "{ views { slug } }"}
        graphql = await as_token(api, secret, "POST", "/graphql", json=query)
        assert graphql.json()["data"]["views"] == [{"slug": "logistics-agv"}]

        app = api.client._transport.app  # type: ignore[attr-defined]
        async with WsClient(app, headers=bearer(secret)) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            assert (await client.receive())["type"] == "snapshot"
        async with WsClient(app, headers=bearer(secret)) as client:
            await client.send({"type": "subscribe", "view": "production"})
            assert (await client.receive())["code"] == "not_found"


async def test_a_revoked_token_stops_working_and_its_connections_close(
    running_app: AppFactory, engine: AsyncEngine
) -> None:
    async with running_app(demo_site_dir=DEMO, ws_revalidate_interval=0.1) as api:
        created = await new_token(api, includes_all=True)
        secret, token_id = created["secret"], created["token"]["id"]
        assert (await as_token(api, secret, "GET", "/api/views")).status_code == 200
        app = api.client._transport.app  # type: ignore[attr-defined]
        async with WsClient(app, headers=bearer(secret)) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            await api.as_user("admin")
            revoked = await api.delete(f"/api/tokens/{token_id}")
            assert revoked.status_code == 200
            assert revoked.json()["revoked_at"] is not None
            messages = await client.until_closed()
        assert messages[-1]["code"] == "access_ended"
        assert (await as_token(api, secret, "GET", "/api/views")).status_code == 401

        listed = (await api.get("/api/tokens")).json()
        assert "secret" not in listed[0]
        assert listed[0]["last_used_at"] is not None
        users = {u["username"]: u for u in (await api.get("/api/users")).json()}
        account = users["token-wallboard-hall-a"]
        assert (account["is_service"], account["is_active"]) == (True, False)
    async with engine.connect() as connection:
        actions = (await connection.scalars(text(
            "SELECT action FROM audit_log WHERE resource_type = 'token' ORDER BY id"
        ))).all()  # fmt: skip
    assert actions == ["token.create", "token.revoke"]


async def test_an_expired_token_is_refused(running_app: AppFactory, engine: AsyncEngine) -> None:
    async with running_app() as api:
        soon = utc_now() + timedelta(hours=1)
        created = await new_token(api, includes_all=True, expires_at=soon.isoformat())
        secret = created["secret"]
        assert (await as_token(api, secret, "GET", "/api/views")).status_code == 200
        async with engine.begin() as connection:
            await connection.execute(
                update(ApiToken).values(expires_at=utc_now() - timedelta(seconds=1))
            )
        assert (await as_token(api, secret, "GET", "/api/views")).status_code == 401
        assert (await as_token(api, "fmt_made-up", "GET", "/api/views")).status_code == 401


async def test_what_a_token_may_do_is_checked_when_it_is_made(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        agv = await view_id(api, "logistics-agv")
        await api.as_user("admin")
        refusals: list[tuple[dict[str, Any], str]] = [
            ({"permissions": ["persons:all"]}, "persons:full"),
            ({"permissions": ["maps:create"]}, "creates no maps or views"),
            ({"resources": [{"type": "view", "id": "0195e7a0-0000-7000-8000-000000000000"}]},
             "no view"),
            ({"includes_all": True, "resources": [{"type": "view", "id": agv}]},
             "lists no resources"),
            ({"expires_at": "2020-01-01T00:00:00Z"}, "in the past"),
        ]  # fmt: skip
        for body, problem in refusals:
            refused = await api.post("/api/tokens", {"name": "x"} | body)
            assert refused.status_code == 422, body
            assert problem in refused.text
        await api.as_user("editor")
        assert (await api.post("/api/tokens", {"name": "mine"})).status_code == 403


async def test_a_service_account_is_nobody_to_sign_in_as(running_app: AppFactory) -> None:
    async with running_app() as api:
        created = await new_token(api)
        account = created["token"]["account"]
        await api.as_user("admin")
        reset = await api.put(f"/api/users/{account['id']}/password", {"password": "a password!"})
        assert (reset.status_code, "has no password" in reset.text) == (422, True)
        made_admin = await api.patch(f"/api/users/{account['id']}", {"is_admin": True})
        assert made_admin.status_code == 422
        team = (await api.get("/api/teams")).json()[0]
        joined = await api.put(f"/api/teams/{team['id']}/members/{account['id']}")
        assert joined.status_code == 422
        runtime = runtime_of(api)
        assert runtime.auth is not None
        assert await runtime.auth.directory.find_login(account["username"], "username")
        refused = await api.post(
            "/api/auth/login", {"identifier": account["username"], "password": ""}
        )
        assert refused.status_code in (401, 422)

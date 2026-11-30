"""Live subscriptions follow access changes at once, not at the periodic check
(DS3; criteria 6 and 7): within a second."""

import asyncio
from pathlib import Path
from typing import Any

from tests.api.conftest import Api, AppFactory
from tests.api.test_ws_api import runtime_of, ws
from tests.api.wsclient import WsClient

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
# The periodic check is 30 s away: whatever closes within a second was told.
SLOW_CHECKS = {"demo_site_dir": DEMO, "ws_revalidate_interval": 30.0}


async def watching(client: WsClient, view: str = "logistics-agv") -> None:
    await client.send({"type": "subscribe", "view": view})
    assert (await client.receive())["type"] == "snapshot"


async def closed_at_once(client: WsClient) -> dict[str, Any]:
    async with asyncio.timeout(1.0):
        messages = await client.until_closed()
    return messages[-1]


async def user_id(api: Api, username: str) -> str:
    users = (await api.get("/api/users")).json()
    return str(next(u["id"] for u in users if u["username"] == username))


async def test_signing_out_closes_the_live_views_at_once(running_app: AppFactory) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        await api.as_user("viewer")
        async with ws(api) as client:
            await watching(client)
            await api.logout()
            last = await closed_at_once(client)
    assert (last["code"], last["message"]) == ("access_ended", "the session ended")


async def test_a_deactivated_user_or_a_reset_password_closes_them_at_once(
    running_app: AppFactory,
) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        for change in ("deactivate", "reset"):
            await api.as_user("admin")
            if change == "reset":
                await api.patch(f"/api/users/{await user_id(api, 'viewer')}", {"is_active": True})
            await api.as_user("viewer")
            async with ws(api) as client:
                await watching(client)
                await api.sign_in_as("admin")
                viewer = await user_id(api, "viewer")
                if change == "deactivate":
                    await api.patch(f"/api/users/{viewer}", {"is_active": False})
                else:
                    await api.put(f"/api/users/{viewer}/password", {"password": "chosen for you"})
                last = await closed_at_once(client)
            assert last["code"] == "access_ended", change


async def test_leaving_a_team_takes_its_permissions_at_once(running_app: AppFactory) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        await api.as_user("operator")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            snapshot = await client.receive()
            assert snapshot["view"]["can_move"] is True  # from the team Operators
            await api.sign_in_as("admin")
            operators = next(t for t in (await api.get("/api/teams")).json()
                             if t["name"] == "Operators")  # fmt: skip
            await api.delete(
                f"/api/teams/{operators['id']}/members/{await user_id(api, 'operator')}"
            )
            last = await closed_at_once(client)
        # Still readable (shared with the workspace), with other permissions: again.
        assert last["code"] == "view_changed"


async def test_a_teams_changed_permissions_reach_its_members_at_once(
    running_app: AppFactory,
) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        await api.as_user("operator")
        async with ws(api) as operator:
            await watching(operator)
            await api.sign_in_as("viewer")  # a member of another team: left alone
            async with ws(api) as viewer:
                await watching(viewer)
                await api.sign_in_as("admin")
                operators = next(t for t in (await api.get("/api/teams")).json()
                                 if t["name"] == "Operators")  # fmt: skip
                await api.patch(f"/api/teams/{operators['id']}", {"permissions": []})
                assert (await closed_at_once(operator))["code"] == "view_changed"
                assert len(runtime_of(api).live.sessions) == 1  # the viewer's


async def test_a_password_changed_keeps_this_session_and_ends_the_others(
    running_app: AppFactory,
) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        await api.as_user("viewer")
        runtime = runtime_of(api)
        assert runtime.auth is not None
        principal = await runtime.auth.principal(api.client.cookies.get("floormesh_session"))
        assert principal is not None
        elsewhere = await runtime.auth.sessions.create(principal.user_id)  # another browser
        app = api.client._transport.app  # type: ignore[attr-defined]
        async with (
            ws(api) as here,
            WsClient(app, cookies={"floormesh_session": elsewhere}) as there,
        ):
            await watching(here)
            await watching(there)
            changed = await api.post(
                "/api/auth/password",
                {"current_password": "segreta", "new_password": "a new one of mine"},
            )
            assert changed.status_code == 204
            assert (await closed_at_once(there))["code"] == "access_ended"
            assert len(runtime.live.sessions) == 1


async def test_a_revoked_api_token_closes_its_connections_at_once(
    running_app: AppFactory,
) -> None:
    async with running_app(**SLOW_CHECKS) as api:
        await api.as_user("admin")
        created = (await api.post("/api/tokens", {"name": "MES", "includes_all": True})).json()
        app = api.client._transport.app  # type: ignore[attr-defined]
        bearer = {"Authorization": f"Bearer {created['secret']}"}
        async with WsClient(app, headers=bearer) as client:
            await watching(client)
            await api.delete(f"/api/tokens/{created['token']['id']}")
            last = await closed_at_once(client)
    assert last == {
        "type": "error",
        "code": "access_ended",
        "message": "the API token was revoked or expired",
    }

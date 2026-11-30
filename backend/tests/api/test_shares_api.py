from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.storage.tables import ShareLink
from tests.api.conftest import Api, AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


async def share(api: Api, view: str = "wallboard", **options: object) -> dict[str, Any]:
    response = await api.post(f"/api/views/{view}/shares", {"label": "screen", **options})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_anyone_with_the_link_opens_the_view(
    running_app: AppFactory, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        created = await share(api, embed=True)
        token = created["token"]
        await api.logout()

        opened = await api.post(f"/api/share/{token}")
        scene = await api.get(f"/api/share/{token}/maps/demo-plant/floors/A1/scene.json")
        other_floor = await api.get(f"/api/share/{token}/maps/demo-plant/floors/B1/scene.json")
        by_floor = await api.get(f"/api/share/{token}/floors/A1/scene.json")
        no_floor = await api.get(f"/api/share/{token}/floors/B1/scene.json")
        not_a_token = await api.post("/api/share/nope")

        await api.as_user("admin")
        [link] = (await api.get("/api/views/wallboard/shares")).json()

    assert created["path"] == f"/s/{token}?embed=1"
    assert len(token) >= 43
    assert opened.status_code == 200
    assert opened.json() == {
        "title": "Plant wallboard",
        "maps": ["demo-plant"],
        "floors": ["A1"],
        "mode": "2d",
        "camera": None,
        "walls": {"mode": "cut", "locked": False, "plinth": 0.3},  # cut down unless it says
        "layers": {"show": [], "hide": []},
        "embed": True,
        "replay": False,  # its past is not replayed through its links
        "layout": None,
        "locations": False,
        "search": {"entities": True, "locations": False, "articles": None},
    }
    assert "filters" not in opened.json()  # visitors never see how the view is filtered
    assert scene.status_code == 200
    assert scene.json()["site"] == "demo-plant"
    assert other_floor.status_code == 404
    assert by_floor.json()["site"] == "demo-plant"
    assert no_floor.status_code == 404
    assert not_a_token.status_code == 404
    assert (link["access_count"], link["status"], link["label"]) == (1, "active", "screen")
    assert link["last_access_at"] is not None
    async with sessions() as session:
        [stored] = (await session.scalars(select(ShareLink))).all()
    assert stored.token_hash != token


async def test_only_public_views_by_their_admins(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        not_public = await api.post("/api/views/logistics-agv/shares", {})

        await api.as_user("editor")  # write on everything, admin on nothing
        not_admin = await api.post("/api/views/wallboard/shares", {})

    assert not_public.status_code == 409
    assert not_admin.status_code == 403


async def test_password_protected_links(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        token = (await share(api, password="open sesame"))["token"]
        await api.logout()

        missing = await api.post(f"/api/share/{token}")
        wrong = await api.post(f"/api/share/{token}", {"password": "nope"})
        right = await api.post(f"/api/share/{token}", {"password": "open sesame"})
        scene_without = await api.get(f"/api/share/{token}/maps/demo-plant/floors/A1/scene.json")
        scene_with = await api.get(
            f"/api/share/{token}/maps/demo-plant/floors/A1/scene.json",
            headers={"X-Share-Password": "open sesame"},
        )

    assert (missing.status_code, missing.json()["password_required"]) == (401, True)
    assert "password protected" in missing.json()["detail"]
    assert (wrong.status_code, right.status_code) == (401, 200)
    assert (scene_without.status_code, scene_with.status_code) == (401, 200)


async def test_dead_links(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        soon = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        assert (
            await api.post("/api/views/wallboard/shares", {"expires_at": past})
        ).status_code == 422
        revoked = await share(api, expires_at=soon)
        unpublished = await share(api)
        await api.delete(f"/api/views/wallboard/shares/{revoked['link']['id']}")

        # Making the view private stops every link.
        spec = (await api.get("/api/views/wallboard")).json()["spec"]
        before = await api.post(f"/api/share/{unpublished['token']}")
        await api.client.put(
            "/api/views/wallboard",
            json={**spec, "visibility": "workspace"},
            headers={"X-FloorMesh-Request": "1"},
        )
        after = await api.post(f"/api/share/{unpublished['token']}")
        statuses = {
            link["id"]: link["status"]
            for link in (await api.get("/api/views/wallboard/shares")).json()
        }

    assert before.status_code == 200
    assert after.status_code == 404
    assert statuses[revoked["link"]["id"]] == "revoked"


async def test_revoking_notifies_listeners(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        revoked: list[str] = []

        async def remember(link_id: object) -> None:
            revoked.append(str(link_id))

        runtime.shares.on_revoke(remember)
        await api.as_user("admin")
        created = await share(api)
        await api.delete(f"/api/views/wallboard/shares/{created['link']['id']}")
        opened = await api.post(f"/api/share/{created['token']}")

    assert revoked == [created["link"]["id"]]
    assert opened.status_code == 404

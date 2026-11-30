"""People in the history (ADR-0023): who replays them as they are is audited."""

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from floormesh.core.types import utc_now
from floormesh.live.moves import RateLimit
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_graphql_api import codes, gql, runtime_of
from tests.api.test_replay_api import DEMO, recorded, report


async def people_full_view(api: Api) -> str:
    """A view showing people as they are to the viewer (team Safety, `persons:full`)."""
    await api.as_user("admin")
    created = await api.post(
        "/api/views",
        {
            "id": "people-full",
            "title": "People",
            "maps": ["demo-plant"],
            "privacy": {"persons": "full"},
            "visibility": "workspace",
        },
    )
    view_id: str = created.json()["id"]
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    team = (
        await api.post(
            "/api/teams", {"name": "Safety", "access": "read", "permissions": ["persons:full"]}
        )
    ).json()
    await api.put(f"/api/teams/{team['id']}/members/{users['viewer']['id']}")
    await api.put(f"/api/teams/{team['id']}/resources/view/{view_id}")
    return view_id


async def audit(api: Api) -> list[AuditEntry]:
    sessions = runtime_of(api).sessions
    assert sessions is not None
    async with sessions() as session:
        return list(
            await session.scalars(select(AuditEntry).where(AuditEntry.action == "view.replay"))
        )


async def test_replaying_people_as_they_are_is_audited(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        report(api, "badge-1", kind="person", x=8, y=5, attributes={"name": "Ada"})
        await recorded(api)
        view_id = await people_full_view(api)
        params: dict[str, Any] = {"from": utc_now().isoformat()}
        as_admin = await api.get("/api/views/people-full/replay", params=params)  # anonymized
        before = await audit(api)
        await api.as_user("viewer")
        first = await api.get("/api/views/people-full/replay", params=params)
        again = await api.get("/api/views/people-full/events", params=params)
        after = await audit(api)

    assert (as_admin.status_code, first.status_code, again.status_code) == (200, 200, 200)
    people = [e["id"] for e in first.json()["start"]["entities"] if e["kind"] == "person"]
    assert people == ["badge-1"]
    assert before == []  # people under pseudonyms: nothing to audit
    [entry] = after  # once for a while, not for every chunk
    assert (entry.resource_type, entry.resource_id) == ("view", view_id)
    assert entry.actor_id is not None
    assert entry.details["what"] == "replay"
    assert entry.details["persons"] == "full"


async def test_trails_through_graphql_are_audited_and_paced_too(running_app: AppFactory) -> None:
    # `View.history` gave people's trails with no audit and at any pace.
    query = """query($since: DateTime!) { view(slug: "people-full") {
                 history(since: $since) { trails { entityId } } } }"""
    async with running_app(demo_site_dir=DEMO) as api:
        report(api, "badge-1", kind="person", x=8, y=5, attributes={"name": "Ada"})
        await recorded(api)
        view_id = await people_full_view(api)
        await api.as_user("viewer")
        since = (utc_now() - timedelta(minutes=5)).isoformat()
        answer = await gql(api, query, since=since)
        entries = await audit(api)
        runtime_of(api).replay_rate = RateLimit(limit=1, window=60)
        first, second = await gql(api, query, since=since), await gql(api, query, since=since)

    trails = answer["data"]["view"]["history"]["trails"]
    assert "badge-1" in [t["entityId"] for t in trails]
    [entry] = entries
    assert (entry.resource_id, entry.details["what"]) == (view_id, "history")
    assert (codes(first), codes(second)) == ([], ["RATE_LIMITED"])

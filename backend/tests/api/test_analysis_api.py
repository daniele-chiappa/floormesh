"""Analyses over REST and GraphQL (ADR-0023): stays, roaming, doors; who may ask."""

from datetime import timedelta

from floormesh.core.types import utc_now
from tests.api.conftest import AppFactory
from tests.api.test_graphql_api import gql
from tests.api.test_replay_api import DEMO, recorded, report


async def test_stays_and_roaming_of_a_view(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        since = utc_now()
        report(api, "agv-s1", x=5, y=5, tags=["line-3"], attributes={"ap": "AP-01"})
        await recorded(api)
        report(api, "agv-s1", x=30, y=6, attributes={"ap": "AP-02"})  # into the press area
        await recorded(api)
        report(api, "agv-s1", x=5, y=5, attributes={"ap": "AP-01"})  # out, and back to AP-01
        await recorded(api)
        await api.as_user("viewer")
        found = await api.get(
            "/api/views/logistics-agv/analysis", params={"from": since.isoformat()}
        )
        graphql = await gql(
            api,
            """query($since: DateTime!) { view(slug: "logistics-agv") {
                 analysis(since: $since) } }""",
            since=since.isoformat(),
        )
        too_long = await api.get(
            "/api/views/logistics-agv/analysis",
            params={"from": (since - timedelta(hours=25)).isoformat()},
        )
        await api.as_user("admin")
        token = (await api.post("/api/views/wallboard/shares", {})).json()["token"]
        await api.logout()
        refused = await api.get(f"/api/share/{token}/analysis", params={"from": since.isoformat()})

    assert found.status_code == 200, found.text
    body = found.json()
    press = next(z for z in body["zones"] if z["zone"] == "press-area")
    assert press["stays"] == 1
    [stay] = [s for s in body["stays"] if s["zone"] == "press-area"]
    assert stay["entity_id"] == "agv-s1"
    assert stay["seconds"] is not None
    assert [(p["a"], p["b"], p["roams"], p["ping_pongs"]) for p in body["roaming"]] == [
        ("AP-01", "AP-02", 2, 1)
    ]
    assert graphql["data"]["view"]["analysis"]["zones"] == body["zones"]
    assert too_long.status_code == 422
    assert refused.status_code == 403

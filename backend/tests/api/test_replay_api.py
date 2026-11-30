"""Replays over REST and GraphQL (ADR-0023): the view as it was, its events, who may ask."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from floormesh.core.entity import EntityPatch
from floormesh.core.types import utc_now
from floormesh.live.moves import RateLimit
from tests.api.conftest import Api, AppFactory
from tests.api.test_graphql_api import gql, runtime_of

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


def report(api: Api, entity_id: str, **fields: Any) -> None:
    now = utc_now()
    patch = {"id": entity_id, "source": "sim", "kind": "agv", **fields}
    if "x" in fields:
        patch["position"] = {
            "x": patch.pop("x"),
            "y": patch.pop("y"),
            "floor": "A1",
            "ts_source": now,
        }
    runtime_of(api).ingestor.ingest(EntityPatch.model_validate(patch))


async def recorded(api: Api) -> None:
    runtime = runtime_of(api)
    runtime.states.collect()
    await runtime.states.flush()
    runtime.events.drain()
    await runtime.events.flush()
    await runtime.history.flush()


async def test_a_view_as_it_was_and_its_events(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        since = utc_now()
        report(api, "agv-r1", x=5, y=5, status="moving")  # not line 3: not in the view
        await recorded(api)
        report(api, "agv-r1", tags=["line-3"])
        report(api, "agv-r1", x=30, y=6)  # into the press area
        await recorded(api)
        middle = utc_now()
        report(api, "agv-r1", tags=[])
        await recorded(api)
        until = utc_now()
        await api.as_user("viewer")
        chunk = await api.get(
            "/api/views/logistics-agv/replay",
            params={"from": since.isoformat(), "to": until.isoformat()},
        )
        frame = await api.get(
            "/api/views/logistics-agv/replay", params={"from": middle.isoformat()}
        )
        events = await api.get(
            "/api/views/logistics-agv/events",
            params={"from": since.isoformat(), "to": until.isoformat()},
        )
        graphql = await gql(
            api,
            """query($at: DateTime!, $since: DateTime!) { view(slug: "logistics-agv") {
                 replayFrame(at: $at) events(since: $since, types: ["zone.entered"]) } }""",
            at=middle.isoformat(),
            since=since.isoformat(),
        )

    assert chunk.status_code == 200, chunk.text
    body = chunk.json()
    assert body["start"]["entities"] == []  # at `since` it was not on line 3
    appeared = [c["entity"]["id"] for c in body["changes"] if c.get("entity")]
    gone = [c["removed"] for c in body["changes"] if c.get("removed")]
    assert "agv-r1" in appeared
    assert gone == ["agv-r1"]
    assert frame.status_code == 200
    assert [e["id"] for e in frame.json()["start"]["entities"]] == ["agv-r1"]
    assert events.status_code == 200
    kinds = [(e["type"], e["subject"]) for e in events.json()["events"]]
    assert ("zone.entered", "press-area") in kinds
    view = graphql["data"]["view"]
    assert [e["id"] for e in view["replayFrame"]["entities"]] == ["agv-r1"]
    assert [e["type"] for e in view["events"]["events"]] == ["zone.entered"]


async def test_ranges_rights_share_links_and_pace(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        now = utc_now()

        def at(minutes: float) -> str:
            return (now + timedelta(minutes=minutes)).isoformat()

        await api.as_user("viewer")
        backwards = await api.get(
            "/api/views/logistics-agv/replay", params={"from": at(-1), "to": at(-2)}
        )
        too_long = await api.get(
            "/api/views/logistics-agv/replay", params={"from": at(-30), "to": at(0)}
        )
        future = await api.get("/api/views/logistics-agv/replay", params={"from": at(10)})
        hidden = await api.get("/api/views/nowhere/replay", params={"from": at(-1)})

        await api.as_user("admin")
        created = await api.post("/api/views/wallboard/shares", {})
        token = created.json()["token"]
        await api.logout()
        refused = await api.get(f"/api/share/{token}/replay", params={"from": at(-1)})
        await api.as_user("admin")
        view = (await api.get("/api/views/wallboard")).json()
        await api.put("/api/views/wallboard", {**view["spec"], "replay": True})
        await api.logout()
        shared = await api.get(f"/api/share/{token}/replay", params={"from": at(-1)})
        shared_events = await api.get(f"/api/share/{token}/events", params={"from": at(-5)})

        runtime_of(api).replay_rate = RateLimit(limit=2, window=60)
        paced = [
            (await api.get(f"/api/share/{token}/replay", params={"from": at(-1)})).status_code
            for _ in range(3)
        ]

    assert (backwards.status_code, too_long.status_code, future.status_code) == (422, 422, 422)
    assert "at most 15 minutes" in too_long.json()["detail"]
    assert hidden.status_code == 404
    assert refused.status_code == 403
    assert shared.status_code == 200, shared.text
    assert shared_events.status_code == 200
    assert paced == [200, 200, 429]

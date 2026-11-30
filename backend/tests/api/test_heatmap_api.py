"""Heatmaps over REST (ADR-0023): a view's floor over a range, who may ask, and how."""

from datetime import timedelta
from typing import Any

from floormesh.core.types import utc_now
from tests.api.conftest import AppFactory
from tests.api.test_graphql_api import gql, runtime_of
from tests.api.test_replay_api import DEMO, recorded, report


def value_at(heatmap: dict[str, Any], x: float, y: float) -> Any:
    column = int((x - heatmap["origin"][0]) // heatmap["cell"])
    row = int((y - heatmap["origin"][1]) // heatmap["cell"])
    return heatmap["values"][row * heatmap["columns"] + column]


async def test_a_floor_of_a_view_over_a_range(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        since = utc_now()
        signal = {"ap": "AP-1", "ap_rssi": -80}
        report(api, "agv-h1", x=30, y=6, tags=["line-3"], attributes=signal)
        await recorded(api)
        await api.as_user("viewer")
        path = "/api/views/logistics-agv/heatmap"
        occupancy = await api.get(path, params={"floor": "A1", "from": since.isoformat()})
        rssi = await api.get(
            path, params={"floor": "A1", "from": since.isoformat(), "metric": "rssi", "cell": 2}
        )
        dead = await api.get(
            path, params={"floor": "A1", "from": since.isoformat(), "metric": "dead_zones"}
        )
        query = """query($since: DateTime!, $metric: String!) { view(slug: "logistics-agv") {
                     heatmap(floor: "A1", since: $since, metric: $metric) } }"""
        graphql = await gql(api, query, since=since.isoformat(), metric="rssi")
        noise = await gql(api, query, since=since.isoformat(), metric="noise")

    assert occupancy.status_code == 200, occupancy.text
    body = occupancy.json()
    assert (body["floor"], body["metric"], body["unit"], body["cell"]) == (
        "A1",
        "occupancy",
        "s",
        1,
    )
    assert body["positions"] >= 1
    assert value_at(body, 30, 6) is not None
    assert value_at(body, 1, 1) is None
    assert rssi.status_code == 200, rssi.text
    assert value_at(rssi.json(), 30, 6) == -80
    assert rssi.json()["cell"] == 2
    assert value_at(dead.json(), 30, 6) == 1  # below -75 dBm all along
    assert dead.json()["threshold"] == -75
    assert value_at(graphql["data"]["view"]["heatmap"], 30, 6) == -80
    assert noise["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"
    assert "unknown metric" in noise["errors"][0]["message"]


async def test_what_is_refused(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        now = utc_now()

        def at(hours: float) -> str:
            return (now + timedelta(hours=hours)).isoformat()

        await api.as_user("viewer")
        path = "/api/views/logistics-agv/heatmap"
        too_long = await api.get(path, params={"floor": "A1", "from": at(-25)})
        elsewhere = await api.get(path, params={"floor": "Z9", "from": at(-1)})
        metric = await api.get(path, params={"floor": "A1", "from": at(-1), "metric": "noise"})
        tiny = await api.get(path, params={"floor": "A1", "from": at(-1), "cell": 0.1})

        await api.as_user("admin")
        token = (await api.post("/api/views/wallboard/shares", {})).json()["token"]
        await api.logout()
        refused = await api.get(
            f"/api/share/{token}/heatmap", params={"floor": "A1", "from": at(-1)}
        )
        await api.as_user("admin")
        view = (await api.get("/api/views/wallboard")).json()
        await api.put("/api/views/wallboard", {**view["spec"], "replay": True})
        await api.logout()
        shared = await api.get(
            f"/api/share/{token}/heatmap", params={"floor": "A1", "from": at(-1)}
        )
        runtime = runtime_of(api)

    assert too_long.status_code == 422
    assert "at most 24 hours" in too_long.json()["detail"]
    assert elsewhere.status_code == 404
    assert (metric.status_code, tiny.status_code) == (422, 422)
    assert refused.status_code == 403
    assert shared.status_code == 200, shared.text
    assert runtime.heatmaps is not None

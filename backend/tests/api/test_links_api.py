"""Cables through a view (ADR-0021): who may read and change them, and what the view shows."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from floormesh.api.deps import CSRF_HEADER
from floormesh.core.links import LinkSpec
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory
from tests.api.test_ws_api import ws

ROOT = Path(__file__).resolve().parents[3] / "examples"
DEMO = ROOT / "sites" / "demo-plant"
WIDGETS = ROOT / "widgets"
LINKS = "/api/views/yard/links"
CABLE = {
    "id": "uplink-ap-05",
    "a": {"entity": "SW-A1", "port": "ge-0/0/5"},
    "b": {"entity": "AP-05"},
    "kind": "ethernet",
}


def runtime_of(api: Api) -> Runtime:
    runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    return runtime


@pytest.fixture
async def site(running_app: AppFactory) -> AsyncIterator[Api]:
    """The demo site, a view `yard` showing everything, a switch inside cabinet CAB-A."""
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        await api.as_user("admin")
        for view in (
            {"id": "yard", "title": "Yard", "maps": ["demo-plant"], "visibility": "workspace"},
            {
                "id": "no-switches",
                "title": "No switches",
                "maps": ["demo-plant"],
                "visibility": "workspace",
                "filters": {"kinds": ["access_point", "cabinet"]},
            },
        ):
            assert (await api.post("/api/views", view)).status_code == 201
        runtime = runtime_of(api)
        assert runtime.links is not None
        switch = runtime.store.get("SW-A1")  # the demo's, inside cabinet CAB-A
        assert switch is not None
        assert switch.parent == "CAB-A"
        for record in runtime.links.records():  # start without the demo's cables
            await runtime.links.delete(None, record.spec.id)
        yield api


async def change(api: Api, url: str, body: Any, revision: int | None = None) -> Any:
    headers = {CSRF_HEADER: "1", **({"if-match": f'"{revision}"'} if revision else {})}
    return await api.client.patch(url, json=body, headers=headers)


async def test_netadmin_lays_a_cable_from_a_switch_in_its_cabinet_and_everyone_sees_it(
    site: Api,
) -> None:
    await site.as_user("netadmin")
    created = await site.post(LINKS, CABLE)
    assert created.status_code == 201, created.text
    assert created.headers["etag"] == '"1"'
    info = created.json()
    assert info["revision"] == 1
    assert info["route"] == {
        # From the switch at U38 of its cabinet, straight to the access point at 2.8 m.
        "segments": [{"floor": "A1", "points": [[2, 15, 1.767], [30, 22, 2.8]], "tray": None}],
        "length": pytest.approx(28.880, abs=1e-3),
        "problem": None,
    }
    link = info["link"]
    assert (link["origin"], link["kind"], link["status"]) == ("link", "ethernet", "installed")
    assert link["a"] == {
        "id": "SW-A1",
        "port": "ge-0/0/5",
        "anchor": [2, 15, 1.767],
        "floor": "A1",
    }
    assert link["widget"]["widget"] == "ethernet-cable"  # the demo's widget for the kind

    listed = (await site.get(LINKS)).json()
    assert listed["can_edit"] is True
    assert [c["spec"]["id"] for c in listed["links"]] == ["uplink-ap-05"]

    await site.as_user("viewer")  # reads, cannot change
    assert (await site.get(LINKS)).json()["can_edit"] is False
    async with ws(site) as client:
        await client.send({"type": "subscribe", "view": "yard"})
        snapshot = await client.receive()
        cables = [link for link in snapshot["links"] if link["origin"] == "link"]
        assert [c["id"] for c in cables] == ["uplink-ap-05"]
        switch = next(e for e in snapshot["entities"] if e["id"] == "SW-A1")
        assert switch["parent"] == "CAB-A"  # shown where its cabinet is
        assert (switch["position"]["x"], switch["position"]["y"]) == (2, 15)

        # The access point is dragged away: the cable follows, for every subscriber.
        await site.sign_in_as("operator")
        moved = await site.post("/api/views/yard/entities/AP-05/position", {"x": 50, "y": 22})
        assert moved.status_code == 200, moved.text
        async with asyncio.timeout(5):
            while True:
                message = await client.receive()
                cable = next(
                    (c for c in message.get("links", []) if c["id"] == "uplink-ap-05"), None
                )
                if cable is not None:
                    break
        assert cable["b"]["anchor"] == [50, 22, 2.8]  # moved by hand, it keeps its height


async def test_changes_carry_revisions_and_routes_can_be_tried_first(site: Api) -> None:
    await site.as_user("netadmin")
    assert (await site.post(LINKS, CABLE)).status_code == 201
    waypoints = {"route": {"waypoints": [{"at": [2, 22, 2.8]}]}}

    preview = await site.post(
        f"{LINKS}/route-preview", {"a": CABLE["a"], "b": CABLE["b"], **waypoints}
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["segments"][0]["points"] == [
        [2, 15, 1.767],
        [2, 22, 2.8],
        [30, 22, 2.8],
    ]
    assert (await site.get(f"{LINKS}/uplink-ap-05")).json()["revision"] == 1  # nothing saved

    changed = await change(site, f"{LINKS}/uplink-ap-05", {**waypoints, "status": "planned"}, 1)
    assert changed.status_code == 200, changed.text
    assert (changed.json()["revision"], changed.json()["spec"]["status"]) == (2, "planned")
    assert changed.json()["link"]["widget"]["states"] == ["planned"]
    stale = await change(site, f"{LINKS}/uplink-ap-05", {"status": "faulty"}, 1)
    assert stale.status_code == 412
    duplicate = await site.post(LINKS, CABLE)
    assert duplicate.status_code == 409


async def test_only_netadmin_changes_cables_whatever_the_access(site: Api) -> None:
    await site.as_user("netadmin")
    assert (await site.post(LINKS, CABLE)).status_code == 201
    for user in ("viewer", "operator", "editor", "admin"):
        await site.as_user(user)
        assert (await site.post(LINKS, {**CABLE, "id": "other"})).status_code == 403, user
        assert (
            await change(site, f"{LINKS}/uplink-ap-05", {"status": "faulty"})
        ).status_code == 403
        assert (await site.delete(f"{LINKS}/uplink-ap-05")).status_code == 403, user
        assert (await site.get(LINKS)).status_code == 200, user
    await site.logout()
    assert (await site.get(LINKS)).status_code == 401
    assert (await site.post(LINKS, {**CABLE, "id": "other"})).status_code == 401


async def test_the_view_decides_which_cables_and_ends_exist(site: Api) -> None:
    await site.as_user("netadmin")
    assert (await site.post(LINKS, CABLE)).status_code == 201
    hidden = "/api/views/no-switches/links"
    assert (await site.get(hidden)).json()["links"] == []  # the switch is filtered out
    assert (await site.get(f"{hidden}/uplink-ap-05")).status_code == 404
    refused = await site.post(hidden, {**CABLE, "id": "another"})
    assert refused.status_code == 404
    assert "no entity 'SW-A1' in this view" in refused.json()["detail"]
    assert (
        await site.post(LINKS, {**CABLE, "id": "x", "b": {"entity": "ghost"}})
    ).status_code == 404
    async with ws(site) as client:
        await client.send({"type": "subscribe", "view": "no-switches"})
        snapshot = await client.receive()
    assert [link for link in snapshot["links"] if link["origin"] == "link"] == []


async def test_entities_with_cables_are_not_deleted(site: Api) -> None:
    await site.as_user("netadmin")
    assert (await site.post(LINKS, CABLE)).status_code == 201
    refused = await site.delete("/api/views/yard/entities/AP-05")
    assert refused.status_code == 409
    assert "has cables (uplink-ap-05)" in refused.json()["detail"]
    assert (await site.delete(f"{LINKS}/uplink-ap-05")).status_code == 204
    assert (await site.delete("/api/views/yard/entities/AP-05")).status_code == 204
    runtime = runtime_of(site)
    assert runtime.links is not None
    assert runtime.links.get("uplink-ap-05") is None
    assert LinkSpec.model_validate(CABLE).b.entity == "AP-05"


async def test_graphql_reads_the_links_of_a_view(site: Api) -> None:
    await site.as_user("netadmin")
    assert (await site.post(LINKS, CABLE)).status_code == 201
    query = '{ view(slug: "yard") { live { links } } }'
    response = await site.post("/graphql", {"query": query})
    assert response.status_code == 200, response.text
    links = response.json()["data"]["view"]["live"]["links"]
    assert [link["id"] for link in links if link["origin"] == "link"] == ["uplink-ap-05"]


async def test_follow_these_walls_then_freeze_the_route(site: Api) -> None:
    await site.as_user("netadmin")
    body = {"a": {"entity": "SW-A1"}, "b": {"entity": "AP-01"}, "walls": ["a-wall-6"]}
    followed = await site.post(f"{LINKS}/follow-walls", body)
    assert followed.status_code == 200, followed.text
    waypoints = followed.json()["waypoints"]
    assert waypoints
    assert all(w["leg"] == "straight" and abs(w["at"][0] - 0.25) < 1e-6 for w in waypoints[:2])
    unknown = await site.post(f"{LINKS}/follow-walls", {**body, "walls": ["nope"]})
    assert unknown.status_code == 422

    cable = {**CABLE, "b": {"entity": "AP-01"}, "route": {"waypoints": waypoints}}
    assert (await site.post(LINKS, cable)).status_code == 201
    auto = await change(site, f"{LINKS}/uplink-ap-05", {"route": {"mode": "auto"}}, 1)
    assert auto.status_code == 200, auto.text
    pinned = await site.client.post(
        f"{LINKS}/uplink-ap-05/pin", headers={CSRF_HEADER: "1", "if-match": '"2"'}
    )
    assert pinned.status_code == 200, pinned.text
    info = pinned.json()
    assert (info["revision"], info["spec"]["route"]["pinned"]) == (3, True)
    assert info["route"] == auto.json()["route"]  # as built: the same route, frozen
    await site.as_user("operator")
    refused = await site.client.post(f"{LINKS}/uplink-ap-05/pin", headers={CSRF_HEADER: "1"})
    assert refused.status_code == 403


async def test_subscribers_are_told_whether_they_may_edit_cables(site: Api) -> None:
    for user, may in (("netadmin", True), ("operator", False), ("admin", False)):
        await site.as_user(user)
        async with ws(site) as client:
            await client.send({"type": "subscribe", "view": "yard"})
            snapshot = await client.receive()
        assert snapshot["view"]["can_edit_links"] is may, user


async def test_the_report_totals_the_routes_and_flags_copper_over_90_m(site: Api) -> None:
    await site.as_user("netadmin")
    around = [[2, 28, 0], [58, 28, 0], [58, 2, 0], [30, 2, 0]]
    long = {**CABLE, "id": "long", "route": {"waypoints": [{"at": p} for p in around]}}
    fibre = {**CABLE, "id": "fibre", "kind": "fiber", "b": {"entity": "CAB-B"}}
    for cable in (CABLE, long, fibre):
        assert (await site.post(LINKS, cable)).status_code == 201, cable["id"]

    report = (await site.get(f"{LINKS}/report")).json()
    rows = {row["id"]: row for row in report["cables"]}
    assert rows["long"]["too_long"] is True
    assert rows["uplink-ap-05"]["too_long"] is False
    assert rows["fibre"]["too_long"] is False  # fibre is not copper
    assert rows["long"]["with_slack"] == pytest.approx(rows["long"]["length"] * 1.1, abs=1e-3)
    listed = {c["spec"]["id"]: c for c in (await site.get(LINKS)).json()["links"]}
    assert listed["long"]["link"]["widget"]["states"] == ["too-long"]

    csv_text = (await site.get(f"{LINKS}/report.csv")).text
    lines = csv_text.strip().split("\n")
    assert lines[0].startswith("id,name,kind,status,a,a_port,b,b_port,length_m")
    total = sum(float(line.split(",")[8]) for line in lines[1:])
    routes = sum(c["route"]["length"] for c in listed.values())
    assert abs(total - routes) < 0.01  # the report's totals are the routes'
    materials = (await site.get(f"{LINKS}/materials.csv")).text.strip().split("\n")
    assert materials[0] == "kind,cables,length_m,with_slack_m"
    assert [m.split(",")[:2] for m in materials[1:]] == [["ethernet", "2"], ["fiber", "1"]]
    geojson = (await site.get(f"{LINKS}/report.geojson")).json()
    assert sorted(f["properties"]["id"] for f in geojson["features"]) == [
        "fibre",
        "long",
        "uplink-ap-05",
    ]


async def test_the_studio_starts_link_widgets_with_a_line(site: Api) -> None:
    await site.as_user("designer")
    created = await site.post("/api/widgets", {"id": "fibre-link", "type": "link", "kind": "fiber"})
    assert created.status_code == 201, created.text
    spec = created.json()["spec"]
    assert (spec["type"], spec["match"]["kind"], spec["base"]["line"]["width"]) == (
        "link",
        "fiber",
        2,
    )
    assert "view2d" not in spec["base"]

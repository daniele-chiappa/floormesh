from pathlib import Path
from typing import Any

import yaml

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from tests.api.conftest import AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"

AGV_VIEW = """
id: agv-only
title: AGV only
maps: [demo-plant]
floors: [A1]
filters:
  kinds: [agv]
  where: "attributes.battery < 50"
visibility: workspace
"""


async def test_views_from_yaml_or_json(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        from_yaml = await api.send("POST", "/api/views", AGV_VIEW, "application/yaml")
        from_json = await api.post(
            "/api/views", {"id": "people", "title": "People", "maps": ["demo-plant"]}
        )
        exported = await api.get("/api/views/agv-only/yaml")

    assert from_yaml.status_code == 201, from_yaml.text
    view = from_yaml.json()
    assert (view["slug"], view["access"], view["revision"]) == ("agv-only", "admin", 1)
    assert view["spec"]["filters"]["where"] == "attributes.battery < 50"
    assert view["spec"]["privacy"] == {"persons": "anonymized", "min_count": 3}
    assert from_json.status_code == 201
    assert exported.headers["content-type"].startswith("application/yaml")
    assert yaml.safe_load(exported.text) == view["spec"]


async def test_definitions_are_validated(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        base = {"id": "v", "title": "V", "maps": ["demo-plant"]}
        unknown_map = await api.post("/api/views", {**base, "maps": ["nowhere"]})
        unknown_floor = await api.post("/api/views", {**base, "floors": ["Z9"]})
        bad_filter = await api.post("/api/views", {**base, "filters": {"where": "stauts == 'x'"}})
        bad_syntax = await api.post("/api/views", {**base, "filters": {"where": "a && b"}})
        not_a_view = await api.send("POST", "/api/views", "- 1", "application/yaml")

    assert unknown_map.status_code == 422
    assert "unknown map 'nowhere'" in unknown_map.json()["detail"]
    assert "unknown floor(s) Z9" in unknown_floor.json()["detail"]
    assert "unknown name(s) stauts" in bad_filter.json()["detail"]
    assert "use 'and'" in bad_syntax.json()["detail"]
    assert not_a_view.status_code == 422


async def test_updates_use_revisions(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        created = (await api.send("POST", "/api/views", AGV_VIEW, "application/yaml")).json()
        spec = {**created["spec"], "title": "AGV fleet"}

        etag = (await api.get("/api/views/agv-only")).headers["etag"]
        saved = await api.send(
            "PUT",
            "/api/views/agv-only",
            yaml.safe_dump(spec),
            "application/yaml",
            **{"If-Match": etag},
        )
        stale = await api.send(
            "PUT",
            "/api/views/agv-only",
            yaml.safe_dump(spec),
            "application/yaml",
            **{"If-Match": etag},
        )
        renamed = await api.send(
            "PUT",
            "/api/views/agv-only",
            yaml.safe_dump({**spec, "id": "other"}),
            "application/yaml",
        )

    assert etag == '"1"'
    assert (saved.status_code, saved.json()["revision"], saved.json()["title"]) == (
        200,
        2,
        "AGV fleet",
    )
    assert stale.status_code == 412
    assert renamed.status_code == 422


async def test_public_views_protect_people(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        public = {"id": "pub", "title": "Pub", "maps": ["demo-plant"], "visibility": "public"}

        await api.as_user("editor")
        defaulted = await api.post("/api/views", public)
        refused = await api.post(
            "/api/views", {**public, "id": "pub2", "privacy": {"persons": "full"}}
        )

        await api.as_user("admin")
        unconfirmed = await api.post(
            "/api/views", {**public, "id": "pub3", "privacy": {"persons": "anonymized"}}
        )
        confirmed = await api.post(
            "/api/views?confirm_public_persons=true",
            {**public, "id": "pub4", "privacy": {"persons": "anonymized"}},
        )

    assert defaulted.json()["spec"]["privacy"] == {"persons": "hidden", "min_count": 3}
    assert refused.status_code == 422
    assert "only an administrator can confirm" in refused.json()["detail"]
    assert unconfirmed.status_code == 422
    assert "confirm_public_persons=true" in unconfirmed.json()["detail"]
    assert confirmed.status_code == 201


async def test_view_access(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.create_outsider()
        await api.as_user("editor")
        await api.post("/api/views", {"id": "private-one", "title": "P", "maps": ["demo-plant"]})

        await api.as_user("viewer")  # Viewers: read on everything
        assert (await api.get("/api/views/private-one")).json()["access"] == "read"
        assert (await api.delete("/api/views/private-one")).status_code == 403

        await api.as_user("outsider", "outsider-pass")
        visible = [v["slug"] for v in (await api.get("/api/views")).json()]
        assert "private-one" not in visible
        assert {"logistics-agv", "safety-people", "wallboard"} <= set(visible)  # workspace/public
        assert (await api.get("/api/views/private-one")).status_code == 404

        await api.as_user("editor")  # the creator administers it
        assert (await api.delete("/api/views/private-one")).status_code == 204


async def test_who_may_change_a_view_learns_which_teams_see_it(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        made = await api.post("/api/views", {"id": "shift", "title": "S", "maps": ["demo-plant"]})
        safety = (await api.post("/api/teams", {"name": "Safety", "access": "write"})).json()
        await api.put(f"/api/teams/{safety['id']}/resources/view/{made.json()['id']}")

        teams = (await api.get("/api/views/shift/teams")).json()["teams"]
        by_name = {team["name"]: team for team in teams}
        assert by_name["Safety"] == {"name": "Safety", "access": "write", "every": False,
                                     "members": 0}  # fmt: skip
        assert all(team["every"] for name, team in by_name.items() if name != "Safety")

        await api.as_user("viewer")  # reads every view, changes none
        assert (await api.get("/api/views/shift/teams")).status_code == 403


async def test_reading_a_view_is_enough_to_see_its_maps(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.create_outsider()
        await api.as_user("admin")
        hidden = await api.patch("/api/maps/demo-plant", {"visibility": "private"})
        assert hidden.status_code == 200, hidden.text

        await api.as_user("outsider", "outsider-pass")  # reads the workspace views, not the map
        base = "/api/views/logistics-agv/maps"
        through_view = await api.get(f"{base}/demo-plant/floors/A1/scene.json")
        direct = await api.get("/api/maps/demo-plant/floors/A1/scene.json")
        other_floor = await api.get(f"{base}/demo-plant/floors/B1/scene.json")
        other_map = await api.get(f"{base}/elsewhere/floors/A1/scene.json")
        unreadable_view = await api.get("/api/views/nope/maps/demo-plant/floors/A1/scene.json")
        by_floor = await api.get("/api/views/logistics-agv/floors/A1/scene.json")
        unknown_floor = await api.get("/api/views/logistics-agv/floors/Z9/scene.json")

    assert through_view.status_code == 200
    assert through_view.json()["site"] == "demo-plant"
    assert direct.status_code == 404
    assert other_floor.status_code == other_map.status_code == unreadable_view.status_code == 404
    assert by_floor.status_code == 200
    assert by_floor.json() == through_view.json()
    assert unknown_floor.status_code == 404


async def test_definitions_can_be_checked_without_saving(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        good = await api.post(
            "/api/views/check", {"id": "draft-view", "title": "Draft", "maps": ["demo-plant"]}
        )
        wrong_floor = await api.post(
            "/api/views/check",
            {"id": "draft-view", "title": "Draft", "maps": ["demo-plant"], "floors": ["Z9"]},
        )
        yaml_text = "id: y\ntitle: Y\nmaps: [demo-plant]\nfilters: { where: 'a && b' }\n"
        bad_yaml = await api.send("POST", "/api/views/check", yaml_text, "application/yaml")
        public_people = await api.post(
            "/api/views/check",
            {
                "id": "p",
                "title": "P",
                "maps": ["demo-plant"],
                "visibility": "public",
                "privacy": {"persons": "full"},
            },
        )
        listed = [v["slug"] for v in (await api.get("/api/views")).json()]

    assert good.json() == {"valid": True, "problems": []}
    assert wrong_floor.json()["valid"] is False
    assert "Z9" in wrong_floor.json()["problems"][0]
    assert bad_yaml.json()["valid"] is False
    assert "administrator" in public_people.json()["problems"][0]
    assert "draft-view" not in listed  # nothing was saved


async def test_views_keep_a_3d_camera(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        base = {"id": "v3d", "title": "3D", "maps": ["demo-plant"], "mode": "3d"}
        camera = {"center": [30, 15], "zoom": 1, "position": [30, -10, 25], "target": [30, 15, 0]}
        created = await api.post("/api/views", {**base, "camera": {**camera, "fov": 50}})
        half = await api.post(
            "/api/views", {**base, "id": "half", "camera": {"center": [0, 0], "target": [0, 0, 0]}}
        )
        wide = await api.post(
            "/api/views", {**base, "id": "wide", "camera": {**camera, "fov": 170}}
        )

    assert created.status_code == 201, created.text
    assert created.json()["spec"]["camera"] == {**camera, "fov": 50}
    assert half.status_code == 422
    assert "needs both position and target" in half.json()["detail"]
    assert wide.status_code == 422


async def test_views_open_with_a_default_layout_without_people(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        now = utc_now()
        runtime.ingestor.ingest(
            EntityPatch(
                id="p-7",
                source="badges",
                kind="person",
                position=Position(x=5, y=5, floor="A1", ts_source=now, ts_received=now),
            )
        )
        base = {"id": "room", "title": "Control room", "maps": ["demo-plant"]}
        layout = {
            "areas": {"right": {"mode": "tabs", "size": 360}},
            "windows": [
                {"entity": "agv-01", "dock": "right"},
                {"tool": "alarms", "dock": "right", "active": True},
                {"entity": "cart-1", "rect": {"x": 10, "y": 20, "width": 300, "height": 200}},
            ],
        }
        saved = await api.post("/api/views", {**base, "layout": layout})
        exported = yaml.safe_load((await api.get("/api/views/room/yaml")).text)

        def check(windows: list[dict[str, object]]) -> Any:
            return api.post("/api/views/check", {**base, "layout": {"windows": windows}})

        person = await check([{"entity": "p-7", "dock": "bottom"}])
        both = await check([{"entity": "agv-01", "tool": "alarms"}])
        neither = await check([{"dock": "left"}])
        twice = await check([{"entity": "agv-01"}, {"entity": "agv-01", "dock": "left"}])
        other_template = await check([{"entity": "agv-01"}, {"entity": "agv-01", "template": "x"}])
        too_many = await check([{"entity": f"agv-{i}"} for i in range(13)])
        nowhere = await check([{"entity": "agv-01", "dock": "top"}])

    assert saved.status_code == 201, saved.text
    assert saved.json()["spec"]["layout"] == {
        "areas": {"right": {"mode": "tabs", "size": 360}},
        "windows": [
            {
                "entity": "agv-01",
                "template": "popup",
                "tool": None,
                "dock": "right",
                "rect": None,
                "collapsed": False,
                "active": False,
            },
            {
                "entity": None,
                "template": "popup",
                "tool": "alarms",
                "dock": "right",
                "rect": None,
                "collapsed": False,
                "active": True,
            },
            {
                "entity": "cart-1",
                "template": "popup",
                "tool": None,
                "dock": None,
                "rect": {"x": 10.0, "y": 20.0, "width": 300.0, "height": 200.0},
                "collapsed": False,
                "active": False,
            },
        ],
    }
    assert exported["layout"] == saved.json()["spec"]["layout"]
    assert person.json() == {
        "valid": False,
        "problems": ["a default layout never opens a person's window (p-7)"],
    }
    for wrong, why in [
        (both, "one of the two"),
        (neither, "one of the two"),
        (twice, "two windows show agv-01/popup"),
        (too_many, "at most 12"),
        (nowhere, "'left', 'right' or 'bottom'"),
    ]:
        assert wrong.json()["valid"] is False
        assert why in "\n".join(wrong.json()["problems"]), wrong.json()
    assert other_template.json()["valid"] is True

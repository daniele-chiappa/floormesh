"""The MCP tools that read what views show now, and walking routes (iteration 16, Q4),
between floors too (ADR-0065)."""

from datetime import timedelta
from typing import Any

from floormesh.core.types import utc_now
from tests.api.conftest import AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_maps import call
from tests.api.test_navigation_api import tower
from tests.api.test_replay_api import recorded, report
from tests.api.test_tokens import DEMO, new_token


async def test_an_agent_reads_what_a_view_shows_now(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            views = {v["slug"]: v for v in (await call(client, "list_views"))["views"]}
            assert {"network", "logistics-agv"} <= set(views)
            assert views["network"]["maps"]

            now = await call(client, "view_now", view="network", limit=5)
            assert now["total"] >= 10  # the demo's cabinets, switches and access points
            assert sum(now["kinds"].values()) == now["total"]
            assert len(now["entities"]) == 5
            first: dict[str, Any] = now["entities"][0]
            assert {"id", "kind", "floor", "x", "y", "zones", "status"} <= set(first)
            assert {"attributes", "metrics"} <= set(first)
            assert all(
                v is None or isinstance(v, str | int | float | bool)
                for v in first["attributes"].values()
            )

            ids = [e["id"] for e in now["entities"]]
            cursor = now["next_cursor"]
            while cursor:
                page = await call(client, "view_now", view="network", limit=5, cursor=cursor)
                ids += [e["id"] for e in page["entities"]]
                cursor = page["next_cursor"]
            assert len(ids) == len(set(ids)) == now["total"]

            kind = first["kind"]
            some = await call(client, "view_now", view="network", kinds=[kind])
            assert {e["kind"] for e in some["entities"]} == {kind}

            alarms = await call(client, "view_alarms", view="network")
            assert alarms["total"] == len(alarms["alarms"])

            unknown = await client.call_tool("view_now", {"view": "nowhere"})
            assert unknown.is_error
            assert "nowhere" in text(unknown)


async def test_the_way_people_walk(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            way = await call(
                client, "route", map="demo-plant", floor="A1", start=[3, 3], goal=[57, 27]
            )
            [leg] = way["legs"]
            assert (leg["kind"], leg["floor"]) == ("walk", "A1")
            assert way["length"] > 54  # at least the straight line
            assert leg["points"][0] == [3, 3]
            nowhere = await client.call_tool(
                "route", {"map": "demo-plant", "floor": "A1", "start": [3, 3], "goal": [300, 300]}
            )
            assert nowhere.is_error
            assert "no way between these points" in text(nowhere)


async def test_the_way_between_floors(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.as_user("admin")
        await tower(api)
        assert (await api.post("/api/maps/tower/publish")).status_code == 200
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            trip = {"map": "tower", "floor": "T1", "start": [18, 2], "goal": [1, 11]}
            down = await call(client, "route", **trip, to_floor="T0")
            lift = await call(client, "route", **trip, to_floor="T0", avoid=["stairs"])
            nowhere = await client.call_tool("route", trip | {"to_floor": "T9"})

    assert [leg["kind"] for leg in down["legs"]] == ["walk", "stairs", "walk"]
    assert down["legs"][1]["vertical"] == "st1"
    assert [leg["kind"] for leg in lift["legs"]] == ["walk", "elevator", "walk"]
    assert nowhere.is_error
    assert "no floor 'T9'" in text(nowhere)


async def test_an_agent_reads_what_happened_in_a_view(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        since = utc_now()
        report(api, "agv-r1", x=5, y=5, status="moving")  # not line 3: not in the view
        await recorded(api)
        report(api, "agv-r1", tags=["line-3"])
        report(api, "agv-r1", x=30, y=6)  # into the press area
        await recorded(api)
        report(api, "agv-r1", status="blocked")
        await recorded(api)
        report(api, "agv-r1", status="moving")
        await recorded(api)
        report(api, "agv-r1", tags=[])  # out of the view
        await recorded(api)
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            happened = await call(client, "view_events", view="logistics-agv", since=since)
            mine = await call(
                client, "view_events", view="logistics-agv", since=since, entity="agv-r1"
            )
            pages, cursor = [], None
            while True:
                page = await call(
                    client, "view_events", view="logistics-agv", since=since,
                    entity="agv-r1", limit=2, cursor=cursor,
                )  # fmt: skip
                pages += page["events"]
                if (cursor := page["next_cursor"]) is None:
                    break
            stranger = await call(
                client, "view_events", view="logistics-agv", since=since, entity="agv-x"
            )
            too_long = await client.call_tool(
                "view_events",
                {"view": "logistics-agv", "since": (since - timedelta(days=2)).isoformat(),
                 "until": since.isoformat()},
            )  # fmt: skip

    kinds = [(e["type"], e["subject"]) for e in happened["events"]]
    assert ("zone.entered", "press-area") in kinds
    times = [e["ts"] for e in happened["events"]]
    assert times == sorted(times, reverse=True)  # the latest first
    statuses = [
        (e["data"]["status"], e["data"]["shown"]) for e in mine["events"] if e["type"] == "status"
    ]
    assert statuses == [
        (None, False),  # it left the view
        ("moving", True),
        ("blocked", True),
        ("moving", True),  # as it came into the view
        (None, False),  # before: the view did not show it
    ]
    assert {e["entity"] for e in mine["events"]} == {"agv-r1"}
    assert pages == list(mine["events"])
    assert stranger["events"] == []
    assert too_long.is_error
    assert "at most 24 hours" in text(too_long)


async def test_an_agent_reads_a_view_s_places(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            views = [v["slug"] for v in (await call(client, "list_views"))["views"]]
            found = {view: await call(client, "view_places", view=view) for view in views}
            shown = {view: places for view, places in found.items() if places["total"]}
            assert shown, "a demo view shows places"
            view, places = next(iter(shown.items()))
            first = await call(client, "view_places", view=view, limit=1)
    listed = places["places"]
    assert len(listed) == places["total"]
    assert {"id", "level", "entities", "people", "shift", "metrics"} <= set(listed[0])
    assert "energy" not in listed[0]
    seen: set[str] = set()
    for place in listed:  # each after its parent
        assert place["parent"] is None or place["parent"] in seen
        seen.add(place["id"])
    assert first["places"] == listed[:1]
    assert (first["next_cursor"] is None) == (places["total"] == 1)


def test_view_now_gives_simple_attributes_cut_short() -> None:
    from floormesh.api.mcp.live import MAX_ATTRIBUTES, MAX_TEXT_ATTRIBUTE, _simple

    simple = _simple(
        {"phase": "running", "pieces": 12, "ok": True, "order": None, "note": "x" * 500,
         "tags": ["a"], "shell": {"id": "s"}} | {f"k{i}": i for i in range(40)}
    )  # fmt: skip
    assert simple["phase"] == "running"
    assert (simple["pieces"], simple["ok"], simple["order"]) == (12, True, None)
    assert simple["note"] == "x" * MAX_TEXT_ATTRIBUTE
    assert not {"tags", "shell"} & set(simple)  # lists and objects: left out
    assert len(simple) == MAX_ATTRIBUTES

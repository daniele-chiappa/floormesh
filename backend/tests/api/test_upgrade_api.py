"""After an upgrade (iteration 17, step 11): published maps are served from what an earlier
FloorMesh built while this one builds them again, in the background."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from floormesh.mapping import builder
from floormesh.mapping.cache import SceneCache
from floormesh.views.maps import MapService
from tests.api.conftest import Api
from tests.api.test_map_jobs_api import runtime_of
from tests.api.test_maps_api import make_map

SCENE = "/api/maps/hall/floors/B1/scene.json"
UPGRADED = "floormesh 99 pipeline 99"


async def published(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    assert (await api.post("/api/maps/hall/publish")).status_code == 200


async def upgraded(api: Api, monkeypatch: pytest.MonkeyPatch, *, reports: bool) -> MapService:
    """The backend as a newer FloorMesh finds the map published: a pipeline of its own, the
    store of the earlier one (with or without its reports, which FloorMesh 0.7 did not
    keep), the scenes it read gone with its restart."""
    maps = runtime_of(api).maps
    assert maps is not None
    assets = maps.cache._assets
    if not reports:
        for key in await assets.keys("scenes/"):
            if key.endswith("report.json"):
                await assets.delete(key)
    monkeypatch.setattr(builder, "pipeline_fingerprint", lambda: UPGRADED)
    maps.cache = SceneCache(assets, pipeline=UPGRADED)
    maps._read.clear()
    return maps


def held(maps: MapService) -> tuple[asyncio.Event, list[str]]:
    """Builds wait until the event is set: what is served meanwhile is what was."""
    release = asyncio.Event()
    run: Callable[..., Any] = maps.jobs.run
    built: list[str] = []

    async def waiting(job: Callable[..., Any], *args: Any) -> Any:
        await release.wait()
        built.append(job.__name__)
        return await run(job, *args)

    maps.jobs.run = waiting  # type: ignore[method-assign]
    return release, built


async def settled(maps: MapService) -> None:
    for _ in range(200):
        if not maps._rebuilds:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("still building")


@pytest.mark.parametrize("reports", [True, False], ids=["0.8", "0.7"])
async def test_published_maps_are_served_while_they_build_again(
    api: Api, monkeypatch: pytest.MonkeyPatch, reports: bool
) -> None:
    await published(api)
    before = await api.get(SCENE)
    maps = await upgraded(api, monkeypatch, reports=reports)
    release, built = held(maps)

    zones = await maps.published_zones()
    served = await api.get(SCENE)
    scene = await maps.scene(None, "hall", "B1")

    assert {zone.id for zone in zones} == {"hot-press"}
    assert served.status_code == 200
    assert served.headers["etag"] == before.headers["etag"]  # the earlier build's
    assert served.json() == before.json()
    assert scene.floor.id == "B1"
    assert built == []  # nothing built yet: all of it from the earlier store
    assert maps._rebuilds  # building again, in the background

    release.set()
    await settled(maps)
    after = await api.get(SCENE)

    assert built == ["build_site"]  # once, for all who asked
    assert after.headers["etag"] != before.headers["etag"]
    assert [z.id for z in await maps.published_zones()] == ["hot-press"]


async def test_a_draft_is_not_served_from_an_earlier_build(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    await published(api)
    maps = await upgraded(api, monkeypatch, reports=True)
    assert (await api.get("/api/maps/hall/draft")).status_code == 200  # a new draft
    release, built = held(maps)

    asking = asyncio.ensure_future(api.get(f"{SCENE}?version=draft"))
    await asyncio.sleep(0.3)

    assert not asking.done()  # the editor waits for this FloorMesh's build
    release.set()
    answer = await asking
    assert answer.status_code == 200
    assert "build_site" in built

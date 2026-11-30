"""Builds outside transactions, once for all who ask (iteration 17, step 8)."""

import asyncio
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from floormesh.mapping.jobs import build_site
from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory
from tests.api.test_maps_api import MANIFEST, make_map


def runtime_of(api: Api) -> Runtime:
    return api.client._transport.app.state.runtime  # type: ignore[attr-defined,no-any-return]


async def test_who_asks_for_the_same_build_waits_for_the_same(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    maps = runtime_of(api).maps
    assert maps is not None
    kinds: list[str] = []
    maps.on_job = lambda kind, _: kinds.append(kind)

    answers = await asyncio.gather(
        api.post("/api/maps/hall/draft/build"),
        api.post("/api/maps/hall/draft/build"),
        api.post("/api/maps/hall/draft/check"),
    )

    assert [a.status_code for a in answers] == [200, 200, 200]
    assert kinds == ["draft"]
    assert answers[0].json() == answers[1].json()


async def test_a_draft_edited_while_it_builds_is_not_published(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    maps = runtime_of(api).maps
    assert maps is not None
    run: Callable[..., Any] = maps.jobs.run

    async def edited_meanwhile(job: Callable[..., Any], *args: Any) -> Any:
        done = await run(job, *args)
        if job is build_site:  # no transaction holds the draft: an editor saves meanwhile
            changed = MANIFEST.format(floor="B2")
            saved = await api.send(
                "PUT", "/api/maps/hall/draft/manifest", changed, "application/yaml"
            )
            assert saved.status_code == 200, saved.text
        return done

    maps.jobs.run = edited_meanwhile  # type: ignore[method-assign]
    refused = await api.post("/api/maps/hall/publish")
    maps.jobs.run = run  # type: ignore[method-assign]

    assert refused.status_code == 409
    assert "changed while it was built" in refused.json()["detail"]
    info = (await api.get("/api/maps/hall")).json()
    assert info["published"] is None
    assert info["draft"]["floors"] == ["B2"]
    assert (await api.post("/api/maps/hall/publish")).status_code == 200


async def test_a_build_done_once_is_not_done_again(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    maps = runtime_of(api).maps
    assert maps is not None
    kinds: list[str] = []
    maps.on_job = lambda kind, _: kinds.append(kind)

    checked = await api.post("/api/maps/hall/draft/check")
    preview = await api.post("/api/maps/hall/draft/floors/B1/build")
    published = await api.post("/api/maps/hall/publish")
    scene = await api.get("/api/maps/hall/floors/B1/scene.json")
    glb = await api.get("/api/maps/hall/floors/B1/scene.glb")

    assert [a.status_code for a in (checked, preview, published, scene, glb)] == [200] * 5
    # The check built the draft; the editor's floor, the publication and the published
    # scenes came from that build.
    assert kinds == ["draft"]
    assert preview.json()["scene"] == scene.json()


def lines(count: int) -> bytes:
    """A drawing of `count` short lines, as DXF R12 writes it."""
    entities = "".join(
        f"0\nLINE\n8\nL{n % 7}\n10\n{x}\n20\n{y}\n11\n{x + 0.5}\n21\n{y}\n"
        for n in range(count)
        for x, y in [(n % 500, n // 500)]
    )
    return f"0\nSECTION\n2\nENTITIES\n{entities}0\nENDSEC\n0\nEOF\n".encode()


async def test_a_build_past_its_time_is_stopped_and_said(running_app: AppFactory) -> None:
    limits = {"build_workers": 1, "build_timeout": timedelta(milliseconds=300)}
    async with running_app(**limits) as api:
        await api.as_user("editor")
        assert (await api.post("/api/maps", {"slug": "big", "title": "Big"})).status_code == 201
        upload = await api.put_bytes(
            "/api/maps/big/draft/files/maps/plan.dxf", lines(60_000), "application/dxf"
        )
        assert upload.status_code == 200, upload.text
        manifest = (
            "site: big\nfloors:\n  - id: G1\n    sources: [{file: maps/plan.dxf, units: m}]\n"
            'layer_rules:\n  - {match: ".*", generator: passthrough}\n'
        )
        saved = await api.send("PUT", "/api/maps/big/draft/manifest", manifest, "application/yaml")
        assert saved.status_code == 200, saved.text

        started = time.perf_counter()
        refused = await api.post("/api/maps/big/draft/build")
        took = time.perf_counter() - started
        maps = await api.get("/api/maps")

    assert refused.status_code == 422
    assert "took longer than 0.3 s" in refused.json()["detail"]
    assert took < 10  # stopped, not waited for
    assert maps.status_code == 200  # the backend goes on

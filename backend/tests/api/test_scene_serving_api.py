"""Scenes served as the store keeps them (iteration 17, step 10): gzipped for clients
that take it, with an ETag naming their build; the backend's own reads read each once."""

import gzip
import json

from tests.api.conftest import Api
from tests.api.test_map_jobs_api import runtime_of
from tests.api.test_maps_api import MANIFEST, make_map

SCENE = "/api/maps/hall/floors/B1/scene.json"


async def published_hall(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    assert (await api.post("/api/maps/hall/publish")).status_code == 200


async def test_scenes_go_out_gzipped_to_who_takes_it(api: Api) -> None:
    await published_hall(api)

    zipped = await api.client.get(SCENE, headers={"Accept-Encoding": "gzip"})
    plain = await api.client.get(SCENE, headers={"Accept-Encoding": "identity"})

    assert zipped.status_code == plain.status_code == 200
    assert zipped.headers["content-encoding"] == "gzip"
    assert "content-encoding" not in plain.headers
    assert zipped.json() == plain.json()  # httpx takes gzip off
    assert zipped.headers["vary"] == "Accept-Encoding"
    assert plain.json()["floor"]["id"] == "B1"


async def test_a_client_that_has_a_scene_is_told_so(api: Api) -> None:
    await published_hall(api)

    first = await api.get(SCENE)
    again = await api.client.get(SCENE, headers={"If-None-Match": first.headers["etag"]})

    assert first.headers["etag"].startswith('"')
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == first.headers["etag"]


async def test_a_draft_s_scene_names_its_build(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    url = f"{SCENE}?version=draft"

    first = await api.get(url)
    renamed = await api.send(
        "PUT", "/api/maps/hall/draft/manifest", MANIFEST.format(floor="B1") + "north: 30\n",
        "application/yaml",
    )  # fmt: skip
    second = await api.get(url)

    assert renamed.status_code == 200, renamed.text
    assert first.status_code == second.status_code == 200
    assert first.headers["etag"] != second.headers["etag"]


async def test_the_editor_s_preview_is_made_around_the_scene_s_bytes(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")

    preview = await api.post("/api/maps/hall/draft/floors/B1/build")
    scene = await api.get(f"{SCENE}?version=draft")

    assert preview.status_code == 200
    body = preview.json()
    assert set(body) == {"report", "scene", "sources"}
    assert body["scene"] == scene.json()
    assert body["report"]["floor"] == "B1"


async def test_the_backend_reads_a_scene_once(api: Api) -> None:
    await published_hall(api)
    maps = runtime_of(api).maps
    assert maps is not None

    first = await maps.scene(None, "hall", "B1")
    second = await maps.scene(None, "hall", "B1")

    assert first is second


async def test_scenes_stored_gzipped_are_the_json(api: Api) -> None:
    await published_hall(api)
    maps = runtime_of(api).maps
    assert maps is not None
    source_hash = (await api.get("/api/maps/hall")).json()["published"]["source_hash"]

    raw = await maps.cache.scene_json(source_hash, "B1")
    zipped = await maps.cache.scene_json(source_hash, "B1", gz=True)

    assert raw is not None
    assert zipped is not None
    assert json.loads(gzip.decompress(zipped)) == json.loads(raw)

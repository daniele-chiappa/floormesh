from pathlib import Path

import pytest
import yaml

from tests.api.conftest import Api, AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" '
    b'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 100 50">'
    b'<g inkscape:groupmode="layer" inkscape:label="floor"><rect width="100" height="50"/></g>'
    b'<g inkscape:groupmode="layer" inkscape:label="zone:danger">'
    b'<rect x="10" y="10" width="10" height="10" data-id="%s"/></g>'
    b'<g inkscape:groupmode="layer" inkscape:label="sketch"><line x1="0" y1="0" x2="5" y2="5"/></g>'
    b"</svg>"
)

MANIFEST = """
site: ignored-the-map-id-wins
floors:
  - id: {floor}
    sources:
      - file: maps/hall.svg
        units: m
layer_rules:
  - {{match: "^floor$", generator: floor}}
  - {{match: "^zone[:_-](?P<type>\\\\w+)$", generator: zone}}
"""


async def make_map(api: Api, slug: str, *, floor: str = "B1", zone: str = "hot-press") -> None:
    assert (await api.post("/api/maps", {"slug": slug, "title": slug.title()})).status_code == 201
    upload = await api.put_bytes(
        f"/api/maps/{slug}/draft/files/maps/hall.svg", SVG % zone.encode(), "image/svg+xml"
    )
    assert upload.status_code == 200, upload.text
    manifest = await api.send(
        "PUT", f"/api/maps/{slug}/draft/manifest", MANIFEST.format(floor=floor), "application/yaml"
    )
    assert manifest.status_code == 200, manifest.text


async def test_editors_create_maps_viewers_cannot(api: Api) -> None:
    await api.as_user("viewer")
    assert (await api.post("/api/maps", {"slug": "hall", "title": "Hall"})).status_code == 403

    await api.as_user("editor")
    created = await api.post("/api/maps", {"slug": "hall", "title": "Hall"})
    duplicate = await api.post("/api/maps", {"slug": "hall", "title": "Hall"})

    assert created.status_code == 201
    assert created.json()["access"] == "admin"  # the creator is the map's admin
    assert created.json()["draft"]["number"] == 1
    assert created.json()["published"] is None
    assert duplicate.status_code == 409


async def test_draft_build_preview_publish(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")

    build = await api.post("/api/maps/hall/draft/build")
    assert build.status_code == 200, build.text
    [floor] = build.json()["floors"]
    assert floor["floor"] == "B1"
    assert floor["zones"] == ["hot-press"]
    assert floor["primitives"] == {"floor": 1, "zone": 1}
    assert floor["warnings"] == ["layer 'sketch' matches no rule: 1 shape(s) skipped"]
    assert floor["warning_phrases"] == [
        {"key": "build.layer.noRule", "params": {"layer": "sketch", "n": 1}}
    ]

    draft_scene = await api.get("/api/maps/hall/floors/B1/scene.json?version=draft")
    assert draft_scene.status_code == 200
    assert draft_scene.json()["site"] == "hall"  # the manifest's site is the map id
    assert (await api.get("/api/maps/hall/floors/B1/scene.json")).status_code == 404  # unpublished

    await api.as_user("viewer")
    assert (await api.get("/api/maps/hall/floors/B1/scene.json?version=draft")).status_code == 403
    assert (await api.post("/api/maps/hall/publish")).status_code == 403

    await api.as_user("editor")
    published = await api.post("/api/maps/hall/publish")
    assert published.status_code == 200
    assert published.json()["published"]["number"] == 1
    assert published.json()["draft"] is None

    await api.as_user("viewer")
    scene = await api.get("/api/maps/hall/floors/B1/scene.json")
    glb = await api.get("/api/maps/hall/floors/B1/scene.glb")
    assert scene.status_code == 200
    assert (glb.headers["content-type"], glb.content[:4]) == ("model/gltf-binary", b"glTF")
    assert (await api.get("/api/maps/hall/floors/Z9/scene.json")).status_code == 404


async def test_new_drafts_start_from_the_published_version_and_rollback(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await api.post("/api/maps/hall/publish")

    draft = (await api.get("/api/maps/hall/draft")).json()
    assert draft["version"]["number"] == 2
    assert [f["path"] for f in draft["files"]] == ["maps/hall.svg"]
    await api.put_bytes(
        "/api/maps/hall/draft/files/maps/hall.svg", SVG % b"cold-press", "image/svg+xml"
    )
    await api.post("/api/maps/hall/publish")
    zones = (await api.post("/api/maps/hall/draft/build")).json()["floors"][0]["zones"]
    assert zones == ["cold-press"]

    rolled_back = await api.post("/api/maps/hall/rollback", {"version": 1})
    versions = (await api.get("/api/maps/hall/versions")).json()

    assert rolled_back.json()["published"]["number"] == 1
    assert [(v["number"], v["status"]) for v in versions] == [
        (1, "published"),
        (2, "archived"),
        (3, "draft"),
    ]
    assert (await api.post("/api/maps/hall/rollback", {"version": 3})).status_code == 409


async def test_floors_and_zones_are_unique_across_published_maps(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "north", floor="N1", zone="press")
    await api.post("/api/maps/north/publish")

    await make_map(api, "south", floor="N1", zone="dock")
    floor_clash = await api.post("/api/maps/south/publish")
    await api.send(
        "PUT", "/api/maps/south/draft/manifest", MANIFEST.format(floor="S1"), "application/yaml"
    )
    await api.put_bytes(
        "/api/maps/south/draft/files/maps/hall.svg", SVG % b"press", "image/svg+xml"
    )
    zone_clash = await api.post("/api/maps/south/publish")

    assert floor_clash.status_code == 409
    assert "floor 'N1' is already used by the published map 'north'" in floor_clash.json()["detail"]
    assert zone_clash.status_code == 409
    assert "zone 'press'" in zone_clash.json()["detail"]


async def test_the_editor_is_told_which_zone_ids_other_maps_use(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "north", floor="N1", zone="press")
    await api.post("/api/maps/north/publish")
    await make_map(api, "south", floor="S1", zone="dock")

    south = await api.get("/api/maps/south/draft/taken")
    north = await api.get("/api/maps/north/draft/taken")
    await api.as_user("viewer")
    viewer = await api.get("/api/maps/south/draft/taken")

    assert south.status_code == 200
    assert south.json() == {"zones": ["press"]}
    assert north.json() == {"zones": []}  # its own published zones are its draft's to keep
    assert viewer.status_code == 403


async def test_draft_validation(running_app: AppFactory) -> None:
    async with running_app(max_upload_mb=1) as api:
        await api.as_user("editor")
        await api.post("/api/maps", {"slug": "hall", "title": "Hall"})

        no_manifest = await api.post("/api/maps/hall/draft/build")
        bad_manifest = await api.send(
            "PUT", "/api/maps/hall/draft/manifest", "floors: []", "application/yaml"
        )
        not_a_mapping = await api.send(
            "PUT", "/api/maps/hall/draft/manifest", "- a list", "application/yaml"
        )
        await api.send(
            "PUT", "/api/maps/hall/draft/manifest", MANIFEST.format(floor="B1"), "application/yaml"
        )
        missing_file = await api.post("/api/maps/hall/draft/build")
        too_big = await api.put_bytes(
            "/api/maps/hall/draft/files/big.dxf", b"0" * (1024 * 1024 + 1), "application/dxf"
        )
        traversal = await api.put_bytes(
            "/api/maps/hall/draft/files/..%2F..%2Fetc%2Fpasswd", b"x", "text/plain"
        )
        no_such_file = await api.delete("/api/maps/hall/draft/files/nope.svg")

    assert no_manifest.status_code == 422
    assert "no site manifest" in no_manifest.json()["detail"]
    assert bad_manifest.status_code == 422
    assert not_a_mapping.status_code == 422
    assert missing_file.status_code == 422
    assert "missing source file 'maps/hall.svg'" in missing_file.json()["detail"]
    assert too_big.status_code == 413
    assert traversal.status_code == 422
    assert no_such_file.status_code == 404


async def test_private_maps_are_invisible_to_users_without_access(api: Api) -> None:
    await api.create_outsider()
    await api.as_user("editor")
    await api.post("/api/maps", {"slug": "secret", "title": "Secret"})
    await api.post("/api/maps", {"slug": "shared", "title": "Shared", "visibility": "workspace"})

    await api.as_user("outsider", "outsider-pass")
    listed = [m["slug"] for m in (await api.get("/api/maps")).json()]

    assert listed == ["shared"]
    assert (await api.get("/api/maps/secret")).status_code == 404
    assert (await api.get("/api/maps/shared")).json()["access"] == "read"
    assert (await api.get("/api/maps/shared")).json()["draft"] is None  # drafts need write


async def test_managing_a_map_needs_admin_access(api: Api) -> None:
    await api.as_user("admin")
    await api.post("/api/maps", {"slug": "hall", "title": "Hall"})

    await api.as_user("editor")  # Editors: write on everything, admin on nothing
    renamed = await api.patch("/api/maps/hall", {"title": "Main hall"})
    hidden = await api.patch("/api/maps/hall", {"visibility": "public"})
    deleted = await api.delete("/api/maps/hall")

    assert (renamed.status_code, renamed.json()["title"]) == (200, "Main hall")
    assert (hidden.status_code, deleted.status_code) == (403, 403)

    await api.as_user("admin")
    assert (await api.delete("/api/maps/hall")).status_code == 204
    assert (await api.get("/api/maps/hall")).status_code == 404


async def test_the_demo_site_is_seeded_and_its_zones_are_live(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("viewer")
        demo = (await api.get("/api/maps/demo-plant")).json()
        views = [v["slug"] for v in (await api.get("/api/views")).json()]
        runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = {zone.id: zone.type for zone in runtime.zones.zones}

    assert (demo["visibility"], demo["published"]["floors"]) == ("workspace", ["A1"])
    assert views == [
        "building",
        "cad-halls",
        "control-room",
        "logistics-agv",
        "network",
        "occupancy",
        "offices",
        "production",
        "safety-people",
        "wallboard",
        "warehouse",
        "wifi-survey",
    ]
    assert zones["press-area"] == "danger"
    assert zones["assembly"] == "area"  # the production hall's (floor P1)
    assert zones["racking"] == "area"  # the warehouse's (floor W1)
    assert "walk-assembly" not in zones  # walkways raise no zone events


@pytest.mark.parametrize("document", [MANIFEST.format(floor="B1")])
async def test_manifests_can_be_sent_as_json_too(api: Api, document: str) -> None:
    await api.as_user("editor")
    await api.post("/api/maps", {"slug": "hall", "title": "Hall"})

    response = await api.client.put(
        "/api/maps/hall/draft/manifest",
        json=yaml.safe_load(document),
        headers={"X-FloorMesh-Request": "1"},
    )

    assert response.status_code == 200
    assert response.json()["manifest"]["site"] == "hall"
    assert response.json()["version"]["floors"] == ["B1"]

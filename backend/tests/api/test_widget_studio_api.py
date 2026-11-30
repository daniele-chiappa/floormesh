"""The widget studio: widgets defined in the web client, their drafts and versions (ADR-0018)."""

import asyncio
import json
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_map_editing_api import put_sketch, sketch
from tests.api.test_maps_api import make_map
from tests.api.test_ws_api import DEMO, put, ws

ICON = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">
  <rect data-part="body" x="0" y="0" width="100" height="60" fill="#8a8f98"/>
  <rect data-part="lid" x="10" y="10" width="80" height="40" fill="#3b7dd8"/>
</svg>
"""

BIN: dict[str, Any] = {
    "name": "Bin",
    "match": {"kind": "bin"},
    "parts": ["body", "lid"],
    "base": {
        "view2d": {"icon": "icon.svg", "size": [1.2, 0.8]},
        "templates": {"popup": "popup.html"},
    },
    "states": [{"id": "full", "when": "status == 'full'", "parts": {"lid": {"color": "#e24b4a"}}}],
    "events": [
        {
            "on": "zone.entered",
            "templates": {"popup": "popup-zone.html"},
            "auto_open": "popup",
            "duration": "30s",
        }
    ],
    "interaction": {"draggable": True},
}


async def put_file(api: Api, widget: str, name: str, data: bytes, etag: str | None = None) -> Any:
    headers = {"X-FloorMesh-Request": "1", "content-type": "application/octet-stream"}
    if etag is not None:
        headers["if-match"] = f'"{etag}"'
    return await api.client.put(
        f"/api/widgets/{widget}/draft/files/{name}", content=data, headers=headers
    )


async def put_spec(api: Api, widget: str, spec: dict[str, Any], etag: str | None = None) -> Any:
    headers = {"if-match": f'"{etag}"'} if etag is not None else {}
    return await api.send(
        "PUT", f"/api/widgets/{widget}/draft/spec", json.dumps(spec), "application/json", **headers
    )


async def make_bin(api: Api) -> dict[str, Any]:
    """The bin widget of the plan's first criterion, as a draft that builds."""
    created = await api.post("/api/widgets", {"id": "bin", "kind": "bin"})
    assert created.status_code == 201, created.text
    for name, data in (
        ("icon.svg", ICON),
        ("popup.html", b"<h3>{{id}}</h3>"),
        ("popup-zone.html", b"<h3>{{id}} entered {{event.zone.id}}</h3>"),
    ):
        assert (await put_file(api, "bin", name, data)).status_code == 200
    saved = await put_spec(api, "bin", BIN)
    assert saved.status_code == 200, saved.text
    draft: dict[str, Any] = saved.json()
    return draft


async def entry(api: Api, widget: str) -> dict[str, Any]:
    catalog = (await api.get("/api/widgets/catalog")).json()
    found: dict[str, Any] = next(w for w in catalog["widgets"] if w["id"] == widget)
    return found


async def test_everyone_reads_the_catalog_only_managers_change_widgets(api: Api) -> None:
    for user, manages in (
        ("viewer", False),
        ("editor", False),
        ("designer", True),
        ("admin", True),
    ):
        await api.as_user(user)
        catalog = await api.get("/api/widgets/catalog")
        assert catalog.status_code == 200
        assert catalog.json()["can_manage"] is manages, user
        generic = next(w for w in catalog.json()["widgets"] if w["id"] == "generic")
        assert generic["system"] is True
        assert generic["custom"] is False

    await api.as_user("designer")
    await make_bin(api)
    for user in ("viewer", "editor", "operator"):
        await api.as_user(user)
        for response in (
            await api.post("/api/widgets", {"id": "crate"}),
            await api.get("/api/widgets/bin/draft"),
            await put_spec(api, "bin", BIN),
            await put_file(api, "bin", "icon.svg", ICON),
            await api.post("/api/widgets/bin/publish"),
            await api.post("/api/widgets/bin/rollback", {"version": 1}),
            await api.delete("/api/widgets/bin"),
            await api.get("/api/widgets/bin/usage"),
        ):
            assert response.status_code == 403, (user, response.request.url)
        assert "widgets:manage" in (await api.get("/api/widgets/bin/draft")).json()["detail"]

    await api.logout()
    assert (await api.get("/api/widgets/catalog")).status_code == 401


async def test_a_widget_made_from_scratch_builds_and_starts_as_a_draft(api: Api) -> None:
    await api.as_user("designer")

    created = await api.post("/api/widgets", {"id": "crate", "name": "Crate", "kind": "crate"})

    assert created.status_code == 201, created.text
    draft = created.json()
    assert created.headers["etag"] == f'"{draft["etag"]}"'
    assert draft["version"]["number"] == 1
    assert draft["version"]["status"] == "draft"
    assert draft["spec"]["id"] == "crate"
    assert draft["spec"]["match"] == {"kind": "crate"}
    assert [f["name"] for f in draft["files"]] == ["icon.svg"]
    assert draft["problems"] == []
    listed = await entry(api, "crate")
    assert {k: listed[k] for k in ("name", "kind", "system", "custom", "published", "draft")} == {
        "name": "Crate",
        "kind": "crate",
        "system": False,
        "custom": True,
        "published": None,
        "draft": 1,
    }
    assert (await api.post("/api/widgets", {"id": "crate"})).status_code == 409
    icon = await api.get("/api/widgets/crate/draft/files/icon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/svg+xml"
    assert "sandbox" in icon.headers["content-security-policy"]
    assert icon.headers["cache-control"] == "no-store"


async def test_publishing_rolling_back_and_the_next_draft(api: Api) -> None:
    await api.as_user("designer")
    draft = await make_bin(api)
    assert draft["problems"] == []
    assert [f["name"] for f in draft["files"]] == ["icon.svg", "popup-zone.html", "popup.html"]

    published = await api.post("/api/widgets/bin/publish")
    assert published.status_code == 200, published.text
    assert published.json()["published"] == 1
    assert published.json()["draft"] is None
    assert (await api.post("/api/widgets/bin/publish")).status_code == 409  # no draft

    # The next change starts a draft from the published version, with its files.
    second = (await api.get("/api/widgets/bin/draft")).json()
    assert second["version"]["number"] == 2
    assert second["spec"] == {**BIN, "id": "bin"}
    assert [f["name"] for f in second["files"]] == [f["name"] for f in draft["files"]]
    renamed = await put_spec(api, "bin", {**BIN, "name": "Waste bin"}, second["etag"])
    assert renamed.status_code == 200
    assert (await api.post("/api/widgets/bin/publish")).json()["published"] == 2
    assert (await entry(api, "bin"))["name"] == "Waste bin"

    statuses = [
        (v["number"], v["status"]) for v in (await api.get("/api/widgets/bin/versions")).json()
    ]
    assert statuses == [(1, "archived"), (2, "published")]
    rolled = await api.post("/api/widgets/bin/rollback", {"version": 1})
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["published"] == 1
    assert (await entry(api, "bin"))["name"] == "Bin"
    statuses = [
        (v["number"], v["status"]) for v in (await api.get("/api/widgets/bin/versions")).json()
    ]
    assert statuses == [(1, "published"), (2, "archived")]
    assert (await api.post("/api/widgets/bin/rollback", {"version": 1})).status_code == 409


async def test_a_page_reading_the_next_draft_twice_at_once_gets_one(api: Api) -> None:
    # The studio, right after a publication, reads the draft and its preview together: both
    # find no draft, and only one may make it.
    await api.as_user("designer")
    await make_bin(api)
    assert (await api.post("/api/widgets/bin/publish")).status_code == 200

    got = await asyncio.gather(
        api.get("/api/widgets/bin/draft"),
        api.post("/api/widgets/bin/preview"),
        api.get("/api/widgets/bin/draft"),
    )

    assert [r.status_code for r in got] == [200, 200, 200], [r.text for r in got]
    assert got[0].json()["etag"] == got[2].json()["etag"]
    numbers = [v["number"] for v in (await api.get("/api/widgets/bin/versions")).json()]
    assert numbers == [1, 2]


async def test_stale_changes_are_refused(api: Api) -> None:
    await api.as_user("designer")
    draft = await make_bin(api)

    saved = await put_spec(api, "bin", {**BIN, "name": "One"}, draft["etag"])
    assert saved.status_code == 200
    assert saved.json()["etag"] != draft["etag"]

    assert (await put_spec(api, "bin", {**BIN, "name": "Two"}, draft["etag"])).status_code == 412
    assert (await put_file(api, "bin", "icon.svg", ICON, draft["etag"])).status_code == 412


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        (
            "icon.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "<script> elements are not allowed",
        ),
        (
            "icon.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><rect/></svg>',
            "event handlers (onload) are not allowed",
        ),
        (
            "badge.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xlink">'
            b'<use x:href="https://example.com/a.svg#b"/></svg>',
            "references to other files or sites are not allowed",
        ),
        (
            "icon.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(x.css);</style></svg>',
            "styles may not import",
        ),
        (
            "icon.svg",
            b'<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>',
            "not a readable SVG file",
        ),
        ("icon.svg", b"<html></html>", "its root element is not <svg>"),
        ("model.glb", b"not a model", "model.glb"),
        ("script.js", b"alert(1)", "only these kinds of files can be used"),
        ("popup.html", b"\xff\xfe\x00", "is not UTF-8 text"),
        ("my icon.svg", ICON, "file names use letters"),
    ],
)
async def test_unsafe_or_unusable_files_are_refused(
    api: Api, name: str, data: bytes, message: str
) -> None:
    await api.as_user("designer")
    await api.post("/api/widgets", {"id": "crate"})

    response = await put_file(api, "crate", name, data)

    assert response.status_code == 422, response.text
    assert message in response.json()["detail"]


async def test_too_large_files_and_inconsistent_parts(api: Api) -> None:
    await api.as_user("designer")
    await api.post("/api/widgets", {"id": "crate"})

    big = await put_file(api, "crate", "popup.html", b"x" * (64 * 1024 + 1))
    assert big.status_code == 413
    huge = await put_file(api, "crate", "icon.svg", b" " * (5 * 1024 * 1024 + 1))
    assert huge.status_code == 413

    # Declared parts must be in the icon, and referenced files must exist.
    spec = {
        "parts": ["body", "lid"],
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}, "templates": {"popup": "p.html"}},
    }
    draft = (await put_spec(api, "crate", spec)).json()
    assert "missing file 'p.html'" in draft["problems"]
    assert (await put_file(api, "crate", "p.html", b"<p>{{id}}</p>")).status_code == 200
    draft = (await api.get("/api/widgets/crate/draft")).json()
    assert draft["problems"] == ["declared part(s) body, lid are not in any icon"]
    refused = await api.post("/api/widgets/crate/publish")
    assert refused.status_code == 422
    assert "declared part(s) body, lid are not in any icon" in refused.json()["detail"]
    # An invalid definition is not saved at all.
    invalid = await put_spec(api, "crate", {"base": {"view2d": {"icon": "icon.svg"}}})
    assert invalid.status_code == 422
    assert "the base needs view2d.icon and view2d.size" in invalid.json()["detail"]


async def test_system_widgets_are_cloned_never_changed(api: Api) -> None:
    await api.as_user("designer")

    assert (await api.get("/api/widgets/generic/draft")).status_code == 409
    assert (await api.post("/api/widgets", {"id": "generic"})).status_code == 409
    assert (await api.delete("/api/widgets/generic")).status_code == 409

    clone = await api.post("/api/widgets", {"id": "generic", "clone": "generic"})
    assert clone.status_code == 201, clone.text
    assert clone.json()["problems"] == []
    assert {f["name"] for f in clone.json()["files"]} >= {"icon.svg", "popup.html"}
    assert (await entry(api, "generic"))["custom"] is True
    copy = await api.post("/api/widgets", {"id": "generic-2", "clone": "generic", "name": "Copy"})
    assert copy.status_code == 201
    assert copy.json()["spec"]["name"] == "Copy"

    assert (await api.delete("/api/widgets/generic")).status_code == 204
    assert (await entry(api, "generic"))["custom"] is False
    assert (await api.post("/api/widgets", {"id": "x", "clone": "nothing"})).status_code == 404


async def test_where_a_widget_is_used(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    fixture = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [35, 25]},
        "properties": {
            "layer": "fixtures",
            "generator": "fixture",
            "widget": "generic",
            "id": "f1",
        },
    }
    assert (await put_sketch(api, sketch(fixture))).status_code == 200
    assert (await api.post("/api/maps/hall/publish")).status_code == 200, "publish"
    view = {
        "id": "tweaks",
        "title": "Tweaks",
        "maps": ["hall"],
        "widget_overrides": {"generic": {"base": {"view2d": {"opacity": 0.5}}}},
    }
    assert (await api.post("/api/views", view)).status_code == 201

    await api.as_user("designer")
    usage = await api.get("/api/widgets/generic/usage")

    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert body["maps"] == [{"map": "hall", "floors": ["B1"], "fixtures": 1}]
    assert body["views"] == ["tweaks"]  # private views of others would count as hidden
    assert body["entities"] == 0


async def test_changes_are_audited(api: Api, sessions: async_sessionmaker[AsyncSession]) -> None:
    await api.as_user("designer")
    await make_bin(api)
    await api.post("/api/widgets/bin/publish")

    async with sessions() as session:
        actions = (
            await session.scalars(
                select(AuditEntry.action)
                .where(AuditEntry.resource_type == "widget")
                .order_by(AuditEntry.id)
            )
        ).all()

    assert actions == [
        "widget.create",
        "widget.file_put",
        "widget.file_put",
        "widget.file_put",
        "widget.spec",
        "widget.publish",
    ]


async def next_snapshot(client: Any) -> list[dict[str, Any]]:
    """The messages up to the next snapshot, included."""
    messages = []
    while True:
        message = await asyncio.wait_for(client.receive(), 5)
        messages.append(message)
        if message["type"] == "snapshot":
            return messages


def drawn_by(snapshot: dict[str, Any], entity: str) -> str:
    found = next(e for e in snapshot["entities"] if e["id"] == entity)
    widget: str = found["widget"]["widget"]
    return widget


async def test_publishing_redraws_subscribers_without_reconnecting(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("admin")
        view = {
            "id": "all-things",
            "title": "All",
            "maps": ["demo-plant"],
            "visibility": "workspace",
        }
        assert (await api.post("/api/views", view)).status_code == 201
        put(api, "bin-01", "bin", 20, 12, status="full")
        await api.as_user("designer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "all-things"})
            first = await client.receive()
            assert drawn_by(first, "bin-01") == "generic"

            await make_bin(api)
            assert drawn_by(first, "bin-01") == "generic"  # a draft changes nothing
            assert (await api.get("/api/widgets/bin")).status_code == 404
            assert (await api.post("/api/widgets/bin/publish")).status_code == 200
            published = await next_snapshot(client)

            await api.delete("/api/widgets/bin")
            deleted = await next_snapshot(client)

    announced = [m for m in published if m["type"] == "widgets"]
    assert len(announced) == 1
    assert published[-1]["seq"] > announced[0]["seq"]
    bin_entity = next(e for e in published[-1]["entities"] if e["id"] == "bin-01")
    assert bin_entity["widget"]["widget"] == "bin"
    assert bin_entity["widget"]["states"] == ["full"]
    assert bin_entity["widget"]["parts"] == {"lid": {"color": "#e24b4a", "effect": None}}
    assert bin_entity["widget"]["interaction"] is not None
    assert [m["type"] for m in deleted][-2:] == ["widgets", "snapshot"]
    assert drawn_by(deleted[-1], "bin-01") == "generic"


async def test_published_widgets_are_served_and_come_back_after_a_restart(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await api.as_user("designer")
        await make_bin(api)
        await api.post("/api/widgets/bin/publish")
        served = (await api.get("/api/widgets/bin")).json()
        assert served["name"] == "Bin"
        assert set(served["meshes"]) == {"icon.svg"}
        mesh = await api.get(served["meshes"]["icon.svg"])
        assert mesh.headers["content-type"] == "model/gltf-binary"
        popup = await api.get(served["assets"]["popup.html"])
        assert popup.text == "<h3>{{id}}</h3>"

    async with running_app() as api:
        assert (await api.get("/api/widgets/bin")).json()["name"] == "Bin"


async def test_a_widget_placed_on_published_maps_cannot_be_deleted(api: Api) -> None:
    await api.as_user("designer")
    await make_bin(api)
    await api.post("/api/widgets/bin/publish")
    await api.as_user("editor")
    await make_map(api, "hall")
    fixture = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [35, 25]},
        "properties": {"layer": "fixtures", "generator": "fixture", "widget": "bin", "id": "b1"},
    }
    await put_sketch(api, sketch(fixture))
    assert (await api.post("/api/maps/hall/publish")).status_code == 200

    await api.as_user("designer")
    refused = await api.delete("/api/widgets/bin")

    assert refused.status_code == 409
    assert "hall" in refused.json()["detail"]
    assert (await api.get("/api/widgets/bin/usage")).json()["maps"] == [
        {"map": "hall", "floors": ["B1"], "fixtures": 1}
    ]


async def test_previews_resolve_the_draft_on_a_sample_entity(api: Api) -> None:
    await api.as_user("designer")
    await make_bin(api)

    plain = await api.post("/api/widgets/bin/preview")
    assert plain.status_code == 200, plain.text
    body = plain.json()
    assert body["resolved"]["widget"] == "bin"
    assert body["resolved"]["states"] == []
    assert body["resolved"]["parts"] == {}
    assert body["info"]["spec"]["name"] == "Bin"
    assert body["info"]["meshes"]["icon.svg"].startswith(
        "/api/widgets/bin/draft/meshes/icon.svg.glb"
    )
    mesh = await api.get(body["info"]["meshes"]["icon.svg"])
    assert mesh.status_code == 200
    assert mesh.headers["content-type"] == "model/gltf-binary"
    popup = await api.get(body["info"]["assets"]["popup-zone.html"])
    assert popup.text.startswith("<h3>{{id}} entered")

    full = await api.post(
        "/api/widgets/bin/preview",
        {
            "entity": {"status": "full", "tags": ["locked"]},
            "events": [{"rule": "zone.entered#0", "age": 5}],
        },
    )
    resolved = full.json()["resolved"]
    assert resolved["states"] == ["full"]
    assert resolved["parts"] == {"lid": {"color": "#e24b4a", "effect": None}}
    assert resolved["events"] == ["zone.entered#0"]
    assert resolved["templates"]["popup"] == "popup-zone.html"
    assert resolved["auto_open"]["template"] == "popup"
    assert resolved["interaction"] is None  # locked

    over = await api.post(
        "/api/widgets/bin/preview", {"events": [{"rule": "zone.entered#0", "age": 30}]}
    )
    assert over.json()["resolved"]["events"] == []
    assert over.json()["ended"] == ["zone.entered#0"]
    unknown = await api.post("/api/widgets/bin/preview", {"events": [{"rule": "nope"}]})
    assert unknown.status_code == 422
    assert "zone.entered#0" in unknown.json()["detail"]


async def test_previews_leave_the_runtime_alone(api: Api) -> None:
    await api.as_user("designer")
    await make_bin(api)
    runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    before = runtime.widgets.checksum

    assert (
        await api.post("/api/widgets/bin/preview", {"entity": {"id": "x-1"}})
    ).status_code == 200

    assert runtime.widgets.checksum == before
    assert runtime.widgets.get("bin") is None
    assert runtime.store.get("x-1") is None
    assert (await api.get("/api/widgets/bin")).status_code == 404
    # A draft that does not build has no preview, only its problems.
    await put_spec(api, "bin", {**BIN, "base": {"view2d": {"icon": "gone.svg", "size": [1, 1]}}})
    broken = await api.post("/api/widgets/bin/preview")
    assert broken.status_code == 422
    assert "missing file 'gone.svg'" in broken.json()["detail"]
    await api.as_user("viewer")
    assert (await api.post("/api/widgets/bin/preview")).status_code == 403

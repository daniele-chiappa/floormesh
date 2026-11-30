import io
from pathlib import Path

import pytest
import trimesh

from floormesh.core.entity import EntityPatch
from floormesh.widgets.models import Fallback
from tests.api.conftest import AppFactory

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"
DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


async def test_widgets_and_assets_are_public(running_app: AppFactory) -> None:
    async with running_app(widgets_dir=EXAMPLES) as api:
        listed = (await api.get("/api/widgets")).json()
        agv = next(w for w in listed if w["id"] == "agv-generic")
        mesh = await api.get(agv["meshes"]["icon.svg"])
        template = await api.get(agv["assets"]["popup-error.html"])
        badge = await api.get(agv["assets"]["offline.svg"])
        missing = await api.get("/api/widgets/agv-generic/files/nope.html")
        unknown = await api.get("/api/widgets/nope")
        runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        version = f"?v={runtime.widgets.get('agv-generic').checksum}"

    assert [w["id"] for w in listed] == [
        "access-point",
        "actuator",
        "agv-generic",
        "air-meter",
        "badge-reader",
        "cabinet",
        "camera",
        "card",
        "cart",
        "door",
        "door-contact",
        "elevator",
        "energy-meter",
        "ethernet-cable",
        "extinguisher",
        "fiber-cable",
        "forklift",
        "gas-meter",
        "gate",
        "generic",
        "generic-link",
        "machine",
        "meter-branch",
        "meter-measures",
        "person",
        "radio-receiver",
        "sectional-door",
        "sensor",
        "siren",
        "survey-robot",
        "switch",
        "time-clock",
        "water-meter",
        "wifi-association",
        "wifi-candidate",
        "window",
        "workbench",
    ]
    assert agv["parts"] == ["body", "beacon", "fork", "battery"]
    assert agv["meshes"] == {
        "fallback": f"/api/widgets/agv-generic/meshes/fallback.glb{version}",
        "icon.svg": f"/api/widgets/agv-generic/meshes/icon.svg.glb{version}",
    }
    assert mesh.headers["content-type"] == "model/gltf-binary"
    loaded = trimesh.load(io.BytesIO(mesh.content), file_type="glb", force="mesh")
    assert isinstance(loaded, trimesh.Trimesh)
    assert "_PART" in loaded.vertex_attributes
    # Templates are text, never pages; SVGs are sandboxed.
    assert template.headers["content-type"] == "text/plain; charset=utf-8"
    assert template.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in badge.headers["content-security-policy"]
    assert (missing.status_code, unknown.status_code) == (404, 404)


async def test_administrators_can_see_how_an_entity_is_drawn(running_app: AppFactory) -> None:
    async with running_app(widgets_dir=EXAMPLES) as api:
        runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        runtime.ingestor.ingest(
            EntityPatch(
                id="agv-9", source="test", kind="agv", status="error", attributes={"battery": 12}
            )
        )
        await api.as_user("viewer")
        forbidden = await api.get("/api/widgets/resolve/agv-9")
        await api.as_user("admin")
        resolved = (await api.get("/api/widgets/resolve/agv-9")).json()
        unknown = await api.get("/api/widgets/resolve/nobody")

    assert forbidden.status_code == 403
    assert resolved["widget"] == "agv-generic"
    assert resolved["states"] == ["error", "low-battery"]
    assert resolved["parts"]["beacon"] == {"color": "#e24b4a", "effect": "blink"}
    assert unknown.status_code == 404


async def test_views_accept_widget_overrides(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("editor")
        good = await api.post(
            "/api/views",
            {
                "id": "long-trails",
                "title": "Long trails",
                "maps": ["demo-plant"],
                "widget_overrides": {"agv-generic": {"base": {"view2d": {"trail": "60s"}}}},
            },
        )
        bad = await api.post(
            "/api/views",
            {
                "id": "bad",
                "title": "Bad",
                "maps": ["demo-plant"],
                "widget_overrides": {"agv-generic": {"base": {"view2d": {"trail": "forever"}}}},
            },
        )

    assert good.status_code == 201
    assert (
        good.json()["spec"]["widget_overrides"]["agv-generic"]["base"]["view2d"]["trail"] == "PT1M"
    )
    assert bad.status_code == 422


async def test_the_api_lists_generators_and_serves_variants(running_app: AppFactory) -> None:
    async with running_app() as api:
        listed = await api.get("/api/widgets/generators")
        assert listed.status_code == 200
        names = [g["name"] for g in listed.json()]
        assert {"agv_box", "box"} <= set(names)

        runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        package = runtime.widgets.get("generic")
        name = package.variants.model(Fallback(generator="box", params={"size": [2, 1, 1]}))
        assert name.startswith("fallback-")
        served = await api.get(f"/api/widgets/generic/meshes/{name}.glb")
        assert served.status_code == 200
        model = trimesh.load(io.BytesIO(served.content), file_type="glb", force="mesh")
        assert model.bounds[1][0] == pytest.approx(1.0)  # 2 m long, around its centre
        unknown = await api.get("/api/widgets/generic/meshes/fallback-feedfacefeedface.glb")
        assert unknown.status_code == 404

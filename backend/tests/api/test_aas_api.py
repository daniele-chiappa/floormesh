"""Asset Administration Shells over REST (ADR-0049): imported, beside their entities."""

from floormesh.aas.package import Shell, ShellFile
from floormesh.api.aas import encode_id
from floormesh.runtime import Runtime
from tests.aas.support import PDF, machine_package, with_part
from tests.api.conftest import AppFactory
from tests.api.test_energy_api import put
from tests.api.test_places_api import DEMO

PACKAGE = "application/asset-administration-shell-package+xml"


async def test_shells_imported_and_shown_beside_their_entities(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        put(runtime, "press-1", "machine", 12, asset_id="urn:example:asset:press-1")
        put(runtime, "press-2", "machine", 13)  # no asset
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "workspace"}
        assert (await api.post("/api/views", view)).status_code == 201
        imported = await api.client.post(
            "/api/aas/shells",
            content=machine_package(),
            headers={"X-FloorMesh-Request": "1", "content-type": PACKAGE},
        )
        hostile = await api.client.post(
            "/api/aas/shells",
            content=with_part(machine_package(), "../evil", b"x"),
            headers={"X-FloorMesh-Request": "1", "content-type": PACKAGE},
        )
        listed = await api.get("/api/aas/shells")
        shell = await api.get("/api/views/plant/entities/press-1/shell")
        manual = await api.get(
            "/api/views/plant/entities/press-1/shell/file", params={"path": "/aasx/docs/manual.pdf"}
        )
        none = await api.get("/api/views/plant/entities/press-2/shell")
        await api.as_user("viewer")
        forbidden = await api.get("/api/aas/shells")
        seen_by_viewer = await api.get("/api/views/plant/entities/press-1/shell")
        await api.as_user("admin")
        gone = await api.delete(f"/api/aas/shells/{encode_id('urn:example:aas:press-1')}")
        after = await api.get("/api/views/plant/entities/press-1/shell")

    assert imported.status_code == 201, imported.text
    [summary] = imported.json()
    assert (summary["id"], summary["global_asset_id"], summary["source"]) == (
        "urn:example:aas:press-1",
        "urn:example:asset:press-1",
        "upload",
    )
    assert sorted(s["id_short"] for s in summary["submodels"]) == ["Nameplate", "TechnicalData"]
    assert summary["entities"] == ["press-1"]
    assert hostile.status_code == 422
    assert "outside the package" in hostile.text
    assert [s["id"] for s in listed.json()] == ["urn:example:aas:press-1"]
    assert shell.status_code == 200, shell.text
    names = sorted(s["idShort"] for s in shell.json()["environment"]["submodels"])
    assert names == ["Nameplate", "TechnicalData"]
    assert shell.json()["files"] == [
        {"path": "/aasx/docs/manual.pdf", "content_type": "application/pdf", "size": len(PDF)}
    ]
    assert manual.content == PDF
    assert manual.headers["content-type"] == "application/pdf"
    assert manual.headers["content-disposition"] == 'inline; filename="manual.pdf"'
    assert manual.headers["x-content-type-options"] == "nosniff"
    assert none.status_code == 404
    assert forbidden.status_code == 403
    assert seen_by_viewer.status_code == 200  # reading follows the view
    assert gone.status_code == 204
    assert after.status_code == 404


async def test_a_repository_s_shells_follow_it(running_app: AppFactory) -> None:
    def shell(n: int) -> Shell:
        return Shell(
            id=f"urn:example:aas:{n}",
            id_short=f"Machine{n}",
            global_asset_id=f"urn:example:asset:{n}",
            environment={"assetAdministrationShells": [], "submodels": []},
            files=[ShellFile("/aasx/a.pdf", "application/pdf", PDF)],
        )

    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("admin")
        await api.client.post(
            "/api/aas/shells",
            content=machine_package(),
            headers={"X-FloorMesh-Request": "1", "content-type": PACKAGE},
        )
        assert runtime.shells is not None
        first = await runtime.shells.sync([shell(1), shell(2)], "connector:repo")
        other = await runtime.shells.sync([shell(3)], "connector:other")
        second = await runtime.shells.sync([shell(2)], "connector:repo")
        listed = await api.get("/api/aas/shells")

    assert (first, other, second) == ([], [], ["urn:example:aas:1"])
    assert sorted((s["id"], s["source"]) for s in listed.json()) == [
        ("urn:example:aas:2", "connector:repo"),
        ("urn:example:aas:3", "connector:other"),
        ("urn:example:aas:press-1", "upload"),
    ]

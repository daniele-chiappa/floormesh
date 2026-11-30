"""The AAS emulator (ADR-0049): machines' shells over the AAS API v3, and as AASX packages."""

import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from floormesh.aas.package import read_package
from floormesh.api.aas_repository import standalone_app
from floormesh.connectors.aas import AasConfig, Repository
from floormesh.emulators.aas import AasEmulator, build, pack, pdf, repository
from tests.aas.conformance import check

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"

CONFIG = AasEmulator.model_validate(
    {
        "shells": [
            {
                "entity": "mc-1",
                "asset": "urn:example:asset:mc-1",
                "manufacturer": "Officine Esempio",
                "designation": "MC-500 machining centre",
                "serial": "MC5-0001",
                "year": 2021,
                "country": "IT",
                "order_code": "MC500-STD",
                "technical": [
                    {"name": "RatedPower", "value": 22.5, "unit": "kW"},
                    {"name": "Axes", "value": 5},
                ],
                "documents": [{"title": "Operating manual", "file": "manual.pdf"}],
            },
            {
                "entity": "mc-2",
                "asset": "urn:example:asset:mc-2",
                "manufacturer": "Officine Esempio",
                "designation": "MC-300 machining centre",
                "serial": "MC3-0002",
                "year": 2019,
            },
        ]
    }
)


def b64(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=standalone_app(repository(CONFIG), "/api/v3.0")),
        base_url="http://emulator",
    )


def test_shells_follow_idta_templates_and_basyx_reads_them() -> None:
    from basyx.aas import model
    from basyx.aas.adapter.json import read_aas_json_file

    built = build(CONFIG, CONFIG.shells[0])
    objects = read_aas_json_file(io.StringIO(json.dumps(built.environment())), failsafe=False)
    shell = objects.get("urn:floormesh:demo:aas:mc-1")
    assert isinstance(shell, model.AssetAdministrationShell)
    assert shell.id_short == "Machine_MC5_0001"
    assert shell.asset_information.global_asset_id == "urn:example:asset:mc-1"
    technical = objects.get("urn:floormesh:demo:sm:mc-1:technical-data")
    assert isinstance(technical, model.Submodel)
    power = technical.get_referable("TechnicalProperties").get_referable("RatedPower")  # type: ignore[attr-defined]
    assert (power.value, power.display_name["en"]) == (22.5, "Rated power (kW)")
    assert [s["idShort"] for s in built.submodels] == [
        "Nameplate",
        "TechnicalData",
        "HandoverDocumentation",
    ]
    data, content_type = built.files["/aasx/mc-1/manual.pdf"]
    assert content_type == "application/pdf"
    assert data.startswith(b"%PDF-1.4") and b"(Operating manual) Tj" in data  # noqa: PT018
    assert data.rstrip().endswith(b"%%EOF")
    # A machine without documents has no handover documentation.
    assert len(build(CONFIG, CONFIG.shells[1]).submodels) == 2


async def test_the_api_pages_ids_values_and_files() -> None:
    async with client() as http:
        first = (await http.get("/api/v3.0/shells", params={"limit": 1})).json()
        second = (
            await http.get(
                "/api/v3.0/shells",
                params={"limit": 1, "cursor": first["paging_metadata"]["cursor"]},
            )
        ).json()
        one = await http.get(f"/api/v3.0/shells/{b64('urn:floormesh:demo:aas:mc-2')}")
        mc1 = b64("urn:floormesh:demo:aas:mc-1")
        refs = (await http.get(f"/api/v3.0/shells/{mc1}/submodel-refs")).json()
        by_asset = await http.get(
            "/api/v3.0/shells",
            params={
                "assetIds": b64(
                    json.dumps([{"name": "globalAssetId", "value": "urn:example:asset:mc-2"}])
                )
            },
        )
        technical = b64("urn:floormesh:demo:sm:mc-1:technical-data")
        value = (await http.get(f"/api/v3.0/submodels/{technical}/$value")).json()
        element = await http.get(
            f"/api/v3.0/submodels/{technical}/submodel-elements/TechnicalProperties.RatedPower"
        )
        handover = b64("urn:floormesh:demo:sm:mc-1:handover-documentation")
        manual = await http.get(
            f"/api/v3.0/submodels/{handover}/submodel-elements/"
            "Document01.DocumentVersion.DigitalFile/attachment"
        )
        missing = await http.get(f"/api/v3.0/submodels/{b64('urn:nothing')}")
        bad_id = await http.get("/api/v3.0/submodels/%%%")
        bad_path = await http.get(
            f"/api/v3.0/submodels/{technical}/submodel-elements/TechnicalProperties..x"
        )
        description = (await http.get("/api/v3.0/description")).json()
        by_semantic = (
            await http.get(
                "/api/v3.0/submodels",
                params={"semanticId": b64("https://admin-shell.io/zvei/nameplate/2/0/Nameplate")},
            )
        ).json()

    assert [s["id"] for s in first["result"]] == ["urn:floormesh:demo:aas:mc-1"]
    assert [s["id"] for s in second["result"]] == ["urn:floormesh:demo:aas:mc-2"]
    assert second["paging_metadata"] == {}
    assert one.json()["idShort"] == "Machine_MC3_0002"
    assert len(refs["result"]) == 3
    assert [s["id"] for s in by_asset.json()["result"]] == ["urn:floormesh:demo:aas:mc-2"]
    assert value["TechnicalProperties"] == {"RatedPower": 22.5, "Axes": 5}
    assert value["GeneralInformation"]["ManufacturerProductDesignation"] == [
        {"en": "MC-500 machining centre"}
    ]
    assert element.json()["value"] == "22.5"
    assert manual.status_code == 200
    assert manual.content.startswith(b"%PDF")
    assert manual.headers["content-disposition"] == 'attachment; filename="manual.pdf"'
    assert missing.status_code == 404
    assert missing.json()["messages"][0]["messageType"] == "Error"
    assert bad_id.status_code == 400
    assert bad_path.status_code == 400
    assert len(description["profiles"]) == 2
    assert len(by_semantic["result"]) == 2


async def test_idta_s_test_engines_find_nothing_wrong() -> None:
    async with client() as http:
        assert await check(http, "http://emulator/api/v3.0") == []


async def test_the_connector_reads_the_emulator(monkeypatch: pytest.MonkeyPatch) -> None:
    async with client() as http:
        shells = await Repository(
            AasConfig.model_validate({"url": "http://emulator/api/v3.0"}), http
        ).read()
    assert [s.global_asset_id for s in shells] == [
        "urn:example:asset:mc-1",
        "urn:example:asset:mc-2",
    ]
    assert [f.path for f in shells[0].files] == ["/aasx/mc-1/manual.pdf"]


def test_packages_are_imported_as_they_are_served(tmp_path: Path) -> None:
    [first, _] = pack(CONFIG, tmp_path)
    [shell] = read_package(first.read_bytes())
    assert shell.global_asset_id == "urn:example:asset:mc-1"
    assert [f.path for f in shell.files] == ["/aasx/mc-1/manual.pdf"]
    names = sorted(s["idShort"] for s in shell.environment["submodels"])
    assert names == ["HandoverDocumentation", "Nameplate", "TechnicalData"]


def test_the_demo_s_file_and_its_limits() -> None:
    demo = AasEmulator.load(DEMO / "emulators" / "aas.yaml")
    assert len(demo.shells) == 8  # five machining centres, three presses
    with pytest.raises(ValidationError, match="unique"):
        AasEmulator.model_validate({"shells": [CONFIG.shells[0].model_dump()] * 2})
    assert pdf(["Ünïcode (title)"]).count(b"\\(title\\)") == 1

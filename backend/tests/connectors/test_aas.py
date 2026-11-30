"""The `aas` connector (ADR-0049): an AAS repository's shells, submodels and files, read."""

import asyncio
import base64
import dataclasses
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from floormesh.aas.package import Shell
from floormesh.connectors import aas
from floormesh.connectors.aas import AasConfig, AasConnector, Repository, file_elements
from floormesh.connectors.definitions import check_definition
from floormesh.connectors.registry import ConnectorRegistry
from tests.connectors.support import make_context
from tests.support import FakeClock

PDF = b"%PDF-1.4 the manual" + b" " * 2000


def b64(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def shell(n: int) -> dict[str, Any]:
    return {
        "modelType": "AssetAdministrationShell",
        "id": f"urn:example:aas:{n}",
        "idShort": f"Machine{n}",
        "description": [{"language": "en", "text": "A machine. " * 100}],
        "assetInformation": {"assetKind": "Instance", "globalAssetId": f"urn:example:asset:{n}"},
        "submodels": [{"type": "ModelReference",
                       "keys": [{"type": "Submodel", "value": f"urn:example:sm:{n}"}]}],
    }  # fmt: skip


def submodel(n: int) -> dict[str, Any]:
    return {
        "modelType": "Submodel",
        "id": f"urn:example:sm:{n}",
        "idShort": "Nameplate",
        "submodelElements": [
            {"modelType": "Property", "idShort": "SerialNumber", "valueType": "xs:string",
             "value": f"SN-{n}"},
            {"modelType": "SubmodelElementCollection", "idShort": "Docs", "value": [
                {"modelType": "File", "idShort": "Manual", "contentType": "application/pdf",
                 "value": f"/aasx/manual-{n}.pdf"},
                {"modelType": "File", "idShort": "Site", "contentType": "text/html",
                 "value": "https://example.com/manual"},
            ]},
        ],
    }  # fmt: skip


class Repo:
    """An AAS repository: three shells over two pages, a token required."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(f"{request.url.path}?{request.url.query.decode()}".rstrip("?"))
        if request.headers.get("authorization") != "Bearer t0ken":
            return httpx.Response(401)
        path = request.url.path.removeprefix("/api/v3.0")
        if path == "/shells":
            cursor = request.url.params.get("cursor")
            if cursor is None:
                return httpx.Response(200, json={"result": [shell(1), shell(2)],
                                                 "paging_metadata": {"cursor": "p2"}})  # fmt: skip
            return httpx.Response(200, json={"result": [shell(3)], "paging_metadata": {}})
        for n in (1, 2, 3):
            here = f"/submodels/{b64(f'urn:example:sm:{n}')}"
            if path == here:
                return httpx.Response(200, json=submodel(n))
            if path == f"{here}/submodel-elements/Docs.Manual/attachment":
                return httpx.Response(200, content=PDF)
        return httpx.Response(404)


CONFIG = {"url": "https://repo.example.com/api/v3.0/", "token": "t0ken"}


def client(repo: Repo) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(repo))


async def test_shells_their_submodels_and_their_files() -> None:
    repo = Repo()
    async with client(repo) as http:
        shells = await Repository(AasConfig.model_validate(CONFIG), http).read()

    assert [s.id for s in shells] == ["urn:example:aas:1", "urn:example:aas:2", "urn:example:aas:3"]
    first = shells[0]
    assert (first.id_short, first.global_asset_id) == ("Machine1", "urn:example:asset:1")
    assert [s["idShort"] for s in first.environment["submodels"]] == ["Nameplate"]
    assert [(f.path, f.content_type, f.data) for f in first.files] == [
        ("/aasx/manual-1.pdf", "application/pdf", PDF)
    ]  # the URL is left as one
    assert "/api/v3.0/shells?limit=100&cursor=p2" in repo.asked


async def test_limits_and_refusals() -> None:
    repo = Repo()
    async with client(repo) as http:
        few = await Repository(AasConfig.model_validate({**CONFIG, "max_shells": 2}), http).read()
        no_files = await Repository(
            AasConfig.model_validate({**CONFIG, "files": False}), http
        ).read()
        with pytest.raises(ConnectionError, match="more than 1024 bytes"):
            await Repository(
                AasConfig.model_validate({**CONFIG, "max_response": 1024}), http
            ).read()
        with pytest.raises(ConnectionError, match="attachment: more than 1024 bytes"):
            await Repository(AasConfig.model_validate({**CONFIG, "max_file": 1024}), http).read()
        with pytest.raises(ConnectionError, match="answered 401"):
            await Repository(AasConfig.model_validate({**CONFIG, "token": "nope"}), http).read()
    assert len(few) == 2
    assert no_files[0].files == []
    with pytest.raises(ValidationError, match="http"):
        AasConfig.model_validate({"url": "ftp://repo"})
    with pytest.raises(ValidationError, match="a minute at least"):
        AasConfig.model_validate({**CONFIG, "every": "10s"})


def test_file_elements_and_their_paths() -> None:
    elements = [
        {"modelType": "File", "idShort": "Photo", "value": "/a.png"},
        {"modelType": "SubmodelElementList", "idShort": "Docs", "value": [
            {"modelType": "File", "value": "/b.pdf"},
            {"modelType": "SubmodelElementCollection", "value": [
                {"modelType": "File", "idShort": "Deep", "value": "/c.pdf"}]},
        ]},
    ]  # fmt: skip
    assert [path for path, _ in file_elements(elements)] == ["Photo", "Docs[0]", "Docs[1].Deep"]


async def test_the_connector_keeps_what_it_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = Repo()
    monkeypatch.setattr(aas, "http_client", lambda timeout: client(repo))
    kept: list[tuple[list[str], str]] = []

    class Sink:
        async def sync(self, shells: Sequence[Shell], source: str) -> list[str]:
            kept.append(([s.id for s in shells], source))
            return []

    context = dataclasses.replace(make_context(FakeClock()), shells=Sink())
    connector = AasConnector("repo", AasConfig.model_validate(CONFIG), context, type_name="aas")
    await connector.start()
    try:
        for _ in range(200):
            if kept:
                break
            await asyncio.sleep(0.01)
    finally:
        await connector.stop()

    assert kept == [(["urn:example:aas:1", "urn:example:aas:2", "urn:example:aas:3"],
                     "connector:repo")]  # fmt: skip
    assert connector.health.snapshot().messages_total == 3
    assert await AasConnector.probe(AasConfig.model_validate(CONFIG)) == (
        "https://repo.example.com/api/v3.0: answers (2 shell on its first page)"
    )


def test_the_type_is_registered_and_its_token_a_reference() -> None:
    registry = ConnectorRegistry.discover()
    config = {"url": "https://repo.example.com/api/v3.0", "token": "env:AAS_TOKEN"}
    assert check_definition("aas", config, registry, {"AAS_TOKEN": "t"}) == []
    assert check_definition("aas", {**config, "token": "t0ken"}, registry, {}) != []

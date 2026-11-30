"""AAS repositories, read (ADR-0049): the `aas` connector.

Every `every` it reads an AAS repository's shells (`GET /shells`, page by page) and
their submodels (`GET /submodels/{id}`), as the AAS API v3 (IDTA-01002) serves them,
and keeps them beside the entities they describe (`floormesh.aas`), as an AASX
upload does: a shell is the entity's whose `asset_id` is its asset's global id. A shell
the repository no longer has is deleted (one it did not answer for is kept). With
`files`, the files its submodels' `File` elements name are read too
(`…/submodel-elements/{path}/attachment`), each at most `max_file` bytes.

It writes nothing to the repository. Its token is a reference (`env:…`, `file:…`);
it follows no redirect, and reads at most `max_response` bytes an answer.
"""

import asyncio
import base64
import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any, Final

import httpx
from pydantic import Field, SecretStr, field_validator

from floormesh.aas.package import Shell, ShellFile
from floormesh.connectors.base import ConnectorConfig, ConnectorContext, InboundConnector
from floormesh.core.types import Duration

PAGE: Final = 100


class AasConfig(ConnectorConfig):
    url: str
    """The repository's API base, e.g. `https://repository.example.com/api/v3.0`."""

    token: SecretStr | None = None
    """A bearer token: a reference to a secret (`env:…`, `file:…`)."""

    every: Duration = timedelta(hours=1)
    timeout: float = Field(default=10.0, gt=0, le=120)
    max_shells: int = Field(default=1000, ge=1, le=100_000)
    max_response: int = Field(default=8 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024)
    files: bool = True
    max_file: int = Field(default=20 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024)

    @field_validator("url")
    @classmethod
    def _http(cls, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            raise ValueError("an http:// or https:// URL")
        return url.rstrip("/")

    @field_validator("every")
    @classmethod
    def _not_too_often(cls, every: timedelta) -> timedelta:
        if every < timedelta(minutes=1):
            raise ValueError("`every` is a minute at least")
        return every


def http_client(timeout: float) -> httpx.AsyncClient:
    """The repository's client (tests give their own)."""
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


def encoded(identifier: str) -> str:
    """An id as the AAS API takes it in a path: base64url, without padding."""
    return base64.urlsafe_b64encode(identifier.encode()).decode().rstrip("=")


class Repository:
    def __init__(self, config: AasConfig, client: httpx.AsyncClient) -> None:
        self.config = config
        self._client = client
        self._headers = {"Accept": "application/json"}
        if config.token is not None:
            self._headers["Authorization"] = f"Bearer {config.token.get_secret_value()}"

    async def _get(self, path: str, most: int, params: dict[str, Any] | None = None) -> bytes:
        async with self._client.stream(
            "GET", f"{self.config.url}{path}", headers=self._headers, params=params
        ) as response:
            if response.status_code != 200:
                raise ConnectionError(f"the repository answered {response.status_code} for {path}")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > most:
                    raise ConnectionError(f"{path}: more than {most} bytes")
            return bytes(data)

    async def _json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            return json.loads(await self._get(path, self.config.max_response, params))
        except ValueError:
            raise ConnectionError(f"{path}: not JSON") from None

    async def shells(self) -> list[dict[str, Any]]:
        """The repository's shells, page by page, at most `max_shells`."""
        found: list[dict[str, Any]] = []
        cursor: str | None = None
        while len(found) < self.config.max_shells:
            params: dict[str, Any] = {"limit": PAGE}
            if cursor:
                params["cursor"] = cursor
            page = await self._json("/shells", params)
            found += [s for s in page.get("result", []) if isinstance(s, dict)]
            cursor = (page.get("paging_metadata") or {}).get("cursor")
            if not cursor:
                break
        return found[: self.config.max_shells]

    async def read(self) -> list[Shell]:
        """Each shell with its submodels, and their files when asked."""
        found = []
        for shell in await self.shells():
            shell_id = shell.get("id")
            if not isinstance(shell_id, str):
                continue
            submodels = []
            for reference in shell.get("submodels") or []:
                keys = (reference.get("keys") or []) if isinstance(reference, dict) else []
                key = keys[0].get("value") if keys and isinstance(keys[0], dict) else None
                if isinstance(key, str):
                    submodel = await self._json(f"/submodels/{encoded(key)}")
                    if isinstance(submodel, dict):
                        submodels.append(submodel)
            files = await self._files(submodels) if self.config.files else []
            info = shell.get("assetInformation") or {}
            found.append(
                Shell(
                    id=shell_id,
                    id_short=shell.get("idShort"),
                    global_asset_id=info.get("globalAssetId") if isinstance(info, dict) else None,
                    environment={"assetAdministrationShells": [shell], "submodels": submodels},
                    files=files,
                )
            )
        return found

    async def _files(self, submodels: list[dict[str, Any]]) -> list[ShellFile]:
        files: list[ShellFile] = []
        seen: set[str] = set()
        for submodel in submodels:
            submodel_id = submodel.get("id")
            if not isinstance(submodel_id, str):
                continue
            for path, element in file_elements(submodel.get("submodelElements") or []):
                value = element.get("value")
                if not isinstance(value, str) or value in seen or "://" in value:
                    continue  # a URL is left as one
                seen.add(value)
                data = await self._get(
                    f"/submodels/{encoded(submodel_id)}/submodel-elements/{path}/attachment",
                    self.config.max_file,
                )
                content_type = element.get("contentType") or "application/octet-stream"
                files.append(ShellFile(value, str(content_type), data))
        return files


def file_elements(elements: list[Any], prefix: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """The `File` elements of a submodel, with their idShort paths (`Docs.Manual`, `List[0]`)."""
    for index, element in enumerate(elements):
        if not isinstance(element, dict):
            continue
        name = element.get("idShort")
        here = f"{prefix}[{index}]" if name is None else f"{prefix}.{name}" if prefix else name
        kind = element.get("modelType")
        if kind == "File":
            yield here, element
        elif kind in ("SubmodelElementCollection", "SubmodelElementList"):
            yield from file_elements(element.get("value") or [], here)


class AasConnector(InboundConnector[AasConfig]):
    """An AAS repository's shells, kept beside their entities (ADR-0049)."""

    config_model = AasConfig

    @classmethod
    async def probe(cls, config: AasConfig, context: ConnectorContext | None = None) -> str | None:
        del context
        async with http_client(config.timeout) as client:
            page = await Repository(config, client)._json("/shells", {"limit": 1})
        return f"{config.url}: answers ({len(page.get('result', []))} shell on its first page)"

    async def run(self) -> None:
        sink = self.context.shells
        if sink is None:
            raise ConnectionError("shells need a database")
        while True:
            async with http_client(self.config.timeout) as client:
                shells = await Repository(self.config, client).read()
            gone = await sink.sync(shells, f"connector:{self.id}")
            for _ in shells:
                self.health.message()
            self.health.connected()
            self.log.info("shells read", shells=len(shells), deleted=len(gone))
            await asyncio.sleep(self.config.every.total_seconds())

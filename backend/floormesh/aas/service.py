"""Asset Administration Shells beside entities (ADR-0049): imported, listed, shown.

Administrators import AASX packages (`floormesh.aas.package`) and delete shells; the
`aas` connector puts those of AAS repositories (`put`). A shell belongs to the entity
whose `asset_id` attribute is its asset's global id; its files go to the asset storage,
by their content's hash, and come back through the entity it belongs to.
"""

import hashlib
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from floormesh.aas.models import EntityShell, ShellFileInfo, ShellSummary, SubmodelSummary
from floormesh.aas.package import PackageError, Shell, read_package
from floormesh.aas.store import ShellStore, StoredShell
from floormesh.auth.access import Principal
from floormesh.core.entity import Entity
from floormesh.storage.assets import AssetStorage
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError

ASSET_ID = "asset_id"
"""The attribute naming an entity's asset, as its shell's `globalAssetId` does."""


def asset_of(entity: Entity) -> str | None:
    value = entity.attributes.get(ASSET_ID)
    return value if isinstance(value, str) and value else None


def _semantic(element: dict[str, Any]) -> str | None:
    keys = (element.get("semanticId") or {}).get("keys") or []
    first = keys[0].get("value") if keys and isinstance(keys[0], dict) else None
    return first if isinstance(first, str) else None


def _files(shell: StoredShell) -> tuple[ShellFileInfo, ...]:
    return tuple(
        ShellFileInfo(path=f["path"], content_type=f["content_type"], size=f["size"])
        for f in shell.files
    )


class ShellService:
    def __init__(
        self,
        store: ShellStore,
        assets: AssetStorage,
        entities: Callable[[], Iterable[Entity]],
        *,
        max_bytes: int,
    ) -> None:
        self.store = store
        self._assets = assets
        self._entities = entities
        self.max_bytes = max_bytes

    def _summary(self, shell: StoredShell) -> ShellSummary:
        submodels = shell.environment.get("submodels") or []
        linked = sorted(
            e.id
            for e in self._entities()
            if shell.global_asset_id and asset_of(e) == shell.global_asset_id
        )
        return ShellSummary(
            id=shell.id,
            id_short=shell.id_short,
            global_asset_id=shell.global_asset_id,
            source=shell.source,
            submodels=tuple(
                SubmodelSummary(
                    id=s.get("id", ""), id_short=s.get("idShort"), semantic_id=_semantic(s)
                )
                for s in submodels
                if isinstance(s, dict)
            ),
            files=_files(shell),
            entities=tuple(linked),
            updated_at=shell.updated_at,
        )

    @staticmethod
    def _admin(principal: Principal) -> None:
        if not principal.is_admin:
            raise ForbiddenError("only administrators manage Asset Administration Shells")

    async def all(self, principal: Principal) -> list[ShellSummary]:
        self._admin(principal)
        return [self._summary(shell) for shell in await self.store.all()]

    async def import_package(self, principal: Principal, data: bytes) -> list[ShellSummary]:
        """An AASX's shells, added or replacing those of the same ids (`InvalidError` when
        the package is refused)."""
        self._admin(principal)
        if len(data) > self.max_bytes:
            raise InvalidError(f"a package is at most {self.max_bytes // (1024 * 1024)} MB")
        try:
            shells = read_package(data)
        except PackageError as error:
            raise InvalidError(str(error)) from None
        stored = [await self._keep(shell, "upload") for shell in shells]
        await self.store.put(stored, principal.user_id, "asset_shell.import")
        return [self._summary(s) for s in stored]

    async def sync(self, shells: Iterable[Shell], source: str) -> list[str]:
        """The shells `source` (an AAS repository) has now: the ones it no longer has go
        (their ids are returned)."""
        return await self.store.sync(source, [await self._keep(s, source) for s in shells])

    async def _keep(self, shell: Shell, source: str) -> StoredShell:
        files = []
        for file in shell.files:
            key = f"aas/files/{hashlib.sha256(file.data).hexdigest()}"
            if not await self._assets.exists(key):  # named by what it holds
                await self._assets.put(key, file.data, file.content_type)
            files.append(
                {
                    "path": file.path,
                    "content_type": file.content_type,
                    "size": len(file.data),
                    "key": key,
                }
            )
        return StoredShell(
            shell.id, shell.id_short, shell.global_asset_id, source, shell.environment, files,
            datetime.now(UTC),
        )  # fmt: skip

    async def delete(self, principal: Principal, shell_id: str) -> None:
        self._admin(principal)
        if await self.store.delete(shell_id, principal.user_id) is None:
            raise NotFoundError(f"no shell {shell_id!r}")

    async def of_entity(self, entity: Entity) -> EntityShell:
        asset = asset_of(entity)
        shell = await self.store.of_asset(asset) if asset else None
        if shell is None:
            raise NotFoundError(f"{entity.id} has no Asset Administration Shell")
        return EntityShell(
            id=shell.id,
            id_short=shell.id_short,
            global_asset_id=shell.global_asset_id,
            source=shell.source,
            environment=shell.environment,
            files=_files(shell),
            updated_at=shell.updated_at,
        )

    async def stored_file(self, shell: StoredShell, path: str) -> tuple[bytes, str] | None:
        """A file of a shell, by its path: its bytes and content type."""
        found = next((f for f in shell.files if f["path"] == path), None)
        if found is None:
            return None
        return await self._assets.get(found["key"]), found["content_type"]

    async def file_of(self, entity: Entity, path: str) -> tuple[bytes, str]:
        """A file of the entity's shell: its bytes and content type."""
        asset = asset_of(entity)
        shell = await self.store.of_asset(asset) if asset else None
        found = next((f for f in shell.files if f["path"] == path), None) if shell else None
        if found is None:
            raise NotFoundError(f"no file {path!r}")
        return await self._assets.get(found["key"]), found["content_type"]

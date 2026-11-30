"""Integrations as people and the rest of FloorMesh use them (ADR-0036).

Reading, writing and trying them needs `integrations:manage`: a definition names
other systems' hosts and where the server keeps their secrets, and a trial sends a
request with those secrets. `call` is for FloorMesh's own features (widgets' actions,
probes), which check their own permissions first.
"""

from collections.abc import Mapping

from pydantic import JsonValue

from floormesh.auth.access import Principal, can_manage_integrations
from floormesh.core.state import EntityStore
from floormesh.integrations.caller import CallRefusedError, IntegrationCaller, read_secrets
from floormesh.integrations.models import (
    Integration,
    IntegrationCall,
    IntegrationCallRequest,
    IntegrationInfo,
    IntegrationResult,
    IntegrationTrial,
)
from floormesh.integrations.store import IntegrationStore
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError


class IntegrationService:
    def __init__(
        self, store: IntegrationStore, caller: IntegrationCaller, entities: EntityStore
    ) -> None:
        self.store = store
        self.caller = caller
        self.entities = entities

    def check(self, definition: Integration) -> list[str]:
        """What stops the integration from being called as written (`[]`: nothing)."""
        try:
            read_secrets(definition, self.caller.environ)
        except CallRefusedError as error:
            return [str(error)]
        return []

    def problems(self, principal: Principal, definition: Integration) -> list[str]:
        """`check`, for someone who may write integrations."""
        self._may_manage(principal)
        return self.check(definition)

    async def all(self, principal: Principal) -> list[IntegrationInfo]:
        self._may_manage(principal)
        return await self.store.all()

    async def get(self, principal: Principal, integration_id: str) -> IntegrationInfo:
        self._may_manage(principal)
        return await self.store.get(integration_id)

    async def create(self, principal: Principal, definition: Integration) -> IntegrationInfo:
        self._may_manage(principal)
        self._valid(definition)
        return await self.store.create(definition, principal.user_id)

    async def update(
        self, principal: Principal, definition: Integration, *, revision: int | None
    ) -> IntegrationInfo:
        self._may_manage(principal)
        self._valid(definition)
        updated = await self.store.update(definition, principal.user_id, revision=revision)
        self.caller.forget(definition.id)
        return updated

    async def delete(
        self, principal: Principal, integration_id: str, *, revision: int | None
    ) -> None:
        self._may_manage(principal)
        await self.store.delete(integration_id, principal.user_id, revision=revision)
        self.caller.forget(integration_id)

    async def log(self, principal: Principal, integration_id: str) -> list[IntegrationCall]:
        self._may_manage(principal)
        await self.store.get(integration_id)  # unknown: not found
        return self.caller.log(integration_id)

    async def try_saved(
        self, principal: Principal, integration_id: str, request: IntegrationCallRequest
    ) -> IntegrationResult:
        """Call it now with sample values, and show the answer."""
        self._may_manage(principal)
        info = await self.store.get(integration_id)
        return await self._try(principal, info.definition, request, info.revision)

    async def try_definition(
        self, principal: Principal, trial: IntegrationTrial
    ) -> IntegrationResult:
        """Call an integration not saved yet, to see what it gives."""
        self._may_manage(principal)
        return await self._try(principal, trial.definition, trial, 0)

    async def call(
        self,
        integration_id: str,
        values: Mapping[str, JsonValue],
        *,
        entity: str | None = None,
        by: str,
    ) -> IntegrationResult:
        """Call it for a feature of FloorMesh's, which checked its own permissions."""
        info = await self.store.get(integration_id)
        return await self.caller.call(
            info.definition, values, entity=self._entity(entity), by=by, revision=info.revision
        )

    async def _try(
        self,
        principal: Principal,
        definition: Integration,
        request: IntegrationCallRequest,
        revision: int,
    ) -> IntegrationResult:
        return await self.caller.call(
            definition,
            request.values,
            entity=self._entity(request.entity),
            by=principal.username,
            revision=revision,
            keep_answer=True,
            cache=False,
        )

    def _entity(self, entity_id: str | None) -> dict[str, JsonValue] | None:
        if entity_id is None:
            return None
        entity = self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError(f"unknown entity {entity_id!r}")
        dumped: dict[str, JsonValue] = entity.model_dump(mode="json")
        return dumped

    @staticmethod
    def _may_manage(principal: Principal) -> None:
        if not can_manage_integrations(principal):
            raise ForbiddenError("integrations need the permission integrations:manage")

    def _valid(self, definition: Integration) -> None:
        if problems := self.check(definition):
            raise InvalidError("\n".join(problems))

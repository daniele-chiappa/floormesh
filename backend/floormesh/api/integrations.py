"""HTTP integrations (ADR-0036): their definitions, trying them, and their log.

Everything here needs `integrations:manage`. A definition is sent as JSON, or as YAML
with a YAML content type. Integrations carry their revision as an `ETag`; changes take
`If-Match`.
"""

from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, Response, status
from pydantic import ValidationError

from floormesh.api.connectors import ConnectorCheck
from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.api.documents import read_document
from floormesh.connectors.definitions import describe
from floormesh.integrations.models import (
    Integration,
    IntegrationCall,
    IntegrationCallRequest,
    IntegrationInfo,
    IntegrationResult,
    IntegrationTrial,
)
from floormesh.integrations.service import IntegrationService
from floormesh.views.errors import ConflictError, InvalidError

router = APIRouter(
    prefix="/api/integrations", tags=["integrations"], dependencies=[Depends(csrf_protect)]
)

IfMatch = Annotated[str | None, Header(alias="If-Match")]


def get_integration_service(runtime: RuntimeDep) -> IntegrationService:
    if runtime.integration_service is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "integrations need a database")
    return runtime.integration_service


IntegrationsDep = Annotated[IntegrationService, Depends(get_integration_service)]


@router.get("")
async def list_integrations(
    integrations: IntegrationsDep, principal: UserDep
) -> list[IntegrationInfo]:
    return await integrations.all(principal)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_integration(
    request: Request, response: Response, integrations: IntegrationsDep, principal: UserDep
) -> IntegrationInfo:
    made = await integrations.create(principal, await _definition(request))
    return _tagged(response, made)


@router.post("/check")
async def check_integration(
    request: Request, integrations: IntegrationsDep, principal: UserDep
) -> ConnectorCheck:
    """Whether the definition could be saved, as saving would check it."""
    try:
        definition = await _definition(request)
    except InvalidError as error:
        return ConnectorCheck(valid=False, problems=tuple(str(error).split("\n")))
    problems = integrations.problems(principal, definition)
    return ConnectorCheck(valid=not problems, problems=tuple(problems))


@router.post("/try")
async def try_definition(
    trial: Annotated[IntegrationTrial, Body()], integrations: IntegrationsDep, principal: UserDep
) -> IntegrationResult:
    """Call an integration not saved yet with sample values: what it answers, and the
    values it would take from that. Nothing is saved."""
    return await integrations.try_definition(principal, trial)


@router.get("/{integration_id}")
async def get_integration(
    integration_id: str, response: Response, integrations: IntegrationsDep, principal: UserDep
) -> IntegrationInfo:
    return _tagged(response, await integrations.get(principal, integration_id))


@router.get("/{integration_id}/yaml")
async def export_integration(
    integration_id: str, integrations: IntegrationsDep, principal: UserDep
) -> Response:
    """The definition as YAML."""
    info = await integrations.get(principal, integration_id)
    data = info.definition.model_dump(mode="json", exclude_defaults=True)
    return Response(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), media_type="application/yaml"
    )


@router.put("/{integration_id}")
async def update_integration(
    integration_id: str,
    request: Request,
    response: Response,
    integrations: IntegrationsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> IntegrationInfo:
    definition = await _definition(request)
    if definition.id != integration_id:
        raise ConflictError(f"the definition's id {definition.id!r} is not {integration_id!r}")
    updated = await integrations.update(principal, definition, revision=_revision(if_match))
    return _tagged(response, updated)


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    integration_id: str, integrations: IntegrationsDep, principal: UserDep, if_match: IfMatch = None
) -> None:
    await integrations.delete(principal, integration_id, revision=_revision(if_match))


@router.post("/{integration_id}/try")
async def try_integration(
    integration_id: str,
    call: Annotated[IntegrationCallRequest, Body()],
    integrations: IntegrationsDep,
    principal: UserDep,
) -> IntegrationResult:
    """Call it now with sample values: what it answers, and the values it takes."""
    return await integrations.try_saved(principal, integration_id, call)


@router.get("/{integration_id}/log")
async def integration_log(
    integration_id: str, integrations: IntegrationsDep, principal: UserDep
) -> list[IntegrationCall]:
    """Its calls since the backend started, oldest first: who, when, how it went."""
    return await integrations.log(principal, integration_id)


async def _definition(request: Request) -> Integration:
    document: Any = await read_document(request)
    try:
        return Integration.model_validate(document)
    except ValidationError as error:
        # Described without the values: a definition may hold a secret written as it is.
        raise InvalidError("\n".join(describe(error))) from None


def _tagged(response: Response, info: IntegrationInfo) -> IntegrationInfo:
    response.headers["ETag"] = f'"{info.revision}"'
    return info


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the integration's revision number")
    return int(value)

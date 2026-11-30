"""Connectors: their health and types, and their instances (ADR 0032).

Anyone signed in reads; writing, trying a connection and restarting need
`connectors:manage`, as renewing FloorMesh's OPC UA certificate does (ADR-0054). A
definition is sent as JSON, or as YAML with a YAML content type. Instances carry their
revision as an `ETag`; changes take `If-Match`.
"""

from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, Response, status
from pydantic import ValidationError

from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.api.documents import read_body, read_document
from floormesh.auth.access import can_manage_connectors, can_push
from floormesh.connectors.definitions import ConfigProblem, describe, issues_of
from floormesh.connectors.health import ConnectorHealth, ConnectorLogEntry
from floormesh.connectors.manager import ConnectorInstance
from floormesh.connectors.opcua.browse import OpcUaBrowse
from floormesh.connectors.opcua.certificates import CertificateInfo
from floormesh.connectors.outbox import ConnectorDeliveries
from floormesh.connectors.probe import ConnectorProbe
from floormesh.connectors.registry import ConnectorTypeInfo
from floormesh.connectors.service import (
    ConnectorService,
    MappingTrial,
    MappingTrialRequest,
    OpcUaBrowseRequest,
)
from floormesh.connectors.store import ConnectorInstanceInfo
from floormesh.connectors.webhook_in import PushResult, WebhookInConnector
from floormesh.core.model import ContractModel
from floormesh.views.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError

router = APIRouter(
    prefix="/api/connectors", tags=["connectors"], dependencies=[Depends(csrf_protect)]
)

IfMatch = Annotated[str | None, Header(alias="If-Match")]


class ConnectorCheck(ContractModel):
    """Whether a definition could be saved, and what stops it: in English (`problems`), and
    each where it is (`issues`), for a form to say it beside its field."""

    valid: bool
    problems: tuple[str, ...]
    issues: tuple[ConfigProblem, ...] = ()


def get_connector_service(runtime: RuntimeDep) -> ConnectorService:
    if runtime.connector_service is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "connectors need a database")
    return runtime.connector_service


ConnectorsDep = Annotated[ConnectorService, Depends(get_connector_service)]


@router.get("")
async def list_connectors(runtime: RuntimeDep, _: UserDep) -> list[ConnectorHealth]:
    """Health of every connector instance; any signed-in user (the viewer shows it)."""
    return runtime.connectors.health()


@router.get("/types")
async def list_connector_types(runtime: RuntimeDep, _: UserDep) -> list[ConnectorTypeInfo]:
    """Connector types and their config schemas, for the forms."""
    return runtime.connectors.registry.describe()


# --- instances ---------------------------------------------------------------------------


@router.get("/instances")
async def list_instances(
    connectors: ConnectorsDep, principal: UserDep
) -> list[ConnectorInstanceInfo]:
    return await connectors.instances(principal)


@router.post("/instances", status_code=status.HTTP_201_CREATED)
async def create_instance(
    request: Request, response: Response, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorInstanceInfo:
    """A new instance; it starts at once."""
    made = await connectors.create(principal, await _definition(request))
    return _tagged(response, made)


@router.post("/instances/check")
async def check_instance(request: Request, connectors: ConnectorsDep, _: UserDep) -> ConnectorCheck:
    """Whether the definition could be saved, as saving would check it."""
    document: Any = await read_document(request)
    try:
        definition = ConnectorInstance.model_validate(document)
    except ValidationError as error:
        return ConnectorCheck(
            valid=False, problems=tuple(describe(error)), issues=tuple(issues_of(error, ()))
        )
    problems, issues = connectors.problems(definition)
    return ConnectorCheck(valid=not problems, problems=tuple(problems), issues=tuple(issues))


@router.post("/instances/test")
async def test_instance(
    request: Request, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorProbe:
    """Try the connection the definition describes, without saving it."""
    return await connectors.test(principal, await _definition(request))


@router.post("/instances/try-mapping")
async def try_mapping(
    body: Annotated[MappingTrialRequest, Body()], connectors: ConnectorsDep, _: UserDep
) -> MappingTrial:
    """What an MQTT message would become with this definition: the matching
    subscription, the topic's captures, the patches, the problems. Nothing is saved."""
    return connectors.try_mapping(body)


@router.get("/instances/{instance_id}")
async def get_instance(
    instance_id: str, response: Response, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorInstanceInfo:
    return _tagged(response, await connectors.instance(principal, instance_id))


@router.get("/instances/{instance_id}/yaml")
async def export_instance(
    instance_id: str, connectors: ConnectorsDep, principal: UserDep
) -> Response:
    """The definition as YAML, as a connectors file would have it."""
    info = await connectors.instance(principal, instance_id)
    data = info.definition.model_dump(mode="json", exclude_defaults=True)
    return Response(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), media_type="application/yaml"
    )


@router.put("/instances/{instance_id}")
async def update_instance(
    instance_id: str,
    request: Request,
    response: Response,
    connectors: ConnectorsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> ConnectorInstanceInfo:
    """Change the instance; it restarts with its new definition."""
    definition = await _definition(request)
    if definition.id != instance_id:
        raise ConflictError(f"the definition's id {definition.id!r} is not {instance_id!r}")
    updated = await connectors.update(principal, definition, revision=_revision(if_match))
    return _tagged(response, updated)


@router.delete("/instances/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_instance(
    instance_id: str, connectors: ConnectorsDep, principal: UserDep, if_match: IfMatch = None
) -> None:
    """Remove the instance, and the entities of its source with it."""
    await connectors.delete(principal, instance_id, revision=_revision(if_match))


@router.post("/instances/{instance_id}/take-over")
async def take_over_instance(
    instance_id: str, response: Response, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorInstanceInfo:
    """The connectors file's instance becomes the database's, to change it here."""
    return _tagged(response, await connectors.take_over(principal, instance_id))


@router.post("/instances/{instance_id}/restart")
async def restart_instance(
    instance_id: str, response: Response, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorInstanceInfo:
    """Start the instance again as it is."""
    return _tagged(response, await connectors.restart(principal, instance_id))


@router.get("/instances/{instance_id}/log")
async def instance_log(
    instance_id: str, connectors: ConnectorsDep, principal: UserDep
) -> list[ConnectorLogEntry]:
    """What happened to the instance since the backend started, oldest first."""
    return await connectors.log(principal, instance_id)


@router.get("/instances/{instance_id}/deliveries")
async def instance_deliveries(
    instance_id: str, connectors: ConnectorsDep, principal: UserDep
) -> ConnectorDeliveries:
    """An outbound instance's latest deliveries through its outbox (ADR-0042), the latest
    first: pending, delivered or given up, with their attempts and last error."""
    return await connectors.deliveries(principal, instance_id)


# --- FloorMesh's certificate as an OPC UA application (ADR-0054) ---------------------------


@router.get("/opcua/certificate")
async def opcua_certificate(runtime: RuntimeDep, _: UserDep) -> CertificateInfo:
    """FloorMesh's certificate, for OPC UA servers to trust: made the first time."""
    store = runtime.certificates
    return (await store.certificate()).info(kept=store.kept)


@router.get("/opcua/certificate.der")
async def opcua_certificate_file(runtime: RuntimeDep, _: UserDep) -> Response:
    """The certificate as a DER file, as servers take it."""
    made = await runtime.certificates.certificate()
    return Response(
        made.certificate,
        media_type="application/pkix-cert",
        headers={"Content-Disposition": 'attachment; filename="floormesh-opcua.der"'},
    )


@router.post("/opcua/browse")
async def browse_opcua(
    body: Annotated[OpcUaBrowseRequest, Body()], connectors: ConnectorsDep, principal: UserDep
) -> OpcUaBrowse:
    """The children of a node of the server the definition names, reached with its
    security: their NodeIds, names, classes, and variables' types and values."""
    return await connectors.browse_opcua(principal, body)


@router.post("/opcua/certificate/renew")
async def renew_opcua_certificate(runtime: RuntimeDep, principal: UserDep) -> CertificateInfo:
    """A new certificate in place of the old one; the `opcua` instances start again with
    it. Servers must trust the new one."""
    if not can_manage_connectors(principal):
        raise ForbiddenError("renewing the certificate needs the permission connectors:manage")
    store = runtime.certificates
    made = await store.renew()
    await runtime.connectors.restart_type("opcua")
    return made.info(kept=store.kept)


@router.post("/{instance_id}/push/{path:path}")
async def push(
    instance_id: str, path: str, request: Request, runtime: RuntimeDep, principal: UserDep
) -> PushResult:
    """Another system's push to a `webhook-in` instance (ADR-0042): mapped by the route of
    its path, written as the instance's. Its accounts only, with `connectors:push`."""
    connector = runtime.connectors.running(instance_id)
    if not isinstance(connector, WebhookInConnector):
        raise NotFoundError(f"no webhook-in instance {instance_id!r} running")
    if not (can_push(principal) and connector.accepts(principal.username)):
        raise ForbiddenError(
            f"pushing to {instance_id!r} needs connectors:push and an account it names"
        )
    payload = await read_body(request, connector.config.max_payload)
    result = await connector.push(path, payload)
    if result.route is None:
        raise NotFoundError(result.problems[0])
    return result


async def _definition(request: Request) -> ConnectorInstance:
    document: Any = await read_document(request)
    try:
        return ConnectorInstance.model_validate(document)
    except ValidationError as error:
        # Described without the values: a definition may hold a secret written as it is.
        raise InvalidError("\n".join(describe(error))) from None


def _tagged(response: Response, info: ConnectorInstanceInfo) -> ConnectorInstanceInfo:
    response.headers["ETag"] = f'"{info.revision}"'
    return info


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the instance's revision number")
    return int(value)

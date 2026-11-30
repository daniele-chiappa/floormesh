"""Asset Administration Shells (ADR-0049): administrators import AASX packages and list
and delete shells; an entity's shell is read under a view that shows the entity; and
each view is an AAS repository of the entities it exports (`view_repository`, the AAS
API v3's read routes at `/api/views/{view}/aas/v3`).

Shells' ids (IRIs, URNs) go in paths base64url-encoded, as the AAS API does.
"""

import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from floormesh.aas.export import Exported, ViewShells, owner_index
from floormesh.aas.models import EntityShell, ShellSummary
from floormesh.aas.service import ShellService
from floormesh.api.aas_repository import repository_router
from floormesh.api.deps import RuntimeDep, UserDep, csrf_protect
from floormesh.api.replay import AccessDep
from floormesh.core.containment import anchor
from floormesh.live.access import Grant
from floormesh.live.actions import reach
from floormesh.live.privacy import PERSON_KINDS
from floormesh.live.view import Counted
from floormesh.runtime import Runtime
from floormesh.views.errors import InvalidError

router = APIRouter(prefix="/api/aas", tags=["aas"], dependencies=[Depends(csrf_protect)])
entity_router = APIRouter(
    prefix="/api/views/{view}/entities", tags=["aas"], dependencies=[Depends(csrf_protect)]
)

INLINE = frozenset({"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"})
"""Files shown in the browser; any other is downloaded."""


def get_shells(runtime: RuntimeDep) -> ShellService:
    if runtime.shells is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "shells need a database")
    return runtime.shells


ShellsDep = Annotated[ShellService, Depends(get_shells)]


def decode_id(encoded: str) -> str:
    """A shell's id from its base64url form (without padding, as the AAS API sends it)."""
    try:
        return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError):
        raise InvalidError("not a base64url-encoded id") from None


def encode_id(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


@router.get("/shells")
async def list_shells(shells: ShellsDep, principal: UserDep) -> list[ShellSummary]:
    """Every shell kept, and the entities each belongs to now (administrators)."""
    return await shells.all(principal)


@router.post("/shells", status_code=status.HTTP_201_CREATED)
async def import_package(
    request: Request, shells: ShellsDep, principal: UserDep
) -> list[ShellSummary]:
    """An AASX package, sent as the request's body: its shells, added or replacing those of
    the same ids (administrators)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > shells.max_bytes:
            raise InvalidError(f"a package is at most {shells.max_bytes // (1024 * 1024)} MB")
    return await shells.import_package(principal, bytes(data))


@router.delete("/shells/{shell}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shell(shell: str, shells: ShellsDep, principal: UserDep) -> None:
    await shells.delete(principal, decode_id(shell))


@entity_router.get("/{entity_id}/shell")
async def entity_shell(
    view: str,
    entity_id: str,
    runtime: RuntimeDep,
    access: AccessDep,
    shells: ShellsDep,
    principal: UserDep,
) -> EntityShell:
    """The shell of an entity the view shows: its submodels as AAS JSON, its files."""
    grant = await access.for_user(principal, view)
    entity, _ = reach(grant, runtime.store, runtime.zones, runtime.widget_engine, entity_id)
    return await shells.of_entity(entity)


@entity_router.get("/{entity_id}/shell/file")
async def entity_shell_file(
    view: str,
    entity_id: str,
    path: Annotated[str, Query(min_length=1, max_length=2048)],
    runtime: RuntimeDep,
    access: AccessDep,
    shells: ShellsDep,
    principal: UserDep,
) -> Response:
    """A file of the entity's shell: shown when a PDF or a picture, downloaded otherwise."""
    grant = await access.for_user(principal, view)
    entity, _ = reach(grant, runtime.store, runtime.zones, runtime.widget_engine, entity_id)
    data, content_type = await shells.file_of(entity, path)
    name = path.rsplit("/", 1)[-1].replace('"', "") or "file"
    inline = content_type in INLINE
    return Response(
        data,
        media_type=content_type if inline else "application/octet-stream",
        headers={
            "content-disposition": f'{"inline" if inline else "attachment"}; filename="{name}"',
            "x-content-type-options": "nosniff",
            "content-security-policy": "sandbox",
        },
    )


async def view_shells(runtime: Runtime, grant: Grant) -> ViewShells:
    """The entities the view shows whose widget exports them, as shells: what the view
    shows of them (its filters, its attributes), never people."""
    view = grant.view
    store = runtime.store
    widgets = runtime.widget_engine
    membership = runtime.zones.membership
    owned = owner_index(await runtime.shells.store.all()) if runtime.shells is not None else {}
    exported = []
    for entity in store.snapshot():
        container = anchor(store, entity) if entity.position is None else None
        outcome = view.evaluate(
            entity,
            membership((container or entity).id),
            widgets,
            container.position if container is not None else None,
        )
        if outcome is None or isinstance(outcome, Counted) or outcome.kind in PERSON_KINDS:
            continue
        package = widgets.registry.get(outcome.widget.widget)
        spec = package.spec if package is not None else None
        if spec is None or spec.aas is None or not spec.aas.export:
            continue
        asset = outcome.attributes.get("asset_id")
        exported.append(
            Exported(
                outcome,
                tuple(n for n, kind in spec.attributes_schema.items() if kind != "person"),
                tuple((t.id, t.unit) for t in spec.totals),
                owned.get(asset) if isinstance(asset, str) else None,
                (spec.oee.pieces, spec.oee.scrap) if spec.oee is not None else None,
            )
        )
    sink = runtime.totals.sink
    return ViewShells(
        view.spec.id,
        exported,
        now=runtime.clock(),
        timezone=runtime.shifts.file.timezone,
        hourly=lambda start, end, ids: sink.between(start, end, ids),
        daily=sink.daily,
        files=runtime.shells.stored_file if runtime.shells is not None else None,
    )


async def _view_source(
    view: str, runtime: RuntimeDep, access: AccessDep, principal: UserDep
) -> ViewShells:
    return await view_shells(runtime, await access.for_user(principal, view))


view_repository = APIRouter(
    prefix="/api/views/{view}/aas/v3", tags=["aas"], dependencies=[Depends(csrf_protect)]
)
view_repository.include_router(repository_router(_view_source))

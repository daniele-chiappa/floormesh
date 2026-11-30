"""Widget definitions and their assets, and the widget studio (ADR-0018).

The widgets in use are public: share-link visitors need them, and they hold no
site data. Templates are served as plain text and SVG badges with a sandboxing
Content-Security-Policy, so that neither can run as a page if opened directly;
clients render templates themselves and sanitize the result (spec §9.4).

The studio's routes (catalog, drafts, files, publishing) need a session, and
all but the catalog the permission `widgets:manage`.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, Response, status

from floormesh.api.deps import AdminDep, RuntimeDep, StudioDep, UserDep, csrf_protect
from floormesh.api.documents import read_body, read_document
from floormesh.views.errors import InvalidError
from floormesh.views.widgets import (
    WidgetCatalog,
    WidgetCreate,
    WidgetDraft,
    WidgetEntry,
    WidgetPreview,
    WidgetPreviewRequest,
    WidgetRollback,
    WidgetUsage,
    WidgetVersionInfo,
)
from floormesh.widgets.files import MAX_FILE_BYTES
from floormesh.widgets.meshes import MeshError
from floormesh.widgets.models import ResolvedWidget, WidgetInfo
from floormesh.widgets.package import WidgetPackage
from floormesh.widgets.procedural import MeshGeneratorInfo, default_generators

router = APIRouter(prefix="/api/widgets", tags=["widgets"], dependencies=[Depends(csrf_protect)])

IfMatch = Annotated[
    str | None,
    Header(description="The draft's ETag: refuse the change (412) if the draft changed since"),
]

_SAFE_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "Cache-Control": "public, max-age=300",
}
_DRAFT_HEADERS: Final = {**_SAFE_HEADERS, "Cache-Control": "no-store"}


def widget_info(package: WidgetPackage, *, draft: bool = False) -> WidgetInfo:
    base = f"/api/widgets/{package.id}" + ("/draft" if draft else "")
    return WidgetInfo(
        id=package.id,
        version=package.spec.version,
        name=package.spec.name,
        match=package.spec.match,
        parts=package.spec.parts,
        spec=package.spec,
        # The checksum changes with every published version: caches never serve an old one.
        meshes={
            name: f"{base}/meshes/{name}.glb?v={package.checksum}"
            for name in sorted(package.meshes)
        },
        assets={
            name: f"{base}/files/{name}?v={package.checksum}" for name in sorted(package.files)
        },
    )


def _package(runtime: RuntimeDep, widget_id: str) -> WidgetPackage:
    package = runtime.widgets.get(widget_id)
    if package is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown widget {widget_id!r}")
    return package


@router.get("")
async def list_widgets(runtime: RuntimeDep) -> list[WidgetInfo]:
    return [widget_info(package) for package in runtime.widgets.packages()]


def _etag(if_match: str | None) -> str | None:
    if if_match is None:
        return None
    return if_match.strip().removeprefix("W/").strip('"')


def _tagged(response: Response, draft: WidgetDraft) -> WidgetDraft:
    response.headers["ETag"] = f'"{draft.etag}"'
    return draft


@router.get("/catalog")
async def catalog(studio: StudioDep, principal: UserDep) -> WidgetCatalog:
    """Every widget: system ones (packages on disk) and those defined here."""
    return await studio.catalog(principal)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_widget(
    body: Annotated[WidgetCreate, Body()], response: Response, studio: StudioDep, principal: UserDep
) -> WidgetDraft:
    """A new widget, from scratch or cloned; its first version is a draft."""
    return _tagged(response, await studio.create(principal, body))


@router.get("/generators")
async def mesh_generators() -> list[MeshGeneratorInfo]:
    """The procedural models installed (ADR-0022): their parts and parameters."""
    return default_generators().infos()


def _mesh_bytes(package: WidgetPackage, name: str) -> bytes | None:
    try:
        return package.mesh(name)
    except MeshError:  # a variant the generator refuses after all: as if there were none
        return None


@router.get("/resolve/{entity_id}")
async def resolve(entity_id: str, runtime: RuntimeDep, _: AdminDep) -> ResolvedWidget:
    """How an entity is drawn right now, without any view (administrators, for debugging)."""
    entity = runtime.store.get(entity_id)
    if entity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown entity {entity_id!r}")
    return runtime.widget_engine.resolve(entity)


@router.get("/{widget_id}")
async def get_widget(widget_id: str, runtime: RuntimeDep) -> WidgetInfo:
    return widget_info(_package(runtime, widget_id))


@router.get("/{widget_id}/meshes/{name}.glb")
async def mesh(widget_id: str, name: str, runtime: RuntimeDep) -> Response:
    package = _package(runtime, widget_id)
    if (data := _mesh_bytes(package, name)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"widget {widget_id!r} has no mesh {name!r}")
    return Response(
        data,
        media_type="model/gltf-binary",
        headers={"Cache-Control": "public, max-age=300", "ETag": f'"{package.checksum}"'},
    )


@router.get("/{widget_id}/files/{name}")
async def file(widget_id: str, name: str, runtime: RuntimeDep) -> Response:
    package = _package(runtime, widget_id)
    if name not in package.files:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"widget {widget_id!r} has no file {name!r}")
    media_type = "image/svg+xml" if name.endswith(".svg") else "text/plain; charset=utf-8"
    return Response(package.files[name], media_type=media_type, headers=_SAFE_HEADERS)


# --- the studio ------------------------------------------------------------------------------


@router.delete("/{widget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_widget(widget_id: str, studio: StudioDep, principal: UserDep) -> None:
    """Delete a widget defined here; the system widget with its id, if any, comes back."""
    await studio.delete(principal, widget_id)


@router.get("/{widget_id}/versions")
async def versions(
    widget_id: str, studio: StudioDep, principal: UserDep
) -> list[WidgetVersionInfo]:
    return await studio.versions(principal, widget_id)


@router.get("/{widget_id}/usage")
async def usage(widget_id: str, studio: StudioDep, principal: UserDep) -> WidgetUsage:
    """Maps placing it as a fixture, views tweaking or selecting it, entities it draws."""
    return await studio.usage(principal, widget_id)


@router.get("/{widget_id}/draft")
async def draft(
    widget_id: str, response: Response, studio: StudioDep, principal: UserDep
) -> WidgetDraft:
    """The widget's draft, created from the published version if there is none yet."""
    return _tagged(response, await studio.draft(principal, widget_id))


@router.put("/{widget_id}/draft/spec")
async def put_spec(
    widget_id: str,
    request: Request,
    response: Response,
    studio: StudioDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> WidgetDraft:
    """Replace the draft's definition (JSON, or YAML with `Content-Type: application/yaml`)."""
    document = await read_document(request)
    if not isinstance(document, dict):
        raise InvalidError("the widget definition must be a mapping")
    draft = await studio.set_spec(principal, widget_id, document, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.put("/{widget_id}/draft/files/{name}")
async def put_draft_file(
    widget_id: str,
    name: str,
    request: Request,
    response: Response,
    studio: StudioDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> WidgetDraft:
    """Upload a file of the draft (icon, model, template, badge); the body is the file."""
    data = await read_body(request, MAX_FILE_BYTES)
    draft = await studio.put_file(principal, widget_id, name, data, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.delete("/{widget_id}/draft/files/{name}")
async def delete_draft_file(
    widget_id: str,
    name: str,
    response: Response,
    studio: StudioDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> WidgetDraft:
    draft = await studio.delete_file(principal, widget_id, name, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.get("/{widget_id}/draft/files/{name}")
async def draft_file(widget_id: str, name: str, studio: StudioDep, principal: UserDep) -> Response:
    data, media_type = await studio.draft_file(principal, widget_id, name)
    return Response(data, media_type=media_type, headers=_DRAFT_HEADERS)


@router.get("/{widget_id}/draft/meshes/{name}.glb")
async def draft_mesh(widget_id: str, name: str, studio: StudioDep, principal: UserDep) -> Response:
    package = await studio.draft_package(principal, widget_id)
    if (data := _mesh_bytes(package, name)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"the draft has no mesh {name!r}")
    return Response(data, media_type="model/gltf-binary", headers={"Cache-Control": "no-store"})


@router.post("/{widget_id}/preview")
async def preview(
    widget_id: str,
    studio: StudioDep,
    principal: UserDep,
    body: Annotated[WidgetPreviewRequest | None, Body()] = None,
) -> WidgetPreview:
    """How the draft draws a sample entity (status, attributes, tags, simulated events).

    Nothing reaches the runtime: the draft stays a draft.
    """
    request = body or WidgetPreviewRequest()
    package, resolved, ended = await studio.preview(principal, widget_id, request)
    return WidgetPreview(info=widget_info(package, draft=True), resolved=resolved, ended=ended)


@router.post("/{widget_id}/publish")
async def publish(widget_id: str, studio: StudioDep, principal: UserDep) -> WidgetEntry:
    """Publish the draft (refused while it does not build); the previous version is archived."""
    return await studio.publish(principal, widget_id)


@router.post("/{widget_id}/rollback")
async def rollback(
    widget_id: str,
    body: Annotated[WidgetRollback, Body()],
    studio: StudioDep,
    principal: UserDep,
) -> WidgetEntry:
    """Publish an archived version again."""
    return await studio.rollback(principal, widget_id, body.version)

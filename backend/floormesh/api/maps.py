"""Maps: listing, drafts (manifest, source files), builds, publishing, scenes."""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response, status
from pydantic import ValidationError

from floormesh.api.deps import MapsDep, UserDep, csrf_protect
from floormesh.api.documents import read_body, read_document
from floormesh.api.scenes import SCENE_RESPONSE, asked, scene_response
from floormesh.mapping.analysis import DrawingAnalysis, DrawingEstimate
from floormesh.mapping.buildings import RoomsRequest, RoomsResult
from floormesh.mapping.checks import DraftCheck
from floormesh.mapping.fill import FillRequest, FillResult
from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.sketch import SketchDocument
from floormesh.mapping.unions import UnionRequest, UnionResult
from floormesh.views.errors import InvalidError
from floormesh.views.models import (
    BuildReport,
    DraftInfo,
    FloorEdit,
    FloorEdited,
    FloorPreview,
    FloorsChanged,
    FloorsEdit,
    MapCreate,
    MapInfo,
    MapUpdate,
    MapVersionInfo,
    MapViews,
    Rollback,
    TakenIds,
)

router = APIRouter(prefix="/api/maps", tags=["maps"], dependencies=[Depends(csrf_protect)])

Version = Annotated[Literal["published", "draft"], Query()]
IfMatch = Annotated[
    str | None,
    Header(description="The draft's ETag: refuse the change (412) if the draft changed since"),
]


def _etag(if_match: str | None) -> str | None:
    """The draft ETag in an `If-Match` header (quotes and weak prefix removed)."""
    if if_match is None:
        return None
    return if_match.strip().removeprefix("W/").strip('"')


def _tagged(response: Response, draft: DraftInfo) -> DraftInfo:
    response.headers["ETag"] = f'"{draft.etag}"'
    return draft


@router.get("")
async def list_maps(maps: MapsDep, principal: UserDep) -> list[MapInfo]:
    return await maps.list_maps(principal)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_map(
    body: Annotated[MapCreate, Body()], maps: MapsDep, principal: UserDep
) -> MapInfo:
    return await maps.create(principal, body)


@router.get("/{slug}")
async def get_map(slug: str, maps: MapsDep, principal: UserDep) -> MapInfo:
    return await maps.get(principal, slug)


@router.patch("/{slug}")
async def update_map(
    slug: str, body: Annotated[MapUpdate, Body()], maps: MapsDep, principal: UserDep
) -> MapInfo:
    return await maps.update(principal, slug, body)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_map(slug: str, maps: MapsDep, principal: UserDep) -> None:
    await maps.delete(principal, slug)


@router.get("/{slug}/versions")
async def list_versions(slug: str, maps: MapsDep, principal: UserDep) -> list[MapVersionInfo]:
    return await maps.versions(principal, slug)


@router.get("/{slug}/draft")
async def get_draft(slug: str, response: Response, maps: MapsDep, principal: UserDep) -> DraftInfo:
    """The map's draft, created from the published version if there is none yet."""
    return _tagged(response, await maps.draft(principal, slug))


@router.put("/{slug}/draft/manifest")
async def put_manifest(
    slug: str,
    request: Request,
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> DraftInfo:
    """Replace the draft's site manifest (JSON, or YAML with `Content-Type: application/yaml`)."""
    document = await read_document(request)
    if not isinstance(document, dict):
        raise InvalidError("the site manifest must be a mapping")
    draft = await maps.set_manifest(principal, slug, document, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.post("/{slug}/draft/floors")
async def edit_floors(
    slug: str,
    body: Annotated[FloorsEdit, Body()],
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> FloorsChanged:
    """Add, change or take away floors of the draft in one revision (ADR-0062)."""
    changed = await maps.edit_floors(principal, slug, body, if_match=_etag(if_match))
    _tagged(response, changed.draft)
    return changed


@router.get("/{slug}/views")
async def map_views(slug: str, maps: MapsDep, principal: UserDep) -> MapViews:
    """The views showing the map: those you may read, and how many others."""
    return await maps.views(principal, slug)


@router.put("/{slug}/draft/files/{path:path}")
async def put_file(
    slug: str,
    path: str,
    request: Request,
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> DraftInfo:
    """Upload a source file of the draft; the body is the file itself."""
    data = await read_body(request, maps.max_file_size)
    content_type = request.headers.get("content-type", "application/octet-stream")
    draft = await maps.put_file(principal, slug, path, data, content_type, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.delete("/{slug}/draft/files/{path:path}")
async def delete_file(
    slug: str,
    path: str,
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> DraftInfo:
    draft = await maps.delete_file(principal, slug, path, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.get("/{slug}/draft/floors/{floor}/sketch")
async def get_sketch(
    slug: str, floor: str, response: Response, maps: MapsDep, principal: UserDep
) -> SketchDocument:
    """A floor's sketch in the draft (GeoJSON, site metres); empty until one is saved."""
    sketch, etag = await maps.sketch(principal, slug, floor)
    response.headers["ETag"] = f'"{etag}"'
    return sketch


@router.put("/{slug}/draft/floors/{floor}/sketch")
async def put_sketch(
    slug: str,
    floor: str,
    request: Request,
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> DraftInfo:
    """Save a floor's sketch; it is added to the floor's sources if needed (ADR-0016)."""
    raw = await read_body(request, maps.max_file_size)
    try:
        document: Any = json.loads(raw)
    except ValueError as error:
        raise InvalidError(f"unreadable sketch: {error}") from None
    draft = await maps.put_sketch(principal, slug, floor, document, if_match=_etag(if_match))
    return _tagged(response, draft)


@router.post("/{slug}/draft/floors/{floor}/edit")
async def edit_floor(
    slug: str,
    floor: str,
    request: Request,
    response: Response,
    maps: MapsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> FloorEdited:
    """Change a floor's sketch and what its drawings hide at once (ADR-0060): the whole
    sketch, or features to add, replace and remove, with elements of the drawings to hide
    or show. One revision of the draft, one entry in the audit log."""
    raw = await read_body(request, maps.max_file_size)
    try:
        edit = FloorEdit.model_validate_json(raw)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise InvalidError(
            f"invalid edit: {first['msg']}{f' ({where})' if where else ''}"
        ) from None
    edited = await maps.edit_floor(principal, slug, floor, edit, if_match=_etag(if_match))
    response.headers["ETag"] = f'"{edited.draft.etag}"'
    return edited


@router.get("/{slug}/draft/taken")
async def taken_ids(slug: str, maps: MapsDep, principal: UserDep) -> TakenIds:
    """The zone ids other published maps use, which the draft's new zones must not take."""
    return await maps.taken_ids(principal, slug)


@router.delete("/{slug}/draft")
async def discard_draft(
    slug: str, response: Response, maps: MapsDep, principal: UserDep
) -> DraftInfo:
    """Throw the draft away: a new one starts from the published version."""
    return _tagged(response, await maps.discard_draft(principal, slug))


@router.post(
    "/{slug}/draft/floors/{floor}/build",
    response_class=Response,
    responses={200: {"model": FloorPreview, "description": "The floor, built"}},
)
async def preview_floor(slug: str, floor: str, maps: MapsDep, principal: UserDep) -> Response:
    """Build one floor of the draft and return its scene, for the editor's preview."""
    preview = await maps.preview_floor(principal, slug, floor)
    return Response(preview, media_type="application/json")


@router.post("/{slug}/draft/floors/{floor}/rooms")
async def building_rooms(
    slug: str, floor: str, request: RoomsRequest, maps: MapsDep, principal: UserDep
) -> RoomsResult:
    """A building's rooms and floor (ADR-0062), from the walls, room separations and rooms
    sent (the editor's, saved or not): rooms that stay keep their ids, names and uses, new
    ones are numbered after the building's last; nothing is written."""
    return await maps.building_rooms(principal, slug, floor, request)


@router.post("/{slug}/draft/floors/{floor}/union")
async def zone_from_union(
    slug: str, floor: str, request: UnionRequest, maps: MapsDep, principal: UserDep
) -> UnionResult:
    """Areas sent (rooms, floors, buildings, zones) united into zones of a use (ADR-0062),
    the walls between them bridged up to `gap`: a zone a piece, without ids; nothing is
    written."""
    return await maps.zone_from_union(principal, slug, floor, request)


@router.post("/{slug}/draft/floors/{floor}/fill")
async def fill_area(
    slug: str, floor: str, request: FillRequest, maps: MapsDep, principal: UserDep
) -> FillResult:
    """The area a click lands in on a floor of the draft as last saved: the space the
    walls, the drawings' lines and outlines and the openings around it close, gaps up to
    `tolerance` closed, for the editor to keep as a zone or a floor. The floor is built as
    for the preview, once for each revision of the draft."""
    return await maps.fill_area(principal, slug, floor, request)


@router.get("/{slug}/draft/files/{path:path}/analysis")
async def analyse_file(slug: str, path: str, maps: MapsDep, principal: UserDep) -> DrawingAnalysis:
    """What a DXF or DWG file of the draft holds, before any rule: its layers and their
    state in CAD, its blocks, units and extents (ADR-0057). The first time, the whole file
    is read (about as long as a build reads it); then the answer is kept."""
    return await maps.analyse_file(principal, slug, path)


@router.post("/{slug}/draft/estimate")
async def estimate_source(
    slug: str, source: SourceSpec, maps: MapsDep, principal: UserDep
) -> DrawingEstimate:
    """What a source's rules would make of its file (`skip_hidden`, `layers`, `blocks`,
    `crop`, `merge`, `simplify`, `min_size`): the shapes, what is left out and why, and the
    primitives and scene size of the drawing on its own, drawn as it is (ADR-0057). The
    file is imported as a build imports it; the answer is kept for the same rules."""
    return await maps.estimate_source(principal, slug, source)


@router.post("/{slug}/draft/check")
async def check_draft(slug: str, maps: MapsDep, principal: UserDep) -> DraftCheck:
    """What publishing would refuse (errors) and what to look at (warnings), with the ids."""
    return await maps.check_draft(principal, slug)


@router.post("/{slug}/draft/build")
async def build_draft(slug: str, maps: MapsDep, principal: UserDep) -> BuildReport:
    """Build the draft's scenes to preview them; nothing changes for viewers."""
    return await maps.build_draft(principal, slug)


@router.post("/{slug}/publish")
async def publish(slug: str, maps: MapsDep, principal: UserDep) -> MapInfo:
    return await maps.publish(principal, slug)


@router.post("/{slug}/rollback")
async def rollback(
    slug: str, body: Annotated[Rollback, Body()], maps: MapsDep, principal: UserDep
) -> MapInfo:
    return await maps.rollback(principal, slug, body.version)


@router.get("/{slug}/floors/{floor}/scene.json", response_class=Response, responses=SCENE_RESPONSE)
async def scene_json(
    slug: str,
    floor: str,
    request: Request,
    maps: MapsDep,
    principal: UserDep,
    version: Version = "published",
) -> Response:
    """A floor's scene; `?version=draft` previews the draft (needs write access)."""
    draft = version == "draft"
    return scene_response(
        await maps.stored_scene(principal, slug, floor, draft=draft, **asked(request))
    )


@router.get("/{slug}/floors/{floor}/scene.glb")
async def scene_glb(
    slug: str,
    floor: str,
    maps: MapsDep,
    principal: UserDep,
    version: Version = "published",
) -> Response:
    data = await maps.glb(principal, slug, floor, draft=version == "draft")
    return Response(data, media_type="model/gltf-binary")

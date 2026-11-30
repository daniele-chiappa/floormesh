"""Cables in a view (ADR-0021): list them, try a route, create, change, remove.

Everything happens under the view: it decides which cables and ends the caller
can reach. Reading needs read access to the view; changing needs the team
permission `links:edit` on it (share links never can). Changes carry the
cable's revision as `If-Match` (412 when someone else changed it).
"""

import csv
import io
import json
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Response, status
from fastapi.responses import PlainTextResponse

from floormesh.api.deps import CablesDep, UserDep, csrf_protect
from floormesh.core.links import LinkSpec
from floormesh.live.cables import (
    CableInfo,
    CableList,
    CableReport,
    FollowWalls,
    LinkChange,
    LinkRoute,
    RoutePreview,
    WaypointList,
)
from floormesh.views.errors import InvalidError

router = APIRouter(
    prefix="/api/views/{view}/links",
    tags=["links"],
    dependencies=[Depends(csrf_protect)],
)

IfMatch = Annotated[
    str | None,
    Header(description="The cable's revision: refuse the change (412) if it changed since"),
]


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the cable's revision number")
    return int(value)


def _tagged(response: Response, info: CableInfo) -> CableInfo:
    response.headers["ETag"] = f'"{info.revision}"'
    return info


@router.get("")
async def list_links(view: str, cables: CablesDep, principal: UserDep) -> CableList:
    """The cables the view shows (both ends visible, a kind it draws), with their routes."""
    return await cables.list(principal, view)


@router.get("/report")
async def cable_report(view: str, cables: CablesDep, principal: UserDep) -> CableReport:
    """Lengths of the cables the view shows, and the bill of materials by kind."""
    return await cables.report(principal, view)


@router.get("/report.csv", response_class=PlainTextResponse)
async def cable_report_csv(view: str, cables: CablesDep, principal: UserDep) -> Response:
    report = await cables.report(principal, view)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "name",
            "kind",
            "status",
            "a",
            "a_port",
            "b",
            "b_port",
            "length_m",
            "with_slack_m",
            "too_long",
            "problem",
        ]
    )
    for row in report.cables:
        writer.writerow(
            [
                row.id,
                row.name or "",
                row.kind,
                row.status,
                row.a,
                row.a_port or "",
                row.b,
                row.b_port or "",
                f"{row.length:.3f}",
                f"{row.with_slack:.3f}",
                "yes" if row.too_long else "",
                row.problem or "",
            ]
        )
    return _download(out.getvalue(), f"{view}-cables.csv", "text/csv")


@router.get("/materials.csv", response_class=PlainTextResponse)
async def cable_materials_csv(view: str, cables: CablesDep, principal: UserDep) -> Response:
    report = await cables.report(principal, view)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["kind", "cables", "length_m", "with_slack_m"])
    for line in report.materials:
        writer.writerow([line.kind, line.cables, f"{line.length:.3f}", f"{line.with_slack:.3f}"])
    return _download(out.getvalue(), f"{view}-materials.csv", "text/csv")


@router.get("/report.geojson")
async def cable_report_geojson(view: str, cables: CablesDep, principal: UserDep) -> Response:
    body = json.dumps(await cables.geojson(principal, view))
    return _download(body, f"{view}-cables.geojson", "application/geo+json")


def _download(body: str, filename: str, media_type: str) -> Response:
    headers = {"content-disposition": f'attachment; filename="{filename}"'}
    return Response(body, media_type=media_type, headers=headers)


@router.post("/route-preview")
async def preview_route(
    view: str, body: Annotated[RoutePreview, Body()], cables: CablesDep, principal: UserDep
) -> LinkRoute:
    """The route a cable would take, without saving anything."""
    return await cables.preview(principal, view, body)


@router.post("/follow-walls")
async def follow_walls(
    view: str, body: Annotated[FollowWalls, Body()], cables: CablesDep, principal: UserDep
) -> WaypointList:
    """Waypoints along these walls, in order, between two ends: "follow these walls"."""
    return await cables.follow_walls(principal, view, body)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_link(
    view: str,
    body: Annotated[LinkSpec, Body()],
    response: Response,
    cables: CablesDep,
    principal: UserDep,
) -> CableInfo:
    """A new cable between two entities the view shows."""
    return _tagged(response, await cables.create(principal, view, body))


@router.get("/{link_id}")
async def get_link(
    view: str, link_id: str, response: Response, cables: CablesDep, principal: UserDep
) -> CableInfo:
    return _tagged(response, await cables.get(principal, view, link_id))


@router.patch("/{link_id}")
async def change_link(
    view: str,
    link_id: str,
    body: Annotated[LinkChange, Body()],
    response: Response,
    cables: CablesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> CableInfo:
    """Change a cable: its ends, waypoints, route policy, status, name..."""
    info = await cables.change(principal, view, link_id, body, if_match=_revision(if_match))
    return _tagged(response, info)


@router.post("/{link_id}/pin")
async def pin_link(
    view: str,
    link_id: str,
    response: Response,
    cables: CablesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> CableInfo:
    """Freeze the route as it runs now: its points become waypoints (as built)."""
    info = await cables.pin(principal, view, link_id, if_match=_revision(if_match))
    return _tagged(response, info)


@router.delete("/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_link(
    view: str,
    link_id: str,
    cables: CablesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> None:
    await cables.delete(principal, view, link_id, if_match=_revision(if_match))

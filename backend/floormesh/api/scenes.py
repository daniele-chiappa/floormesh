"""Floor scenes as responses, as the store keeps them (iteration 17): their bytes, never
read and written again; gzipped for clients that take it, compressed once when they were
built; an ETag naming the build, so that a client asking again is told it has them."""

from typing import Any, Final

from fastapi import Request, Response

from floormesh.mapping.scene import FloorScene
from floormesh.views.maps import StoredScene

SCENE_RESPONSE: Final[dict[int | str, dict[str, Any]]] = {
    200: {"model": FloorScene, "description": "The floor's scene"},
    304: {"description": "The scene has not changed since the ETag given"},
}
"""What the routes serving scenes document."""

_HEADERS: Final = {"Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}


def takes_gzip(request: Request) -> bool:
    accepted = request.headers.get("accept-encoding", "")
    return any(
        part.split(";")[0].strip() == "gzip" and "q=0" not in part.replace(" ", "")
        for part in accepted.split(",")
    )


def asked(request: Request) -> dict[str, Any]:
    """What `MapService.stored_scene` takes from the request."""
    return {"gz": takes_gzip(request), "unless": request.headers.get("if-none-match")}


def scene_response(scene: StoredScene) -> Response:
    headers = {**_HEADERS, "ETag": scene.etag}
    if scene.content is None:
        return Response(status_code=304, headers=headers)
    if scene.encoding is not None:
        headers["Content-Encoding"] = scene.encoding
    return Response(scene.content, media_type="application/json", headers=headers)

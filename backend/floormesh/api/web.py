"""The web client, served by the backend (`FLOORMESH_WEB_DIR`, the built `frontend/dist`).

One image then holds the whole of FloorMesh: the client is served from the same origin
as the API, which the session cookie relies on. Files of the build are served as they
are: those under `assets/` carry a hash in their name and are cached for good, the rest
(`index.html` first) are checked again each time. Any other page of the client (`/v/…`,
`/maps/…`) gets `index.html`, and its router takes over. Paths of the API are never
answered with the client: an unknown `/api/…` is a 404.

Its pages carry a Content-Security-Policy: scripts from the server only (none inline,
no `eval`: the documents' validators are compiled at build time), styles from the
server and inline (widgets' templates style their elements), images, fonts and data
from the server, `data:` and `blob:` (textures, icons). They may be framed by the
server's own pages only, except share links (`/s/…`), which the embed origins may
frame (`FLOORMESH_EMBED_ORIGINS`).

The web components for other sites' pages (`embed/v1/floormesh.js`, ADR-0035) may be
loaded by any page: a module script from another origin needs CORS, and the code is no
secret. What they show still needs a session, which only trusted origins get.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Final

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response

API_ROOTS: Final = frozenset({"api", "graphql", "mcp", "ws", "health", "ready", "metrics"})
"""First path segments that belong to the server, never to the client."""

HASHED: Final = "assets/"
"""Vite's output with content hashes in the names: never changes under the same name."""

IMMUTABLE: Final = "public, max-age=31536000, immutable"
REVALIDATE: Final = "no-cache"

POLICY: Final = (
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self' data: blob:",
    "worker-src 'self' blob:",
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
)
SHARED: Final = "s/"
"""Share links' pages: the ones any site may frame (`FLOORMESH_EMBED_ORIGINS`)."""

COMPONENTS: Final = "embed/"
"""The web components' modules: any page may load them."""


def content_security_policy(frame_ancestors: Iterable[str]) -> str:
    ancestors = " ".join(frame_ancestors) or "'none'"
    return "; ".join((*POLICY, f"frame-ancestors {ancestors}"))


def mount_web(
    app: FastAPI,
    root: Path,
    *,
    embed_origins: Iterable[str] = ("*",),
    trusted_origins: Iterable[str] = (),
) -> None:
    """Serve the client in `root` at `/`, after every route of the API. The trusted
    origins may frame its pages (ADR-0035); `embed_origins`, share links' only."""
    root = root.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise ValueError(f"{index} not found: FLOORMESH_WEB_DIR is the built client")
    own = content_security_policy(["'self'", *trusted_origins])
    shared = content_security_policy(["'self'", *embed_origins])

    def page(file: Path, path: str) -> FileResponse:
        policy = shared if path.startswith(SHARED) else own
        headers = {"Cache-Control": REVALIDATE, "Content-Security-Policy": policy}
        return FileResponse(file, headers=headers)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def web(path: str) -> Response:
        if path.split("/", 1)[0] in API_ROOTS:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            if file.suffix == ".html":
                return page(file, path)
            headers = {"Cache-Control": IMMUTABLE if path.startswith(HASHED) else REVALIDATE}
            if path.startswith(COMPONENTS):
                headers["Access-Control-Allow-Origin"] = "*"
            return FileResponse(file, headers=headers)
        if "." in path.rsplit("/", 1)[-1]:
            # A file that is not there (an old asset, a mistyped name): not a page.
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return page(index, path)

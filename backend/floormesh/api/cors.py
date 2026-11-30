"""CORS for the trusted origins (ADR-0035): pages of the intranet that embeds FloorMesh
call its API with the person's session. Any other origin gets no CORS headers, and the
browser keeps its page from reading or sending."""

from collections.abc import Iterable
from typing import Final

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from floormesh.api.deps import CSRF_HEADER

API_PATHS: Final = ("/api/", "/graphql")


class TrustedOrigins:
    """CORS on the API (`/api`, `/graphql`) only, for exactly these origins: echoed, never
    `*`, with credentials."""

    def __init__(self, app: ASGIApp, origins: Iterable[str]) -> None:
        self.app = app
        self.cors = CORSMiddleware(
            app,
            allow_origins=list(origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "If-Match", CSRF_HEADER],
            expose_headers=["ETag", "Retry-After"],
            max_age=600,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope["path"]).startswith(API_PATHS):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)

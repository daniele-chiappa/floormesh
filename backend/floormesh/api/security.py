"""Security headers on every response of the server.

- `X-Content-Type-Options: nosniff`: a file is what its type says, never guessed;
- `Referrer-Policy: same-origin`: links to other sites do not carry FloorMesh's paths
  (views' names, share links' tokens);
- `Strict-Transport-Security` in production behind HTTPS: browsers keep to HTTPS.

The web client's pages also carry their Content-Security-Policy (`floormesh.api.web`).
"""

from typing import Final

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HSTS: Final = "max-age=31536000"


class SecurityHeaders:
    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def sending(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "same-origin")
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", HSTS)
            await send(message)

        await self.app(scope, receive, sending)

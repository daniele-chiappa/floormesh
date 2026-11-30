"""`/ws`: live view subscriptions (protocol in `contracts/ws-protocol.md`).

This module only adapts Starlette's WebSocket to the hub's transport and
checks the handshake's `Origin`; subscriptions are handled by `floormesh.live`.
"""

import contextlib
from collections.abc import Iterable
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from floormesh.api.deps import bearer_token, session_cookie
from floormesh.live.hub import TransportClosedError
from floormesh.runtime import Runtime

router = APIRouter()


class WebSocketTransport:
    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket

    async def receive(self) -> str | None:
        try:
            message = await self._websocket.receive()
        except (WebSocketDisconnect, RuntimeError):
            return None
        if message["type"] == "websocket.disconnect":
            return None
        text = message.get("text")
        return text if isinstance(text, str) else ""  # binary frames are not part of the protocol

    async def send(self, text: str) -> None:
        try:
            await self._websocket.send_text(text)
        except (WebSocketDisconnect, RuntimeError, OSError) as error:
            raise TransportClosedError from error

    async def close(self, code: int, reason: str) -> None:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
            await self._websocket.close(code, reason)


def origin_allowed(origin: str | None, host: str | None, allowed: Iterable[str]) -> bool:
    """Whether a page from `origin` may use the session cookie.

    Browsers send cookies on cross-site WebSocket handshakes and no CORS check
    applies, so a foreign page could otherwise watch views as the signed-in
    user. Clients that are not browsers send no `Origin`.
    """
    if origin is None:
        return True
    if origin.rstrip("/") in allowed:
        return True
    return host is not None and urlsplit(origin).netloc == host


@router.websocket("/ws")
async def live(websocket: WebSocket) -> None:
    runtime: Runtime = websocket.app.state.runtime
    await websocket.accept()
    headers = websocket.headers
    bearer = bearer_token(headers)
    await runtime.live.serve(
        WebSocketTransport(websocket),
        # A bearer token (clients that are not browsers), else the session cookie.
        session_token=bearer or session_cookie(websocket.cookies),
        # Only the cookie is an ambient credential: a bearer works from any origin,
        # as a share token does (ADR-0035).
        origin_allowed=bearer is not None
        or origin_allowed(
            headers.get("origin"), headers.get("host"), runtime.settings.trusted_origins
        ),
        address=websocket.client.host if websocket.client else "unknown",
    )

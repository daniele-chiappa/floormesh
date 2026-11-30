"""Each request's id (DO2): taken from `X-Request-ID` when it is one (a proxy's), made
otherwise; in every line of the log written while the request is served, in the
response's `X-Request-ID`, and in one line saying how the request went.
"""

import re
import time
import uuid
from typing import Final

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from floormesh.logs import bound

log = structlog.get_logger("floormesh.requests")

HEADER: Final = b"x-request-id"
_VALID: Final = re.compile(rb"^[A-Za-z0-9._:-]{1,64}$")
QUIET: Final = frozenset({"/health", "/ready", "/metrics"})
"""Asked every few seconds by health checks and Prometheus: logged at debug."""


class RequestIds:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(HEADER, b"")
        request_id = given.decode() if _VALID.match(given) else uuid.uuid4().hex[:16]
        status = 0
        started = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), (HEADER, request_id.encode())]
            await send(message)

        with bound(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_id)
            finally:
                if scope["type"] == "http":
                    path = scope.get("path", "")
                    report = log.debug if path in QUIET else log.info
                    report(
                        "request",
                        method=scope.get("method"),
                        path=path,
                        status=status,
                        ms=round((time.perf_counter() - started) * 1000, 1),
                    )

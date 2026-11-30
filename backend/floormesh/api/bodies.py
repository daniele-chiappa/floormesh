"""Request bodies read to their end before a response that comes first.

A response may start before the request's body was read: a 413 for a file too large, a
401 or 403 on an upload. When the client asked to close the connection after it (proxies
do: Vite's development proxy sends `Connection: close`), uvicorn closes the socket right
after the response, while the body is still coming. Closing a socket with data it did not
read resets the connection, and a proxy still sending the body can lose the response
with it: it answers 502 instead. nginx reads such bodies before it closes ("lingering
close"); uvicorn does not. So before such a response starts, the rest of the body is read
and dropped, up to `limit` bytes (the app takes twice its largest upload,
`FLOORMESH_MAX_UPLOAD_MB`) and for `seconds` at most; a body longer than that is left to
the reset. Even after `Expect: 100-continue`, which a client sends to wait for an
answer before the body: a proxy may pass it on and send the body all the same (Vite's
answers the client's itself).
"""

import asyncio
import contextlib
from typing import Final

from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECONDS: Final = 10.0


class UnreadBodies:
    def __init__(self, app: ASGIApp, limit: int, seconds: float = SECONDS) -> None:
        self.app = app
        self.limit = limit
        self.seconds = seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._worth_reading(scope):
            await self.app(scope, receive, send)
            return
        ended = False  # the body read to its end, or the client gone

        async def receive_tracked() -> Message:
            nonlocal ended
            message = await receive()
            if message["type"] != "http.request" or not message.get("more_body", False):
                ended = True
            return message

        async def send_after_the_body(message: Message) -> None:
            nonlocal ended
            if message["type"] == "http.response.start" and not ended:
                ended = True
                await self._drop_the_rest(receive)
            await send(message)

        await self.app(scope, receive_tracked, send_after_the_body)

    def _worth_reading(self, scope: Scope) -> bool:
        headers = dict(scope["headers"])
        if headers.get(b"transfer-encoding", b"").lower().endswith(b"chunked"):
            return True
        length = headers.get(b"content-length", b"")
        return length.isdigit() and 0 < int(length) <= self.limit

    async def _drop_the_rest(self, receive: Receive) -> None:
        read = 0
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self.seconds):
                while read <= self.limit:
                    message = await receive()
                    if message["type"] != "http.request" or not message.get("more_body", False):
                        return
                    read += len(message.get("body", b""))

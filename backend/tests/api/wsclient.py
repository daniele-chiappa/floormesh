"""A WebSocket client for ASGI apps that runs in the test's own event loop.

httpx's ASGI transport has no WebSockets, and Starlette's TestClient runs the
app in another thread and loop, where the database connections of the test
cannot follow.
"""

import asyncio
import contextlib
import json
from types import TracebackType
from typing import Any, Self

from starlette.types import ASGIApp, Message


class WsClosedError(Exception):
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(f"closed with {code} ({reason})")
        self.code = code
        self.reason = reason


class WsClient:
    def __init__(
        self,
        app: ASGIApp,
        *,
        cookies: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        origin: str | None = None,
        host: str = "test",
        client: str = "127.0.0.1",
        path: str = "/ws",
    ) -> None:
        raw = [(b"host", host.encode())]
        raw.extend(
            (name.lower().encode(), value.encode()) for name, value in (headers or {}).items()
        )
        if cookies:
            cookie = "; ".join(f"{name}={value}" for name, value in cookies.items())
            raw.append((b"cookie", cookie.encode()))
        if origin is not None:
            raw.append((b"origin", origin.encode()))
        self._scope: dict[str, Any] = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "scheme": "ws",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": raw,
            "client": (client, 50000),
            "server": (host, 80),
            "subprotocols": [],
        }
        self._app = app
        self._to_app: asyncio.Queue[Message] = asyncio.Queue()
        self._from_app: asyncio.Queue[Message] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self.close_code: int | None = None
        self.close_reason = ""

    async def __aenter__(self) -> Self:
        self._task = asyncio.create_task(self._run())
        await self._to_app.put({"type": "websocket.connect"})
        accepted = await self._next_message()
        assert accepted["type"] == "websocket.accept", accepted
        return self

    async def _run(self) -> None:
        await self._app(self._scope, self._to_app.get, self._send)

    async def _send(self, message: Message) -> None:
        if message["type"] == "websocket.close":
            await self._to_app.put({"type": "websocket.disconnect", "code": message.get("code")})
        await self._from_app.put(message)

    async def _next_message(self) -> Message:
        async with asyncio.timeout(2.0):
            return await self._from_app.get()

    async def send(self, data: dict[str, Any]) -> None:
        await self._to_app.put({"type": "websocket.receive", "text": json.dumps(data)})

    async def receive(self) -> dict[str, Any]:
        """The next message; `WsClosedError` when the server closed instead."""
        if self.close_code is not None:
            raise WsClosedError(self.close_code, self.close_reason)
        message = await self._next_message()
        if message["type"] == "websocket.close":
            self.close_code = message.get("code", 1000)
            self.close_reason = message.get("reason", "")
            raise WsClosedError(self.close_code or 1000, self.close_reason)
        data: dict[str, Any] = json.loads(message["text"])
        return data

    async def until_closed(self) -> list[dict[str, Any]]:
        """Every message until the server closes the connection."""
        messages = []
        while True:
            try:
                messages.append(await self.receive())
            except WsClosedError:
                return messages

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._to_app.put({"type": "websocket.disconnect", "code": 1000})
        if self._task is not None:
            try:
                async with asyncio.timeout(2.0):
                    await self._task
            except TimeoutError:
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task

"""Responses that come before the request's body, as a client that asked to close sees them."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import uvicorn
from starlette.types import Message, Receive, Scope, Send

from floormesh.api.app import create_app
from floormesh.api.bodies import UnreadBodies
from floormesh.settings import Settings

BODY = 16 * 1024 * 1024  # more than the loopback's socket buffers hold


@asynccontextmanager
async def serving(app: object, http: str) -> AsyncIterator[int]:
    listening = socket.create_server(("127.0.0.1", 0))
    config = uvicorn.Config(app, http=http, lifespan="off", log_config=None)  # type: ignore[arg-type]
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listening]))
    try:  # the socket listens already: a client's connection waits for the server
        yield listening.getsockname()[1]
    finally:
        server.should_exit = True
        await task


async def put_as_a_proxy(port: int, path: str, *, expect: bool) -> bytes:
    """The whole body sent, then the response read, on a connection to close: as Vite's
    development proxy does, which passes on a client's `Expect: 100-continue` and sends
    the body all the same."""
    expecting = "Expect: 100-continue\r\n" if expect else ""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"PUT {path} HTTP/1.1\r\nHost: floormesh\r\nConnection: close\r\n{expecting}"
        f"Content-Type: application/octet-stream\r\nContent-Length: {BODY}\r\n\r\n".encode()
    )
    piece = bytes(256 * 1024)
    for _ in range(BODY // len(piece)):
        writer.write(piece)
        await writer.drain()
    response = await reader.read()
    writer.close()
    return response


@pytest.mark.parametrize("expect", [False, True])
@pytest.mark.parametrize("http", ["httptools", "h11"])
async def test_a_response_before_the_body_reaches_a_client_that_asked_to_close(
    tmp_path: Path, http: str, expect: bool
) -> None:
    # Without the body read first, the connection was reset: a proxy answered 502.
    app = create_app(Settings(assets_path=tmp_path))
    async with serving(app, http) as port:
        response = await put_as_a_proxy(
            port, "/api/widgets/pallet/draft/files/model.glb", expect=expect
        )
    statuses = [line for line in response.split(b"\r\n") if line.startswith(b"HTTP/1.1 ")]
    assert statuses[-1] == b"HTTP/1.1 403 Forbidden"


def answering_first(events: list[str]) -> object:
    """An app that answers 413 after one piece of the body, as `read_body` does."""

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await receive()
        await send({"type": "http.response.start", "status": 413, "headers": []})
        events.append("answered")
        await send({"type": "http.response.body", "body": b""})

    return app


def body_of(
    pieces: int, events: list[str], *, ends: bool = True, then: Message | None = None
) -> Receive:
    """A body in pieces of 10 bytes; when it does not end, `then` comes after them, or
    nothing more."""
    messages = [
        {"type": "http.request", "body": b"x" * 10, "more_body": not ends or i < pieces - 1}
        for i in range(pieces)
    ]

    async def receive() -> Message:
        if messages:
            events.append("read")
            return messages.pop(0)
        if then is None:
            await asyncio.Event().wait()
        return then  # type: ignore[return-value]

    return receive


def request(**headers: str) -> Scope:
    return {
        "type": "http",
        "method": "PUT",
        "headers": [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()],
    }


async def sent(message: Message) -> None:
    pass


async def test_the_rest_of_the_body_is_read_before_the_response_starts() -> None:
    events: list[str] = []
    app = UnreadBodies(answering_first(events), limit=1000)  # type: ignore[arg-type]
    await app(request(content_length="40"), body_of(4, events), sent)
    assert events == ["read", "read", "read", "read", "answered"]

    events.clear()  # a proxy may send it before the server says to (Vite's does)
    await app(request(content_length="40", expect="100-continue"), body_of(4, events), sent)
    assert events == ["read", "read", "read", "read", "answered"]

    events.clear()  # the client gone halfway
    gone = body_of(2, events, ends=False, then={"type": "http.disconnect"})
    await app(request(transfer_encoding="chunked"), gone, sent)
    assert events == ["read", "read", "answered"]


@pytest.mark.parametrize(
    "headers",
    [
        {"content_length": "1001"},  # longer than it reads
        {},  # no body
    ],
)
async def test_bodies_it_leaves_unread(headers: dict[str, str]) -> None:
    events: list[str] = []
    app = UnreadBodies(answering_first(events), limit=1000)  # type: ignore[arg-type]
    await app(request(**headers), body_of(4, events), sent)
    assert events == ["read", "answered"]


async def test_a_body_that_stops_coming_is_waited_for_a_while_only() -> None:
    events: list[str] = []
    app = UnreadBodies(answering_first(events), limit=1000, seconds=0.05)  # type: ignore[arg-type]
    stopped = body_of(2, events, ends=False)
    await asyncio.wait_for(app(request(content_length="1000"), stopped, sent), 1)
    assert events == ["read", "read", "answered"]

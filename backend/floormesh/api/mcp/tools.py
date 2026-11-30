"""What every tool shares: its annotations, its result as compact JSON within a size, and
the services' errors as tool errors."""

import base64
import functools
import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any, Final

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel

from floormesh.views.errors import DomainError

READ_ONLY: Final = ToolAnnotations(read_only_hint=True, open_world_hint=False)

MAX_TEXT: Final = 50_000
"""Bytes of text a result may take (ADR-0060): what a model reads, all of it, in its context."""

TOO_LARGE: Final = (
    "the answer would be too large: ask for less (a floor, a layer, a box, fewer items)"
)


def tool[**P, R](
    server: MCPServer, *, annotations: ToolAnnotations, structured_output: bool | None = None
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """`server.tool()`, for a function returning a model:
    - the result's text is its compact JSON (the SDK's is indented), at most `MAX_TEXT`;
    - what the services refuse (not found, forbidden, invalid, a stale revision) is a tool
      error with their message, for the model to act on. Any other failure the SDK masks,
      its traceback in the server's log."""

    def register(function: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(function)
        async def call(*args: P.args, **kwargs: P.kwargs) -> Any:
            try:
                result = await function(*args, **kwargs)
            except DomainError as error:
                raise ToolError(str(error)) from error
            if isinstance(result, CallToolResult) or not isinstance(result, BaseModel):
                return result  # made by the tool itself
            text = result.model_dump_json()
            if len(text.encode()) > MAX_TEXT:
                raise ToolError(TOO_LARGE)
            return CallToolResult(
                content=[TextContent(type="text", text=text)],
                structured_content=result.model_dump(mode="json"),
            )

        server.tool(annotations=annotations, structured_output=structured_output)(call)
        return function

    return register


def resource[**P, R](
    server: MCPServer,
    uri: str,
    *,
    mime_type: str,
    description: str | None = None,
    name: str | None = None,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """`server.resource()`, with what the services refuse as a resource error with their
    message (the SDK would mask it as a crash)."""

    def register(function: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(function)
        async def read(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return await function(*args, **kwargs)
            except (DomainError, ToolError) as error:
                raise ResourceError(str(error)) from error

        server.resource(uri, name=name, mime_type=mime_type, description=description)(read)
        return function

    return register


# --- pages -----------------------------------------------------------------------------------


def question_of(*parts: object) -> str:
    """What a list was asked, in short: a cursor answers its own question only."""
    text = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def cursor_at(offset: int, question: str) -> str:
    return base64.urlsafe_b64encode(f"{offset}:{question}".encode()).decode().rstrip("=")


def page_start(cursor: str | None, question: str) -> int:
    if cursor is None:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        offset, _, of = base64.urlsafe_b64decode(padded).decode().partition(":")
        start = int(offset)
    except ValueError:
        raise ToolError("the cursor cannot be read: start again without one") from None
    if of != question:
        raise ToolError(
            "the cursor is of another question, or what it lists changed since: start "
            "again without one"
        )
    return start

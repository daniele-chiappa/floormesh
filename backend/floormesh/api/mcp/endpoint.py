"""`/mcp`: the SDK's Streamable HTTP transport, without sessions, behind FloorMesh's checks.

Only a bearer counts: an API token (ADR-0031) or an external issuer's JWT (ADR-0034).
The session cookie does not, since a page elsewhere could make the browser send it. A
request with an `Origin` that is not a trusted one is refused, against DNS rebinding, as
the specification asks; programs send none. There is no CORS on `/mcp` either: its
clients are programs, not pages.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp_types import INVALID_REQUEST
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from floormesh.agent.tokens import is_agent_token
from floormesh.api.deps import MUST_CHOOSE, bearer_token, session_cookie
from floormesh.auth.access import Principal
from floormesh.runtime import Runtime

PATH: Final = "/mcp"

_CALLER: Final[ContextVar[Principal | None]] = ContextVar("mcp_caller", default=None)
"""Who the request is from. The SDK runs a request's tools in its context."""


@contextmanager
def calling(principal: Principal) -> Iterator[None]:
    """What is served inside answers `principal`."""
    reset = _CALLER.set(principal)
    try:
        yield
    finally:
        _CALLER.reset(reset)


def current() -> Principal | None:
    """The principal of the request being served, if any."""
    return _CALLER.get()


def caller() -> Principal:
    """The principal of the request a tool answers."""
    principal = _CALLER.get()
    if principal is None:  # a tool called other than through /mcp
        raise ToolError("not signed in")
    return principal


class McpEndpoint:
    """The ASGI endpoint at `/mcp`: the caller is checked, then the SDK answers."""

    def __init__(
        self, runtime: Runtime, manager: StreamableHTTPSessionManager, origins: Iterable[str]
    ) -> None:
        self.runtime = runtime
        self.manager = manager
        self.origins = frozenset(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        checked = await self._check(HTTPConnection(scope))
        if isinstance(checked, JSONResponse):
            await checked(scope, receive, send)
            return
        with calling(checked):
            await self.manager.handle_request(scope, receive, send)

    async def _check(self, connection: HTTPConnection) -> Principal | JSONResponse:
        """The caller, or the answer that refuses the request."""
        origin = connection.headers.get("origin")
        if origin is not None and origin not in self.origins:
            return _refusal(403, f"requests from {origin} are not accepted")
        auth = self.runtime.auth
        if auth is None:
            return _refusal(503, "sign-in needs a database")
        token = bearer_token(connection.headers)
        if token is None:
            if session_cookie(connection.cookies) is not None:
                return _refusal(401, f"the session cookie does not count here: {_SEND}", _NONE)
            return _refusal(401, _SEND, _NONE)
        if is_agent_token(token):  # FloorMesh's agent's (ADR-0071, ADR-0072)
            agent = await auth.agent_principal(token)
            if agent is not None:
                return agent
            return _refusal(
                401,
                "the agent's token is not valid: its conversation ended, or the person may no "
                "longer edit its map or read its view, or the view turned the agent off",
                _INVALID,
            )
        principal = await auth.principal(token)
        if principal is not None:
            return principal
        if await auth.principal(token, pending=True) is not None:
            return _refusal(403, MUST_CHOOSE)
        return _refusal(401, "the token is not valid: unknown, revoked or expired", _INVALID)


_SEND: Final = "send an API token as `Authorization: Bearer <token>`"
_NONE: Final = {"WWW-Authenticate": 'Bearer realm="FloorMesh"'}
_INVALID: Final = {"WWW-Authenticate": 'Bearer realm="FloorMesh", error="invalid_token"'}
"""RFC 6750's challenges: without a credential, and with one that is not valid."""


def _refusal(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    """A JSON-RPC error with no id, as the SDK answers what it refuses before a request."""
    body = {"jsonrpc": "2.0", "id": None, "error": {"code": INVALID_REQUEST, "message": message}}
    return JSONResponse(body, status_code=status, headers=headers)

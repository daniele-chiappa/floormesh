"""The agent service as the backend reaches it (ADR-0071): one WebSocket a conversation,
signed with the shared secret (contracts/agent-protocol.md)."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Final, Protocol
from urllib.parse import urlsplit, urlunsplit

import structlog
from pydantic import ValidationError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from floormesh.agent.protocol import (
    AgentError,
    AgentFromService,
    AgentServiceEvent,
    ServiceEnd,
    ServiceReady,
    ServiceSay,
    ServiceStart,
    ServiceStop,
)

log = structlog.get_logger(__name__)

PATH: Final = "/conversations"
START_TIMEOUT: Final = 120.0
"""How long the service may take to open a session: Claude Code starts, and connects to
FloorMesh's MCP server."""

MAX_MESSAGE: Final = 1 << 20


class AgentUnavailableError(Exception):
    """The service cannot be reached, or would not open the session."""


type ToService = ServiceSay | ServiceStop | ServiceEnd


class ServiceLink(Protocol):
    """A conversation's session in the service, once open."""

    async def send(self, message: ToService) -> None:
        """Pass a message on; a link that is gone drops it (its events end)."""
        ...

    def events(self) -> AsyncIterator[AgentServiceEvent]:
        """What the agent does, until the link is gone."""
        ...

    async def close(self) -> None: ...


class AgentService(Protocol):
    async def open(self, start: ServiceStart) -> tuple[ServiceReady, ServiceLink]:
        """Open (or resume) a conversation's session; `AgentUnavailableError` if it cannot."""
        ...


def conversations_url(base: str) -> str:
    """`ws://agent:8100/conversations` for `http://agent:8100`."""
    parts = urlsplit(base)
    scheme = "wss" if parts.scheme == "https" else "ws"
    return urlunsplit((scheme, parts.netloc, parts.path.rstrip("/") + PATH, "", ""))


class _Link:
    def __init__(self, socket: ClientConnection) -> None:
        self._socket = socket

    async def send(self, message: ToService) -> None:
        with contextlib.suppress(ConnectionClosed):
            await self._socket.send(message.model_dump_json())

    async def events(self) -> AsyncIterator[AgentServiceEvent]:
        try:
            async for raw in self._socket:
                try:
                    yield AgentFromService.model_validate_json(raw).root
                except ValidationError as error:
                    log.warning("the agent service said something unknown", error=str(error))
        except ConnectionClosed:
            return

    async def close(self) -> None:
        await self._socket.close()


class WebSocketAgentService:
    """The `agent` service at `url` (`FLOORMESH_AGENT_URL`)."""

    def __init__(self, url: str, secret: str) -> None:
        self._url = conversations_url(url)
        self._secret = secret

    async def open(self, start: ServiceStart) -> tuple[ServiceReady, ServiceLink]:
        try:
            socket = await connect(
                self._url,
                additional_headers={"Authorization": f"Bearer {self._secret}"},
                max_size=MAX_MESSAGE,
                open_timeout=10,
            )
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as error:
            raise AgentUnavailableError(f"the agent service cannot be reached ({error})") from error
        try:
            await socket.send(start.model_dump_json())
            async with asyncio.timeout(START_TIMEOUT):
                first = AgentFromService.model_validate_json(await socket.recv()).root
        except (ConnectionClosed, TimeoutError, ValidationError) as error:
            await socket.close()
            raise AgentUnavailableError(f"the agent service did not start ({error})") from error
        if isinstance(first, AgentError):
            await socket.close()
            raise AgentUnavailableError(first.message)
        if not isinstance(first, ServiceReady):
            await socket.close()
            raise AgentUnavailableError(f"the agent service began with {first.type!r}")
        return first, _Link(socket)

"""The agent service (ADR-0071): one WebSocket a conversation, `/conversations`, opened by
the backend with the shared secret; `/health` for the containers' checks.

A conversation starts with `start` and is answered `ready` (or an error, and closed); then
each `say` plays a turn, whose events go back as they come, and `stop` stops it; `end`, or
the connection closing, lets the session go. One turn at a time; a turn always ends with
`turn_ended`.
"""

import asyncio
import contextlib
import hmac
import json
from typing import Any, Final

import structlog
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from floormesh_agent.claude import ClaudeSession
from floormesh_agent.protocol import (
    End,
    Error,
    ErrorCode,
    Incoming,
    Outgoing,
    Say,
    Start,
    Stop,
    TurnEnded,
)
from floormesh_agent.scripted import Script, ScriptedSession
from floormesh_agent.sessions import Session, SessionFactory, UnexpectedToolsError
from floormesh_agent.settings import Settings

log = structlog.get_logger(__name__)

MAX_MESSAGE: Final = 256_000
"""Longest message the backend sends, in characters."""

_CLOSE: Final[dict[ErrorCode, int]] = {
    "bad_request": 4400,
    "unsupported_protocol": 4400,
    "too_many_conversations": 4429,
    "agent_unavailable": 4503,
}


def default_factory(settings: Settings) -> SessionFactory:
    if settings.script is not None:
        script = Script.load(settings.script)
        return lambda start: ScriptedSession(start, script)
    return lambda start: ClaudeSession(start, settings.home)


class Capacity:
    """Conversations open at once, at most `limit`."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.open = 0

    def take(self) -> bool:
        if self.open >= self.limit:
            return False
        self.open += 1
        return True

    def give_back(self) -> None:
        self.open -= 1


class Conversation:
    """One WebSocket: a session, and its turns one at a time."""

    def __init__(self, socket: WebSocket, factory: SessionFactory, capacity: Capacity) -> None:
        self._socket = socket
        self._factory = factory
        self._capacity = capacity
        self._sending = asyncio.Lock()
        self._turn: asyncio.Task[None] | None = None

    async def run(self) -> None:
        start = await self._receive()
        if start is None:
            return
        if not isinstance(start, Start):
            await self._fail("bad_request", "a conversation begins with `start`")
            return
        if not self._capacity.take():
            await self._fail("too_many_conversations", "the agent has as many as it may")
            return
        logger = log.bind(conversation=str(start.conversation))
        session: Session | None = None
        try:
            session = self._factory(start)
            await self._converse(session, start, logger)
        except Exception as error:
            logger.exception("the session did not start")
            await self._fail("agent_unavailable", f"the agent could not start: {error}")
        finally:
            if session is not None:
                if self._turn is not None and not self._turn.done():
                    await session.stop()
                    self._turn.cancel()
                await session.close()
            self._capacity.give_back()
            logger.info("conversation closed")

    async def _converse(self, session: Session, start: Start, logger: Any) -> None:
        try:
            ready = await session.open()
        except UnexpectedToolsError as error:
            logger.error("unexpected tools", error=str(error))
            await self._fail("agent_unavailable", str(error))
            return
        except Exception as error:
            logger.exception("the session did not start")
            await self._fail("agent_unavailable", f"the agent could not start: {error}")
            return
        logger.info(
            "conversation open",
            session=ready.session_id,
            resumed=start.resume is not None,
            model=ready.model,
            tools=len(ready.tools),  # FloorMesh's alone: the session checked them
        )
        await self._send(ready)
        while (message := await self._receive()) is not None:
            if isinstance(message, End):
                return
            if isinstance(message, Stop):
                if self._turn is not None and not self._turn.done():
                    await session.stop()
            elif isinstance(message, Say):
                if self._turn is not None and not self._turn.done():
                    await self._send(Error(code="busy", message="a turn is under way"))
                else:
                    self._turn = asyncio.create_task(self._play(session, message, logger))
            else:
                await self._fail("bad_request", "the conversation has started already")
                return

    async def _play(self, session: Session, say: Say, logger: Any) -> None:
        ended = False
        try:
            async for event in session.turn(say.turn, say.text):
                await self._send(event)
                if isinstance(event, TurnEnded):
                    ended = True
                    logger.info(
                        "turn ended", turn=say.turn, status=event.status, cost=event.cost_usd
                    )
        except UnexpectedToolsError as error:
            logger.error("unexpected tools", turn=say.turn, error=str(error))
            await self._send(TurnEnded(turn=say.turn, status="error", message=str(error)[:1_000]))
            await self._fail("agent_unavailable", str(error))
            return
        except Exception as error:
            logger.exception("the turn failed", turn=say.turn)
            if not ended:
                await self._send(
                    TurnEnded(turn=say.turn, status="error", message=str(error)[:1_000])
                )
                ended = True
        if not ended:
            await self._send(
                TurnEnded(turn=say.turn, status="error", message="the turn ended early")
            )

    async def _receive(self) -> Start | Say | Stop | End | None:
        try:
            raw = await self._socket.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            return None
        if len(raw) > MAX_MESSAGE:
            await self._fail("bad_request", "the message is too long")
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            await self._fail("bad_request", "not JSON")
            return None
        if isinstance(data, dict) and data.get("v") != 1:
            await self._fail("unsupported_protocol", "this service speaks version 1")
            return None
        try:
            return Incoming.model_validate(data).root
        except ValidationError as error:
            await self._fail("bad_request", str(error.errors(include_url=False)[0]["msg"]))
            return None

    async def _send(self, message: Outgoing) -> None:
        async with self._sending:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                await self._socket.send_text(message.model_dump_json())

    async def _fail(self, code: ErrorCode, message: str) -> None:
        await self._send(Error(code=code, message=message))
        with contextlib.suppress(RuntimeError):
            await self._socket.close(_CLOSE.get(code, 4400))


def _bearer(socket: WebSocket) -> str:
    scheme, _, value = socket.headers.get("authorization", "").partition(" ")
    return value if scheme.lower() == "bearer" else ""


def create_app(settings: Settings, factory: SessionFactory | None = None) -> Starlette:
    sessions = factory or default_factory(settings)
    capacity = Capacity(settings.sessions)
    secret = settings.secret.get_secret_value().encode()

    async def health(request: Request) -> JSONResponse:
        mode = "script" if settings.script is not None else "claude"
        return JSONResponse(
            {"ok": True, "mode": mode, "open": capacity.open, "max": capacity.limit}
        )

    async def conversation(socket: WebSocket) -> None:
        if not hmac.compare_digest(_bearer(socket).encode(), secret):
            await socket.close(4401)
            return
        await socket.accept()
        await Conversation(socket, sessions, capacity).run()

    routes: list[Route | WebSocketRoute] = [
        Route("/health", health),
        WebSocketRoute("/conversations", conversation),
    ]
    return Starlette(routes=routes)

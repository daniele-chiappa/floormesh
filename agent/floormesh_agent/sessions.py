"""A conversation's session, as the service runs it: Claude Code's, or a script's."""

from collections.abc import AsyncIterator
from typing import Protocol

from floormesh_agent.protocol import Event, Ready, Start


class UnexpectedToolsError(Exception):
    """The agent has tools other than FloorMesh's MCP server's: the session is not run."""


class Session(Protocol):
    """One conversation: opened once, then a turn for each message, one at a time."""

    async def open(self) -> Ready:
        """Start the session (or resume it), with the tools the agent has."""
        ...

    def turn(self, turn: int, text: str) -> AsyncIterator[Event]:
        """What the agent does with `text`, ending with `TurnEnded`."""
        ...

    async def stop(self) -> None:
        """Stop the turn under way: it ends `stopped`."""
        ...

    async def close(self) -> None:
        """Let the session go; its transcript stays, to be resumed."""
        ...


class SessionFactory(Protocol):
    def __call__(self, start: Start) -> Session: ...

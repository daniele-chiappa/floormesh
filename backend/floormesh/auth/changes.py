"""Changes to who may see what, told to whoever holds access open (DS3).

Signing out, a password changed or reset, a user deactivated or promoted, a team's
members, access or resources changed, a token revoked: the live hub checks the
subscriptions concerned again at once instead of at its next periodic check. Changes
made by another process (the command line) are still seen at that periodic check.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class AccessChange:
    """Whose access to check again: `credential` ended (a session or a token), or the
    access of `users` changed; neither: anyone's may have."""

    users: frozenset[uuid.UUID] | None = None
    credential: str | None = None

    @classmethod
    def of(cls, users: Iterable[uuid.UUID]) -> "AccessChange":
        return cls(users=frozenset(users))

    def concerns(self, user_id: uuid.UUID | None) -> bool:
        if self.credential is not None:
            return False
        return self.users is None or user_id in self.users


type AccessListener = Callable[[AccessChange], Awaitable[None]]


class AccessChanges:
    def __init__(self) -> None:
        self._listeners: list[AccessListener] = []

    def subscribe(self, listener: AccessListener) -> None:
        self._listeners.append(listener)

    async def publish(self, change: AccessChange) -> None:
        """After the change is committed. A listener that fails does not undo it."""
        for listener in list(self._listeners):
            try:
                await listener(change)
            except Exception:
                log.exception("an access change listener failed")


async def publish(changes: AccessChanges | None, change: AccessChange) -> None:
    if changes is not None:
        await changes.publish(change)

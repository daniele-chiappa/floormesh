"""In-process event bus.

Publishing never blocks and never waits for subscribers: each subscription has
its own bounded queue, so a slow consumer (an outbound connector, a WebSocket
client) cannot stall ingestion. When a queue is full the **oldest** event is
dropped, because consumers care most about the latest state, and the drop is
counted. Events are delivered to each subscriber in publication order.

The bus lives in one event loop: call `publish` from that loop's thread.
"""

import asyncio
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Final, Self

import structlog

from floormesh.core.events import BaseEvent

log = structlog.get_logger(__name__)

DEFAULT_QUEUE_SIZE: Final = 1024

_CLOSED: Final = object()


class Subscription:
    """A subscriber's view of the bus: iterate it, drain it, close it."""

    def __init__(
        self, bus: "EventBus", types: tuple[type[BaseEvent], ...], maxsize: int, name: str
    ) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be at least 1")
        self._bus = bus
        self._types = types
        self._queue: asyncio.Queue[object] = asyncio.Queue(maxsize)
        self.name = name
        self.dropped = 0
        """Events discarded because the queue was full."""

        self.closed = False

    @property
    def depth(self) -> int:
        """Events waiting for the subscriber."""
        return self._queue.qsize()

    def accepts(self, event: BaseEvent) -> bool:
        return not self._types or isinstance(event, self._types)

    def _offer(self, item: object) -> None:
        if self._queue.full():
            self._queue.get_nowait()
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 1000 == 0:
                log.warning("bus subscriber is lagging", subscriber=self.name, dropped=self.dropped)
        self._queue.put_nowait(item)

    def drain(self) -> list[BaseEvent]:
        """Return every queued event without waiting."""
        events: list[BaseEvent] = []
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if isinstance(item, BaseEvent):
                events.append(item)
        return events

    def close(self) -> None:
        """Stop receiving events; a pending iteration ends once the queue is empty."""
        if not self.closed:
            self.closed = True
            self._bus._unsubscribe(self)
            self._offer(_CLOSED)

    def __aiter__(self) -> AsyncIterator[BaseEvent]:
        return self

    async def __anext__(self) -> BaseEvent:
        if self.closed and self._queue.empty():
            raise StopAsyncIteration
        item = await self._queue.get()
        if isinstance(item, BaseEvent):
            return item
        raise StopAsyncIteration

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


class EventBus:
    def __init__(self) -> None:
        self._subscriptions: list[Subscription] = []

    def subscribe(
        self, *types: type[BaseEvent], maxsize: int = DEFAULT_QUEUE_SIZE, name: str = "anonymous"
    ) -> Subscription:
        """Receive events of the given types (all events when none is given)."""
        subscription = Subscription(self, types, maxsize, name)
        self._subscriptions.append(subscription)
        return subscription

    def publish(self, event: BaseEvent) -> None:
        for subscription in self._subscriptions:
            if subscription.accepts(event):
                subscription._offer(event)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriptions)

    @property
    def subscriptions(self) -> tuple[Subscription, ...]:
        return tuple(self._subscriptions)

    def _unsubscribe(self, subscription: Subscription) -> None:
        self._subscriptions.remove(subscription)

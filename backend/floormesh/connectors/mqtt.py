"""MQTT plumbing shared by the MQTT connectors: broker settings, topic patterns, clients."""

import asyncio
import functools
import logging
import re
import ssl
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Self

import aiomqtt
from pydantic import AfterValidator, Field, SecretStr, model_validator

from floormesh.connectors.base import ConnectorConfig

MAX_QUEUED_MESSAGES: Final = 10_000
"""Incoming messages the client keeps waiting; it discards those that come after."""

DISCARDING: Final = "Message queue is full. Discarding message."
"""What aiomqtt writes for each message it discards."""

COALESCE_ABOVE: Final = 1_000
"""Messages waiting past which a new one replaces the one waiting on its topic."""


class CoalescingQueue(asyncio.Queue[aiomqtt.Message]):
    """Incoming messages in order; once `COALESCE_ABOVE` wait, a message on a topic already
    waiting replaces the waiting one, where it stands (ADR-0033). A backend that
    falls behind then handles the latest of each topic (for a position, only the latest
    counts) instead of messages ever older."""

    def __init__(
        self,
        maxsize: int = 0,
        *,
        coalesced: Callable[[], None] | None = None,
        above: int = COALESCE_ABOVE,
    ) -> None:
        self._coalesced = coalesced
        self._above = above
        super().__init__(maxsize)

    def _init(self, maxsize: int) -> None:
        # Named as asyncio.Queue names its own, whose methods (empty, qsize) read it.
        self._queue: deque[list[Any]] = deque()
        """`[topic, message]` entries, oldest first."""

        self._latest: dict[str, list[Any]] = {}
        """The entry of each topic's latest message waiting."""

    def put_nowait(self, item: aiomqtt.Message) -> None:
        if self.qsize() >= self._above:
            entry = self._latest.get(item.topic.value)
            if entry is not None:
                entry[1] = item
                if self._coalesced is not None:
                    self._coalesced()
                return
        super().put_nowait(item)

    def _put(self, item: aiomqtt.Message) -> None:
        topic = item.topic.value
        entry: list[Any] = [topic, item]
        self._queue.append(entry)
        self._latest[topic] = entry

    def _get(self) -> aiomqtt.Message:
        entry = self._queue.popleft()
        if self._latest.get(entry[0]) is entry:
            del self._latest[entry[0]]
        return entry[1]  # type: ignore[no-any-return]


_NAME = re.compile(r"^\{([A-Za-z_][A-Za-z0-9_]*)\}$")


class BrokerConfig(ConnectorConfig):
    """Where the broker is and how to sign in."""

    host: str = "localhost"
    port: int = Field(default=1883, ge=1, le=65535)
    username: str | None = None
    password: SecretStr | None = None
    client_id: str | None = None
    """Defaults to `floormesh-<connector id>`. Two clients with the same id
    disconnect each other."""

    keepalive: int = Field(default=30, ge=5)
    tls: bool = False
    ca_file: Path | None = None
    """CA bundle for TLS; the system's by default."""

    cert_file: Path | None = None
    key_file: Path | None = None

    @model_validator(mode="after")
    def _tls_files(self) -> Self:
        if not self.tls and (self.ca_file or self.cert_file or self.key_file):
            raise ValueError("ca_file, cert_file and key_file need tls: true")
        if (self.cert_file is None) != (self.key_file is None):
            raise ValueError("cert_file and key_file go together")
        return self


class _Discards(logging.Filter):
    """aiomqtt's line for each message it discards: counted instead of written."""

    def __init__(self, discarded: Callable[[], None]) -> None:
        super().__init__()
        self._discarded = discarded

    def filter(self, record: logging.LogRecord) -> bool:
        if record.msg == DISCARDING:
            self._discarded()
            return False
        return True


def _logger(connector_id: str, discarded: Callable[[], None] | None) -> logging.Logger:
    """The client's own logger (aiomqtt's and paho's lines go on to `mqtt`'s handlers)."""
    logger = logging.Logger(f"mqtt.{connector_id}")  # not registered: one per client
    logger.parent = logging.getLogger("mqtt")
    if discarded is not None:
        logger.addFilter(_Discards(discarded))
    return logger


def client(
    config: BrokerConfig,
    connector_id: str,
    *,
    discarded: Callable[[], None] | None = None,
    coalesced: Callable[[], None] | None = None,
    will: aiomqtt.Will | None = None,
    coalesce: bool = True,
) -> aiomqtt.Client:
    """An MQTT client for the broker; use it as `async with client(...) as c:`.

    `discarded` is called for each incoming message the client discards because
    `MAX_QUEUED_MESSAGES` are waiting already; `coalesced` for each one that replaces a
    message waiting on its topic (`CoalescingQueue`, unless `coalesce` is false: every
    message counts, as orders do). `will` is what the broker publishes if the client is
    gone without saying goodbye."""
    tls_context = None
    if config.tls:
        tls_context = ssl.create_default_context(
            cafile=str(config.ca_file) if config.ca_file else None
        )
        if config.cert_file and config.key_file:
            tls_context.load_cert_chain(str(config.cert_file), str(config.key_file))
    return aiomqtt.Client(
        config.host,
        config.port,
        username=config.username,
        password=config.password.get_secret_value() if config.password else None,
        identifier=config.client_id or f"floormesh-{connector_id}",
        keepalive=config.keepalive,
        timeout=10,
        tls_context=tls_context,
        max_queued_incoming_messages=MAX_QUEUED_MESSAGES,
        queue_type=functools.partial(CoalescingQueue, coalesced=coalesced) if coalesce else None,  # type: ignore[arg-type]
        logger=_logger(connector_id, discarded),
        will=will,
    )


def payload_bytes(payload: Any) -> bytes:
    """aiomqtt payloads as bytes, whatever type the library chose."""
    if isinstance(payload, bytes | bytearray):
        return bytes(payload)
    if payload is None:
        return b""
    return str(payload).encode()


@dataclass(frozen=True, slots=True)
class TopicPattern:
    """An MQTT topic filter whose levels can be named: `site/{site}/badges/{badge}`.

    `{name}` matches one level, like `+`, and captures it. `+` and a final `#`
    work as usual, without capturing.
    """

    pattern: str
    filter: str
    names: tuple[str | None, ...]
    """Capture name of each level (`None` for literal levels, `+` and `#`)."""

    @classmethod
    def parse(cls, pattern: str) -> "TopicPattern":
        if not pattern or len(pattern) > 1024:
            raise ValueError("a topic pattern needs 1 to 1024 characters")
        levels = pattern.split("/")
        filters: list[str] = []
        names: list[str | None] = []
        for position, level in enumerate(levels):
            if match := _NAME.match(level):
                if match[1] in names:
                    raise ValueError(f"capture {match[1]!r} appears twice in {pattern!r}")
                filters.append("+")
                names.append(match[1])
                continue
            if level == "#" and position != len(levels) - 1:
                raise ValueError(f"'#' must be the last level of {pattern!r}")
            if level not in ("+", "#") and any(c in level for c in "+#{}"):
                raise ValueError(
                    f"level {level!r} of {pattern!r}: use {{name}}, + or # as a whole level"
                )
            filters.append(level)
            names.append(None)
        return cls(pattern=pattern, filter="/".join(filters), names=tuple(names))

    @property
    def captures(self) -> tuple[str, ...]:
        return tuple(name for name in self.names if name is not None)

    def match(self, topic: str) -> dict[str, str] | None:
        """The captures when `topic` matches, else `None`."""
        levels = topic.split("/")
        wanted = self.filter.split("/")
        multi = wanted[-1] == "#"
        if multi:
            wanted = wanted[:-1]
            if len(levels) < len(wanted):
                return None
        elif len(levels) != len(wanted):
            return None
        captures: dict[str, str] = {}
        for level, filter_level, name in zip(levels, wanted, self.names, strict=False):
            if filter_level == "+":
                if name is not None:
                    captures[name] = level
            elif level != filter_level:
                return None
        return captures


@functools.lru_cache(maxsize=256)
def topic_pattern(pattern: str) -> TopicPattern:
    return TopicPattern.parse(pattern)


def _check_pattern(value: str) -> str:
    topic_pattern(value)
    return value


TopicPatternStr = Annotated[str, AfterValidator(_check_pattern)]
"""A topic pattern in configuration; `topic_pattern()` gives its parsed form."""

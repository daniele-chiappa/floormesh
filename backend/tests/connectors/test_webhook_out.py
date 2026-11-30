"""`webhook-out` (ADR-0042): events as signed HTTP requests, delivered at most once as
they come, or at least once through the outbox."""

import asyncio
import json
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from floormesh.connectors import webhook_out
from floormesh.connectors.base import Outgoing
from floormesh.connectors.definitions import check_definition
from floormesh.connectors.outbox import retry_after
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.connectors.webhook_out import (
    WebhookOutConfig,
    WebhookOutConnector,
    signature,
)
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ZoneEntered, ZoneRef
from tests.connectors.support import make_context
from tests.support import FakeClock, pos

REQUEST = {
    "url": "https://mes.example.com/zones/{event.zone.id}/arrivals?name={event.zone.name}",
    "body": {
        "who": "{event.entity_id}",
        "zone": "{event.zone.id}",
        "battery": "{entity.attributes.battery}",
    },
}


class Receiver:
    """The other system: what it was sent, answering `statuses` in turn (then 200)."""

    def __init__(self, *statuses: int) -> None:
        self.requests: list[httpx.Request] = []
        self.statuses = list(statuses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.statuses.pop(0) if self.statuses else 200)


class MemoryOutbox:
    """The outbox, in memory: the database's, as far as a connector can tell."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.rows: list[dict[str, Any]] = []

    async def put(self, connector: str, messages: Sequence[tuple[str, dict[str, Any]]]) -> None:
        for event_type, message in messages:
            row = {"id": uuid.uuid4(), "event": event_type, "message": message}
            self.rows.append(row | {"attempts": 0, "due": self.clock.now, "state": "pending"})

    async def claim(self, connector: str, *, limit: int = 20) -> list[Outgoing]:
        taken = [r for r in self.rows if r["state"] == "pending" and r["due"] <= self.clock.now]
        for row in taken:
            row["attempts"] += 1
            row["due"] = datetime.max.replace(tzinfo=self.clock.now.tzinfo)  # leased
        return [Outgoing(r["id"], r["event"], r["message"], r["attempts"]) for r in taken]

    async def delivered(self, outgoing: Outgoing) -> None:
        self._row(outgoing)["state"] = "delivered"

    async def failed(self, outgoing: Outgoing, error: str) -> datetime | None:
        row = self._row(outgoing)
        row["error"] = error
        due: datetime = self.clock.now + retry_after(outgoing.attempts)
        row["due"] = due
        return due

    async def next_due(self, connector: str) -> datetime | None:
        return min((r["due"] for r in self.rows if r["state"] == "pending"), default=None)

    def _row(self, outgoing: Outgoing) -> dict[str, Any]:
        return next(r for r in self.rows if r["id"] == outgoing.id)


def connector(
    receiver: Receiver,
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
    outbox: MemoryOutbox | None = None,
    **config: Any,
) -> WebhookOutConnector:
    monkeypatch.setattr(
        webhook_out,
        "http_client",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(receiver)),
    )
    settings = WebhookOutConfig.model_validate(
        {"events": ["zone.entered"], "requests": [REQUEST], "secret": "s3cret"} | config
    )
    context = replace(make_context(clock), outbox=outbox)
    context.ingestor.ingest(
        EntityPatch(id="agv-1", source="fleet", kind="agv", position=pos(1, 1),
                    attributes={"battery": 81})
    )  # fmt: skip
    return WebhookOutConnector("mes-out", settings, context, type_name="webhook-out")


def entered(clock: FakeClock) -> ZoneEntered:
    zone = ZoneRef(id="press", type="danger", name="Press area")
    return ZoneEntered(ts=clock.now, entity_id="agv-1", zone=zone)


async def test_an_event_is_a_signed_request(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    receiver = Receiver()
    hook = connector(receiver, monkeypatch, clock, delivery="at-most-once")
    await hook.start()
    await hook.handle(entered(clock))
    await hook.stop()

    [request] = receiver.requests
    assert str(request.url) == "https://mes.example.com/zones/press/arrivals?name=Press%20area"
    assert json.loads(request.content) == {"who": "agv-1", "zone": "press", "battery": 81}
    assert request.headers["content-type"] == "application/json"
    assert request.headers["x-floormesh-event"] == "zone.entered"
    uuid.UUID(request.headers["x-floormesh-delivery"])
    timestamp = request.headers["x-floormesh-timestamp"]
    assert timestamp == str(int(clock.now.timestamp()))
    # What the receiver checks: the same HMAC of the timestamp and the body.
    assert request.headers["x-floormesh-signature"] == signature(
        "s3cret", timestamp, request.content
    )
    assert hook.health.snapshot().state == "stopped"


async def test_a_refusal_counts_as_not_delivered(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    hook = connector(Receiver(503), monkeypatch, clock, delivery="at-most-once")
    await hook.start()
    with pytest.raises(ConnectionError, match=r"mes\.example\.com answered 503"):
        await hook.handle(entered(clock))
    assert hook.health.snapshot().state == "error"
    await hook.handle(entered(clock))  # the next one goes through
    assert hook.health.snapshot().state == "connected"
    await hook.stop()


async def test_at_least_once_the_outbox_keeps_a_message_until_it_is_delivered(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    receiver = Receiver(503, 502)
    outbox = MemoryOutbox(clock)
    hook = connector(receiver, monkeypatch, clock, outbox=outbox)
    assert hook.config.delivery == "at-least-once"  # webhook-out's own default
    await hook.start()
    hook.context.bus.publish(entered(clock))
    for _ in range(50):
        await asyncio.sleep(0)
        if receiver.requests:
            break
    [row] = outbox.rows
    assert (row["state"], row["attempts"], row["error"]) == (
        "pending", 1, "ConnectionError: mes.example.com answered 503"
    )  # fmt: skip

    for _ in range(2):  # the retries, when due
        clock.now = row["due"]
        hook._wake.set()
        for _ in range(50):
            await asyncio.sleep(0)
    await hook.stop()
    assert (row["state"], row["attempts"]) == ("delivered", 3)
    ids = {r.headers["x-floormesh-delivery"] for r in receiver.requests}
    assert ids == {str(row["id"])}  # the same delivery, three times


def test_a_url_s_host_is_written_in_full() -> None:
    for url in ("https://{event.host}/x", "mes.example.com/x", "ftp://mes.example.com/x"):
        with pytest.raises(ValidationError, match="scheme and host in full"):
            WebhookOutConfig.model_validate(
                {"events": ["zone.entered"], "requests": [{"url": url}]}
            )
    request = {"url": "https://a.b/c", "on": ["alarm.raised"]}
    with pytest.raises(ValidationError, match=r"request for alarm\.raised"):
        WebhookOutConfig.model_validate({"events": ["zone.entered"], "requests": [request]})


def test_its_secret_is_a_reference() -> None:
    registry = ConnectorRegistry.discover()
    config = {"events": ["zone.entered"], "requests": [{"url": "https://a.b/c"}]}
    assert check_definition("webhook-out", config | {"secret": "env:MES_SECRET"}, registry,
                            {"MES_SECRET": "x"}) == []  # fmt: skip
    [problem] = check_definition("webhook-out", config | {"secret": "s3cret"}, registry, {})
    assert problem.startswith("secret is a secret: write where to read it")
    assert "s3cret" not in problem

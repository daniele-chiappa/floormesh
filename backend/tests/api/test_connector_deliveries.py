"""Deliveries of outbound connectors (ADR-0042): kept in the outbox until the other
system takes them, across a restart of the backend, and listed for the Connectors page."""

import asyncio
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors import webhook_out
from floormesh.core.events import ZoneEntered, ZoneRef
from floormesh.core.types import utc_now
from floormesh.storage.tables import ConnectorOutboxRow
from tests.api.conftest import Api, AppFactory
from tests.api.test_ws_api import runtime_of

REQUEST = {"url": "https://mes.example.com/arrivals", "body": {"who": "{event.entity_id}"}}
HOOK = {
    "id": "mes-out",
    "type": "webhook-out",
    "config": {
        "events": ["zone.entered"],
        "requests": [REQUEST],
        "secret": "env:FLOORMESH_TEST_MES_SECRET",
    },
}


class Receiver:
    def __init__(self, status: int) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)

    def client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


async def deliveries(api: Api) -> dict[str, Any]:
    found: dict[str, Any] = (await api.get("/api/connectors/instances/mes-out/deliveries")).json()
    return found


async def until(check: Any, seconds: float = 5.0) -> None:
    for _ in range(int(seconds * 20)):
        if await check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not in time")


async def test_a_delivery_waits_in_the_outbox_across_a_restart(
    running_app: AppFactory,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLOORMESH_TEST_MES_SECRET", "s3cret")
    away = Receiver(503)
    monkeypatch.setattr(webhook_out, "http_client", away.client)
    async with running_app() as api:
        await api.as_user("admin")
        made = await api.post("/api/connectors/instances", HOOK)
        assert made.status_code == 201, made.text
        zone = ZoneRef(id="press", type="danger")
        runtime_of(api).bus.publish(ZoneEntered(ts=utc_now(), entity_id="agv-1", zone=zone))

        async def tried() -> bool:
            log = await deliveries(api)
            return bool(away.requests) and log["deliveries"][0]["attempts"] >= 1

        await until(tried)
        log = await deliveries(api)
        [pending] = log["deliveries"]
        assert (log["pending"], pending["state"], pending["event"]) == (
            1,
            "pending",
            "zone.entered",
        )
        assert pending["summary"] == "POST https://mes.example.com/arrivals"
        assert pending["last_error"] == "ConnectionError: mes.example.com answered 503"

    # The backend stopped with it pending; it is due now, and the system is back.
    async with sessions.begin() as session:
        await session.execute(update(ConnectorOutboxRow).values(next_attempt_at=utc_now()))
    back = Receiver(200)
    monkeypatch.setattr(webhook_out, "http_client", back.client)
    async with running_app() as api:
        await api.as_user("admin")
        await until(lambda: _delivered(api))
        [request] = back.requests
        assert request.headers["x-floormesh-delivery"] == pending["id"]  # the same delivery
        log = await deliveries(api)
        assert (log["pending"], log["deliveries"][0]["attempts"]) == (0, 2)


async def _delivered(api: Api) -> bool:
    log = await deliveries(api)
    return bool(log["deliveries"]) and log["deliveries"][0]["state"] == "delivered"

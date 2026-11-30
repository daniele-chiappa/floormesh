"""`/mcp` (ADR-0060): who may call it, both revisions of the protocol, what is around every
call (errors, rate, audit, log), and `list_maps`."""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp_types import TextContent
from structlog.testing import capture_logs

from floormesh.api.mcp.endpoint import calling
from floormesh.api.mcp.server import Calls, create_server
from floormesh.api.mcp.tools import READ_ONLY, tool
from floormesh.auth.access import Principal
from floormesh.live.moves import RateLimit
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage import audit
from floormesh.views.errors import NotFoundError
from tests.api.conftest import Api, AppFactory
from tests.api.test_tokens import bearer, new_token

HELLO: Any = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
"""Any request: what is checked here is refused before it is read."""


@asynccontextmanager
async def agent(
    api: Api, secret: str, *, mode: Any = "auto", **headers: str
) -> AsyncIterator[Client]:
    """An MCP client on the app, as Claude Code is with `--header "Authorization: Bearer …"`."""
    app = api.client._transport.app  # type: ignore[attr-defined]
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://test",
            headers=bearer(secret) | headers,
        ) as http,
        Client(streamable_http_client("http://test/mcp", http_client=http), mode=mode) as client,
    ):
        yield client


async def hall_and_office(api: Api) -> str:
    """Two maps, as the administrator; the hall's id."""
    await api.as_user("admin")
    hall = await api.post("/api/maps", {"slug": "hall", "title": "Hall"})
    assert hall.status_code == 201, hall.text
    assert (await api.post("/api/maps", {"slug": "office", "title": "Office"})).status_code == 201
    await api.logout()
    return str(hall.json()["id"])


@pytest.mark.parametrize(("mode", "revision"), [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
async def test_an_agent_lists_the_maps_its_token_may_read(
    running_app: AppFactory, mode: str, revision: str
) -> None:
    async with running_app() as api:
        hall = await hall_and_office(api)
        secret = (await new_token(api, resources=[{"type": "map", "id": hall}]))["secret"]
        async with agent(api, secret, mode=mode) as client:
            assert client.protocol_version == revision
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert {"list_maps", "describe_map", "find_elements"} <= set(tools)
            annotations = tools["list_maps"].annotations
            assert annotations is not None
            assert annotations.read_only_hint
            result = await client.call_tool("list_maps", {})
        assert not result.is_error
        maps = cast(dict[str, Any], result.structured_content)["maps"]
        assert [(m["slug"], m["access"], m["draft"]) for m in maps] == [("hall", "read", None)]


async def test_only_a_bearer_counts(api: Api) -> None:
    # The `api` fixture: its app's lifespan begins in one task and ends in another.
    refused = await api.client.post("/mcp", json=HELLO)
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"] == 'Bearer realm="FloorMesh"'
    assert refused.json()["error"]["message"].startswith("send an API token")

    await api.as_user("admin")  # the browser's session: a page elsewhere could send it
    refused = await api.client.post("/mcp", json=HELLO)
    assert refused.status_code == 401
    assert "session cookie does not count" in refused.json()["error"]["message"]
    await api.logout()

    refused = await api.client.post("/mcp", json=HELLO, headers=bearer("fmt_" + "0" * 43))
    assert refused.status_code == 401
    assert 'error="invalid_token"' in refused.headers["www-authenticate"]

    secret = (await new_token(api, includes_all=True))["secret"]
    async with agent(api, secret, mode="legacy") as client:  # served in the transport's task
        assert (await client.call_tool("list_maps", {})).is_error is False


async def test_requests_from_other_origins_are_refused(running_app: AppFactory) -> None:
    async with running_app(public_url="https://floormesh.example.com") as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        headers = bearer(secret) | {"Origin": "http://rebound.example"}
        refused = await api.client.post("/mcp", json=HELLO, headers=headers)
        assert refused.status_code == 403
        assert "http://rebound.example" in refused.json()["error"]["message"]

        async with agent(api, secret, Origin="https://floormesh.example.com") as client:
            assert (await client.call_tool("list_maps", {})).is_error is False


def test_the_server_leaves_the_root_logger_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    create_server(cast(Runtime, SimpleNamespace(settings=Settings())))  # services when called
    assert root.handlers == []


def text(result: Any) -> str:
    return "".join(part.text for part in result.content if isinstance(part, TextContent))


async def test_what_a_service_refuses_is_told_and_a_crash_is_not() -> None:
    server = MCPServer("test")

    @tool(server, annotations=READ_ONLY)
    async def find_rack(code: str) -> str:
        """A rack by its code."""
        raise NotFoundError(f"no rack {code!r} on this floor")

    @tool(server, annotations=READ_ONLY)
    async def crash() -> str:
        """Fails."""
        raise RuntimeError("the database password is hunter2")

    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["find_rack"].input_schema["required"] == ["code"]  # the signature kept
        refused = await client.call_tool("find_rack", {"code": "A-01"})
        assert refused.is_error
        assert "no rack 'A-01' on this floor" in text(refused)
        crashed = await client.call_tool("crash", {})
        assert crashed.is_error
        assert "hunter2" not in text(crashed)


async def test_past_its_rate_an_agent_is_told_to_wait(running_app: AppFactory) -> None:
    async with running_app(mcp_calls_a_minute=2) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            for _ in range(2):
                assert not (await client.call_tool("list_maps", {})).is_error
            with capture_logs() as logs:
                limited = await client.call_tool("list_maps", {})
        assert limited.is_error
        assert text(limited) == "more than 2 calls in a minute: wait a moment"
        calls = [line for line in logs if line["event"] == "mcp call"]
        assert [(c["tool"], c["outcome"]) for c in calls] == [("list_maps", "limited")]
        assert calls[0]["user"].startswith("token-")


async def test_a_call_is_logged_and_its_changes_audited_as_an_agents() -> None:
    seen: list[Any] = []

    async def handler(ctx: Any) -> Any:
        seen.append(dict(audit._THROUGH.get() or {}))
        return {"content": [], "isError": False}

    call = Calls(RateLimit(10, 60.0))
    principal = Principal(user_id=uuid.uuid4(), username="token-wallboard", display_name="W")
    with capture_logs() as logs, calling(principal):
        ctx = cast(Any, SimpleNamespace(method="tools/call", params={"name": "edit_features"}))
        await call(ctx, handler)
        await call(cast(Any, SimpleNamespace(method="tools/list", params=None)), handler)
    assert seen == [{"via": "mcp", "tool": "edit_features"}, {}]
    assert audit._THROUGH.get() is None
    (line,) = [entry for entry in logs if entry["event"] == "mcp call"]
    assert line["tool"] == "edit_features"
    assert line["user"] == "token-wallboard"
    assert line["outcome"] == "ok"

    added: list[Any] = []
    session = cast(Any, SimpleNamespace(add=added.append))
    with audit.through(via="mcp", tool="edit_features"):
        audit.record(
            session, workspace_id="w", actor_id=None, action="map.sketch", details={"floor": "C1"}
        )
    assert added[0].details == {"floor": "C1", "via": "mcp", "tool": "edit_features"}


async def test_the_server_can_be_turned_off(running_app: AppFactory) -> None:
    async with running_app(mcp_enabled=False) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        refused = await api.client.post("/mcp", json=HELLO, headers=bearer(secret))
        assert refused.status_code == 404

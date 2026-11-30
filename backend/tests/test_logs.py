"""The server's log (DO2): JSON lines, each request's id, the last warnings kept."""

import json
from collections.abc import Iterator

import pytest
import structlog
from httpx import ASGITransport, AsyncClient
from starlette.types import Receive, Scope, Send

from floormesh import logs
from floormesh.api.requests import RequestIds


@pytest.fixture(autouse=True)
def fresh() -> Iterator[None]:
    logs.RECENT.clear()
    logs._configured = None
    yield
    logs.RECENT.clear()
    logs._configured = None
    logs.configure("console")


def test_lines_are_json_objects_with_their_level_and_time(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logs.configure("json")
    with logs.bound(request_id="r-1"):
        structlog.get_logger("floormesh.test").warning("broker gone", host="mosquitto")
    line = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert line["event"] == "broker gone"
    assert (line["level"], line["host"], line["request_id"]) == ("warning", "mosquitto", "r-1")
    assert line["timestamp"].endswith("Z")


def test_warnings_and_errors_are_kept_newest_first_the_rest_not() -> None:
    logs.configure("console", "debug")
    log = structlog.get_logger("floormesh.test")
    log.info("fine")
    log.warning("odd", sensor="t-1")
    try:
        raise ValueError("boom")
    except ValueError:
        log.exception("failed")
    kept = logs.recent()
    assert [(e.level, e.event) for e in kept] == [("error", "failed"), ("warning", "odd")]
    assert kept[1].details == "sensor=t-1"


def test_below_the_level_nothing_is_written(capsys: pytest.CaptureFixture[str]) -> None:
    logs.configure("json", "warning")
    structlog.get_logger().info("chatty")
    assert capsys.readouterr().err == ""


async def test_each_request_has_an_id_in_its_lines_and_its_answer() -> None:
    logs.configure("console")

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        structlog.get_logger("floormesh.test").warning("while serving")
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async with AsyncClient(transport=ASGITransport(app=RequestIds(app)), base_url="http://t") as c:
        made = await c.get("/x")
        given = await c.get("/x", headers={"X-Request-ID": "from-the-proxy-7"})
        refused = await c.get("/x", headers={"X-Request-ID": "no spaces, please"})
    assert len(made.headers["x-request-id"]) == 16
    assert given.headers["x-request-id"] == "from-the-proxy-7"
    assert refused.headers["x-request-id"] != "no spaces, please"
    ids = [entry.request_id for entry in reversed(logs.recent())]
    assert ids == [made.headers["x-request-id"], "from-the-proxy-7",
                   refused.headers["x-request-id"]]  # fmt: skip

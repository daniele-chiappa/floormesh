"""The System page's API (DO2)."""

import pytest
import structlog

from floormesh import __version__, logs
from floormesh import runtime as runtime_module
from tests.api.conftest import Api, AppFactory


async def test_the_system_says_what_runs_and_what_went_wrong(api: Api) -> None:
    structlog.get_logger("floormesh.test").warning("something odd", part="bus")
    await api.login("viewer")
    assert (await api.get("/api/system")).status_code == 403
    await api.as_user("admin")
    answer = await api.get("/api/system")
    assert answer.status_code == 200
    assert answer.headers["x-request-id"]
    body = answer.json()
    assert (body["version"], body["env"]) == (__version__, "development")
    assert body["uptime_seconds"] >= 0
    assert {c["name"]: c["ok"] for c in body["checks"]} == {
        "runtime": True, "database": True, "schema": True, "assets": True,
    }  # fmt: skip
    odd = next(e for e in body["recent"] if e["event"] == "something odd")
    assert (odd["level"], odd["details"]) == ("warning", "part=bus")
    assert (
        body["recent"] == [e.model_dump(mode="json") for e in logs.recent()][: len(body["recent"])]
    )


async def test_the_capacity_measured_at_start_is_told(running_app: AppFactory) -> None:
    async with running_app(capacity_check=True, metrics_public=True) as api:
        await api.login("admin")
        report = (await api.get("/api/system")).json()["capacity"]
        assert report["messages_per_second"] > 0
        assert report["session_updates_per_second"] > 0
        assert 0 < report["cpu_available"] <= 1
        scraped = (await api.get("/metrics")).text
        assert f"floormesh_capacity_messages_per_second {report['messages_per_second']}" in (
            scraped
        )


async def test_a_measure_that_fails_stops_nothing(
    running_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("no luck")

    monkeypatch.setattr(runtime_module, "calibrate", broken)
    async with running_app(capacity_check=True) as api:
        await api.login("admin")
        assert (await api.get("/api/system")).json()["capacity"] is None
    async with running_app() as api:  # off: none either
        await api.login("admin")
        assert (await api.get("/api/system")).json()["capacity"] is None

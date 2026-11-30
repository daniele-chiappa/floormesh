"""`/api/integrations` (ADR-0036): definitions with revisions, trying them, their log, and
`integrations:manage`."""

from typing import Any

import httpx
import pytest

from floormesh.api.deps import CSRF_HEADER
from tests.api.conftest import AppFactory
from tests.api.test_ws_api import runtime_of

STATUS = {
    "id": "bench-status",
    "title": "A bench's status",
    "url": "https://bench-api.example.com/benches/{bench}",
    "headers": {"Authorization": "Bearer {secrets.token}"},
    "secrets": {"token": "env:BENCH_TOKEN"},
    "params": [{"id": "bench", "example": "B07"}],
    "allowed_hosts": ["bench-api.example.com"],
    "results": {"state": "$.state"},
}


def bench_api(request: httpx.Request) -> httpx.Response:
    if request.headers.get("authorization") != "Bearer s3cr3t":
        return httpx.Response(401)
    return httpx.Response(200, json={"state": "testing", "bench": request.url.path})


@pytest.fixture(autouse=True)
def token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BENCH_TOKEN", "s3cr3t")


def reach_bench_api(api: Any) -> None:
    caller = runtime_of(api).integration_caller
    caller._client = httpx.AsyncClient(transport=httpx.MockTransport(bench_api))


async def test_integrations_need_their_permission(running_app: AppFactory) -> None:
    async with running_app() as api:
        assert (await api.get("/api/integrations")).status_code == 401
        await api.login("viewer")
        assert (await api.get("/api/integrations")).status_code == 403
        assert (await api.post("/api/integrations", STATUS)).status_code == 403
        assert (await api.get("/api/auth/me")).json()["can_manage_integrations"] is False
        await api.as_user("admin")
        assert (await api.get("/api/auth/me")).json()["can_manage_integrations"] is True


async def test_definitions_are_kept_with_their_revisions(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("admin")
        made = await api.post("/api/integrations", STATUS)
        again = await api.post("/api/integrations", STATUS)
        changed = {**STATUS, "timeout": 2}
        stale = await api.client.put(
            "/api/integrations/bench-status",
            json=changed,
            headers={CSRF_HEADER: "1", "If-Match": '"7"'},
        )
        updated = await api.client.put(
            "/api/integrations/bench-status",
            json=changed,
            headers={CSRF_HEADER: "1", "If-Match": made.headers["etag"]},
        )
        listed = (await api.get("/api/integrations")).json()
        exported = await api.get("/api/integrations/bench-status/yaml")
        gone = await api.client.delete(
            "/api/integrations/bench-status",
            headers={CSRF_HEADER: "1", "If-Match": updated.headers["etag"]},
        )
        missing = await api.get("/api/integrations/bench-status")

    assert (made.status_code, made.headers["etag"]) == (201, '"1"')
    assert made.json()["definition"]["secrets"] == {"token": "env:BENCH_TOKEN"}
    assert again.status_code == 409
    assert stale.status_code == 412
    assert (updated.status_code, updated.json()["revision"]) == (200, 2)
    assert [i["definition"]["timeout"] for i in listed] == [2]
    assert "timeout: 2" in exported.text
    assert gone.status_code == 204
    assert missing.status_code == 404


async def test_secrets_written_as_they_are_or_unreadable_are_refused(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await api.login("admin")
        literal = await api.post("/api/integrations", {**STATUS, "secrets": {"token": "hunter2"}})
        unset = await api.post(
            "/api/integrations", {**STATUS, "secrets": {"token": "env:FLOORMESH_NOT_SET"}}
        )
        check = await api.post(
            "/api/integrations/check", {**STATUS, "secrets": {"token": "env:FLOORMESH_NOT_SET"}}
        )

    assert literal.status_code == 422
    assert "hunter2" not in literal.text
    assert unset.status_code == 422
    assert "FLOORMESH_NOT_SET not set" in unset.json()["detail"]
    assert check.json() == {
        "valid": False,
        "problems": ["secrets.token: environment variable FLOORMESH_NOT_SET not set"],
        "issues": [],  # where each is: for connectors' forms only, so far
    }


async def test_trying_shows_the_answer_and_the_log_keeps_the_calls(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        reach_bench_api(api)
        await api.login("admin")
        trial = await api.post(
            "/api/integrations/try", {"definition": STATUS, "values": {"bench": "B07"}}
        )
        await api.post("/api/integrations", STATUS)
        saved = await api.post("/api/integrations/bench-status/try", {"values": {"bench": "B 8"}})
        refused = await api.post("/api/integrations/bench-status/try", {"values": {}})
        unknown = await api.post(
            "/api/integrations/bench-status/try", {"values": {"bench": "B07"}, "entity": "nope"}
        )
        log = (await api.get("/api/integrations/bench-status/log")).json()

    assert trial.status_code == 200
    assert trial.json() | {"duration_ms": 0} == {
        "integration": "bench-status",
        "outcome": "ok",
        "status": 200,
        "values": {"state": "testing"},
        "error": None,
        "duration_ms": 0,
        "answer": {"state": "testing", "bench": "/benches/B07"},
    }
    assert saved.json()["answer"]["bench"] == "/benches/B 8"
    assert (refused.json()["outcome"], refused.json()["error"]) == (
        "refused",
        "parameter bench missing",
    )
    assert unknown.status_code == 404
    assert [(c["by"], c["outcome"], c["target"]) for c in log] == [
        ("admin", "ok", "https://bench-api.example.com/benches/B07"),  # the trial's
        ("admin", "ok", "https://bench-api.example.com/benches/B%208"),
        ("admin", "refused", "https://bench-api.example.com/benches/{bench}"),
    ]
    assert "s3cr3t" not in str(log)

"""Integrations as written, and their calls (ADR-0036): what leaves, what is refused,
the limits, and what is kept."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from floormesh.connectors.definitions import describe
from floormesh.integrations.caller import IntegrationCaller
from floormesh.integrations.models import Integration

BENCH = {
    "id": "bench-status",
    "url": "https://bench-api.example.com/benches/{entity.attributes.bench}/status?lot={lot}",
    "headers": {"Authorization": "Bearer {secrets.token}"},
    "secrets": {"token": "env:BENCH_TOKEN"},
    "params": [{"id": "lot", "example": "L-42"}],
    "allowed_hosts": ["bench-api.example.com"],
    "results": {"state": "$.state", "errors": "$.errors[*].code"},
}
ENTITY = {"id": "bench-07", "attributes": {"bench": "B 07"}}
ENVIRON = {"BENCH_TOKEN": "s3cr3t-token"}


def integration(**changes: Any) -> Integration:
    return Integration.model_validate({**BENCH, **changes})


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


type Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def caller(
    handler: Handler, clock: Clock | None = None
) -> tuple[IntegrationCaller, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response = handler(request)
        return response if isinstance(response, httpx.Response) else await response

    made = IntegrationCaller(
        environ=ENVIRON, transport=httpx.MockTransport(handle), clock=clock or Clock()
    )
    return made, seen


def answer(body: Any, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(status, json=body)


# --- as written --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"secrets": {"token": "hunter2"}}, "secrets.token: write where to read it"),
        ({"secrets": {"token": "${BENCH_TOKEN}"}}, "write where to read it"),
        ({"url": "https://x.example.com/{nope}"}, "{nope} is no parameter"),
        ({"headers": {"X": "{secrets.other}"}}, "{secrets.other} is no secret"),
        ({"params": [{"id": "entity"}]}, "reserved name"),
        ({"params": [{"id": "lot"}, {"id": "lot"}]}, "unique"),
        ({"body": {"a": 1}}, "a GET has no body"),
        ({"url": "ftp://bench-api.example.com/x"}, "http:// or https://"),
        ({"allowed_hosts": []}, "allowed_hosts"),
        ({"allowed_hosts": ["https://bench-api.example.com"]}, "allowed_hosts"),
        # A host written as it is must be allowed when written, not only when called.
        ({"allowed_hosts": ["other.example.com"]}, "bench-api.example.com is not one of"),
        ({"allowed_hosts": ["bench-api.example.com:8443"]}, "is not one of allowed_hosts"),
        ({"url": "https://bench-api.example.com:99999/x"}, "url: Port out of range"),
        ({"results": {"state": "state"}}, "invalid JSONPath"),
        ({"timeout": 60}, "timeout"),
    ],
)
def test_definitions_are_checked_without_showing_secrets(
    changes: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        integration(**changes)
    told = "\n".join(describe(caught.value))  # as the API tells it
    assert problem in told
    assert "hunter2" not in told


# --- what leaves -------------------------------------------------------------------------


async def test_a_call_fills_its_templates_and_takes_its_results() -> None:
    made, seen = caller(answer({"state": "testing", "errors": [{"code": "E12"}]}))

    result = await made.call(integration(), {"lot": "L/42&x=1"}, entity=ENTITY, by="ada")

    [sent] = seen
    assert str(sent.url) == (
        "https://bench-api.example.com/benches/B%2007/status?lot=L%2F42%26x%3D1"
    )
    assert sent.headers["authorization"] == "Bearer s3cr3t-token"
    assert (result.outcome, result.status, result.error) == ("ok", 200, None)
    assert result.values == {"state": "testing", "errors": "E12"}  # the first match
    assert result.answer is None  # kept for trials only
    [entry] = made.log("bench-status")
    assert (entry.by, entry.method, entry.outcome, entry.status) == ("ada", "GET", "ok", 200)
    assert entry.target == "https://bench-api.example.com/benches/B%2007/status"  # no query


async def test_a_json_body_keeps_its_values_types() -> None:
    made, seen = caller(answer({"queued": True}))
    post = integration(
        method="POST",
        url="https://bench-api.example.com/benches/{entity.id}/analyses",
        params=[{"id": "depth"}, {"id": "note", "required": False}],
        body={"depth": "{depth}", "label": "lot {depth} by {note}", "note": "{note}"},
    )

    result = await made.call(post, {"depth": 3}, entity=ENTITY, by="ada")

    assert result.outcome == "ok"
    assert json.loads(seen[0].content) == {"depth": 3, "label": "lot 3 by ", "note": None}


@pytest.mark.parametrize(
    ("values", "entity", "changes", "error"),
    [
        ({}, ENTITY, {}, "parameter lot missing"),
        ({"lot": "1", "other": 2}, ENTITY, {}, "no parameter other"),
        ({"lot": "1"}, None, {}, "{entity.attributes.bench} has no value"),
        (
            {"lot": "1", "host": "evil.example.com/x?"},
            ENTITY,
            {
                "url": "https://{host}/status",
                "params": [{"id": "lot"}, {"id": "host"}],
            },
            "evil.example.com%2fx%3f is not one of the hosts",  # its value, encoded
        ),
        ({"lot": "1"}, ENTITY, {"secrets": {"token": "env:NOT_SET"}}, "NOT_SET not set"),
    ],
)
async def test_calls_that_may_not_leave_are_refused(
    values: dict[str, Any], entity: Any, changes: dict[str, Any], error: str
) -> None:
    made, seen = caller(answer({}))

    result = await made.call(integration(**changes), values, entity=entity, by="ada")

    assert seen == []
    assert result.outcome == "refused"
    assert result.error is not None
    assert error in result.error
    assert made.log("bench-status")[-1].outcome == "refused"


async def test_secrets_come_from_files_and_never_reach_the_log(tmp_path: Path) -> None:
    secret = tmp_path / "token"
    secret.write_text("from-a-file\n")
    made, seen = caller(answer({}, status=403))
    in_url = integration(
        url="https://bench-api.example.com/{secrets.token}/x",
        headers={},
        secrets={"token": f"file:{secret}"},
        params=[],
    )

    result = await made.call(in_url, {}, entity=ENTITY, by="ada")

    assert seen[0].url.path == "/from-a-file/x"
    assert (result.outcome, result.error) == ("failed", "HTTP 403")
    assert made.log("bench-status")[-1].target == "https://bench-api.example.com/***/x"


# --- the limits --------------------------------------------------------------------------


async def test_redirects_are_followed_to_allowed_hosts_only() -> None:
    def moved(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/benches"):
            return httpx.Response(302, headers={"location": "/v2/status"})
        if request.url.path == "/v2/status":
            return httpx.Response(302, headers={"location": "https://evil.example.com/x"})
        return httpx.Response(200, json={})

    made, seen = caller(moved)

    result = await made.call(integration(), {"lot": "1"}, entity=ENTITY, by="ada")

    assert [r.url.raw_path for r in seen] == [b"/benches/B%2007/status?lot=1", b"/v2/status"]
    assert (result.outcome, result.status) == ("failed", 302)
    assert result.error == "redirected to evil.example.com, which it may not reach"


async def test_long_answers_and_slow_ones_fail() -> None:
    made, _ = caller(lambda _: httpx.Response(200, content=b"x" * 2048))
    result = await made.call(integration(max_response=1024), {"lot": "1"}, entity=ENTITY, by="a")
    assert (result.outcome, result.error) == ("failed", "the answer is longer than 1024 bytes")

    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return httpx.Response(200)

    made, _ = caller(slow)
    result = await made.call(integration(timeout=0.05), {"lot": "1"}, entity=ENTITY, by="a")
    assert (result.outcome, result.error) == ("timed_out", "no answer within 0.05 s")


async def test_answers_are_cached_and_calls_rate_limited() -> None:
    clock = Clock()
    made, seen = caller(answer({"state": "idle"}), clock)
    cached = integration(cache_ttl=30, rate_limit=2)

    first = await made.call(cached, {"lot": "1"}, entity=ENTITY, by="a")
    again = await made.call(cached, {"lot": "1"}, entity=ENTITY, by="a")
    other = await made.call(cached, {"lot": "2"}, entity=ENTITY, by="a")
    third = await made.call(cached, {"lot": "3"}, entity=ENTITY, by="a")
    clock.now += 61
    later = await made.call(cached, {"lot": "1"}, entity=ENTITY, by="a")  # cache over too

    assert [r.outcome for r in (first, again, other, third, later)] == [
        "ok",
        "cached",
        "ok",
        "refused",
        "ok",
    ]
    assert again.values == {"state": "idle", "errors": None}
    assert third.error == "more than 2 calls a minute"
    assert len(seen) == 3


async def test_a_trial_shows_the_answer_and_skips_the_cache() -> None:
    made, seen = caller(lambda _: httpx.Response(500, text="bench offline"))
    cached = integration(cache_ttl=30)

    for _ in range(2):
        result = await made.call(
            cached, {"lot": "1"}, entity=ENTITY, by="a", keep_answer=True, cache=False
        )

    assert (result.outcome, result.status, result.answer) == ("failed", 500, "bench offline")
    assert len(seen) == 2

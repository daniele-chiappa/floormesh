"""IDTA's AAS test engines (`aas_test_engines`, Apache-2.0) against an app under test.

The engines are synchronous and send their requests with `requests`; here they run in
a thread, their requests sent through the test's ASGI client on the test's event loop.
They and their dependencies warn on Python 3.13 (`ForwardRef._evaluate`, invalid escape
sequences): not this suite's to fix.
"""

import asyncio
import warnings
from typing import Any
from unittest import mock

import httpx

SUITES = (
    "https://admin-shell.io/aas/API/3/0/AssetAdministrationShellRepositoryServiceSpecification/SSP-002",
    "https://admin-shell.io/aas/API/3/0/SubmodelRepositoryServiceSpecification/SSP-002",
)


def _failures(node: dict[str, Any], path: tuple[str, ...] = ()) -> list[str]:
    here = (*path, node["m"].strip().replace("\n", " ")[:80])
    failing = [c for c in node["s"] if c["l"] >= 2]
    if node["l"] >= 2 and not failing:
        return [" > ".join(here[-3:])]
    return [f for c in failing for f in _failures(c, here)]


async def check(client: httpx.AsyncClient, base: str) -> list[str]:
    """What fails of the read profiles at `base` (a URL `client` reaches): nothing, when
    the server conforms."""
    loop = asyncio.get_running_loop()

    def send(url: str, method: str, data: Any, headers: dict[str, str], **_: Any) -> Any:
        request = client.request(method, url, content=data, headers=headers)
        return asyncio.run_coroutine_threadsafe(request, loop).result(timeout=60)

    def run() -> list[str]:
        failures = []
        with warnings.catch_warnings(), mock.patch("requests.request", send):
            warnings.filterwarnings("ignore", "Failing to pass a value", DeprecationWarning)
            warnings.filterwarnings("ignore", "invalid escape sequence", SyntaxWarning)
            from aas_test_engines import api, config, http

            for suite in SUITES:
                result, _ = api.execute_tests(
                    http.HttpClient(host=base), config.CheckApiConfig(suite=suite)
                )
                failures += _failures(result.to_dict())  # type: ignore[no-untyped-call]
        return failures

    return await asyncio.to_thread(run)

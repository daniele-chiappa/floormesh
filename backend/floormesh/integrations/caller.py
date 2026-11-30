"""Calling integrations (ADR-0036): the request from the templates, the checks before it
leaves, the limits while it runs, and what is kept of it.

- **Before**: the secrets are read (references only, ADR-0032); the parameters are
  checked; the URL is built with every value percent-encoded, so that a value cannot
  add a host, a path or a query; the host must be one of `allowed_hosts`; and the
  integration's rate limit must allow one more call.
- **While**: one deadline for the whole call (`timeout`); redirects are followed by
  hand, at most three, to allowed hosts only; the answer is read up to `max_response`
  bytes.
- **After**: the values of `results` are taken from a JSON answer; a 2xx answer is
  cached for `cache_ttl`; the call is logged (who, when, how it went, how long), with
  the secrets' values taken out of what is logged, and never the query nor the body.
"""

import asyncio
import hashlib
import json
import time
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

import httpx
import structlog
from pydantic import JsonValue

from floormesh.connectors.definitions import REFERENCE
from floormesh.connectors.mapping import compile_path
from floormesh.connectors.templates import MISSING, Lookup, dotted_lookup, placeholders, render
from floormesh.core.types import utc_now
from floormesh.integrations.models import (
    CallOutcome,
    Integration,
    IntegrationCall,
    IntegrationResult,
    host_allowed,
)

log = structlog.get_logger(__name__)

MAX_REDIRECTS: Final = 3
LOG_LINES: Final = 200
"""Calls kept per integration, since the backend started."""

ANSWER_SHOWN: Final = 16 * 1024
"""Characters of the answer a trial shows."""

RATE_WINDOW: Final = 60.0
REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})


class CallRefusedError(Exception):
    """The call is not sent: why, without any secret."""


class CallFailedError(Exception):
    """The call was sent and went wrong: why, without any secret."""

    def __init__(
        self, message: str, status: int | None = None, outcome: CallOutcome = "failed"
    ) -> None:
        super().__init__(message)
        self.status = status
        self.outcome = outcome


def read_secrets(integration: Integration, environ: Mapping[str, str]) -> dict[str, str]:
    """The integration's secrets, read from their references now."""
    values = {}
    for name, written in integration.secrets.items():
        match = REFERENCE.match(written)
        if match is None or match["var"] is not None:  # pragma: no cover - the model refuses it
            raise CallRefusedError(f"secrets.{name}: not a reference")
        if match["env"] is not None:
            if match["env"] not in environ:
                missing = match["env"]
                raise CallRefusedError(f"secrets.{name}: environment variable {missing} not set")
            values[name] = environ[match["env"]]
        else:
            try:
                values[name] = Path(match["file"]).read_text(encoding="utf-8").rstrip("\r\n")
            except OSError as error:
                reason = error.strerror or error
                raise CallRefusedError(f"secrets.{name}: {match['file']}: {reason}") from None
    return values


def _allowed(url: httpx.URL, hosts: tuple[str, ...]) -> bool:
    return host_allowed(url.scheme, url.host, url.port, hosts)


def _url_value(value: Any) -> str:
    # `:` stays for hosts with a port; `/`, `?`, `#`, `@` and `&` never pass as such.
    return quote(value, safe=":")


class IntegrationCaller:
    """Makes the calls, and keeps their cache, their rate and their log in memory."""

    def __init__(
        self,
        *,
        environ: Mapping[str, str],
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.environ = environ
        self._client = httpx.AsyncClient(transport=transport, follow_redirects=False)
        self._clock = clock
        self._cache: dict[str, tuple[float, IntegrationResult]] = {}
        self._rates: dict[str, deque[float]] = {}
        self._logs: dict[str, deque[IntegrationCall]] = {}

    async def close(self) -> None:
        await self._client.aclose()

    def log(self, integration_id: str) -> list[IntegrationCall]:
        """Its calls since the backend started, oldest first."""
        return list(self._logs.get(integration_id, ()))

    def forget(self, integration_id: str) -> None:
        """Its definition changed or is gone: its cached answers too."""
        prefix = f"{integration_id}\0"
        for key in [k for k in self._cache if k.startswith(prefix)]:
            del self._cache[key]

    async def call(
        self,
        integration: Integration,
        values: Mapping[str, JsonValue],
        *,
        entity: Mapping[str, Any] | None = None,
        by: str,
        revision: int = 0,
        keep_answer: bool = False,
        cache: bool = True,
    ) -> IntegrationResult:
        """Call it with these parameters, about this entity (as the store has it). A trial
        keeps the answer, and neither uses nor fills the cache."""
        started = self._clock()
        secrets: dict[str, str] = {}
        target = integration.url.split("?", 1)[0]
        try:
            secrets = read_secrets(integration, self.environ)
            request = self._request(integration, values, entity, secrets)
            target = _target(request.url)
            key = self._key(integration, revision, request)
            if cache and (cached := self._cached(key)) is not None:
                result = cached.model_copy(update={"outcome": "cached", "duration_ms": 0.0})
            else:
                self._take_turn(integration)
                result = await self._send(integration, request, keep_answer)
                if cache and result.outcome == "ok" and integration.cache_ttl:
                    self._cache[key] = (self._clock() + integration.cache_ttl, result)
        except CallRefusedError as error:
            result = self._result(integration, "refused", error=str(error))
        except CallFailedError as error:
            result = self._result(integration, error.outcome, error=str(error), status=error.status)
        duration = round((self._clock() - started) * 1000, 1)
        if result.outcome != "cached":
            result = result.model_copy(update={"duration_ms": duration})
        self._record(integration, by, target, result, secrets)
        return result

    # --- before ----------------------------------------------------------------------

    def _request(
        self,
        integration: Integration,
        values: Mapping[str, JsonValue],
        entity: Mapping[str, Any] | None,
        secrets: Mapping[str, str],
    ) -> httpx.Request:
        params = {param.id: param for param in integration.params}
        if unknown := sorted(set(values) - set(params)):
            raise CallRefusedError(f"no parameter {', '.join(unknown)}")
        missing = [p.id for p in integration.params if p.required and values.get(p.id) is None]
        if missing:
            raise CallRefusedError(f"parameter {', '.join(missing)} missing")
        context = {
            **{name: values.get(name) for name in params},
            "entity": dict(entity) if entity is not None else None,
            "secrets": dict(secrets),
        }
        lookup = dotted_lookup(context)
        for name in placeholders(integration.url):
            if lookup(name) is None:
                raise CallRefusedError(f"url: {{{name}}} has no value")
        url = httpx.URL(render(integration.url, lookup, escape=_url_value))
        if url.scheme not in ("http", "https"):
            raise CallRefusedError("url: only http and https")
        if not _allowed(url, integration.allowed_hosts):
            raise CallRefusedError(f"url: {url.host} is not one of the hosts it may reach")
        text = _text_lookup(lookup)
        headers = {}
        for name, template in integration.headers.items():
            value = render(template, text)
            if "\r" in value or "\n" in value:
                raise CallRefusedError(f"headers.{name}: a value has a line break")
            headers[name] = value
        body = _render_json(integration.body, lookup, text)
        return self._client.build_request(
            integration.method, url, headers=headers, json=body if body is not None else None
        )

    def _key(self, integration: Integration, revision: int, request: httpx.Request) -> str:
        digest = hashlib.sha256()
        for part in (
            request.method,
            str(request.url),
            json.dumps(sorted(request.headers.items())),
            request.content.decode(errors="replace"),
        ):
            digest.update(part.encode())
            digest.update(b"\0")
        return f"{integration.id}\0{revision}\0{digest.hexdigest()}"

    def _cached(self, key: str) -> IntegrationResult | None:
        hit = self._cache.get(key)
        if hit is None:
            return None
        if hit[0] <= self._clock():
            del self._cache[key]
            return None
        return hit[1]

    def _take_turn(self, integration: Integration) -> None:
        now = self._clock()
        calls = self._rates.setdefault(integration.id, deque())
        while calls and calls[0] <= now - RATE_WINDOW:
            calls.popleft()
        if len(calls) >= integration.rate_limit:
            raise CallRefusedError(f"more than {integration.rate_limit} calls a minute")
        calls.append(now)

    # --- while -----------------------------------------------------------------------

    async def _send(
        self, integration: Integration, request: httpx.Request, keep_answer: bool
    ) -> IntegrationResult:
        try:
            async with asyncio.timeout(integration.timeout):
                for _ in range(MAX_REDIRECTS + 1):
                    response = await self._client.send(request, stream=True)
                    try:
                        if response.status_code in REDIRECTS and "location" in response.headers:
                            request = self._redirected(integration, request, response)
                            continue
                        content = await self._read(response, integration.max_response)
                    finally:
                        await response.aclose()
                    return self._answer(integration, response, content, keep_answer)
                raise CallFailedError(f"more than {MAX_REDIRECTS} redirects")
        except TimeoutError:
            reason = f"no answer within {integration.timeout:g} s"
            raise CallFailedError(reason, outcome="timed_out") from None
        except httpx.HTTPError as error:
            raise CallFailedError(f"{type(error).__name__}: {error}") from None

    def _redirected(
        self, integration: Integration, request: httpx.Request, response: httpx.Response
    ) -> httpx.Request:
        url = request.url.join(response.headers["location"])
        if url.scheme not in ("http", "https") or not _allowed(url, integration.allowed_hosts):
            reason = f"redirected to {url.host}, which it may not reach"
            raise CallFailedError(reason, response.status_code)
        if response.status_code == 303 or (
            response.status_code in (301, 302) and request.method == "POST"
        ):
            return self._client.build_request("GET", url, headers=_without_body(request.headers))
        return self._client.build_request(
            request.method, url, headers=request.headers, content=request.content
        )

    @staticmethod
    async def _read(response: httpx.Response, limit: int) -> bytes:
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > limit:
                reason = f"the answer is longer than {limit} bytes"
                raise CallFailedError(reason, response.status_code)
            chunks.append(chunk)
        return b"".join(chunks)

    # --- after -----------------------------------------------------------------------

    def _answer(
        self,
        integration: Integration,
        response: httpx.Response,
        content: bytes,
        keep_answer: bool,
    ) -> IntegrationResult:
        text = content.decode(response.encoding or "utf-8", errors="replace")
        data: JsonValue = None
        parsed = False
        if content.strip():
            try:
                data, parsed = json.loads(text), True
            except ValueError:
                parsed = False
        values: dict[str, JsonValue] = {}
        if parsed and isinstance(data, dict | list):
            for name, path in integration.results.items():
                match = compile_path(path).match(data)
                values[name] = match.obj if match is not None else None  # type: ignore[assignment]
        ok = 200 <= response.status_code < 300
        answer: JsonValue = None
        if keep_answer and parsed:
            dumped = json.dumps(data, ensure_ascii=False)
            answer = data if len(dumped) <= ANSWER_SHOWN else dumped[:ANSWER_SHOWN]
        elif keep_answer:
            answer = text[:ANSWER_SHOWN]
        return self._result(
            integration,
            "ok" if ok else "failed",
            status=response.status_code,
            values=values,
            error=None if ok else f"HTTP {response.status_code}",
            answer=answer,
        )

    @staticmethod
    def _result(integration: Integration, outcome: CallOutcome, **fields: Any) -> IntegrationResult:
        return IntegrationResult(integration=integration.id, outcome=outcome, **fields)

    def _record(
        self,
        integration: Integration,
        by: str,
        target: str,
        result: IntegrationResult,
        secrets: Mapping[str, str],
    ) -> None:
        target = _hidden(target, secrets)
        error = _hidden(result.error, secrets) if result.error is not None else None
        entry = IntegrationCall(
            at=utc_now(),
            by=by,
            method=integration.method,
            target=target,
            outcome=result.outcome,
            status=result.status,
            duration_ms=result.duration_ms,
            error=error,
        )
        self._logs.setdefault(integration.id, deque(maxlen=LOG_LINES)).append(entry)
        log.info(
            "integration call",
            integration=integration.id,
            by=by,
            method=integration.method,
            target=target,
            outcome=result.outcome,
            status=result.status,
            duration_ms=result.duration_ms,
            error=error,
        )


def _target(url: httpx.URL) -> str:
    """What the log keeps of a URL: scheme, host and path as sent, never the query."""
    path = url.raw_path.split(b"?", 1)[0].decode("ascii", errors="replace")
    return f"{url.scheme}://{url.netloc.decode('ascii', errors='replace')}{path}"


def _text_lookup(lookup: Lookup) -> Lookup:
    """In a text, a value that is missing or `null` reads as nothing."""

    def text(name: str) -> Any:
        value = lookup(name)
        return "" if value is None or value is MISSING else value

    return text


def _render_json(value: JsonValue, lookup: Lookup, text: Lookup) -> JsonValue:
    if isinstance(value, str):
        names = placeholders(value)
        if len(names) == 1 and value.strip() == f"{{{names[0]}}}":
            found: Any = lookup(names[0])
            typed: JsonValue = None if found is MISSING else found
            return typed
        rendered: str = render(value, text)
        return rendered
    if isinstance(value, dict):
        return {key: _render_json(item, lookup, text) for key, item in value.items()}
    if isinstance(value, list):
        return [_render_json(item, lookup, text) for item in value]
    return value


def _without_body(headers: httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in ("content-length", "content-type")}


def _hidden(text: str, secrets: Mapping[str, str]) -> str:
    """`text` with the secrets' values (and their URL-encoded form) taken out."""
    for secret in secrets.values():
        if len(secret) >= 4:
            text = text.replace(secret, "***").replace(quote(secret, safe=":"), "***")
    return text

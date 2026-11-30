"""`webhook-out` (ADR-0042): bus events as HTTP requests to another system, signed.

Like `mqtt-generic-out`, it takes the events it lists; each of its `requests` (for the
events it is `on`, when its `when` holds) renders a URL and a body from the event and
its entity. It delivers at least once by default: through the outbox, tried again until
the system answers 2xx, across restarts.

Every request says which delivery it is (`X-FloorMesh-Delivery`, the same when it is
sent again), its event (`X-FloorMesh-Event`) and when it was sent
(`X-FloorMesh-Timestamp`, Unix seconds). With a `secret`, `X-FloorMesh-Signature` is
`sha256=` and the hex HMAC-SHA256, keyed by the secret, of the timestamp, a dot and the
body: the receiver checks it, and that the timestamp is recent.

The URL's scheme and host are written in full: placeholders go in its path and query
only, their values percent-encoded, so that no event sends a request elsewhere.
Redirects are not followed.
"""

import hashlib
import hmac
import re
from datetime import timedelta
from typing import Any, Final, Literal, Self
from urllib.parse import quote, urlsplit

import httpx
from pydantic import Field, JsonValue, SecretStr, model_validator

from floormesh import __version__
from floormesh.connectors.base import (
    ConnectorConfig,
    DeliveringConfig,
    DeliveringConnector,
    Delivery,
)
from floormesh.connectors.outgoing import (
    EventCondition,
    check_template,
    event_view,
    render_payload,
    strings_in,
)
from floormesh.connectors.templates import MISSING, dotted_lookup, render
from floormesh.core.events import BaseEvent
from floormesh.core.types import Duration

FIXED_HOST: Final = re.compile(r"^https?://[^/{}?#]+(?:[/?#]|$)")
"""A URL whose scheme and host come before any placeholder."""


def http_client(timeout: float) -> httpx.AsyncClient:
    """The HTTP client of an instance (tests give their own)."""
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


def _url_safe(value: str) -> str:
    return quote(value, safe="")


class WebhookRequest(ConnectorConfig):
    on: tuple[str, ...] = ()
    """Events this request is for; all the connector's events by default."""

    when: EventCondition | None = None
    """Condition over `event` and `entity` (the entity's current state)."""

    url: str = Field(min_length=1, max_length=2000)
    """`https://mes.example.com/api/assignments/{event.assignment.id}`: placeholders in
    the path and query only."""

    method: Literal["POST", "PUT", "PATCH", "DELETE"] = "POST"
    body: JsonValue = None
    """A JSON template (a lone placeholder keeps its type), a text template, or nothing
    for the event as JSON."""

    headers: dict[str, str] = Field(default_factory=dict)
    """Headers of its own, as written (secrets go in `bearer`)."""

    @model_validator(mode="after")
    def _templates(self) -> Self:
        check_template(self.url)
        if not FIXED_HOST.match(self.url) or not urlsplit(self.url.split("{", 1)[0]).netloc:
            raise ValueError(
                f"url {self.url!r}: write its scheme and host in full (http or https), "
                "placeholders after them"
            )
        for text in strings_in(self.body):
            check_template(text)
        return self


class WebhookOutConfig(DeliveringConfig):
    delivery: Delivery = "at-least-once"
    requests: tuple[WebhookRequest, ...] = Field(min_length=1)
    secret: SecretStr | None = None
    """Signs every request: a reference, `env:NAME` or `file:/path`."""

    bearer: SecretStr | None = None
    """`Authorization: Bearer …` on every request: a reference too."""

    timeout: Duration = timedelta(seconds=10)

    @model_validator(mode="after")
    def _events_covered(self) -> Self:
        for request in self.requests:
            if extra := sorted(set(request.on) - set(self.events)):
                raise ValueError(
                    f"request for {', '.join(extra)}: add them to the connector's events"
                )
        return self


def signature(secret: str, timestamp: str, body: bytes) -> str:
    """`X-FloorMesh-Signature`: what a receiver computes again to check a request."""
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return f"sha256={digest.hexdigest()}"


class WebhookOutConnector(DeliveringConnector[WebhookOutConfig]):
    config_model = WebhookOutConfig

    _http: httpx.AsyncClient | None = None

    async def open(self) -> None:
        await super().open()
        self._http = http_client(self.config.timeout.total_seconds())

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def outgoing(self, event: BaseEvent) -> list[dict[str, Any]]:
        requests = [r for r in self.config.requests if not r.on or event.type in r.on]
        if not requests:
            return []
        context = event_view(self.context, self.id, event)
        lookup = dotted_lookup(context)
        produced = []
        for request in requests:
            if request.when is not None and not request.when.matches(context):
                continue
            url = render(request.url, lookup, escape=_url_safe)
            if url is MISSING:
                raise ValueError(f"{request.url}: a placeholder has no value in {event.type}")
            text = isinstance(request.body, str)
            produced.append(
                {
                    "method": request.method,
                    "url": str(url),
                    "headers": dict(request.headers),
                    "content_type": "text/plain; charset=utf-8" if text else "application/json",
                    "body": render_payload(request.body, context).decode(),
                }
            )
        return produced

    async def send(self, message: dict[str, Any], delivery: str, event_type: str) -> None:
        if self._http is None:
            raise ConnectionError("not open")
        body = message["body"].encode()
        timestamp = str(int(self.context.clock().timestamp()))
        headers = {
            **message.get("headers", {}),
            "Content-Type": message["content_type"],
            "User-Agent": f"FloorMesh/{__version__}",
            "X-FloorMesh-Delivery": delivery,
            "X-FloorMesh-Event": event_type,
            "X-FloorMesh-Timestamp": timestamp,
        }
        if self.config.secret is not None:
            secret = self.config.secret.get_secret_value()
            headers["X-FloorMesh-Signature"] = signature(secret, timestamp, body)
        if self.config.bearer is not None:
            headers["Authorization"] = f"Bearer {self.config.bearer.get_secret_value()}"
        response = await self._http.request(
            message["method"], message["url"], content=body, headers=headers
        )
        if not 200 <= response.status_code < 300:
            host = urlsplit(message["url"]).netloc
            raise ConnectionError(f"{host} answered {response.status_code}")

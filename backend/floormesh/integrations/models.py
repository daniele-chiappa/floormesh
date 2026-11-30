"""An integration as written, a call to it and what came back (ADR-0036).

An integration is a named HTTP endpoint of another system that FloorMesh calls: the
test bench's API, the ERP, a device's status page. Its `url`, `headers` and `body` are
templates over the call's parameters (`{lot}`), the entity it is about
(`{entity.attributes.host}`) and its secrets (`{secrets.token}`). Its secrets are
references (`env:NAME`, `file:/path`), never values, as for connectors (ADR-0032). It
may reach only the hosts it lists.
"""

from collections.abc import Iterable
from typing import Annotated, Final, Literal, Self
from urllib.parse import urlsplit

from jsonpath import JSONPathError
from pydantic import Field, JsonValue, StringConstraints, field_validator, model_validator

from floormesh.connectors.definitions import REFERENCE
from floormesh.connectors.mapping import compile_path
from floormesh.connectors.templates import TemplateError, placeholders
from floormesh.core.model import ContractModel
from floormesh.core.types import Identifier, UtcDatetime

MAX_TIMEOUT: Final = 30.0
MAX_RESPONSE: Final = 4 * 1024 * 1024
MAX_CACHE_TTL: Final = 3600.0
MAX_PARAMS: Final = 16
MAX_RESULTS: Final = 32

type Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]

ParamName = Annotated[
    str, StringConstraints(min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9_]*$")
]
"""A parameter's name, `{name}` in the templates; never `entity` nor `secrets`."""

Host = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=253,
        pattern=r"^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?::\d{1,5})?$|^\[[0-9a-f:.]+\](?::\d{1,5})?$",
    ),
]
"""A host the integration may reach (`bench-api.example.com`, `10.0.4.20:8080`): its
name, lower case, and a port when only that one."""

RESERVED: Final = frozenset({"entity", "secrets"})


def host_allowed(scheme: str, host: str, port: int | None, hosts: Iterable[str]) -> bool:
    """Whether `host`, at `port` (the scheme's by default), is one of `hosts`."""
    host = host.lower()
    shown = f"[{host}]" if ":" in host else host
    port = port or (443 if scheme == "https" else 80)
    return any(allowed in (shown, f"{shown}:{port}") for allowed in hosts)


class IntegrationParam(ContractModel):
    """A value a call passes, `{id}` in the templates."""

    id: ParamName
    label: str | None = Field(default=None, max_length=64)
    required: bool = True
    example: JsonValue = None
    """For trying the integration, and the documentation."""


class Integration(ContractModel):
    """An HTTP endpoint FloorMesh may call, as written (ADR-0036)."""

    id: Identifier
    title: str | None = Field(default=None, max_length=120)
    method: Method = "GET"
    url: str = Field(min_length=1, max_length=2048)
    """A template: `https://bench-api.example.com/benches/{entity.attributes.bench}`.
    Values in it are percent-encoded."""

    headers: dict[str, str] = Field(default_factory=dict, max_length=32)
    """Templates too, such as `Authorization: Bearer {secrets.token}`."""

    body: JsonValue = None
    """For `POST`, `PUT` and `PATCH`: JSON whose strings are templates; a string that is
    one placeholder keeps its value's type (`"{count}"` stays a number)."""

    secrets: dict[ParamName, str] = Field(default_factory=dict, max_length=16)
    """`{secrets.name}` in the templates: where to read each, `env:NAME` or
    `file:/run/secrets/name`; never the value."""

    params: tuple[IntegrationParam, ...] = Field(default=(), max_length=MAX_PARAMS)
    allowed_hosts: tuple[Host, ...] = Field(min_length=1, max_length=16)
    """The only hosts it may reach, redirects included."""

    timeout: float = Field(default=5.0, gt=0, le=MAX_TIMEOUT)
    """Seconds for the whole call."""

    max_response: int = Field(default=256 * 1024, gt=0, le=MAX_RESPONSE)
    """Bytes of the answer at most; a longer one fails."""

    cache_ttl: float = Field(default=0.0, ge=0, le=MAX_CACHE_TTL)
    """Seconds an answer is kept for the same request (0: never)."""

    rate_limit: int = Field(default=60, gt=0, le=6000)
    """Calls per minute at most, for everyone together."""

    results: dict[ParamName, str] = Field(default_factory=dict, max_length=MAX_RESULTS)
    """Values taken from a JSON answer with JSONPath (`$.state`, the first match)."""

    @field_validator("secrets")
    @classmethod
    def _references(cls, secrets: dict[str, str]) -> dict[str, str]:
        for name, written in secrets.items():
            if not REFERENCE.match(written) or written.startswith("${"):
                # Never the value in the message: it may be a secret written as it is.
                raise ValueError(f"secrets.{name}: write where to read it (env:NAME or file:/path)")
        return secrets

    @field_validator("results")
    @classmethod
    def _paths(cls, results: dict[str, str]) -> dict[str, str]:
        for name, path in results.items():
            try:
                compile_path(path)
            except JSONPathError as error:
                raise ValueError(f"results.{name}: invalid JSONPath {path!r}: {error}") from None
        return results

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [param.id for param in self.params]
        if len(set(ids)) != len(ids):
            raise ValueError("params: their ids must be unique")
        if reserved := RESERVED & set(ids):
            raise ValueError(f"params: {', '.join(sorted(reserved))} is a reserved name")
        if self.body is not None and self.method in ("GET", "DELETE"):
            raise ValueError(f"a {self.method} has no body")
        scheme = urlsplit(self.url.split("{", 1)[0]).scheme
        if scheme not in ("http", "https"):
            raise ValueError("url: it starts with http:// or https://")
        known = {*ids, "entity", "secrets"}
        for where, template in self.templates():
            try:
                names = placeholders(template)
            except TemplateError as error:
                raise ValueError(f"{where}: {error}") from None
            for name in names:
                root = name.split(".", 1)[0]
                if root not in known:
                    raise ValueError(f"{where}: {{{name}}} is no parameter of the integration")
                if root == "secrets" and name.removeprefix("secrets.") not in self.secrets:
                    raise ValueError(f"{where}: {{{name}}} is no secret of the integration")
        written = urlsplit(self.url)
        if "{" not in written.netloc:  # a host written as it is: checked now, not at a call
            try:
                host, port = written.hostname or "", written.port
            except ValueError as error:
                raise ValueError(f"url: {error}") from None
            if not host_allowed(scheme, host, port, self.allowed_hosts):
                raise ValueError(f"url: {written.netloc} is not one of allowed_hosts")
        return self

    def templates(self) -> list[tuple[str, str]]:
        """Every template, with where it is: `url`, `headers.X`, `body.a.b`."""
        found = [("url", self.url), *((f"headers.{k}", v) for k, v in self.headers.items())]

        def walk(value: JsonValue, where: str) -> None:
            if isinstance(value, str):
                found.append((where, value))
            elif isinstance(value, dict):
                for key, item in value.items():
                    walk(item, f"{where}.{key}")
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, f"{where}.{index}")

        walk(self.body, "body")
        return found


class IntegrationInfo(ContractModel):
    """An integration as written, with its revision."""

    definition: Integration
    revision: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class IntegrationCallRequest(ContractModel):
    """A call to try: the parameters' values, and the entity it is about."""

    values: dict[str, JsonValue] = Field(default_factory=dict)
    entity: Identifier | None = None
    """An entity of the store, for `{entity.…}` in the templates."""


class IntegrationTrial(IntegrationCallRequest):
    """An integration not saved yet, and a call to it."""

    definition: Integration


type CallOutcome = Literal["ok", "failed", "timed_out", "refused", "cached"]


class IntegrationResult(ContractModel):
    """What a call gave: the answer's values (`results`), or why it failed."""

    integration: Identifier
    outcome: CallOutcome
    """`ok`: answered with a 2xx; `failed`: another status, an answer too long, no
    connection; `timed_out`: no answer within its `timeout`; `refused`: not sent (a host it
    may not reach, a parameter missing, the rate limit); `cached`: the answer to the same
    request a moment ago."""

    status: int | None = None
    """The HTTP status, when there was an answer."""

    values: dict[str, JsonValue] = Field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0
    answer: JsonValue = None
    """When trying it: the answer (JSON, or its text), cut to 16 KB."""


class IntegrationCall(ContractModel):
    """A line of an integration's log: who called it, when, and how it went."""

    at: UtcDatetime
    by: str
    """Who or what called it: the operator's username (a widget's action or a try),
    `probe:<id>`, `card:<card id>` or `search:<view id>`."""

    method: Method
    target: str
    """Scheme, host and path, without the query, the secrets taken out."""

    outcome: CallOutcome
    status: int | None = None
    duration_ms: float = 0.0
    error: str | None = None

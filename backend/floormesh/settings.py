"""Backend settings, read from `FLOORMESH_*` environment variables.

Any of them may come from a file instead, `FLOORMESH_<NAME>_FILE` naming it: Docker and
Kubernetes secrets, so that passwords and keys stay out of the environment. Setting both
a variable and its `_FILE` is an error.
"""

import os
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
)
from sqlalchemy.engine import make_url

from floormesh.core.history import HistoryRetention
from floormesh.core.types import Duration

# Deliberately simple so that a fresh install can be opened; the backend logs a
# warning while it is in use. Override FLOORMESH_BOOTSTRAP_ADMIN_PASSWORD in production.
DEFAULT_ADMIN_PASSWORD: Final = "segreta"  # noqa: S105

DEVELOPMENT_SECRETS: Final = frozenset(
    {
        DEFAULT_ADMIN_PASSWORD,
        "floormesh",
        "floormesh-dev-only",
        "floormesh-dev-only-secret",
        "floormesh-agent-dev-only",
    }
)
"""The development stack's defaults (deploy/docker-compose.yml): refused in production."""

MIN_SECRET_KEY: Final = 16


PREFIX: Final = "FLOORMESH_"


class OidcProviderSettings(BaseModel):
    """An OpenID Connect identity provider people sign in with (ADR 0030)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]
    """In its URLs (`/api/auth/oidc/{name}/callback`) and its users' identities."""

    label: Annotated[str, Field(min_length=1, max_length=80)]
    """What its button on the sign-in page says: *Sign in with {label}*."""

    issuer: str
    """E.g. `https://sso.example.com/realms/plant`; its discovery document is read from
    `{issuer}/.well-known/openid-configuration`."""

    discovery_url: str | None = None
    """Where the server reads the discovery document instead, when it reaches the
    provider by another address than browsers do (a provider on the same Docker
    network). The document must still name `issuer`, and its endpoints are used as it
    lists them."""

    client_id: Annotated[str, Field(min_length=1)]
    client_secret: SecretStr | None = None
    """None for a public client (PKCE only)."""

    scopes: tuple[str, ...] = ("openid", "profile", "email")
    username_claim: str = "preferred_username"
    """The ID token's claim new users' usernames are made from."""

    link_existing: Literal["none", "username", "email"] = "none"
    """A first sign-in takes over the local user with that username or (verified)
    e-mail address, never an administrator. Only for providers where people cannot
    change those themselves."""

    groups_claim: str = "groups"
    """The ID token's claim listing the person's groups at the provider."""

    group_teams: dict[str, tuple[str, ...]] = {}
    """Groups at the provider → FloorMesh teams, e.g. `{"/plant/logistics": ["Logistics"]}`.
    At every sign-in the user joins the teams of their groups and leaves the other teams
    named here (the synchronized ones); teams named nowhere here stay managed by hand."""

    admin_groups: tuple[str, ...] = ()
    """Members of these groups are instance administrators, decided at every sign-in (the
    last active administrator is never demoted). Empty: FloorMesh decides."""

    @field_validator("issuer", "discovery_url")
    @classmethod
    def _issuer(cls, value: str | None) -> str | None:
        parts = urlsplit(value or "https://-")
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.query:
            raise ValueError("must be an http(s) URL without a query")
        return value  # as the provider writes it: ID tokens' `iss` must match it exactly

    @field_validator("scopes")
    @classmethod
    def _openid(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return value if "openid" in value else ("openid", *value)

    @field_validator("group_teams", mode="before")
    @classmethod
    def _one_team(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {group: [teams] if isinstance(teams, str) else teams
                    for group, teams in value.items()}  # fmt: skip
        return value


JWT_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512",
     "EdDSA", "Ed25519", "Ed448"}
)  # fmt: skip
"""Signatures an external JWT may carry: asymmetric ones only, never `none` nor HMAC.
`EdDSA` is the name RFC 9864 deprecates for `Ed25519`/`Ed448`; issuers still send it."""


class JwtLoginSettings(BaseModel):
    """Signing in on FloorMesh's own form with an issuer's accounts (ADR 0034): the
    username and password go to the issuer's login endpoint, and the access token it
    gives back is checked as any of its tokens."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str
    """E.g. `https://auth.example.com/auth/login`, or an OAuth 2.0 token endpoint."""

    label: Annotated[str, Field(min_length=1, max_length=80)]
    """What the sign-in page calls these accounts: *your {label} account*."""

    format: Literal["json", "oauth2-password"] = "json"
    """`json`: a JSON object with the username and the password. `oauth2-password`: the
    OAuth 2.0 password grant (RFC 6749 §4.3), form-encoded."""

    username_field: str = "username"
    password_field: str = "password"  # noqa: S105 (a field's name)
    """The JSON object's fields (`json` only)."""

    token_field: str = "access_token"  # noqa: S105 (a field's name)
    """The answer's field holding the access token."""

    client_id: str | None = None
    client_secret: SecretStr | None = None
    """FloorMesh as a client of the token endpoint (`oauth2-password`), if it asks."""

    scope: str | None = None
    max_age: Annotated[int, Field(ge=300, le=7 * 24 * 3600)] = 12 * 3600
    """Seconds such a session lasts at most (FloorMesh keeps no refresh token)."""

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must be an http(s) URL")
        return value


class JwtIssuerSettings(BaseModel):
    """A service whose signed access tokens (JWT) sign people in (ADR 0034)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]
    """In its users' identities, like an identity provider's name."""

    issuer: Annotated[str, Field(min_length=1)]
    """The tokens' `iss`, exactly."""

    audiences: Annotated[tuple[str, ...], Field(min_length=1)]
    """The tokens' `aud` must name one of these."""

    jwks_url: str | None = None
    """Where the server reads the issuer's public keys (a JWKS, e.g.
    `https://auth.example.com/.well-known/jwks.json`)."""

    public_key_file: Path | None = None
    """Its public key instead: a PEM file, or a JWK or JWKS in JSON."""

    algorithms: tuple[str, ...] = ("EdDSA", "Ed25519", "ES256", "RS256")
    leeway: Annotated[int, Field(ge=0, le=300)] = 60
    """Seconds of clock difference with the issuer accepted on `exp`, `nbf` and `iat`."""

    session_grace: Annotated[int, Field(ge=0, le=3600)] = 300
    """Seconds a session made from one of its tokens outlives the token, waiting for the
    page to exchange a newer one (`POST /api/auth/token-exchange`)."""

    username_claim: str = "sub"
    """The claim new users' usernames are made from."""

    name_claim: str = "name"
    email_claim: str = "email"
    email_verified: bool = False
    """The issuer checks the e-mail addresses it puts in tokens (a company directory):
    `link_existing: email` may then use them."""

    link_existing: Literal["none", "username", "email"] = "none"
    """As for an identity provider (`OidcProviderSettings.link_existing`)."""

    groups_claim: str = "groups"
    group_teams: dict[str, tuple[str, ...]] = {}
    """Groups in the tokens → FloorMesh teams, synchronized as an identity provider's."""

    admin_groups: tuple[str, ...] = ()

    login: JwtLoginSettings | None = None
    """Its accounts on FloorMesh's sign-in form too."""

    @field_validator("jwks_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        parts = urlsplit(value or "https://-")
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must be an http(s) URL")
        return value

    @field_validator("algorithms")
    @classmethod
    def _asymmetric(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or not set(value) <= JWT_ALGORITHMS:
            raise ValueError(f"must be some of {sorted(JWT_ALGORITHMS)}")
        return value

    @field_validator("group_teams", mode="before")
    @classmethod
    def _one_team(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {group: [teams] if isinstance(teams, str) else teams
                    for group, teams in value.items()}  # fmt: skip
        return value

    @model_validator(mode="after")
    def _one_source_of_keys(self) -> Self:
        if (self.jwks_url is None) == (self.public_key_file is None):
            raise ValueError("give its keys as jwks_url or public_key_file, one of the two")
        return self


class FileSettings(PydanticBaseSettingsSource):
    """`FLOORMESH_<NAME>_FILE`: a setting read from the file it names (its content, less
    the line end)."""

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        variable = f"{PREFIX}{field_name.upper()}"
        path = os.environ.get(f"{variable}_FILE")
        if path is None:
            return None, field_name, False
        if variable in os.environ:
            raise SettingsError(f"set {variable} or {variable}_FILE, not both")
        try:
            value: Any = Path(path).read_text(encoding="utf-8").rstrip("\r\n")
        except OSError as error:
            raise SettingsError(f"{variable}_FILE: {error}") from None
        if self.field_is_complex(field):
            value = self.decode_complex_value(field_name, field, value)
        return value, field_name, False

    def __call__(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for name, field in self.settings_cls.model_fields.items():
            value, key, _ = self.get_field_value(field, name)
            if value is not None:
                found[key] = value
        return found


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=PREFIX, extra="ignore")

    env: Literal["development", "production"] = "development"
    """`production` (the production image's) refuses to start while a setting is unsafe:
    see `production_problems`. It also sends HSTS and turns GraphiQL off by default."""

    public_url: str | None = None
    """Where people open FloorMesh, e.g. `https://floormesh.example.com`: the reverse
    proxy's address. Its origin may use the session (WebSocket), and it decides HSTS."""

    embed_origins: Annotated[tuple[str, ...], NoDecode] = ("*",)
    """Origins whose pages may show share links in a frame (comma-separated, `*` for
    any: a link is read-only, and its token is its secret). The rest of the client is
    never framed by other sites."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        files = FileSettings(settings_cls)
        return init_settings, env_settings, files, dotenv_settings, file_secret_settings

    connectors_file: Path | None = None
    """YAML file declaring the connector instances to run (see `floormesh.connectors.manager`)."""

    shifts_file: Path | None = None
    """YAML file of the site's shifts and planned stops, by place (`floormesh.core.shifts`)."""

    energy_file: Path | None = None
    """YAML file of the site's energy indicators (`floormesh.energy.indicators`, ADR-0048)."""

    alarms_file: Path | None = None
    """YAML file of the alarms' notification channels and escalation (`floormesh.alarms.config`)."""

    attendance_max_presence: Duration = timedelta(hours=16)
    """How long a clock-in counts with no clock-out (a shift, and then some): past it,
    the person is no longer counted present, nor in a roll call."""

    # --- persistence ---------------------------------------------------------------

    database_url: SecretStr | None = None
    """PostgreSQL URL, e.g. `postgresql+asyncpg://user:password@host:5432/floormesh`.

    Without it the backend still runs, with position history kept in memory and
    without sign-in.
    """

    database_password: SecretStr | None = None
    """The database's password, apart from its URL (whose own it replaces): the URL is
    then no secret, and the password can come from a file (`FLOORMESH_DATABASE_PASSWORD_FILE`)."""

    assets_backend: Literal["filesystem", "s3"] = "filesystem"
    assets_path: Path = Path("data/assets")
    """Root directory of the filesystem asset backend."""

    s3_endpoint: str | None = None
    """S3-compatible endpoint, e.g. `http://rustfs:9000`; unset for AWS S3."""

    s3_bucket: str = "floormesh"
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None

    # --- authentication ------------------------------------------------------------

    auth_login_field: Literal["username", "email"] = "username"
    """Sign in with the username (default; what directory services such as LDAP use)
    or with the e-mail address."""

    cookie_secure: bool = True
    """Send the session cookie over HTTPS only. Disable for plain-HTTP development."""

    session_idle_timeout: Duration = timedelta(hours=12)
    session_max_age: Duration = timedelta(days=7)
    login_max_failures: int = 10
    """Failed sign-ins per account and per client address before a temporary lock."""

    login_failure_window: Duration = timedelta(minutes=15)

    auth_local_sign_in: Literal["everyone", "administrators"] = "everyone"
    """Who may sign in with a password. `administrators`: everyone else signs in through
    an identity provider, and administrators keep a way in when it is down."""

    log_format: Literal["console", "json"] | None = None
    """`json` (one object per line, for a log collector) or `console`; by default `json`
    in production, `console` otherwise."""

    log_level: Literal["debug", "info", "warning", "error"] = "info"

    metrics_token: SecretStr | None = None
    """`GET /metrics` answers `Authorization: Bearer <this>` (Prometheus's
    `authorization: {credentials_file: ...}`). Without it, and without `metrics_public`,
    there is no `/metrics`."""

    metrics_public: bool = False
    """`/metrics` without a token: only where nothing untrusted reaches the server."""

    oidc_providers: tuple[OidcProviderSettings, ...] = ()
    """Identity providers people may sign in with, as a JSON list; they hold client
    secrets, so better from a file: `FLOORMESH_OIDC_PROVIDERS_FILE`."""

    jwt_issuers: tuple[JwtIssuerSettings, ...] = ()
    """Services whose signed access tokens are accepted as `Authorization: Bearer`, as a
    JSON list (ADR 0034)."""

    bootstrap_admin_username: str = "admin"
    """Administrator created on the first start, when there are no users yet."""

    bootstrap_admin_password: SecretStr = SecretStr(DEFAULT_ADMIN_PASSWORD)
    """Password of that first administrator. Change the default right after installing."""

    bootstrap_admin_email: str | None = "admin@floormesh.local"
    widgets_dir: Path | None = None
    """Directory of widget packages (one sub-directory each), next to the built-in ones."""

    max_upload_mb: int = 100
    """Largest source file accepted for a map, in MiB: a plant's whole CAD drawing can be
    past 50."""

    build_workers: int = Field(default=1, ge=0)
    """Heavy jobs on maps' drawings (analyses, estimates, builds) at once, each in a process
    of its own; the others wait their turn (ADR-0061). 0 runs them in the backend's own
    process, unbounded: for tests."""

    build_timeout: Duration = timedelta(minutes=10)
    """How long such a job may take before it is stopped."""

    build_memory_mb: int = Field(default=4096, ge=0)
    """The memory a job's process may take, in MiB; 0 sets no limit."""

    demo_site_dir: Path | None = None
    """With `demo_seed`: a site directory published as a demo map on start (with the views in
    its `views/` folder)."""

    demo_seed: bool = False
    """Also create the demo users `editor` and `viewer` (same password as the first
    administrator) with the teams `Editors` and `Viewers`. For demos only."""

    graphql_ide: bool = True
    """Serve the GraphiQL explorer at `GET /graphql`."""

    mcp_enabled: bool = True
    """Serve the MCP server at `/mcp`, for agents holding an API token (ADR-0060)."""

    mcp_calls_a_minute: int = Field(default=120, ge=1)
    """Tool calls an agent may make in a minute, by the account its token acts as."""

    mcp_publish: bool = False
    """Let agents publish a map's draft (`publish_draft`); off, a person publishes it."""

    agent_url: str | None = None
    """The agent service (ADR-0071, docs/agent.md), as the backend reaches it
    (`http://agent:8100`): the Agent of map editors and live views is off without it."""

    agent_secret: SecretStr | None = None
    """Shared with the agent service, which opens conversations for the backend only."""

    agent_mcp_url: str = "http://backend:8000/mcp"
    """FloorMesh's MCP server as the agent service reaches it."""

    agent_model: Annotated[str, Field(min_length=1, max_length=64)] = "claude-opus-5-5"
    """The model the agent runs."""

    agent_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    """How hard the model thinks before it answers and acts."""

    agent_max_turns: int = Field(default=40, ge=1, le=1_000)
    """Tool calls and answers one message may take."""

    agent_max_budget_usd: float = Field(default=5.0, gt=0)
    """What a conversation may cost, in dollars, as the agent estimates it: then it stops."""

    agent_max_conversations: int = Field(default=4, ge=1)
    """Conversations with a session open in the agent service at once, in all: as many as
    it holds (`FLOORMESH_AGENT_SESSIONS` there)."""

    agent_per_person: int = Field(default=1, ge=1)
    """Conversations with a session open at once, for each person."""

    agent_idle: Duration = timedelta(minutes=30)
    """How long a conversation keeps its session once no editor shows it: then its token
    is revoked, and its next message resumes the session."""

    agent_turn_timeout: Duration = timedelta(minutes=30)
    """How long a turn may take before it is stopped."""

    agent_history: Duration = timedelta(days=30)
    """How long conversations are kept after their last message."""

    agent_publish: bool = True
    """Let the agent in a map's editor publish the draft, as the person it acts for may
    (ADR-0071); `mcp_publish` is for other agents."""

    agent_views: bool = True
    """The agent in live views (ADR-0072), where the agent is on: off, it is in map
    editors only, and no view's data reaches it."""

    agent_actions: bool = True
    """The agent in a live view proposes actions, carried out once the person says yes
    (ADR-0073): off, it only reads there."""

    agent_proposal_wait: Duration = timedelta(minutes=2)
    """How long a proposal waits for the person's answer."""

    mcp_render: bool = True
    """Let agents have images of floors (`render_floor`); off where no plan may reach a
    model as a picture."""

    docs_dir: Path | None = None
    """FloorMesh's guides (`docs/` of the repository, the image's `/opt/floormesh/docs`):
    the web client's help shows them all, with the decisions (`adr/`), and the MCP server
    gives agents those on maps, the editor and CAD plans."""

    trusted_proxies: str = "127.0.0.1"
    """Addresses whose `X-Forwarded-For` and `X-Forwarded-Proto` `floormesh serve` believes
    (comma-separated, or `*`): the reverse proxy's. Sign-in throttling and the WebSocket's
    limits go by the client's address."""

    web_dir: Path | None = None
    """The web client, built (`frontend/dist`): served at `/`, its pages falling back to
    `index.html`. Unset, the backend serves the API only (in development, Vite serves the
    client)."""

    # --- history (ADR-0023) ---------------------------------------------------------

    history_positions_every: Duration = timedelta(seconds=1)
    """A moving entity's position is kept at most this often (the replay interpolates)."""

    history_positions_retention: Duration = timedelta(days=30)
    history_states_retention: Duration = timedelta(days=90)
    history_events_retention: Duration = timedelta(days=90)
    history_totals_retention: Duration = timedelta(days=1095)
    """Counters' growth by the hour (ADR-0048): kept for years, to compare with a baseline."""

    history_kinds_retention: dict[str, Duration] = {"person": timedelta(days=7)}
    """Kinds kept for less time than their tables say, as JSON: `{"person": "7d"}`."""

    capacity_check: bool = True
    """Measure at start what the server can carry on this machine (ADR-0033): about a second,
    before the connectors start."""

    history_backfill: Duration = timedelta(0)
    """At the first start (no history yet), the simulators make up this much of the past, so
    that replays, heatmaps and analyses have something to show. For demos."""

    history_totals_backfill: Duration = timedelta(0)
    """At the first start, this much of the hourly totals of the simulators' meters and
    benches is made up (ADR-0048), so that a baseline has a year to compare with. For demos."""

    def history_retention(self) -> HistoryRetention:
        return HistoryRetention(
            positions=self.history_positions_retention,
            states=self.history_states_retention,
            events=self.history_events_retention,
            totals=self.history_totals_retention,
            kinds=dict(self.history_kinds_retention),
        )

    # --- live updates (WebSocket) --------------------------------------------------

    secret_key: SecretStr | None = None
    """Server secret for keyed hashes, such as people's pseudonyms in anonymized views.
    Without it a random one is made at every start, so pseudonyms change on restart."""

    ws_tick: Duration = timedelta(milliseconds=100)
    """How often changes are gathered and sent to subscribers."""

    ws_revalidate_interval: Duration = timedelta(seconds=30)
    """How often each subscriber's session and access are checked again."""

    ws_max_connections_per_share: int = 50
    ws_max_connections_per_user: int = 20
    ws_subscribe_rate: int = 30
    """WebSocket connections per client address and minute."""

    ws_max_sessions: int = Field(default=0, ge=0)
    """Live views open at once, in all; 0: no fixed limit. Past its capacity the server
    refuses new ones anyway while it has more work than time (ADR-0033)."""

    ws_compression: bool = True
    """Compress live messages (permessage-deflate) for the browsers that ask, as they all
    do: a fifth of the traffic, but each session compresses every message for itself. Off
    for wall screens on the plant's network, where the CPU is worth more than the bytes.
    `floormesh serve` passes it to uvicorn; the capacity measure counts it."""

    allowed_origins: Annotated[tuple[str, ...], NoDecode] = ()
    """Origins, besides the backend's own, trusted to embed FloorMesh (comma-separated,
    e.g. `https://intranet.example.com`; ADR-0035): their pages may frame the web
    client's, call the API with the person's session (CORS), and use it on `/ws`."""

    @property
    def trusted_origins(self) -> tuple[str, ...]:
        """`allowed_origins` and the public URL's."""
        public = (self.public_url,) if self.public_url else ()
        return (*self.allowed_origins, *public)

    def production_problems(self) -> list[str]:
        """What makes these settings unsafe outside development."""
        problems = []
        if not self.public_url:
            problems.append("FLOORMESH_PUBLIC_URL is not set (where people open FloorMesh)")
        elif self.public_url.startswith("http://") and self.cookie_secure:
            problems.append(
                "FLOORMESH_PUBLIC_URL is plain HTTP, and sessions need HTTPS: put FloorMesh"
                " behind HTTPS, or set FLOORMESH_COOKIE_SECURE=false for a trusted network"
            )
        secret = self.secret_key.get_secret_value() if self.secret_key else ""
        if len(secret) < MIN_SECRET_KEY:
            problems.append(f"FLOORMESH_SECRET_KEY is missing or shorter than {MIN_SECRET_KEY}")
        for name, value in (
            ("FLOORMESH_SECRET_KEY", self.secret_key),
            ("FLOORMESH_S3_SECRET_KEY", self.s3_secret_key),
            ("the database password", self._database_secret()),
        ):
            if value is not None and value.get_secret_value() in DEVELOPMENT_SECRETS:
                problems.append(f"{name} is a development default")
        if self.demo_seed or self.demo_site_dir is not None:
            problems.append("the demo is on (FLOORMESH_DEMO_SEED, FLOORMESH_DEMO_SITE_DIR)")
        agent = self.agent_secret.get_secret_value() if self.agent_secret else ""
        if self.agent_url and (len(agent) < MIN_SECRET_KEY or agent in DEVELOPMENT_SECRETS):
            problems.append(
                f"FLOORMESH_AGENT_SECRET is a development default or shorter than {MIN_SECRET_KEY}"
            )
        problems.extend(
            f"the identity provider {p.name!r} is not reached over HTTPS ({url})"
            for p in self.oidc_providers
            for url in (p.issuer, p.discovery_url)
            if url is not None and not url.startswith("https://")
        )
        problems.extend(
            f"the JWT issuer {i.name!r} has its keys read over plain HTTP ({i.jwks_url})"
            for i in self.jwt_issuers
            if i.jwks_url is not None and not i.jwks_url.startswith("https://")
        )
        problems.extend(
            f"the JWT issuer {i.name!r} gets passwords over plain HTTP ({i.login.url})"
            for i in self.jwt_issuers
            if i.login is not None and not i.login.url.startswith("https://")
        )
        return problems

    def _database_secret(self) -> SecretStr | None:
        if self.database_url is None:
            return None
        password = make_url(self.database_url.get_secret_value()).password
        return SecretStr(password) if password else None

    @field_validator("public_url")
    @classmethod
    def _public_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        url = make_url_parts(value)
        if url is None:
            raise ValueError("must be http(s)://host[:port], without a path")
        return url

    @field_validator("allowed_origins", "embed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            return tuple(
                origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()
            )
        return value

    @field_validator("oidc_providers")
    @classmethod
    def _provider_names(
        cls, value: tuple[OidcProviderSettings, ...]
    ) -> tuple[OidcProviderSettings, ...]:
        names = [provider.name for provider in value]
        if len(set(names)) != len(names):
            raise ValueError("provider names must be different")
        if "local" in names:
            raise ValueError("'local' is the password sign-in's name")
        return value

    @field_validator("jwt_issuers")
    @classmethod
    def _issuer_names(cls, value: tuple[JwtIssuerSettings, ...]) -> tuple[JwtIssuerSettings, ...]:
        names = [issuer.name for issuer in value]
        if len(set(names)) != len(names):
            raise ValueError("issuer names must be different")
        if "local" in names:
            raise ValueError("'local' is the password sign-in's name")
        if len({issuer.issuer for issuer in value}) != len(value):
            raise ValueError("two issuers with the same `issuer`: tokens could not tell them apart")
        return value

    @model_validator(mode="after")
    def _identity_names(self) -> Self:
        """Identities are kept by provider name: an issuer's must not be a provider's."""
        shared = {p.name for p in self.oidc_providers} & {i.name for i in self.jwt_issuers}
        if shared:
            raise ValueError(f"both an identity provider's and a JWT issuer's: {sorted(shared)}")
        return self

    @field_validator("ws_tick", "ws_revalidate_interval")
    @classmethod
    def _positive(cls, value: timedelta) -> timedelta:
        if value <= timedelta(0):
            raise ValueError("must be positive")
        return value

    @model_validator(mode="after")
    def _someone_signs_in(self) -> Self:
        delegated = any(issuer.login is not None for issuer in self.jwt_issuers)
        if self.auth_local_sign_in == "administrators" and not (self.oidc_providers or delegated):
            raise ValueError(
                "FLOORMESH_AUTH_LOCAL_SIGN_IN=administrators needs an identity provider"
                " (FLOORMESH_OIDC_PROVIDERS) or an issuer's login for everyone else"
            )
        return self

    @property
    def log_output(self) -> Literal["console", "json"]:
        if self.log_format is not None:
            return self.log_format
        return "json" if self.env == "production" else "console"

    @model_validator(mode="after")
    def _production_defaults(self) -> Self:
        if self.env == "production" and "graphql_ide" not in self.model_fields_set:
            self.graphql_ide = False  # its page loads scripts from elsewhere
        return self

    @model_validator(mode="after")
    def _agent(self) -> Self:
        if self.agent_url is not None and not self.agent_url.strip():
            self.agent_url = None  # FLOORMESH_AGENT_URL= in a compose file
        if self.agent_url is not None:
            if urlsplit(self.agent_url).scheme not in ("http", "https"):
                raise ValueError("FLOORMESH_AGENT_URL is the agent service's http(s) URL")
            if self.agent_secret is None or not self.agent_secret.get_secret_value():
                raise ValueError("FLOORMESH_AGENT_URL needs FLOORMESH_AGENT_SECRET")
        return self

    @model_validator(mode="after")
    def _database_password(self) -> Self:
        if self.database_password is not None and self.database_url is not None:
            url = make_url(self.database_url.get_secret_value()).set(
                password=self.database_password.get_secret_value()
            )
            self.database_url = SecretStr(url.render_as_string(hide_password=False))
        return self


def make_url_parts(value: str) -> str | None:
    """`scheme://host[:port]` of an http(s) URL without a path (a trailing `/` dropped)."""
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    return f"{parts.scheme}://{parts.netloc}"

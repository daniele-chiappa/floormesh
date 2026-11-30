"""Auth-related shapes exposed by the API (part of the shared contracts)."""

import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from floormesh.core.model import ContractModel

type LoginField = Literal["username", "email"]
type AccessLevel = Literal["read", "write", "admin"]


class IdentityProvider(ContractModel):
    """An identity provider people may sign in with (OpenID Connect, ADR 0030)."""

    name: str
    """In its URLs: the sign-in starts at `/api/auth/oidc/{name}/start?next=...`."""

    label: str
    """What its button says: *Sign in with {label}*."""


class AuthConfig(ContractModel):
    """What the login form needs to know. Public."""

    login_field: LoginField
    """Whether users sign in with their username or their e-mail address."""

    providers: tuple[str, ...]
    """Enabled password sign-in methods, e.g. `["local"]`, and issuers' (`intranet`)."""

    password_delegates: tuple[IdentityProvider, ...] = ()
    """Issuers whose accounts sign in on the password form too (ADR 0034): what the form
    calls them."""

    identity_providers: tuple[IdentityProvider, ...] = ()
    local_sign_in: Literal["everyone", "administrators"] = "everyone"
    """Who may use the password form: `administrators` when everyone else signs in
    through an identity provider."""

    trusted_origins: tuple[str, ...] = ()
    """Origins whose pages may embed FloorMesh (ADR-0035): an embedded client talks with
    its host page only when the host's origin is one of these."""


class TeamRef(ContractModel):
    id: uuid.UUID
    name: str


Locale = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")]
"""A language tag the interface may speak (`en`, `it`, `pt-BR`): which ones it does is the
web client's (ADR-0074)."""


class CurrentUser(ContractModel):
    """The signed-in user, as returned by `GET /api/auth/me`.

    The UI uses it to show or hide actions; the server checks every request anyway.
    """

    id: uuid.UUID
    username: str
    email: str | None
    display_name: str
    is_admin: bool
    can_create_maps: bool
    """May create maps (`maps:create`)."""

    can_create_views: bool
    """May create views (`views:create`)."""

    can_manage_alarms: bool = False
    """May write the alarm rules (`alarms:manage`, ADR-0027)."""

    can_manage_connectors: bool = False
    """May write the connector instances (`connectors:manage`, ADR-0032)."""

    can_manage_integrations: bool = False
    """May write and try the HTTP integrations (`integrations:manage`, ADR-0036)."""

    can_manage_people: bool = False
    """May read and write the registry of people (`people:manage`, ADR-0041)."""

    password_change_required: bool = False
    """Must choose a new password before anything else: the server refuses the rest."""

    has_password: bool = True
    """False for users who sign in through an identity provider only."""

    locale: Locale | None = None
    """The language the user chose for the interface (ADR-0074); `None`: the browser's,
    which the interface then speaks without keeping it for them."""

    agent: bool = False
    """Whether this instance runs the agent (ADR-0071): whoever may edit a map may ask it,
    starting with a map that has no floor yet."""

    teams: tuple[TeamRef, ...]


class SessionInfo(ContractModel):
    """Who the session is, if anyone: for a client to know whether to sign in, without an
    error when no one is (`GET /api/auth/session`)."""

    user: CurrentUser | None


class TokenSessionInfo(ContractModel):
    """A session made from an external issuer's token (`POST /api/auth/token-exchange`,
    ADR 0034), or renewed by a newer one."""

    user: CurrentUser
    expires_at: datetime
    """When it ends unless a newer token renews it: exchange one before then."""

    renewed: bool
    """The browser's session was kept, ending later (the same cookie, lasting longer)."""


class UserInfo(ContractModel):
    """A user as seen by instance administrators."""

    id: uuid.UUID
    username: str
    email: str | None
    display_name: str
    is_admin: bool
    is_active: bool
    has_password: bool
    password_change_required: bool = False
    identity_providers: tuple[str, ...] = ()
    """The identity providers the user signs in through (ADR 0030)."""

    is_service: bool = False
    """A service account: what an API token acts as (ADR 0031)."""

    created_at: datetime
    last_login_at: datetime | None
    teams: tuple[TeamRef, ...]


class UserRef(ContractModel):
    id: uuid.UUID
    username: str
    display_name: str


class ResourceRef(ContractModel):
    type: Literal["map", "view"]
    id: uuid.UUID


class IdentitySourceInfo(ContractModel):
    """Where people sign in from besides FloorMesh's passwords, and the teams its groups
    make: from the configuration, so read-only (ADR 0030, ADR 0034). Administrators only."""

    name: str
    """As in the users' identities (`UserInfo.identity_providers`)."""

    kind: Literal["oidc", "jwt"]
    """An OpenID Connect provider, or an issuer of access tokens."""

    label: str | None
    """Its sign-in button's (`oidc`) or its accounts' on the form (`jwt` with a login)."""

    groups_claim: str
    group_teams: dict[str, tuple[str, ...]]
    """Groups → teams: at every sign-in (or first use of a token), members join the teams
    of their groups and leave the others named here."""

    admin_groups: tuple[str, ...]
    missing_teams: tuple[str, ...]
    """Teams `group_teams` names that do not exist: create them, or fix the name."""


class TeamInfo(ContractModel):
    id: uuid.UUID
    name: str
    description: str | None
    access: AccessLevel
    includes_all: bool
    permissions: tuple[str, ...]
    members: tuple[UserRef, ...]
    resources: tuple[ResourceRef, ...]


# --- request bodies (exported in validation mode: defaulted fields are optional) ---

Password = Annotated[str, StringConstraints(min_length=1, max_length=1024)]


class LoginRequest(ContractModel):
    identifier: Annotated[str, StringConstraints(min_length=1, max_length=320)]
    """Username or e-mail address, depending on `AuthConfig.login_field`."""

    password: Password


class LocaleChoice(ContractModel):
    """The language a user chooses for the interface; `null` goes back to the browser's."""

    locale: Locale | None


class PasswordChange(ContractModel):
    current_password: Password
    new_password: Password


class PasswordReset(ContractModel):
    password: Password


class UserCreate(ContractModel):
    username: str
    password: Password | None = None
    """Omit for users who only sign in through an identity provider."""

    display_name: str | None = None
    email: str | None = None
    is_admin: bool = False


class _PartialUpdate(ContractModel):
    """Only the fields present are changed; `null` is allowed only where documented."""

    _nullable: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _no_null_for_required(self) -> Self:
        for name in self.model_fields_set - self._nullable:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class UserUpdate(_PartialUpdate):
    _nullable: ClassVar[frozenset[str]] = frozenset({"email"})

    display_name: str | None = None
    email: str | None = None
    """`null` removes the address."""

    is_admin: bool | None = None
    is_active: bool | None = None
    """Deactivating a user also ends their sessions."""


class TeamCreate(ContractModel):
    name: str
    access: AccessLevel
    includes_all: bool = False
    permissions: tuple[str, ...] = ()
    description: str | None = None


class TeamUpdate(_PartialUpdate):
    _nullable: ClassVar[frozenset[str]] = frozenset({"description"})

    name: str | None = None
    access: AccessLevel | None = None
    includes_all: bool | None = None
    permissions: tuple[str, ...] | None = Field(default=None)
    description: str | None = None


type ApiTokenAccess = Literal["read", "write"]
type Permission = Literal[
    "persons:full",
    "entities:move",
    "entities:operate",
    "links:edit",
    "widgets:manage",
    "alarms:ack",
    "alarms:shelve",
    "alarms:manage",
    "evacuation:call",
    "connectors:manage",
    "integrations:manage",
    "locations:write",
    "people:manage",
    "assignments:edit",
    "connectors:push",
    "maps:create",
    "views:create",
]
"""A team's or a token's extra permissions (`floormesh.auth.access.KNOWN_PERMISSIONS`);
a token's never `maps:create` nor `views:create`."""


class ApiTokenInfo(ContractModel):
    """An API token as administrators see it (ADR 0031); never its secret."""

    id: uuid.UUID
    name: str
    prefix: str
    """The secret's first characters, to tell tokens apart."""

    access: ApiTokenAccess
    includes_all: bool
    resources: tuple[ResourceRef, ...]
    permissions: tuple[Permission, ...]
    account: UserRef
    """The service account the token acts as (in the audit log, for instance)."""

    created_by: UserRef | None
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiTokenCreate(ContractModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    access: ApiTokenAccess = "read"
    includes_all: bool = False
    """Every map and view; else only `resources`."""

    resources: tuple[ResourceRef, ...] = ()
    permissions: tuple[Permission, ...] = ()
    expires_at: datetime | None = None
    """None: until it is revoked."""


class ApiTokenCreated(ContractModel):
    token: ApiTokenInfo
    secret: str
    """`Authorization: Bearer <secret>`. Shown this once: only its hash is kept."""

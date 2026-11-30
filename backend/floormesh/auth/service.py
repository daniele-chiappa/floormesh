"""Signing in and out, and turning a session cookie into a principal."""

import asyncio
import hashlib
import uuid
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal

import structlog

from floormesh.agent.tokens import AgentTokens, is_agent_token
from floormesh.auth.access import (
    Principal,
    can_create_maps,
    can_create_views,
    can_manage_alarms,
    can_manage_connectors,
    can_manage_integrations,
    can_manage_people,
)
from floormesh.auth.delegated import (
    CredentialsRefusedError,
    DelegatedLogin,
    IssuerThrottledError,
    LoginUnavailableError,
)
from floormesh.auth.directory import Directory
from floormesh.auth.issuers import (
    Bearer,
    IssuerUnavailableError,
    JwtIssuer,
    JwtIssuers,
    TokenRejectedError,
    looks_like_jwt,
)
from floormesh.auth.models import (
    AuthConfig,
    CurrentUser,
    IdentityProvider,
    IdentitySourceInfo,
    LoginField,
    TeamRef,
    UserInfo,
)
from floormesh.auth.oidc import (
    Identity,
    OidcError,
    OidcProvider,
    ProviderUnavailableError,
    SignIn,
    SignIns,
    username_for,
)
from floormesh.auth.passwords import verify_password
from floormesh.auth.providers import PasswordProvider
from floormesh.auth.sessions import SessionStore
from floormesh.auth.throttle import LoginThrottle, LoginThrottledError
from floormesh.auth.tokens import TokenStore, is_api_token
from floormesh.core.types import utc_now

log = structlog.get_logger(__name__)

MAX_BEARERS: Final = 10_000
"""External tokens whose user is kept until they expire; past it, the oldest go."""

type IdentitySource = OidcProvider | JwtIssuer
"""Who vouches for an identity: an identity provider, or an issuer of tokens."""


class LoginRejectedError(Exception):
    """Wrong identifier or password. Deliberately says nothing more."""

    def __init__(self) -> None:
        super().__init__("invalid credentials")


type SignInFailure = Literal["failed", "cancelled", "inactive", "unavailable"]


class SignInFailedError(Exception):
    """A sign-in through an identity provider failed: `reason` is what the sign-in page
    is told; what went wrong is in the log."""

    def __init__(self, reason: SignInFailure) -> None:
        super().__init__(reason)
        self.reason: SignInFailure = reason


@dataclass(frozen=True, slots=True)
class LoginResult:
    token: str
    user: CurrentUser


@dataclass(frozen=True, slots=True)
class TokenSession:
    """A session made from an external token, or renewed by a newer one (ADR 0034)."""

    token: str
    user: CurrentUser
    expires_at: datetime
    renewed: bool
    """The browser's session was kept, ending later: the same token."""


class AuthService:
    def __init__(
        self,
        *,
        directory: Directory,
        sessions: SessionStore,
        providers: list[PasswordProvider],
        throttle: LoginThrottle,
        login_field: LoginField,
        identity_providers: Sequence[OidcProvider] = (),
        sign_ins: SignIns | None = None,
        local_sign_in: Literal["everyone", "administrators"] = "everyone",
        tokens: TokenStore | None = None,
        issuers: JwtIssuers | None = None,
        delegates: Sequence[DelegatedLogin] = (),
        agents: AgentTokens | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.directory = directory
        self.sessions = sessions
        self.providers = providers
        self.throttle = throttle
        self.login_field = login_field
        self.identity_providers = {provider.name: provider for provider in identity_providers}
        self.sign_ins = sign_ins or SignIns()
        self.local_sign_in: Literal["everyone", "administrators"] = local_sign_in
        self.tokens = tokens
        """API tokens (ADR 0031): their bearers are principals too."""
        self.issuers = issuers
        """External issuers of JWTs (ADR 0034): their tokens' bearers are principals too."""
        self.delegates = tuple(delegates)
        """Issuers whose accounts sign in on the password form too (ADR 0034)."""
        self.agents = agents
        """The agent's delegated tokens (ADR-0071): good on `/mcp` only (`agent_principal`)."""
        self._clock = clock
        self._bearers: OrderedDict[str, tuple[uuid.UUID, datetime]] = OrderedDict()
        """The user of each external token seen, by its hash, until it expires."""
        self._first_sight = asyncio.Lock()
        """A page fires several requests with a new token at once: one makes its user."""
        self._exchanged: OrderedDict[str, datetime] = OrderedDict()
        """The tokens exchanged for a session (issuer and `jti`), until they expire."""

    def config(self) -> AuthConfig:
        return AuthConfig(
            login_field=self.login_field,
            providers=(
                *(p.name for p in self.providers),
                *(d.name for d in self.delegates),
            ),
            password_delegates=tuple(
                IdentityProvider(name=d.name, label=d.label) for d in self.delegates
            ),
            identity_providers=tuple(
                IdentityProvider(name=p.name, label=p.label)
                for p in self.identity_providers.values()
            ),
            local_sign_in=self.local_sign_in,
        )

    async def identity_sources(self) -> list[IdentitySourceInfo]:
        """The providers and issuers, with the teams their groups make (ADR 0030, 0034)."""
        teams = {team.name for team in await self.directory.list_teams()}
        sources: list[tuple[str, Literal["oidc", "jwt"], str | None, Any]] = [
            (p.name, "oidc", p.label, p.settings) for p in self.identity_providers.values()
        ]
        if self.issuers is not None:
            sources += [
                (i.name, "jwt", i.settings.login.label if i.settings.login else None, i.settings)
                for i in self.issuers
            ]
        return [
            IdentitySourceInfo(
                name=name,
                kind=kind,
                label=label,
                groups_claim=settings.groups_claim,
                group_teams=dict(settings.group_teams),
                admin_groups=tuple(settings.admin_groups),
                missing_teams=tuple(
                    sorted({t for ts in settings.group_teams.values() for t in ts} - teams)
                ),
            )
            for name, kind, label, settings in sources
        ]

    async def login(
        self,
        identifier: str,
        password: str,
        *,
        client: str | None = None,
        user_agent: str | None = None,
    ) -> LoginResult:
        account_key = f"account:{identifier.strip().lower()}"
        keys = [account_key] + ([f"client:{client}"] if client else [])
        self.throttle.check(keys)
        for provider in self.providers:
            authenticated = await provider.authenticate(identifier, password)
            if authenticated is None:
                continue
            principal = await self.directory.principal(authenticated.user_id)
            if principal is None:
                continue
            self.throttle.succeeded(account_key)
            token = await self.sessions.create(principal.user_id, user_agent)
            log.info("signed in", user=principal.username, provider=authenticated.provider)
            return LoginResult(token=token, user=current_user(principal))
        unavailable = False
        for delegate in self.delegates:
            try:
                bearer = await delegate.sign_in(identifier, password)
            except CredentialsRefusedError:
                continue
            except IssuerThrottledError as error:
                # The issuer's own limit, before the directory locks the account: not
                # one more failure here.
                raise LoginThrottledError(error.retry_after) from None
            except LoginUnavailableError as error:
                log.warning("delegated sign-in unavailable", issuer=delegate.name, error=str(error))
                unavailable = True
                continue
            async with self._first_sight:
                user_id = await self._bearer_user(bearer)
            if user_id is None:
                continue
            self.throttle.succeeded(account_key)
            until = self._clock() + timedelta(seconds=delegate.settings.max_age)
            token = await self.sessions.create(user_id, user_agent, until=until)
            log.info("signed in", user_id=str(user_id), provider=delegate.name)
            return await self._login_result(token, user_id)
        if unavailable:
            raise LoginUnavailableError("an issuer could not be asked: the password is unknown")
        self.throttle.failed(keys)
        log.info("sign-in refused", identifier=identifier[:64], client=client)
        raise LoginRejectedError

    async def _login_result(self, token: str, user_id: uuid.UUID) -> LoginResult:
        principal = await self.directory.principal(user_id)
        if principal is None:
            raise LoginRejectedError
        return LoginResult(token=token, user=current_user(principal))

    async def begin_sign_in(
        self, provider: str, redirect_uri: str, next_path: str
    ) -> tuple[str, str]:
        """Where to send the browser to sign in at an identity provider, and the state
        to bind to that browser. `KeyError` for an unknown provider."""
        identity_provider = self.identity_providers[provider]
        state, sign_in = self.sign_ins.begin(provider, redirect_uri, next_path)
        try:
            return await identity_provider.authorization_url(state, sign_in), state
        except OidcError as error:
            self.sign_ins.take(state)
            log.warning("identity provider unavailable", provider=provider, error=str(error))
            raise SignInFailedError("unavailable") from None

    async def complete_sign_in(
        self, sign_in: SignIn, code: str, *, user_agent: str | None = None
    ) -> LoginResult:
        """The session of whom the provider's callback code stands for: the user of that
        identity, linked or created at its first sign-in (ADR 0030)."""
        provider = self.identity_providers[sign_in.provider]
        try:
            identity = await provider.complete(code, sign_in)
        except ProviderUnavailableError as error:
            log.warning("identity provider unavailable", provider=provider.name, error=str(error))
            raise SignInFailedError("unavailable") from None
        except OidcError as error:
            log.warning("sign-in refused", provider=provider.name, reason=str(error))
            raise SignInFailedError("failed") from None
        user_id = await self._identity_user(provider, identity)
        if await self.directory.principal(user_id) is None:
            log.info("sign-in refused: deactivated", provider=provider.name, user_id=str(user_id))
            raise SignInFailedError("inactive")
        await self._sync_groups(provider, identity, user_id)
        await self.directory.record_identity_login(
            user_id,
            identity.provider,
            identity.subject,
            display_name=identity.display_name,
            email=identity.email,
        )
        principal = await self.directory.principal(user_id)
        if principal is None:
            raise SignInFailedError("inactive")
        token = await self.sessions.create(principal.user_id, user_agent)
        log.info("signed in", user=principal.username, provider=provider.name)
        return LoginResult(token=token, user=current_user(principal))

    async def _sync_groups(
        self, provider: IdentitySource, identity: Identity, user_id: uuid.UUID
    ) -> None:
        """The teams, and whether an administrator, as the provider's groups say."""
        settings = provider.settings
        if not settings.group_teams and not settings.admin_groups:
            return
        groups = identity.groups(settings.groups_claim)
        if groups is None:
            log.warning(
                "the token has no groups claim: the user is in none of the provider's groups",
                provider=provider.name,
                claim=settings.groups_claim,
            )
            groups = frozenset()
        if settings.group_teams:
            missing = await self.directory.sync_identity_teams(
                user_id,
                synced={team for teams in settings.group_teams.values() for team in teams},
                wanted={team for group in groups for team in settings.group_teams.get(group, ())},
                provider=provider.name,
            )
            if missing:
                log.warning("group_teams names teams that do not exist", provider=provider.name,
                            teams=missing)  # fmt: skip
        if settings.admin_groups:
            await self.directory.sync_identity_admin(
                user_id, bool(groups & set(settings.admin_groups)), provider=provider.name
            )

    async def _identity_user(self, provider: IdentitySource, identity: Identity) -> uuid.UUID:
        user = await self.directory.identity_user(identity.provider, identity.subject)
        if user is not None:
            return user.id
        settings = provider.settings
        existing = None
        if settings.link_existing == "username" and (
            name := identity.claim(settings.username_claim)
        ):
            existing = await self.directory.find_user("username", name)
        elif settings.link_existing == "email" and identity.email and identity.email_verified:
            existing = await self.directory.find_user("email", identity.email)
        if existing is not None and not existing.is_admin and not existing.is_service:
            await self.directory.link_identity(existing.id, identity.provider, identity.subject)
            log.info("identity linked", provider=provider.name, user=existing.username)
            return existing.id
        user_id = await self.directory.create_identity_user(
            provider=identity.provider,
            subject=identity.subject,
            username=username_for(identity, settings.username_claim),
            display_name=identity.display_name or "",
            email=identity.email,
        )
        log.info("user created at first sign-in", provider=provider.name, user_id=str(user_id))
        return user_id

    async def principal(self, token: str | None, *, pending: bool = False) -> Principal | None:
        """The session's user, an API token's service account (`fmt_...`), or the user
        of an external issuer's JWT (ADR 0034). One who must choose a new password counts
        as signed out, unless `pending` (their account's own endpoints: who they are, the
        new password)."""
        if not token or is_agent_token(token):  # an agent's: on `/mcp` only
            return None
        if is_api_token(token):
            return await self.tokens.principal(token) if self.tokens is not None else None
        if looks_like_jwt(token):
            return await self._bearer_principal(token)
        user_id = await self.sessions.resolve(token)
        principal = await self.directory.principal(user_id) if user_id is not None else None
        if principal is not None and principal.password_change_required and not pending:
            return None
        return principal

    async def agent_principal(self, token: str) -> Principal | None:
        """Who the agent acts as with a delegated token (ADR-0071), on `/mcp`."""
        return await self.agents.principal(token) if self.agents is not None else None

    async def _bearer_principal(self, token: str) -> Principal | None:
        """The user of an external JWT. The first time a token is seen, its user is found
        or made, and their teams synced, as at an OpenID Connect sign-in; then the token's
        user is kept until it expires, so later requests only look the user up."""
        if self.issuers is None:
            return None
        key = hashlib.sha256(token.encode()).hexdigest()
        user_id = self._known_bearer(key)
        if user_id is None:
            async with self._first_sight:
                user_id = self._known_bearer(key) or await self._first_bearer(
                    self.issuers, key, token
                )
        return await self.directory.principal(user_id) if user_id is not None else None

    def _known_bearer(self, key: str) -> uuid.UUID | None:
        known = self._bearers.get(key)
        if known is None:
            return None
        if known[1] <= self._clock():
            del self._bearers[key]
            return None
        return known[0]

    async def _first_bearer(self, issuers: JwtIssuers, key: str, token: str) -> uuid.UUID | None:
        try:
            bearer = await issuers.verify(token)
        except IssuerUnavailableError as error:
            log.warning("a JWT issuer is unavailable", error=str(error))
            return None
        except TokenRejectedError as error:
            log.info("bearer token refused", reason=str(error))
            return None
        user_id = await self._bearer_user(bearer)
        if user_id is None:
            return None
        now = self._clock()
        while self._bearers and (
            len(self._bearers) >= MAX_BEARERS or next(iter(self._bearers.values()))[1] <= now
        ):
            self._bearers.popitem(last=False)
        self._bearers[key] = (user_id, bearer.expires_at)
        log.info("signed in with a token", issuer=bearer.issuer.name, user_id=str(user_id))
        return user_id

    async def _bearer_user(self, bearer: Bearer) -> uuid.UUID | None:
        """The active user a checked token stands for, found, linked or made, with the
        teams its groups give, as at an OpenID Connect sign-in."""
        issuer, identity = bearer.issuer, bearer.identity
        user_id = await self._identity_user(issuer, identity)
        if await self.directory.principal(user_id) is None:
            log.info("bearer token refused: deactivated", issuer=issuer.name, user_id=str(user_id))
            return None
        await self._sync_groups(issuer, identity, user_id)
        await self.directory.record_identity_login(
            user_id,
            identity.provider,
            identity.subject,
            display_name=identity.display_name,
            email=identity.email,
        )
        return user_id

    async def exchange(
        self, token: str, *, current: str | None = None, user_agent: str | None = None
    ) -> TokenSession:
        """A session for the bearer of an external JWT, bound to the token (ADR 0034): it
        ends `session_grace` after the token's `exp`, unless a newer token renews it. The
        browser's `current` session of the same user is renewed rather than replaced; one
        of someone else ends. Each token is exchanged once."""
        if self.issuers is None:
            raise TokenRejectedError("no issuers are trusted")
        bearer = await self.issuers.verify(token)
        used = (
            f"{bearer.issuer.name}:{bearer.token_id or hashlib.sha256(token.encode()).hexdigest()}"
        )
        now = self._clock()
        while self._exchanged and next(iter(self._exchanged.values())) <= now:
            self._exchanged.popitem(last=False)
        if used in self._exchanged:
            raise TokenRejectedError("the token was exchanged already")
        async with self._first_sight:
            user_id = await self._bearer_user(bearer)
        if user_id is None:
            raise TokenRejectedError("its user is deactivated")
        self._exchanged[used] = bearer.expires_at
        until = bearer.issued_until + timedelta(seconds=bearer.issuer.settings.session_grace)
        if current is not None:
            renewed = await self.sessions.extend(current, user_id, until)
            if renewed is not None:
                return await self._token_session(current, user_id, renewed, renewed=True)
            if await self.sessions.resolve(current) is not None:
                await self.sessions.delete(current)  # someone else's session in that browser
        session = await self.sessions.create(user_id, user_agent, until=until)
        expires = min(now + self.sessions.max_age, until)
        log.info("session from a token", issuer=bearer.issuer.name, user_id=str(user_id))
        return await self._token_session(session, user_id, expires, renewed=False)

    async def _token_session(
        self, token: str, user_id: uuid.UUID, expires_at: datetime, *, renewed: bool
    ) -> TokenSession:
        principal = await self.directory.principal(user_id)
        if principal is None:
            raise TokenRejectedError("its user is deactivated")
        return TokenSession(
            token=token, user=current_user(principal), expires_at=expires_at, renewed=renewed
        )

    async def logout(self, token: str) -> None:
        await self.sessions.delete(token)

    async def change_own_password(
        self, principal: Principal, current: str, new: str, *, token: str
    ) -> None:
        """Change the caller's password; other sessions of the user are ended."""
        user = await self.directory.find_login(principal.username, "username")
        if user is None or not verify_password(user.password_hash, current):
            raise LoginRejectedError
        await self.directory.set_password(principal.user_id, new, actor=principal.user_id)
        await self.sessions.delete_for_user(principal.user_id, keep=token)

    async def reset_password(self, user_id: uuid.UUID, new: str, *, actor: Principal) -> None:
        """An administrator sets a user's password; every session of that user ends. Set
        for someone else, the user must choose theirs at the next sign-in."""
        must_change = user_id != actor.user_id
        await self.directory.set_password(
            user_id, new, actor=actor.user_id, must_change=must_change
        )
        await self.sessions.delete_for_user(user_id)


def current_user(principal: Principal) -> CurrentUser:
    return CurrentUser(
        id=principal.user_id,
        username=principal.username,
        email=principal.email,
        display_name=principal.display_name,
        is_admin=principal.is_admin,
        can_create_maps=can_create_maps(principal),
        can_create_views=can_create_views(principal),
        can_manage_alarms=can_manage_alarms(principal),
        can_manage_connectors=can_manage_connectors(principal),
        can_manage_integrations=can_manage_integrations(principal),
        can_manage_people=can_manage_people(principal),
        password_change_required=principal.password_change_required,
        has_password=principal.has_password,
        locale=principal.locale,
        teams=tuple(TeamRef(id=team.team_id, name=team.name) for team in principal.teams),
    )


async def update_user_and_sessions(
    auth: AuthService, user_id: uuid.UUID, changes: dict[str, object], *, actor: Principal
) -> UserInfo:
    """Apply an administrator's changes to a user; deactivation ends the user's sessions."""
    info = await auth.directory.update_user(user_id, actor=actor.user_id, **changes)
    if changes.get("is_active") is False:
        await auth.sessions.delete_for_user(user_id)
    return info

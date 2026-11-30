"""Users and teams in the database, and the principals built from them.

Every change is written to the audit log in the same transaction.
"""

import re
import uuid
from collections.abc import Callable, Collection, Iterable, Sequence
from datetime import datetime
from typing import Any, Final

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import (
    ALARMS_ACK,
    ALARMS_MANAGE,
    ALARMS_SHELVE,
    ASSIGNMENTS_EDIT,
    ENTITIES_MOVE,
    ENTITIES_OPERATE,
    EVACUATION_CALL,
    KNOWN_PERMISSIONS,
    LINKS_EDIT,
    MAPS_CREATE,
    PEOPLE_MANAGE,
    VIEWS_CREATE,
    WIDGETS_MANAGE,
    Access,
    Principal,
    ResourceType,
    TeamGrant,
)
from floormesh.auth.changes import AccessChange, AccessChanges, publish
from floormesh.auth.models import (
    AccessLevel,
    LoginField,
    ResourceRef,
    TeamInfo,
    TeamRef,
    UserInfo,
    UserRef,
)
from floormesh.auth.passwords import check_password_policy, hash_password
from floormesh.core.types import utc_now
from floormesh.settings import DEFAULT_ADMIN_PASSWORD
from floormesh.storage import audit
from floormesh.storage.tables import (
    Collaborator,
    Membership,
    Team,
    TeamMember,
    TeamResource,
    User,
    UserIdentity,
)

log = structlog.get_logger(__name__)

DEFAULT_WORKSPACE: Final = "default"

_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")


class DirectoryError(ValueError):
    """A user or team change was refused; the message says why."""


class ConflictError(DirectoryError):
    """The change clashes with existing data, e.g. a username already taken."""


class NotFoundError(LookupError):
    pass


def normalize_username(username: str) -> str:
    value = username.strip().lower()
    if not _USERNAME.match(value):
        raise DirectoryError(
            "username must be 1-64 characters: letters, digits, '.', '_' or '-', "
            "starting with a letter or a digit"
        )
    return value


def normalize_email(email: str | None) -> str | None:
    if email is None or not email.strip():
        return None
    value = email.strip().lower()
    if len(value) > 320 or not _EMAIL.match(value):
        raise DirectoryError(f"invalid e-mail address {email!r}")
    return value


def _check_permissions(permissions: Iterable[str]) -> list[str]:
    values = sorted(set(permissions))
    unknown = [p for p in values if p not in KNOWN_PERMISSIONS]
    if unknown:
        raise DirectoryError(
            f"unknown permission(s) {', '.join(unknown)}; "
            f"available: {', '.join(sorted(KNOWN_PERMISSIONS))}"
        )
    return values


class Directory:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        workspace_id: str = DEFAULT_WORKSPACE,
        clock: Callable[[], datetime] = utc_now,
        changes: AccessChanges | None = None,
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id
        self._clock = clock
        self._changes = changes
        """Told whose access changed, once it is committed (DS3)."""

    # --- users -----------------------------------------------------------------------

    async def create_user(
        self,
        *,
        username: str,
        password: str | None,
        display_name: str | None = None,
        email: str | None = None,
        is_admin: bool = False,
        actor: uuid.UUID | None = None,
        enforce_policy: bool = True,
        must_change: bool = False,
    ) -> UserInfo:
        name = normalize_username(username)
        if password is not None and enforce_policy:
            check_password_policy(password)
        user = User(
            username=name,
            email=normalize_email(email),
            display_name=(display_name or name).strip()[:200],
            password_hash=hash_password(password) if password is not None else None,
            is_admin=is_admin,
            password_change_required=must_change and password is not None,
        )
        try:
            async with self._sessions.begin() as session:
                session.add(user)
                await session.flush()
                session.add(Membership(workspace_id=self.workspace_id, user_id=user.id))
                self._audit(session, actor, "user.create", user.id, {"username": name})
        except IntegrityError as error:
            raise ConflictError(_duplicate_message(error, name, email)) from None
        return await self.get_user(user.id)

    async def update_user(
        self,
        user_id: uuid.UUID,
        *,
        actor: uuid.UUID | None,
        **changes: Any,
    ) -> UserInfo:
        """Change `display_name`, `email`, `is_admin` or `is_active`."""
        allowed = {"display_name", "email", "is_admin", "is_active"}
        if unknown := set(changes) - allowed:
            raise DirectoryError(f"cannot change {', '.join(sorted(unknown))}")
        if "email" in changes:
            changes["email"] = normalize_email(changes["email"])
        try:
            async with self._sessions.begin() as session:
                user = await self._user(session, user_id)
                if user.is_service and changes.get("is_admin"):
                    raise DirectoryError("a service account gets what it may do from its token")
                if changes.get("is_admin") is False or changes.get("is_active") is False:
                    await self._keep_an_admin(session, user)
                for name, value in changes.items():
                    setattr(user, name, value)
                self._audit(session, actor, "user.update", user_id, _jsonable(changes))
        except IntegrityError as error:
            raise ConflictError(_duplicate_message(error, None, changes.get("email"))) from None
        await publish(self._changes, AccessChange.of([user_id]))
        return await self.get_user(user_id)

    async def set_password(
        self,
        user_id: uuid.UUID,
        password: str,
        *,
        actor: uuid.UUID | None,
        must_change: bool = False,
    ) -> None:
        """Set a password; `must_change`: someone else chose it, the user must choose theirs."""
        check_password_policy(password)
        async with self._sessions.begin() as session:
            user = await self._user(session, user_id)
            if user.is_service:
                raise DirectoryError("a service account never signs in: it has no password")
            user.password_hash = hash_password(password)
            user.password_change_required = must_change
            self._audit(session, actor, "user.password", user_id, {"must_change": must_change})
        await publish(self._changes, AccessChange.of([user_id]))

    async def set_locale(self, user_id: uuid.UUID, locale: str | None) -> None:
        """The language a user chose for the interface (ADR-0074); `None`: the browser's.
        Their own preference, not audited."""
        async with self._sessions.begin() as session:
            user = await self._user(session, user_id)
            if user.is_service:
                raise DirectoryError("a service account has no interface to speak")
            user.locale = locale
        await publish(self._changes, AccessChange.of([user_id]))

    async def get_user(self, user_id: uuid.UUID) -> UserInfo:
        async with self._sessions() as session:
            user = await self._user(session, user_id)
            teams = await self._team_refs(session, [user_id])
            identities = await self._identity_refs(session, [user_id])
        return _user_info(user, teams.get(user_id, ()), identities.get(user_id, ()))

    async def list_users(self) -> list[UserInfo]:
        async with self._sessions() as session:
            users = (await session.scalars(select(User).order_by(User.username))).all()
            teams = await self._team_refs(session, [u.id for u in users])
            identities = await self._identity_refs(session, [u.id for u in users])
        return [
            _user_info(user, teams.get(user.id, ()), identities.get(user.id, ())) for user in users
        ]

    async def find_login(self, identifier: str, field: LoginField) -> User | None:
        """The active user a login identifier designates."""
        value = identifier.strip().lower()
        column = User.username if field == "username" else User.email
        async with self._sessions() as session:
            return await session.scalar(select(User).where(column == value, User.is_active))

    async def record_login(self, user_id: uuid.UUID, rehashed: str | None = None) -> None:
        async with self._sessions.begin() as session:
            user = await self._user(session, user_id)
            user.last_login_at = self._clock()
            if rehashed is not None:
                user.password_hash = rehashed

    async def principal(self, user_id: uuid.UUID) -> Principal | None:
        """Everything needed to decide what an active user may do."""
        async with self._sessions() as session:
            user = await session.get(User, user_id)
            if user is None or not user.is_active:
                return None
            is_member = (await session.get(Membership, (self.workspace_id, user_id))) is not None
            teams = (
                await session.scalars(
                    select(Team)
                    .join(TeamMember, TeamMember.team_id == Team.id)
                    .where(TeamMember.user_id == user_id, Team.workspace_id == self.workspace_id)
                    .order_by(Team.name)
                )
            ).all()
            resources = await self._team_resources(session, [team.id for team in teams])
            collaborations = (
                await session.scalars(
                    select(Collaborator).where(
                        Collaborator.user_id == user_id,
                        Collaborator.workspace_id == self.workspace_id,
                    )
                )
            ).all()
        return Principal(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            email=user.email,
            is_admin=user.is_admin,
            is_member=is_member,
            has_password=user.password_hash is not None,
            password_change_required=user.password_change_required,
            locale=user.locale,
            teams=tuple(
                TeamGrant(
                    team_id=team.id,
                    name=team.name,
                    access=Access.parse(team.access),
                    includes_all=team.includes_all,
                    permissions=frozenset(team.permissions),
                    resources=frozenset(resources.get(team.id, ())),
                )
                for team in teams
            ),
            collaborations={
                (_resource_type(c.resource_type), c.resource_id): Access.parse(c.access)
                for c in collaborations
            },
        )

    async def has_users(self) -> bool:
        async with self._sessions() as session:
            return bool(await session.scalar(select(func.count()).select_from(User)))

    # --- identities at identity providers (ADR 0030) ----------------------------------

    async def identity_user(self, provider: str, subject: str) -> User | None:
        """The user an identity provider's account signs in as, active or not."""
        async with self._sessions() as session:
            return await session.scalar(
                select(User)
                .join(UserIdentity, UserIdentity.user_id == User.id)
                .where(UserIdentity.provider == provider, UserIdentity.subject == subject)
            )

    async def find_user(self, field: LoginField, value: str) -> User | None:
        """The user with that username or e-mail address, active or not."""
        column = User.username if field == "username" else User.email
        async with self._sessions() as session:
            return await session.scalar(select(User).where(column == value.strip().lower()))

    async def link_identity(self, user_id: uuid.UUID, provider: str, subject: str) -> None:
        """From now on the identity signs in as this existing user."""
        async with self._sessions.begin() as session:
            session.add(UserIdentity(provider=provider, subject=subject, user_id=user_id))
            self._audit(session, None, "user.link", user_id, {"provider": provider})

    async def create_identity_user(
        self,
        *,
        provider: str,
        subject: str,
        username: str,
        display_name: str,
        email: str | None,
    ) -> uuid.UUID:
        """A user for an identity signing in for the first time: no password, the
        username made unique (`ada`, `ada-2`, ...), the e-mail address kept only when
        no one else has it."""
        address = await self._free_email(email, None)
        for attempt in range(1, 100):
            suffix = f"-{attempt}" if attempt > 1 else ""
            name = username[: 64 - len(suffix)] + suffix
            user = User(
                username=name,
                email=address,
                display_name=display_name.strip()[:200] or name,
                password_hash=None,
            )
            try:
                async with self._sessions.begin() as session:
                    if await session.scalar(select(User.id).where(User.username == name)):
                        continue
                    session.add(user)
                    await session.flush()
                    session.add(Membership(workspace_id=self.workspace_id, user_id=user.id))
                    session.add(UserIdentity(provider=provider, subject=subject, user_id=user.id))
                    self._audit(
                        session, None, "user.create", user.id,
                        {"username": name, "provider": provider},
                    )  # fmt: skip
            except IntegrityError:
                # Taken meanwhile: the name by someone else, or this identity by a
                # sign-in running at the same time.
                if (existing := await self.identity_user(provider, subject)) is not None:
                    return existing.id
                continue
            return user.id
        raise ConflictError(f"no free username like {username!r}")

    async def record_identity_login(
        self,
        user_id: uuid.UUID,
        provider: str,
        subject: str,
        *,
        display_name: str | None,
        email: str | None,
    ) -> None:
        """A sign-in through a provider, which keeps the display name and the e-mail
        address (the latter when no one else has it)."""
        address = await self._free_email(email, user_id)
        now = self._clock()
        async with self._sessions.begin() as session:
            user = await self._user(session, user_id)
            user.last_login_at = now
            if display_name and display_name.strip():
                user.display_name = display_name.strip()[:200]
            if address is not None:
                user.email = address
            identity = await session.get(UserIdentity, (provider, subject))
            if identity is not None:
                identity.last_login_at = now

    async def sync_identity_teams(
        self,
        user_id: uuid.UUID,
        *,
        synced: Collection[str],
        wanted: Collection[str],
        provider: str,
    ) -> list[str]:
        """Membership of the teams a provider's groups decide (`synced`, by name): in the
        `wanted` ones, out of the others. The synced names no team has are returned."""
        async with self._sessions.begin() as session:
            teams = {
                team.name: team
                for team in await session.scalars(
                    select(Team).where(
                        Team.workspace_id == self.workspace_id, Team.name.in_(list(synced))
                    )
                )
            }
            changed = False
            current = set(
                await session.scalars(
                    select(TeamMember.team_id).where(
                        TeamMember.user_id == user_id,
                        TeamMember.team_id.in_([team.id for team in teams.values()]),
                    )
                )
            )
            for name, team in teams.items():
                member = name in wanted
                if member == (team.id in current):
                    continue
                if member:
                    session.add(TeamMember(team_id=team.id, user_id=user_id))
                else:
                    await session.execute(
                        delete(TeamMember).where(
                            TeamMember.team_id == team.id, TeamMember.user_id == user_id
                        )
                    )
                action = "team.member_add" if member else "team.member_remove"
                details = {"user_id": str(user_id), "provider": provider}
                self._audit(session, None, action, team.id, details)
                changed = True
        if changed:
            await publish(self._changes, AccessChange.of([user_id]))
        return sorted(set(synced) - set(teams))

    async def sync_identity_admin(
        self, user_id: uuid.UUID, is_admin: bool, *, provider: str
    ) -> bool:
        """Administrator or not, as the provider's groups say; the last active
        administrator stays one. Whether the user is one now."""
        async with self._sessions.begin() as session:
            user = await self._user(session, user_id)
            if user.is_admin == is_admin:
                return is_admin
            if not is_admin:
                try:
                    await self._keep_an_admin(session, user)
                except DirectoryError:
                    log.warning(
                        "the provider's groups would demote the last administrator: kept",
                        user=user.username,
                        provider=provider,
                    )
                    return True
            user.is_admin = is_admin
            self._audit(
                session, None, "user.update", user_id, {"is_admin": is_admin, "provider": provider}
            )
        await publish(self._changes, AccessChange.of([user_id]))
        return is_admin

    async def _free_email(self, email: str | None, owner: uuid.UUID | None) -> str | None:
        try:
            address = normalize_email(email)
        except DirectoryError:
            return None
        if address is None:
            return None
        async with self._sessions() as session:
            holder = await session.scalar(select(User.id).where(User.email == address))
        return address if holder is None or holder == owner else None

    # --- teams -------------------------------------------------------------------------

    async def create_team(
        self,
        *,
        name: str,
        access: AccessLevel,
        includes_all: bool = False,
        permissions: Iterable[str] = (),
        description: str | None = None,
        actor: uuid.UUID | None = None,
    ) -> TeamInfo:
        team = Team(
            workspace_id=self.workspace_id,
            name=_team_name(name),
            description=description,
            access=access,
            includes_all=includes_all,
            permissions=_check_permissions(permissions),
        )
        try:
            async with self._sessions.begin() as session:
                session.add(team)
                await session.flush()
                self._audit(session, actor, "team.create", team.id, {"name": team.name})
        except IntegrityError:
            raise ConflictError(f"a team named {team.name!r} already exists") from None
        return await self.get_team(team.id)

    async def update_team(
        self, team_id: uuid.UUID, *, actor: uuid.UUID | None, **changes: Any
    ) -> TeamInfo:
        """Change `name`, `description`, `access`, `includes_all` or `permissions`."""
        allowed = {"name", "description", "access", "includes_all", "permissions"}
        if unknown := set(changes) - allowed:
            raise DirectoryError(f"cannot change {', '.join(sorted(unknown))}")
        if "name" in changes:
            changes["name"] = _team_name(changes["name"])
        if "permissions" in changes:
            changes["permissions"] = _check_permissions(changes["permissions"])
        try:
            async with self._sessions.begin() as session:
                team = await self._team(session, team_id)
                for field_name, value in changes.items():
                    setattr(team, field_name, value)
                self._audit(session, actor, "team.update", team_id, _jsonable(changes))
                members = await self._members(session, team_id)
        except IntegrityError:
            raise ConflictError(f"a team named {changes.get('name')!r} already exists") from None
        await publish(self._changes, AccessChange.of(members))
        return await self.get_team(team_id)

    async def delete_team(self, team_id: uuid.UUID, *, actor: uuid.UUID | None) -> None:
        async with self._sessions.begin() as session:
            team = await self._team(session, team_id)
            members = await self._members(session, team_id)
            await session.delete(team)
            self._audit(session, actor, "team.delete", team_id, {"name": team.name})
        await publish(self._changes, AccessChange.of(members))

    async def set_member(
        self, team_id: uuid.UUID, user_id: uuid.UUID, member: bool, *, actor: uuid.UUID | None
    ) -> TeamInfo:
        async with self._sessions.begin() as session:
            await self._team(session, team_id)
            user = await self._user(session, user_id)
            if member and user.is_service:
                raise DirectoryError("a service account gets what it may do from its token")
            existing = await session.get(TeamMember, (team_id, user_id))
            if member and existing is None:
                session.add(TeamMember(team_id=team_id, user_id=user_id))
            elif not member and existing is not None:
                await session.delete(existing)
            action = "team.member_add" if member else "team.member_remove"
            self._audit(session, actor, action, team_id, {"user_id": str(user_id)})
        await publish(self._changes, AccessChange.of([user_id]))
        return await self.get_team(team_id)

    async def set_resource(
        self,
        team_id: uuid.UUID,
        resource: ResourceRef,
        included: bool,
        *,
        actor: uuid.UUID | None,
    ) -> TeamInfo:
        async with self._sessions.begin() as session:
            await self._team(session, team_id)
            key = (team_id, resource.type, resource.id)
            existing = await session.get(TeamResource, key)
            if included and existing is None:
                session.add(
                    TeamResource(
                        team_id=team_id, resource_type=resource.type, resource_id=resource.id
                    )
                )
            elif not included and existing is not None:
                await session.delete(existing)
            action = "team.resource_add" if included else "team.resource_remove"
            self._audit(session, actor, action, team_id, resource.model_dump(mode="json"))
            members = await self._members(session, team_id)
        await publish(self._changes, AccessChange.of(members))
        return await self.get_team(team_id)

    async def get_team(self, team_id: uuid.UUID) -> TeamInfo:
        async with self._sessions() as session:
            team = await self._team(session, team_id)
            [info] = await self._team_infos(session, [team])
        return info

    async def list_teams(self) -> list[TeamInfo]:
        async with self._sessions() as session:
            teams = (
                await session.scalars(
                    select(Team).where(Team.workspace_id == self.workspace_id).order_by(Team.name)
                )
            ).all()
            return await self._team_infos(session, teams)

    # --- first start and demo data ---------------------------------------------------------

    async def bootstrap_admin(
        self, *, username: str, password: str, email: str | None, must_change: bool = False
    ) -> bool:
        """Create the first instance administrator, only when there are no users at all;
        `must_change`: it chooses its own password at its first sign-in."""
        if await self.has_users():
            return False
        await self.create_user(
            username=username,
            password=password,
            display_name="Administrator",
            email=email,
            is_admin=True,
            enforce_policy=False,
            must_change=must_change,
        )
        if password == DEFAULT_ADMIN_PASSWORD:
            log.warning(
                "created the default administrator with the default password: change it now",
                username=username,
            )
        else:
            log.info("created the first administrator", username=username)
        return True

    async def seed_demo(self, password: str = DEFAULT_ADMIN_PASSWORD) -> list[str]:
        """Demo users `editor`, `viewer`, `operator`, `designer`, `netadmin` and `planner`,
        with teams `Editors` (who also write the alarm rules), `Viewers`, `Operators` (who
        may move entities by hand, run their actions, acknowledge and shelve alarms),
        `Designers` (widgets), `Network` (cables, ADR-0021) and `Planners` (the registry
        of people, ADR-0041). Idempotent: a demo seeded before a
        permission existed gets it too."""
        teams = {team.name: team for team in await self.list_teams()}
        editors = [ALARMS_MANAGE, MAPS_CREATE, VIEWS_CREATE]
        if "Editors" not in teams:
            teams["Editors"] = await self.create_team(
                name="Editors",
                access="write",
                includes_all=True,
                permissions=editors,
                description="Create and edit every map and view, and write the alarm rules.",
            )
        if "Viewers" not in teams:
            teams["Viewers"] = await self.create_team(
                name="Viewers",
                access="read",
                includes_all=True,
                description="Look at every map and view.",
            )
        operators = [ENTITIES_MOVE, ENTITIES_OPERATE, ALARMS_ACK, ALARMS_SHELVE, EVACUATION_CALL]
        if "Operators" not in teams:
            teams["Operators"] = await self.create_team(
                name="Operators",
                access="read",
                includes_all=True,
                permissions=operators,
                description="Look at every map and view, move things by hand, run the "
                "actions of shop-floor devices and take care of alarms in views.",
            )
        for name, wanted in (("Editors", editors), ("Operators", operators)):
            if missing := [p for p in wanted if p not in teams[name].permissions]:
                teams[name] = await self.update_team(
                    teams[name].id, actor=None, permissions=[*teams[name].permissions, *missing]
                )
        if "Designers" not in teams:
            teams["Designers"] = await self.create_team(
                name="Designers",
                access="read",
                includes_all=True,
                permissions=[WIDGETS_MANAGE],
                description="Look at every map and view, and create and publish widgets.",
            )
        planners = [PEOPLE_MANAGE, ASSIGNMENTS_EDIT]
        if "Planners" not in teams:
            teams["Planners"] = await self.create_team(
                name="Planners",
                access="read",
                includes_all=True,
                permissions=planners,
                description="Look at every map and view, keep the registry of people and "
                "assign them.",
            )
        elif missing := [p for p in planners if p not in teams["Planners"].permissions]:
            teams["Planners"] = await self.update_team(
                teams["Planners"].id,
                actor=None,
                permissions=[*teams["Planners"].permissions, *missing],
            )
        if "Network" not in teams:
            teams["Network"] = await self.create_team(
                name="Network",
                access="read",
                includes_all=True,
                permissions=[LINKS_EDIT, ENTITIES_MOVE],
                description="Look at every map and view, lay cables and place network devices.",
            )
        existing = {user.username for user in await self.list_users()}
        created = []
        for username, team in (
            ("editor", "Editors"),
            ("viewer", "Viewers"),
            ("operator", "Operators"),
            ("designer", "Designers"),
            ("netadmin", "Network"),
            ("planner", "Planners"),
        ):
            if username in existing:
                continue
            user = await self.create_user(
                username=username,
                password=password,
                display_name=username.capitalize(),
                email=f"{username}@floormesh.local",
                enforce_policy=False,
            )
            await self.set_member(teams[team].id, user.id, True, actor=None)
            created.append(username)
        return created

    # --- helpers -----------------------------------------------------------------------------

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        resource_id: uuid.UUID,
        details: dict[str, Any] | None = None,
    ) -> None:
        resource_type = action.split(".", 1)[0]
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details,
        )

    @staticmethod
    async def _user(session: AsyncSession, user_id: uuid.UUID) -> User:
        user = await session.get(User, user_id)
        if user is None:
            raise NotFoundError(f"unknown user {user_id}")
        return user

    async def _team(self, session: AsyncSession, team_id: uuid.UUID) -> Team:
        team = await session.get(Team, team_id)
        if team is None or team.workspace_id != self.workspace_id:
            raise NotFoundError(f"unknown team {team_id}")
        return team

    @staticmethod
    async def _keep_an_admin(session: AsyncSession, user: User) -> None:
        if not (user.is_admin and user.is_active):
            return
        others = await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.is_admin, User.is_active, User.id != user.id)
        )
        if not others:
            raise DirectoryError("the last active administrator cannot be demoted or deactivated")

    @staticmethod
    async def _members(session: AsyncSession, team_id: uuid.UUID) -> list[uuid.UUID]:
        return list(
            await session.scalars(select(TeamMember.user_id).where(TeamMember.team_id == team_id))
        )

    @staticmethod
    async def _identity_refs(
        session: AsyncSession, user_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[str, ...]]:
        rows = await session.execute(
            select(UserIdentity.user_id, UserIdentity.provider)
            .where(UserIdentity.user_id.in_(user_ids))
            .order_by(UserIdentity.provider)
        )
        providers: dict[uuid.UUID, list[str]] = {}
        for user_id, provider in rows:
            if provider not in providers.setdefault(user_id, []):
                providers[user_id].append(provider)
        return {user_id: tuple(names) for user_id, names in providers.items()}

    async def _team_refs(
        self, session: AsyncSession, user_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[TeamRef, ...]]:
        rows = (
            await session.execute(
                select(TeamMember.user_id, Team.id, Team.name)
                .join(Team, Team.id == TeamMember.team_id)
                .where(TeamMember.user_id.in_(user_ids), Team.workspace_id == self.workspace_id)
                .order_by(Team.name)
            )
        ).all()
        refs: dict[uuid.UUID, list[TeamRef]] = {}
        for user_id, team_id, name in rows:
            refs.setdefault(user_id, []).append(TeamRef(id=team_id, name=name))
        return {user_id: tuple(teams) for user_id, teams in refs.items()}

    @staticmethod
    async def _team_resources(
        session: AsyncSession, team_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[tuple[ResourceType, uuid.UUID]]]:
        rows = (
            await session.scalars(select(TeamResource).where(TeamResource.team_id.in_(team_ids)))
        ).all()
        resources: dict[uuid.UUID, list[tuple[ResourceType, uuid.UUID]]] = {}
        for row in rows:
            resources.setdefault(row.team_id, []).append(
                (_resource_type(row.resource_type), row.resource_id)
            )
        return resources

    async def _team_infos(self, session: AsyncSession, teams: Sequence[Team]) -> list[TeamInfo]:
        team_ids = [team.id for team in teams]
        members = (
            await session.execute(
                select(TeamMember.team_id, User.id, User.username, User.display_name)
                .join(User, User.id == TeamMember.user_id)
                .where(TeamMember.team_id.in_(team_ids))
                .order_by(User.username)
            )
        ).all()
        by_team: dict[uuid.UUID, list[UserRef]] = {}
        for team_id, user_id, username, display_name in members:
            by_team.setdefault(team_id, []).append(
                UserRef(id=user_id, username=username, display_name=display_name)
            )
        resources = await self._team_resources(session, team_ids)
        return [
            TeamInfo(
                id=team.id,
                name=team.name,
                description=team.description,
                access=_access_level(team.access),
                includes_all=team.includes_all,
                permissions=tuple(team.permissions),
                members=tuple(by_team.get(team.id, ())),
                resources=tuple(
                    ResourceRef(type=kind, id=resource_id)
                    for kind, resource_id in sorted(resources.get(team.id, ()), key=str)
                ),
            )
            for team in teams
        ]


def _user_info(
    user: User, teams: tuple[TeamRef, ...], identity_providers: tuple[str, ...] = ()
) -> UserInfo:
    return UserInfo(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        is_admin=user.is_admin,
        is_active=user.is_active,
        has_password=user.password_hash is not None,
        password_change_required=user.password_change_required,
        identity_providers=identity_providers,
        is_service=user.is_service,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        teams=teams,
    )


def _team_name(name: str) -> str:
    value = name.strip()
    if not 1 <= len(value) <= 100:
        raise DirectoryError("team name must be 1-100 characters")
    return value


def _resource_type(value: str) -> ResourceType:
    if value == "map":
        return "map"
    if value == "view":
        return "view"
    raise ValueError(f"unknown resource type {value!r}")


def _access_level(value: str) -> AccessLevel:
    if value == "read":
        return "read"
    if value == "write":
        return "write"
    if value == "admin":
        return "admin"
    raise ValueError(f"unknown access level {value!r}")


def _jsonable(changes: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value if not isinstance(value, uuid.UUID) else str(value)
        for key, value in changes.items()
    }


def _duplicate_message(error: IntegrityError, username: str | None, email: str | None) -> str:
    text = str(error.orig)
    if "uq_users_username" in text:
        return f"username {username!r} is already taken"
    if "uq_users_email" in text:
        return f"e-mail {email!r} is already used by another user"
    return "the change conflicts with existing data"

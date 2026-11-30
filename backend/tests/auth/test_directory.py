import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import PERSONS_FULL, Access, Resource, access_to, has_permission
from floormesh.auth.directory import ConflictError, Directory, DirectoryError, NotFoundError
from floormesh.auth.models import ResourceRef
from floormesh.auth.passwords import WeakPasswordError, verify_password
from floormesh.storage.tables import AuditEntry, User

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def directory(sessions: Sessions) -> Directory:
    return Directory(sessions)


class TestUsers:
    async def test_create_normalizes_and_hashes(
        self, directory: Directory, sessions: Sessions
    ) -> None:
        info = await directory.create_user(
            username="  Ada.Lovelace ", password="correct horse", email=" Ada@Example.COM "
        )

        assert (info.username, info.email, info.display_name) == (
            "ada.lovelace",
            "ada@example.com",
            "ada.lovelace",
        )
        assert info.has_password
        async with sessions() as session:
            user = await session.get(User, info.id)
        assert user is not None
        assert verify_password(user.password_hash, "correct horse")

    @pytest.mark.parametrize("username", ["", "-ada", "ada lovelace", "a" * 65, "ada@home"])
    async def test_invalid_usernames(self, directory: Directory, username: str) -> None:
        with pytest.raises(DirectoryError, match="username must be"):
            await directory.create_user(username=username, password="correct horse")

    async def test_duplicates_conflict(self, directory: Directory) -> None:
        await directory.create_user(username="ada", password=None, email="ada@example.com")

        with pytest.raises(ConflictError, match="username 'ada' is already taken"):
            await directory.create_user(username="ADA", password=None)
        with pytest.raises(ConflictError, match="e-mail"):
            await directory.create_user(username="bob", password=None, email="ada@example.com")

    async def test_weak_passwords_are_refused(self, directory: Directory) -> None:
        with pytest.raises(WeakPasswordError):
            await directory.create_user(username="ada", password="short")

    async def test_users_without_email_or_password(self, directory: Directory) -> None:
        info = await directory.create_user(username="ldap-user", password=None)

        assert (info.email, info.has_password) == (None, False)

    async def test_find_login_by_username_or_email(self, directory: Directory) -> None:
        await directory.create_user(username="ada", password=None, email="ada@example.com")

        by_name = await directory.find_login(" ADA ", "username")
        by_email = await directory.find_login("Ada@Example.com", "email")

        assert by_name is not None
        assert by_email is not None
        assert by_name.id == by_email.id
        assert await directory.find_login("ada@example.com", "username") is None

    async def test_inactive_users_cannot_log_in(self, directory: Directory) -> None:
        admin = await directory.create_user(username="root", password=None, is_admin=True)
        ada = await directory.create_user(username="ada", password=None)

        await directory.update_user(ada.id, actor=admin.id, is_active=False)

        assert await directory.find_login("ada", "username") is None
        assert await directory.principal(ada.id) is None

    async def test_the_last_admin_is_protected(self, directory: Directory) -> None:
        admin = await directory.create_user(username="root", password=None, is_admin=True)

        with pytest.raises(DirectoryError, match="last active administrator"):
            await directory.update_user(admin.id, actor=admin.id, is_admin=False)

        other = await directory.create_user(username="root2", password=None, is_admin=True)
        info = await directory.update_user(admin.id, actor=other.id, is_admin=False)
        assert not info.is_admin

    async def test_unknown_changes_and_users(self, directory: Directory) -> None:
        user = await directory.create_user(username="ada", password=None)

        with pytest.raises(DirectoryError, match="cannot change username"):
            await directory.update_user(user.id, actor=None, username="bob")
        with pytest.raises(NotFoundError):
            await directory.get_user(uuid.uuid4())

    async def test_changes_are_audited(self, directory: Directory, sessions: Sessions) -> None:
        admin = await directory.create_user(username="root", password=None, is_admin=True)
        ada = await directory.create_user(username="ada", password=None, actor=admin.id)
        await directory.set_password(ada.id, "correct horse", actor=admin.id)

        async with sessions() as session:
            entries = (await session.scalars(select(AuditEntry).order_by(AuditEntry.id))).all()

        assert [(e.action, e.resource_type) for e in entries] == [
            ("user.create", "user"),
            ("user.create", "user"),
            ("user.password", "user"),
        ]
        assert entries[1].actor_id == admin.id
        assert entries[1].details == {"username": "ada"}
        assert "correct horse" not in str([e.details for e in entries])


class TestTeamsAndPrincipals:
    async def test_principal_combines_teams_and_membership(self, directory: Directory) -> None:
        ada = await directory.create_user(username="ada", password=None)
        map_id = uuid.uuid4()
        security = await directory.create_team(
            name="Security", access="read", permissions=[PERSONS_FULL]
        )
        editors = await directory.create_team(
            name="Editors",
            access="write",
            includes_all=True,
            permissions=["maps:create", "views:create"],
        )
        await directory.set_resource(
            security.id, ResourceRef(type="map", id=map_id), True, actor=None
        )
        await directory.set_member(security.id, ada.id, True, actor=None)
        await directory.set_member(editors.id, ada.id, True, actor=None)

        principal = await directory.principal(ada.id)

        assert principal is not None
        assert principal.is_member
        assert [team.name for team in principal.teams] == ["Editors", "Security"]
        resource = Resource("map", map_id, "private")
        assert access_to(principal, resource) is Access.WRITE
        assert has_permission(principal, PERSONS_FULL, resource)
        assert not has_permission(principal, PERSONS_FULL, Resource("map", uuid.uuid4(), "private"))

    async def test_team_info_lists_members_and_resources(self, directory: Directory) -> None:
        ada = await directory.create_user(username="ada", password=None)
        team = await directory.create_team(name="Line 3", access="read")
        view = ResourceRef(type="view", id=uuid.uuid4())

        await directory.set_member(team.id, ada.id, True, actor=None)
        await directory.set_member(team.id, ada.id, True, actor=None)  # idempotent
        info = await directory.set_resource(team.id, view, True, actor=None)

        assert [m.username for m in info.members] == ["ada"]
        assert info.resources == (view,)
        assert [t.name for t in (await directory.get_user(ada.id)).teams] == ["Line 3"]

        info = await directory.set_member(team.id, ada.id, False, actor=None)
        info = await directory.set_resource(team.id, view, False, actor=None)
        assert (info.members, info.resources) == ((), ())

    async def test_team_validation(self, directory: Directory) -> None:
        await directory.create_team(name="Viewers", access="read")

        with pytest.raises(ConflictError, match="already exists"):
            await directory.create_team(name="Viewers", access="write")
        with pytest.raises(DirectoryError, match=r"unknown permission.*persons:everything"):
            await directory.create_team(name="X", access="read", permissions=["persons:everything"])
        with pytest.raises(DirectoryError, match="team name"):
            await directory.create_team(name="  ", access="read")

    async def test_update_and_delete_teams(self, directory: Directory) -> None:
        team = await directory.create_team(name="Viewers", access="read")

        updated = await directory.update_team(
            team.id, actor=None, access="write", includes_all=True
        )
        assert (updated.access, updated.includes_all) == ("write", True)

        await directory.delete_team(team.id, actor=None)
        assert await directory.list_teams() == []
        with pytest.raises(NotFoundError):
            await directory.get_team(team.id)


class TestBootstrap:
    async def test_first_admin_only_on_an_empty_database(self, directory: Directory) -> None:
        assert await directory.bootstrap_admin(
            username="admin", password="segreta", email="admin@floormesh.local"
        )
        assert not await directory.bootstrap_admin(
            username="admin2", password="segreta", email=None
        )

        [admin] = await directory.list_users()
        assert (admin.username, admin.is_admin) == ("admin", True)

    async def test_demo_seed_is_idempotent(self, directory: Directory) -> None:
        assert await directory.seed_demo() == [
            "editor",
            "viewer",
            "operator",
            "designer",
            "netadmin",
            "planner",
        ]
        assert await directory.seed_demo() == []

        users = {u.username: u for u in await directory.list_users()}
        assert [t.name for t in users["editor"].teams] == ["Editors"]
        assert [t.name for t in users["viewer"].teams] == ["Viewers"]
        editors = next(t for t in await directory.list_teams() if t.name == "Editors")
        assert (editors.access, editors.includes_all) == ("write", True)
        assert {"maps:create", "views:create"} <= set(editors.permissions)


class TestIdentities:
    """Users of identity providers (ADR 0030)."""

    async def test_a_new_identity_gets_a_free_username_and_no_password(
        self, directory: Directory
    ) -> None:
        await directory.create_user(username="ada", password=None, email="ada@example.com")
        user_id = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name=" Ada L. ",
            email="ADA@example.com",
        )  # fmt: skip
        info = await directory.get_user(user_id)
        assert (info.username, info.display_name, info.email) == ("ada-2", "Ada L.", None)
        assert info.has_password is False
        assert info.identity_providers == ("plant",)
        found = await directory.identity_user("plant", "s-1")
        assert found is not None
        assert found.id == user_id
        assert await directory.identity_user("elsewhere", "s-1") is None

    async def test_the_same_identity_signing_in_twice_at_once_is_one_user(
        self, directory: Directory
    ) -> None:
        first = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name="", email=None
        )
        # The other sign-in did not see the first one's user: it tries, and finds it.
        again = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name="", email=None
        )
        assert again == first
        assert [u.username for u in await directory.list_users()] == ["ada"]

    async def test_a_sign_in_keeps_the_providers_name_and_free_address(
        self, directory: Directory
    ) -> None:
        await directory.create_user(username="bob", password=None, email="taken@example.com")
        user_id = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name="Ada", email=None
        )
        await directory.record_identity_login(
            user_id, "plant", "s-1", display_name="Ada King", email="taken@example.com"
        )
        info = await directory.get_user(user_id)
        assert (info.display_name, info.email) == ("Ada King", None)
        await directory.record_identity_login(
            user_id, "plant", "s-1", display_name=None, email="ada@example.com"
        )
        info = await directory.get_user(user_id)
        assert (info.display_name, info.email) == ("Ada King", "ada@example.com")
        assert info.last_login_at is not None

    async def test_groups_never_demote_the_last_administrator(self, directory: Directory) -> None:
        user_id = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name="", email=None
        )
        assert await directory.sync_identity_admin(user_id, True, provider="plant") is True
        # The only administrator: out of the group, still one (else no one could get in).
        assert await directory.sync_identity_admin(user_id, False, provider="plant") is True
        assert (await directory.get_user(user_id)).is_admin is True
        await directory.create_user(username="root", password=None, is_admin=True)
        assert await directory.sync_identity_admin(user_id, False, provider="plant") is False

    async def test_only_the_teams_named_are_synchronized(self, directory: Directory) -> None:
        user_id = await directory.create_identity_user(
            provider="plant", subject="s-1", username="ada", display_name="", email=None
        )
        for name in ("Logistics", "Safety", "Night shift"):
            team = await directory.create_team(name=name, access="read", actor=None)
            if name != "Logistics":
                await directory.set_member(team.id, user_id, True, actor=None)
        missing = await directory.sync_identity_teams(
            user_id, synced={"Logistics", "Safety", "Ghosts"}, wanted={"Logistics"},
            provider="plant",
        )  # fmt: skip
        assert missing == ["Ghosts"]
        teams = sorted(team.name for team in (await directory.get_user(user_id)).teams)
        assert teams == ["Logistics", "Night shift"]

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.storage.tables import (
    AuditEntry,
    Collaborator,
    Map,
    MapFile,
    MapVersion,
    ShareLink,
    Team,
    TeamResource,
    User,
    View,
    Widget,
    WidgetFile,
    WidgetVersion,
)

Sessions = async_sessionmaker[AsyncSession]


async def add_user(
    session: AsyncSession, username: str = "ada", email: str | None = "ada@example.com"
) -> User:
    user = User(username=username, email=email, display_name="Ada")
    session.add(user)
    await session.flush()
    return user


async def add_map(session: AsyncSession, slug: str = "demo-plant") -> Map:
    site = Map(workspace_id="default", slug=slug, title="Demo plant")
    session.add(site)
    await session.flush()
    return site


async def test_ids_are_generated_by_the_database_and_time_ordered(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        first = await add_user(session, "a", "a@example.com")
        second = await add_user(session, "b", "b@example.com")

    assert first.id.version == 7
    assert first.id < second.id
    assert first.is_active
    assert first.created_at.tzinfo is not None


async def test_usernames_and_emails_are_unique_and_lower_case(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        user = await add_user(session)
        await add_user(session, "no-mail", None)  # e-mail is optional
    assert not user.is_admin

    for username, email, constraint in [
        ("ada", None, "uq_users_username"),
        ("bob", "ada@example.com", "uq_users_email"),
        ("Ada2", None, "ck_users_username_lower_case"),
        ("carl", "Carl@Example.com", "ck_users_email_lower_case"),
    ]:
        with pytest.raises(IntegrityError, match=constraint):
            async with sessions.begin() as session:
                await add_user(session, username, email)


async def test_team_and_collaborator_access_levels_are_checked(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        user = await add_user(session)
        team = Team(workspace_id="default", name="Viewers", access="read")
        session.add(team)
        await session.flush()
    async with sessions() as session:
        stored = await session.get(Team, team.id)
        assert stored is not None
        assert (stored.includes_all, stored.permissions) == (False, [])

    with pytest.raises(IntegrityError, match="ck_teams_access_valid"):
        async with sessions.begin() as session:
            session.add(Team(workspace_id="default", name="Owners", access="owner"))
    with pytest.raises(IntegrityError, match="uq_teams_workspace_id_name"):
        async with sessions.begin() as session:
            session.add(Team(workspace_id="default", name="Viewers", access="write"))
    with pytest.raises(IntegrityError, match="ck_team_resources_resource_type_valid"):
        async with sessions.begin() as session:
            session.add(TeamResource(team_id=team.id, resource_type="entity", resource_id=user.id))
    with pytest.raises(IntegrityError, match="ck_collaborators_access_valid"):
        async with sessions.begin() as session:
            session.add(
                Collaborator(
                    workspace_id="default",
                    resource_type="map",
                    resource_id=user.id,
                    user_id=user.id,
                    access="viewer",
                )
            )


async def test_a_map_has_at_most_one_draft(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        site = await add_map(session)
        session.add(MapVersion(map_id=site.id, number=1, status="published", manifest={}))
        session.add(MapVersion(map_id=site.id, number=2, status="draft", manifest={}))

    with pytest.raises(IntegrityError, match="uq_map_versions_one_draft"):
        async with sessions.begin() as session:
            session.add(MapVersion(map_id=site.id, number=3, status="draft", manifest={}))


async def test_published_version_and_cascades(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        site = await add_map(session)
        version = MapVersion(map_id=site.id, number=1, status="published", manifest={"floors": []})
        session.add(version)
        await session.flush()
        site.published_version_id = version.id
        session.add(
            MapFile(
                version_id=version.id,
                path="maps/a1.svg",
                asset_key="maps/x/v1/a1.svg",
                sha256="0" * 64,
                size=10,
                content_type="image/svg+xml",
            )
        )

    async with sessions.begin() as session:
        await session.delete(await session.get(Map, site.id))

    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(MapVersion)) == 0
        assert await session.scalar(select(func.count()).select_from(MapFile)) == 0


async def add_widget(session: AsyncSession, slug: str = "cart") -> Widget:
    widget = Widget(workspace_id="default", slug=slug)
    session.add(widget)
    await session.flush()
    return widget


async def test_widget_ids_are_unique_and_each_has_at_most_one_draft(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        widget = await add_widget(session)
        session.add(WidgetVersion(widget_id=widget.id, number=1, status="published", spec={}))
        session.add(WidgetVersion(widget_id=widget.id, number=2, status="draft", spec={}))

    with pytest.raises(IntegrityError, match="uq_widget_versions_one_draft"):
        async with sessions.begin() as session:
            session.add(WidgetVersion(widget_id=widget.id, number=3, status="draft", spec={}))
    with pytest.raises(IntegrityError, match="uq_widgets_workspace_id_slug"):
        async with sessions.begin() as session:
            await add_widget(session)
    with pytest.raises(IntegrityError, match="ck_widget_versions_status_valid"):
        async with sessions.begin() as session:
            session.add(WidgetVersion(widget_id=widget.id, number=4, status="gone", spec={}))


async def test_widget_versions_and_files_follow_their_widget(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        widget = await add_widget(session)
        version = WidgetVersion(
            widget_id=widget.id, number=1, status="published", spec={"id": "cart"}
        )
        session.add(version)
        await session.flush()
        widget.published_version_id = version.id
        session.add(
            WidgetFile(
                version_id=version.id,
                name="icon.svg",
                asset_key=f"widgets/{widget.id}/{'0' * 64}",
                sha256="0" * 64,
                size=10,
                content_type="image/svg+xml",
            )
        )

    async with sessions() as session:
        stored = await session.get(WidgetVersion, version.id)
        assert stored is not None
        assert stored.revision == 1
        assert stored.spec == {"id": "cart"}

    async with sessions.begin() as session:
        await session.delete(await session.get(Widget, widget.id))

    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(WidgetVersion)) == 0
        assert await session.scalar(select(func.count()).select_from(WidgetFile)) == 0


async def test_share_link_tokens_are_unique_and_follow_their_view(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        view = View(workspace_id="default", slug="agv", title="AGV", definition={})
        session.add(view)
        await session.flush()
        session.add(ShareLink(view_id=view.id, token_hash="a" * 64))

    with pytest.raises(IntegrityError, match="uq_share_links_token_hash"):
        async with sessions.begin() as session:
            session.add(ShareLink(view_id=view.id, token_hash="a" * 64))

    async with sessions.begin() as session:
        stored = await session.get(View, view.id)
        assert stored is not None
        assert (stored.visibility, stored.revision) == ("private", 1)
        await session.delete(stored)

    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(ShareLink)) == 0


async def test_audit_entries_default_to_empty_details(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        session.add(AuditEntry(workspace_id="default", action="map.publish"))

    async with sessions() as session:
        entry = await session.scalar(select(AuditEntry))
        assert entry is not None
        assert (entry.id, entry.actor_id, entry.details) == (1, None, {})

import uuid
from typing import Any

import pytest

from floormesh.auth.access import (
    ENTITIES_MOVE,
    KNOWN_PERMISSIONS,
    PERSONS_FULL,
    WIDGETS_MANAGE,
    Access,
    Action,
    Principal,
    Resource,
    TeamGrant,
    Visibility,
    access_to,
    can,
    can_create_maps,
    can_create_views,
    can_manage_widgets,
    has_permission,
)

MAP = Resource("map", uuid.uuid4(), "private")
OTHER_MAP = Resource("map", uuid.uuid4(), "private")
VIEW = Resource("view", uuid.uuid4(), "private")


def user(**fields: Any) -> Principal:
    return Principal(user_id=uuid.uuid4(), username="u", display_name="U", **fields)


def team(access: Access, *resources: Resource, **fields: Any) -> TeamGrant:
    return TeamGrant(
        team_id=uuid.uuid4(),
        name="t",
        access=access,
        resources=frozenset((r.type, r.id) for r in resources),
        **fields,
    )


class TestEffectiveAccess:
    def test_nothing_by_default_on_private_resources(self) -> None:
        assert access_to(user(), MAP) is Access.NONE

    def test_instance_admins_have_admin_access_everywhere(self) -> None:
        assert access_to(user(is_admin=True), MAP) is Access.ADMIN

    @pytest.mark.parametrize(
        ("visibility", "expected"),
        [("private", Access.NONE), ("workspace", Access.READ), ("public", Access.READ)],
    )
    def test_visibility_gives_members_read_access(
        self, visibility: Visibility, expected: Access
    ) -> None:
        resource = Resource("view", VIEW.id, visibility)

        assert access_to(user(), resource) is expected
        assert access_to(user(is_member=False), resource) is Access.NONE

    def test_teams_cover_selected_resources(self) -> None:
        member = user(teams=(team(Access.WRITE, MAP),))

        assert access_to(member, MAP) is Access.WRITE
        assert access_to(member, OTHER_MAP) is Access.NONE

    def test_teams_can_include_every_resource(self) -> None:
        member = user(teams=(team(Access.READ, includes_all=True),))

        assert access_to(member, OTHER_MAP) is Access.READ
        assert access_to(member, VIEW) is Access.READ

    def test_the_highest_grant_wins(self) -> None:
        member = user(
            teams=(team(Access.READ, includes_all=True), team(Access.WRITE, MAP)),
            collaborations={("map", MAP.id): Access.ADMIN},
        )

        assert access_to(member, MAP) is Access.ADMIN
        assert access_to(member, OTHER_MAP) is Access.READ

    def test_collaborator_access_is_per_resource(self) -> None:
        collaborator = user(collaborations={("view", VIEW.id): Access.WRITE})

        assert access_to(collaborator, VIEW) is Access.WRITE
        # Same id but another resource type: not covered.
        assert access_to(collaborator, Resource("map", VIEW.id, "private")) is Access.NONE


@pytest.mark.parametrize(
    ("access", "allowed"),
    [
        (Access.READ, {"map.read", "view.read"}),
        (Access.WRITE, {"map.read", "map.edit", "map.publish", "view.read", "view.edit"}),
        (
            Access.ADMIN,
            {
                "map.read",
                "map.edit",
                "map.publish",
                "map.manage",
                "view.read",
                "view.edit",
                "view.share",
                "view.manage",
            },
        ),
    ],
)
def test_actions_by_access_level(access: Access, allowed: set[str]) -> None:
    member = user(teams=(team(access, includes_all=True),))
    actions: list[Action] = [
        "map.read",
        "map.edit",
        "map.publish",
        "map.manage",
        "view.read",
        "view.edit",
        "view.share",
        "view.manage",
    ]

    granted = {
        action
        for action in actions
        if can(member, action, MAP if action.startswith("map") else VIEW)
    }

    assert granted == allowed


def test_creating_needs_a_team_that_allows_it_or_admin() -> None:
    admin_of_all = user(teams=(team(Access.ADMIN, includes_all=True),))
    assert not can_create_maps(admin_of_all)
    assert not can_create_views(admin_of_all)
    views_only = user(teams=(team(Access.READ, permissions=frozenset({"views:create"})),))
    assert (can_create_maps(views_only), can_create_views(views_only)) == (False, True)
    maps_only = user(teams=(team(Access.READ, permissions=frozenset({"maps:create"})),))
    assert (can_create_maps(maps_only), can_create_views(maps_only)) == (True, False)
    assert can_create_maps(user(is_admin=True))
    assert can_create_views(user(is_admin=True))


def test_persons_full_comes_only_from_teams_covering_the_resource() -> None:
    security = team(Access.READ, VIEW, permissions=frozenset({PERSONS_FULL}))
    member = user(teams=(security,))

    assert has_permission(member, PERSONS_FULL, VIEW)
    assert not has_permission(member, PERSONS_FULL, Resource("view", uuid.uuid4(), "public"))
    # Privacy by design: administrators do not get it implicitly.
    assert not has_permission(user(is_admin=True), PERSONS_FULL, VIEW)


def test_moving_entities_is_a_team_permission_never_implicit() -> None:
    operators = team(Access.READ, VIEW, permissions=frozenset({ENTITIES_MOVE}))

    assert ENTITIES_MOVE in KNOWN_PERMISSIONS
    assert has_permission(user(teams=(operators,)), ENTITIES_MOVE, VIEW)
    # Not from write access, nor from being an administrator.
    editors = team(Access.WRITE, includes_all=True)
    assert not has_permission(user(teams=(editors,)), ENTITIES_MOVE, VIEW)
    assert not has_permission(user(is_admin=True), ENTITIES_MOVE, VIEW)


def test_managing_widgets_comes_from_any_team_with_it_or_admin() -> None:
    designers = team(Access.READ, permissions=frozenset({WIDGETS_MANAGE}))

    assert WIDGETS_MANAGE in KNOWN_PERMISSIONS
    # A team covering no map or view gives it: widgets belong to the workspace.
    assert can_manage_widgets(user(teams=(designers,)))
    assert can_manage_widgets(user(is_admin=True))
    assert not can_manage_widgets(user(teams=(team(Access.ADMIN, includes_all=True),)))
    assert not can_manage_widgets(user())


def test_access_levels_parse_and_print() -> None:
    assert Access.parse("write") is Access.WRITE
    assert Access.ADMIN.label == "admin"


def test_the_contracts_permissions_are_the_known_ones() -> None:
    from typing import get_args

    from floormesh.auth.access import KNOWN_PERMISSIONS
    from floormesh.auth.models import Permission

    assert set(get_args(Permission.__value__)) == KNOWN_PERMISSIONS

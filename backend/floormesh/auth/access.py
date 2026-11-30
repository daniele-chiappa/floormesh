"""Who may do what: Gitea-style access to maps and views (ADR-0007).

A user's access to a resource is the highest of:

- `admin` if the user is an instance administrator;
- the access of every team the user belongs to that covers the resource
  (teams cover all resources of the workspace, or a selection);
- the user's own collaborator access to the resource (its creator gets `admin`);
- `read` if the resource's visibility is `workspace` or `public` and the user
  is a member of the workspace.

Anonymous visitors get nothing here: they only reach a view through a share
link, which is checked separately. Everything in this module is pure, so the
policy can be tested exhaustively.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Final, Literal

type ResourceType = Literal["map", "view"]
type Visibility = Literal["private", "workspace", "public"]
type Action = Literal[
    "map.read",
    "map.edit",
    "map.publish",
    "map.manage",
    "view.read",
    "view.edit",
    "view.share",
    "view.manage",
]

PERSONS_FULL: Final = "persons:full"
"""See people without anonymization or aggregation."""

ENTITIES_MOVE: Final = "entities:move"
"""Place and move entities by hand in a view (ADR-0017)."""

WIDGETS_MANAGE: Final = "widgets:manage"
"""Create, change and publish widgets (ADR-0018); for the whole workspace."""

LINKS_EDIT: Final = "links:edit"
"""Create, route and remove the cables of a view (ADR-0021)."""

ENTITIES_OPERATE: Final = "entities:operate"
"""Run the actions widgets offer on entities in a view, commands to devices included
(ADR-0025)."""

ALARMS_ACK: Final = "alarms:ack"
"""Acknowledge the alarms of a view, comment on them and assign them (ADR-0027)."""

ALARMS_SHELVE: Final = "alarms:shelve"
"""Shelve the alarms of a view for a while (ADR-0027)."""

ALARMS_MANAGE: Final = "alarms:manage"
"""Write the alarm rules (ADR-0027); for the whole workspace."""

EVACUATION_CALL: Final = "evacuation:call"
"""Call an evacuation, and end it, from a view (ADR-0028)."""

CONNECTORS_MANAGE: Final = "connectors:manage"
"""Make, change and remove connector instances (ADR-0032); for the whole workspace."""

INTEGRATIONS_MANAGE: Final = "integrations:manage"
"""Make, change, remove and try the HTTP integrations (ADR-0036); for the whole workspace."""

LOCATIONS_WRITE: Final = "locations:write"
"""Write the state of a map's storage locations (ADR-0040): what a warehouse system's
connector or API token does."""

PEOPLE_MANAGE: Final = "people:manage"
"""Read and write the registry of people (ADR-0041); for the whole workspace."""

ASSIGNMENTS_EDIT: Final = "assignments:edit"
"""Assign people of the registry to what a view shows, and read who is (ADR-0041)."""

CONNECTORS_PUSH: Final = "connectors:push"
"""Push to the `webhook-in` instances that name one's account (ADR-0042): an API
token's, for another system."""

MAPS_CREATE: Final = "maps:create"
"""Create maps; for the whole workspace."""

VIEWS_CREATE: Final = "views:create"
"""Create views (of the maps one can read); for the whole workspace."""

CREATE_PERMISSIONS: Final = frozenset({MAPS_CREATE, VIEWS_CREATE})
"""For people only: an API token manages no resources (ADR-0031)."""

KNOWN_PERMISSIONS: Final = frozenset(
    {
        PERSONS_FULL,
        ENTITIES_MOVE,
        WIDGETS_MANAGE,
        LINKS_EDIT,
        ENTITIES_OPERATE,
        ALARMS_ACK,
        ALARMS_SHELVE,
        ALARMS_MANAGE,
        EVACUATION_CALL,
        CONNECTORS_MANAGE,
        INTEGRATIONS_MANAGE,
        LOCATIONS_WRITE,
        PEOPLE_MANAGE,
        ASSIGNMENTS_EDIT,
        CONNECTORS_PUSH,
        MAPS_CREATE,
        VIEWS_CREATE,
    }
)


class Access(IntEnum):
    NONE = 0
    READ = 1
    WRITE = 2
    ADMIN = 3

    @classmethod
    def parse(cls, name: str) -> "Access":
        return cls[name.upper()]

    @property
    def label(self) -> str:
        return self.name.lower()


REQUIRED_ACCESS: Final[Mapping[Action, Access]] = {
    "map.read": Access.READ,
    "map.edit": Access.WRITE,  # drafts, source files, layer rules
    "map.publish": Access.WRITE,
    "map.manage": Access.ADMIN,  # visibility, collaborators, deletion
    "view.read": Access.READ,
    "view.edit": Access.WRITE,
    "view.share": Access.ADMIN,  # share links expose the view outside the workspace
    "view.manage": Access.ADMIN,
}


@dataclass(frozen=True, slots=True)
class Resource:
    type: ResourceType
    id: uuid.UUID
    visibility: Visibility


@dataclass(frozen=True, slots=True)
class TeamGrant:
    """What one team gives its members."""

    team_id: uuid.UUID
    name: str
    access: Access
    includes_all: bool = False
    permissions: frozenset[str] = frozenset()
    resources: frozenset[tuple[ResourceType, uuid.UUID]] = frozenset()

    def covers(self, resource: Resource) -> bool:
        return self.includes_all or (resource.type, resource.id) in self.resources


@dataclass(frozen=True, slots=True)
class Principal:
    """A signed-in user, with everything needed to decide access."""

    user_id: uuid.UUID
    username: str
    display_name: str
    email: str | None = None
    is_admin: bool = False
    is_member: bool = True
    """Member of the workspace (every user is, while there is a single workspace)."""

    has_password: bool = True
    """False for users who sign in through an identity provider only."""

    password_change_required: bool = False
    """Signed in, but good for choosing a new password only (`AuthService.principal`)."""

    locale: str | None = None
    """The language chosen for the interface (ADR-0074); `None`: the browser's."""

    teams: tuple[TeamGrant, ...] = ()
    collaborations: Mapping[tuple[ResourceType, uuid.UUID], Access] = field(default_factory=dict)
    agent_conversation: uuid.UUID | None = None
    """The agent acts for this person, in this conversation, with a delegated token
    (ADR-0071): their access on one map only, through `/mcp`."""


def access_to(principal: Principal, resource: Resource) -> Access:
    if principal.is_admin:
        return Access.ADMIN
    levels = [principal.collaborations.get((resource.type, resource.id), Access.NONE)]
    levels.extend(team.access for team in principal.teams if team.covers(resource))
    if principal.is_member and resource.visibility in ("workspace", "public"):
        levels.append(Access.READ)
    return max(levels)


def can(principal: Principal, action: Action, resource: Resource) -> bool:
    return access_to(principal, resource) >= REQUIRED_ACCESS[action]


def can_create_maps(principal: Principal) -> bool:
    """Whether the user may create maps (`maps:create`)."""
    return principal.is_admin or any(MAPS_CREATE in team.permissions for team in principal.teams)


def can_create_views(principal: Principal) -> bool:
    """Whether the user may create views (`views:create`) of the maps they can read."""
    return principal.is_admin or any(VIEWS_CREATE in team.permissions for team in principal.teams)


def can_manage_widgets(principal: Principal) -> bool:
    """Whether the user may create, change and publish widgets (ADR-0018).

    Widgets belong to the workspace, not to a map or a view: any team with
    `widgets:manage` gives it, whatever resources it covers. Instance
    administrators have it too, since widgets hold no site or personal data.
    """
    return principal.is_admin or any(WIDGETS_MANAGE in team.permissions for team in principal.teams)


def can_manage_alarms(principal: Principal) -> bool:
    """Whether the user may write the alarm rules (ADR-0027): like widgets, rules belong to
    the workspace; any team with `alarms:manage` gives it, and administrators have it."""
    return principal.is_admin or any(ALARMS_MANAGE in team.permissions for team in principal.teams)


def can_manage_connectors(principal: Principal) -> bool:
    """Whether the user may write connector instances (ADR-0032): they feed the whole
    workspace; any team with `connectors:manage` gives it, and administrators have it."""
    return principal.is_admin or any(
        CONNECTORS_MANAGE in team.permissions for team in principal.teams
    )


def can_manage_integrations(principal: Principal) -> bool:
    """Whether the user may write and try the HTTP integrations (ADR-0036): they reach
    other systems with the server's secrets; any team with `integrations:manage` gives it,
    and administrators have it."""
    return principal.is_admin or any(
        INTEGRATIONS_MANAGE in team.permissions for team in principal.teams
    )


def can_manage_people(principal: Principal) -> bool:
    """Whether the user may read and write the registry of people (ADR-0041): any team
    with `people:manage` gives it, whatever resources it covers. Administrators do not
    have it by themselves: the registry names people, and who reads it is decided as for
    `persons:full`."""
    return any(PEOPLE_MANAGE in team.permissions for team in principal.teams)


def can_push(principal: Principal) -> bool:
    """Whether the account may push to `webhook-in` instances that name it
    (`connectors:push`, ADR-0042): any team or token giving it, whatever it covers."""
    return any(CONNECTORS_PUSH in team.permissions for team in principal.teams)


def has_permission(principal: Principal, permission: str, resource: Resource) -> bool:
    """Extra permissions (e.g. `persons:full`) come from teams covering the resource.

    Instance administrators do not get them implicitly: seeing people
    unanonymized, or moving things by hand, is always an explicit decision.
    """
    return any(permission in team.permissions and team.covers(resource) for team in principal.teams)

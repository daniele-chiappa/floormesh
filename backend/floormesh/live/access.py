"""Who may watch which view, compiled for them: shared by the WebSocket and GraphQL.

A **grant** is the outcome of checking a signed-in user's access to a view, or
a share link: the view compiled for that subscriber (floors, filters,
effective privacy), and what the check relied on, so that it can be redone.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from floormesh.auth.access import (
    ALARMS_ACK,
    ALARMS_SHELVE,
    ASSIGNMENTS_EDIT,
    ENTITIES_MOVE,
    ENTITIES_OPERATE,
    EVACUATION_CALL,
    LINKS_EDIT,
    PERSONS_FULL,
    Principal,
    Resource,
    has_permission,
)
from floormesh.auth.service import AuthService
from floormesh.core.places import PlaceTree
from floormesh.live.privacy import effective_privacy
from floormesh.live.view import LiveView
from floormesh.views.errors import NotFoundError
from floormesh.views.maps import MapService
from floormesh.views.models import PersonsPrivacy, ViewSpec
from floormesh.views.shares import ShareService
from floormesh.views.views import ViewService


@dataclass(frozen=True, slots=True)
class LiveServices:
    """What subscriptions are checked against; absent without a database."""

    auth: AuthService
    maps: MapService
    views: ViewService
    shares: ShareService


@dataclass(frozen=True, slots=True)
class Grant:
    """Who watches which view, and on what grounds."""

    view: LiveView
    revision: int
    map_versions: Mapping[str, uuid.UUID | None]
    """Published version of each of the view's maps when the grant was made."""

    user_id: uuid.UUID | None = None
    username: str | None = None
    session_token: str | None = None
    link_id: uuid.UUID | None = None
    embed: bool = False
    """For share links: the link opens the view in embed mode."""


class ViewAccess:
    def __init__(
        self,
        services: LiveServices,
        pseudonym_key: bytes,
        places: Callable[[], PlaceTree] | None = None,
        people_names: Callable[[str], str | None] | None = None,
    ) -> None:
        self.services = services
        self._pseudonym_key = pseudonym_key
        self._places = places
        self._people_names = people_names
        """A person's name by their id in the registry, for `assigned` (ADR-0041)."""
        """The tree of places now, for `zones` filters to take in the places under theirs."""

    async def for_user(
        self, principal: Principal, slug: str, *, session_token: str | None = None
    ) -> Grant:
        """A view the user can read; `NotFoundError` otherwise (unknown or not readable)."""
        info = await self.services.views.get(principal, slug)
        resource = Resource("view", info.id, info.visibility)
        grant = await self.grant(
            info.id,
            info.spec,
            info.revision,
            self.persons_for(principal, info.spec, resource),
            **self.abilities(principal, resource),
        )
        return replace(
            grant,
            user_id=principal.user_id,
            username=principal.username,
            session_token=session_token,
        )

    async def for_share(self, token: str, password: str | None = None) -> Grant:
        """The view of a live share link; `NotFoundError` or `PasswordRequiredError` otherwise.

        Visits are not counted here: the page counts one when it opens the link.
        """
        access = await self.services.shares.open(token, password, record=False)
        found = await self.services.views.spec_of(access.view_id)
        if found is None:
            raise NotFoundError("unknown or expired share link")
        row, spec = found
        # A public view shows people as its administrator confirmed, to everyone.
        grant = await self.grant(row.id, spec, row.revision, spec.privacy.persons, anonymous=True)
        return replace(grant, link_id=access.link_id, embed=access.embed)

    @staticmethod
    def abilities(principal: Principal, resource: Resource) -> dict[str, bool]:
        """What the user may do in the view, besides looking (`LiveView.can_*`)."""
        return {
            "can_move": has_permission(principal, ENTITIES_MOVE, resource),
            "can_edit_links": has_permission(principal, LINKS_EDIT, resource),
            "can_operate": has_permission(principal, ENTITIES_OPERATE, resource),
            "can_acknowledge_alarms": has_permission(principal, ALARMS_ACK, resource),
            "can_shelve_alarms": has_permission(principal, ALARMS_SHELVE, resource),
            "can_call_evacuation": has_permission(principal, EVACUATION_CALL, resource),
            "can_assign": has_permission(principal, ASSIGNMENTS_EDIT, resource),
            "holds_persons_full": has_permission(principal, PERSONS_FULL, resource),
        }

    @staticmethod
    def persons_for(principal: Principal, spec: ViewSpec, resource: Resource) -> PersonsPrivacy:
        may_see_people = resource.visibility == "public" or has_permission(
            principal, PERSONS_FULL, resource
        )
        return effective_privacy(spec.privacy.persons, may_see_people=may_see_people)

    async def grant(
        self,
        view_id: uuid.UUID,
        spec: ViewSpec,
        revision: int,
        persons: PersonsPrivacy,
        *,
        can_move: bool = False,
        can_edit_links: bool = False,
        can_operate: bool = False,
        can_acknowledge_alarms: bool = False,
        can_shelve_alarms: bool = False,
        can_call_evacuation: bool = False,
        can_assign: bool = False,
        holds_persons_full: bool = False,
        anonymous: bool = False,
    ) -> Grant:
        published = await self.services.maps.published_floors()
        versions = await self.services.maps.published_versions()
        floors = frozenset(
            floor
            for floor, (slug, _) in published.items()
            if slug in spec.maps and (not spec.floors or floor in spec.floors)
        )
        zones = spec.filters.zones
        view = LiveView(
            view_id=view_id,
            spec=spec,
            floors=floors,
            elevations={floor: published[floor][1] for floor in floors},
            persons=persons,
            pseudonym_key=self._pseudonym_key,
            can_move=can_move,
            can_edit_links=can_edit_links,
            can_operate=can_operate,
            can_acknowledge_alarms=can_acknowledge_alarms,
            can_shelve_alarms=can_shelve_alarms,
            can_call_evacuation=can_call_evacuation,
            can_assign=can_assign,
            holds_persons_full=holds_persons_full,
            anonymous=anonymous,
            zone_filter=(
                self._places().with_descendants(zones)
                if zones and self._places is not None
                else frozenset()
            ),
            **({"people_names": self._people_names} if self._people_names else {}),
        )
        return Grant(
            view=view,
            revision=revision,
            map_versions={slug: versions.get(slug) for slug in spec.maps},
        )

"""Tools that read what views show: the views, their entities and open alarms now, what
happened in them, their places, and the way people walk; and, for FloorMesh's agent in a
live view, showing things on the map of the person it talks with. Nothing an agent does
here moves or commands anything."""

import base64
import json
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any, Final

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from floormesh.agent.proposals import PersonFound, ViewActions
from floormesh.agent.protocol import (
    MAX_SHOWN,
    MAX_SHOWN_LOCATIONS,
    ProposalStatus,
    ProposedAction,
    ShownOnMap,
)
from floormesh.alarms.lifecycle import AlarmService
from floormesh.api import replay
from floormesh.api.mcp.endpoint import caller
from floormesh.api.mcp.maps import FloorArg, MapArg, VersionArg, one_floor
from floormesh.api.mcp.tools import READ_ONLY, cursor_at, page_start, question_of, tool
from floormesh.api.navigation import journey_on_map
from floormesh.api.places import places as places_of
from floormesh.api.places import snapshot
from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.embed import EmbedLocation, EmbedPlace
from floormesh.live.protocol import LiveEntity, PersonCount
from floormesh.mapping.journeys import Avoid, FloorPoint, Journey
from floormesh.runtime import Runtime
from floormesh.views.errors import NotFoundError
from floormesh.views.views import ViewService

MAX_PAGE: Final = 200
MAX_EVENTS_PAGE: Final = 100
"""Events a page holds at most: a hundred of a busy hall's are some 33 KB."""

MAX_ALARMS: Final = 50
MAX_ATTRIBUTES: Final = 24
"""An entity's attributes `view_now` gives at most: its simple ones, the first in order."""

MAX_TEXT_ATTRIBUTE: Final = 120
"""Longer texts are cut to this many characters."""
EVENTS_BACK: Final = timedelta(hours=1)
"""What `view_events` reads without `since`."""

SHOWS: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
"""Changes no data: what one person's map highlights."""

ONLY_THE_VIEW_S_AGENT: Final = (
    "only FloorMesh's agent in a live view shows things, on the map of the person it talks with"
)

PROPOSES: Final = ToolAnnotations(
    title="Propose an action to the person",
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
"""Changes nothing by itself: the person carries it out with a yes (ADR-0073). Its title
sets it apart from the draft's writes, whose hints are the same."""

ONLY_THE_VIEW_S_AGENT_ACTS: Final = (
    "only FloorMesh's agent in a live view proposes actions, to the person it talks with"
)

ViewArg = Annotated[str, Field(description="The view's slug, as `list_views` gives it.")]


class ProposalOutcome(ContractModel):
    """How a proposal ended (ADR-0073)."""

    proposal: str
    status: ProposalStatus
    """`done`; `refused` (when carried out: why in `outcome`); `declined` (they said no);
    `stopped` (the turn was stopped); `expired` (no answer in time)."""

    did: str
    """What it does, in FloorMesh's words, people as references."""

    outcome: str | None


class PeopleFound(ContractModel):
    people: tuple[PersonFound, ...]
    """At most 10, as references with their department: never their names."""


class ViewSummary(ContractModel):
    slug: str
    title: str
    access: str
    maps: tuple[str, ...]
    floors: tuple[str, ...]
    """The floors it shows; all of its maps' when none are named."""

    persons: str
    """How it shows people: `hidden`, `anonymized` (pseudonyms), `aggregated` (counts per
    zone) or `full`."""


class ViewList(ContractModel):
    views: tuple[ViewSummary, ...]


class LiveSummary(ContractModel):
    id: str
    kind: str
    name: str | None
    floor: str
    x: float
    y: float
    theta: float | None
    status: str | None
    zones: tuple[str, ...]
    """The zones it is in now."""

    alarm: str | None
    """The priority of its most pressing open alarm."""

    offline: bool
    """Silent past what its widget expects."""

    attributes: dict[str, str | float | bool | None]
    """Its simple attributes as the view shows them (a bench's `phase`, `order`, `pieces`):
    numbers, texts cut short, flags; none for people the view does not show by name."""

    metrics: dict[str, float | None]
    """Its metrics, worked out by the server (`rate`, `vs_shift`, `oee`)."""


class ViewNow(ContractModel):
    view: str
    at: datetime
    persons: str
    total: int
    """Entities that match, in all."""

    kinds: dict[str, int]
    statuses: dict[str, int]
    """Those that match, by status."""

    person_counts: tuple[PersonCount, ...] | None
    """Head counts, floor by floor and zone by zone, when the view shows people as counts."""

    entities: tuple[LiveSummary, ...]
    next_cursor: str | None


class AlarmSummary(ContractModel):
    id: str
    rule: str
    title: str
    priority: str
    subject: str
    """The entity or place it is about."""

    active: bool
    """Its condition holds now."""

    acknowledged: bool
    raised_at: datetime
    message: str | None


class ViewAlarmList(ContractModel):
    view: str
    total: int
    alarms: tuple[AlarmSummary, ...]
    """The most pressing first, then the oldest; 50 at most."""


class ViewEvent(ContractModel):
    ts: datetime
    type: str
    """`zone.entered`, `door.forced`, `alarm.raised`, `widget.event`, `connector.lost`…, or
    `status`: the entity's status changed (`data.status`; `data.shown` false once it left
    the view)."""

    entity: str | None
    """As the view shows it."""

    subject: str | None
    """The zone, the widget event's rule, the source."""

    data: dict[str, Any]


class ViewEventList(ContractModel):
    view: str
    since: datetime
    until: datetime
    total: int
    events: tuple[ViewEvent, ...]
    """The latest first."""

    truncated: bool
    """The range held more than is read at once: ask for a shorter one."""

    next_cursor: str | None


class PlaceAtView(ContractModel):
    id: str
    name: str | None
    level: str | None
    """Its level in the tree (`department`, `line`, `workbench`)."""

    type: str
    floor: str
    parent: str | None
    depth: int
    entities: dict[str, int]
    """What the view shows in it and under it, by kind (people apart)."""

    people: int | None
    """Its head count, as the view may tell it."""

    present: int | None
    """Clocked in at its time clocks and not out, as the view may tell it."""

    assigned: tuple[str, ...] | None
    """Who is assigned to it, as the view shows people."""

    shift: str | None
    """The shift it works now, by its calendar."""

    stop: str | None
    """The stop planned now in that shift (a break)."""

    metrics: dict[str, float | None]
    """Its entities' metrics, in it and under it (pieces, OEE, rates)."""


class Shown(ContractModel):
    shown: ShownOnMap
    """What the person's map highlights now."""

    not_in_view: tuple[str, ...]
    """Entities and zones named that the view does not show: left out."""


class ViewPlaceList(ContractModel):
    view: str
    total: int
    places: tuple[PlaceAtView, ...]
    """The tree, root first, each followed by the places under it."""

    next_cursor: str | None


def register(server: MCPServer, runtime: Runtime) -> None:
    def views() -> ViewService:
        if runtime.views is None:
            raise ToolError("views need a database")
        return runtime.views

    def access() -> ViewAccess:
        if runtime.view_access is None:
            raise ToolError("views need a database")
        return runtime.view_access

    def alarms() -> AlarmService:
        if runtime.alarm_service is None:
            raise ToolError("alarms need a database")
        return runtime.alarm_service

    async def grant(view: str) -> Grant:
        return await access().for_user(caller(), view)

    @tool(server, annotations=READ_ONLY)
    async def list_views() -> ViewList:
        """The views you may open: what each shows (maps, floors) and how it shows people."""
        infos = await views().list_views(caller())
        return ViewList(
            views=tuple(
                ViewSummary(
                    slug=info.slug,
                    title=info.title,
                    access=info.access,
                    maps=info.spec.maps,
                    floors=info.spec.floors,
                    persons=info.spec.privacy.persons,
                )
                for info in infos
            )
        )

    @tool(server, annotations=READ_ONLY)
    async def view_now(
        view: ViewArg,
        floor: Annotated[str | None, Field(description="Only this floor's.")] = None,
        kinds: Annotated[tuple[str, ...], Field(description="Kinds wanted; any if none.")] = (),
        zone: Annotated[str | None, Field(description="Only those in this zone.")] = None,
        status: Annotated[str | None, Field(description="Only those in this status.")] = None,
        limit: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 50,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the page before.")
        ] = None,
    ) -> ViewNow:
        """What a view shows now, as the people watching it see it (its filters and privacy
        applied): its devices, vehicles and people with where they are, their status, the
        zones they are in, their alarms, their simple attributes (a bench's phase, order,
        pieces) and their metrics (rates, OEE); counts by kind and status; head counts where
        it shows people as numbers. A page at a time."""
        granted = await grant(view)
        now = snapshot(runtime, granted)
        membership = runtime.zones.membership
        rows = [
            (key, entity)
            for key, entity in now.entities.items()
            if (floor is None or entity.position.floor == floor)
            and (not kinds or entity.kind in kinds)
            and (zone is None or zone in membership(key))
            and (status is None or entity.status == status)
        ]
        rows.sort(key=lambda row: (row[1].kind, row[1].id))
        question = question_of(view, floor, sorted(kinds), zone, status)
        start = page_start(cursor, question)
        page = rows[start : start + limit]
        end = start + len(page)
        return ViewNow(
            view=view,
            at=runtime.clock(),
            persons=granted.view.persons,
            total=len(rows),
            kinds=dict(Counter(e.kind for _, e in rows).most_common()),
            statuses=dict(Counter(e.status or "none" for _, e in rows).most_common()),
            person_counts=now.persons,
            entities=tuple(_summary(e, membership(key)) for key, e in page),
            next_cursor=cursor_at(end, question) if end < len(rows) else None,
        )

    @tool(server, annotations=READ_ONLY)
    async def view_alarms(view: ViewArg) -> ViewAlarmList:
        """The open alarms a view shows, the most pressing first: what, about what, since
        when, whether they hold now and whether someone acknowledged them."""
        shown = alarms().alarms_of(await grant(view)).alarms
        return ViewAlarmList(
            view=view,
            total=len(shown),
            alarms=tuple(
                AlarmSummary(
                    id=str(alarm.id),
                    rule=alarm.rule,
                    title=alarm.title,
                    priority=alarm.priority,
                    subject=alarm.subject,
                    active=alarm.active,
                    acknowledged=alarm.acknowledged,
                    raised_at=alarm.raised_at,
                    message=alarm.message,
                )
                for alarm in shown[:MAX_ALARMS]
            ),
        )

    @tool(server, annotations=READ_ONLY)
    async def view_events(
        view: ViewArg,
        since: Annotated[
            datetime | None, Field(description="From when (UTC); an hour before `until`.")
        ] = None,
        until: Annotated[
            datetime | None, Field(description="Until when (UTC); now. A day at most.")
        ] = None,
        entity: Annotated[
            str | None,
            Field(description="Only this entity's, as the view shows it; its status changes too."),
        ] = None,
        types: Annotated[
            tuple[str, ...],
            Field(description="Event types wanted (`alarm.raised`, `zone.entered`); any if none."),
        ] = (),
        limit: Annotated[int, Field(ge=1, le=MAX_EVENTS_PAGE)] = 100,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the page before.")
        ] = None,
    ) -> ViewEventList:
        """What happened in a view, as its watchers see it, the latest first: zones entered
        and left, doors, time clocks, alarms raised and cleared, the widgets' events (a
        vehicle blocked, a machine stopped), connectors lost. With `entity`, its own, and how
        its status changed: the answer to "since when?". A day at most, a page at a time."""
        granted = await grant(view)
        question = question_of(view, since, until, entity, sorted(types))
        pinned = _events_page(cursor, question)
        if pinned is None:
            end = until or runtime.clock()
            start, offset = since or end - EVENTS_BACK, 0
        else:
            start, end, offset = pinned
        key = f"user:{caller().user_id}"
        found = await replay.events(runtime, granted, key, start, end, list(types) or None)
        rows = [
            ViewEvent(ts=e.ts, type=e.type, entity=e.entity_id, subject=e.subject, data=e.data)
            for e in found.events
            if entity is None or e.entity_id == entity
        ]
        truncated = found.truncated
        if entity is not None and (not types or "status" in types):
            changes, cut = await replay.statuses(runtime, granted, key, entity, start, end)
            rows += [
                ViewEvent(
                    ts=c.ts,
                    type="status",
                    entity=entity,
                    subject=None,
                    data={"status": c.status, "shown": c.shown},
                )
                for c in changes
            ]
            truncated = truncated or cut
        rows.sort(key=lambda row: row.ts, reverse=True)
        page = rows[offset : offset + limit]
        after = offset + len(page)
        return ViewEventList(
            view=view,
            since=found.since,
            until=found.until,
            total=len(rows),
            events=tuple(page),
            truncated=truncated,
            next_cursor=(
                _events_cursor(after, found.since, found.until, question)
                if after < len(rows)
                else None
            ),
        )

    @tool(server, annotations=READ_ONLY)
    async def view_places(
        view: ViewArg,
        floor: Annotated[str | None, Field(description="Only this floor's.")] = None,
        limit: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 100,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the page before.")
        ] = None,
    ) -> ViewPlaceList:
        """The places a view shows (departments, lines, workbenches, rooms), as a tree:
        what it shows in each by kind, who is there as the view may tell it, the shift each
        works now and its break, and their metrics (pieces, OEE). A page at a time."""
        tree = places_of(runtime, await grant(view)).places
        rows = [
            PlaceAtView(
                id=p.id,
                name=p.name,
                level=p.level,
                type=p.type,
                floor=p.floor,
                parent=p.parent,
                depth=p.depth,
                entities=p.entities,
                people=p.people,
                present=p.present,
                assigned=p.assigned,
                shift=p.shift,
                stop=p.stop,
                metrics=p.metrics,
            )
            for p in tree
            if floor is None or p.floor == floor
        ]
        question = question_of(view, floor)
        start = page_start(cursor, question)
        page = rows[start : start + limit]
        end = start + len(page)
        return ViewPlaceList(
            view=view,
            total=len(rows),
            places=tuple(page),
            next_cursor=cursor_at(end, question) if end < len(rows) else None,
        )

    @tool(server, annotations=SHOWS)
    async def show_on_view(
        view: ViewArg,
        entities: Annotated[
            tuple[str, ...],
            Field(max_length=MAX_SHOWN, description="Entities, by the ids the view shows."),
        ] = (),
        zones: Annotated[
            tuple[str, ...],
            Field(max_length=MAX_SHOWN, description="Zones and places, by their ids."),
        ] = (),
        locations: Annotated[
            tuple[str, ...],
            Field(max_length=MAX_SHOWN_LOCATIONS, description="Storage locations, by code."),
        ] = (),
        floor: Annotated[
            str | None, Field(description="The floor to show; the first one's by default.")
        ] = None,
        note: Annotated[
            str | None, Field(max_length=300, description="A line the map shows by them.")
        ] = None,
    ) -> Shown:
        """Show the person you talk with, on their map of the view, what you speak of:
        entities and zones highlighted, storage locations ringed, all framed, with a note;
        in place of what you showed before in this answer. For FloorMesh's agent in a live
        view only. Entities and zones the view does not show are left out, and named."""
        principal = caller()
        if principal.agent_conversation is None or runtime.agent is None:
            raise ToolError(ONLY_THE_VIEW_S_AGENT)
        granted = await grant(view)
        shown_ids = {e.id: e for e in snapshot(runtime, granted).entities.values()}
        known = {z.id: z for z in runtime.zones.zones if z.floor in granted.view.floors}
        picked = tuple(dict.fromkeys(e for e in entities if e in shown_ids))
        places = tuple(
            EmbedPlace(id=z, floor=known[z].floor) for z in dict.fromkeys(zones) if z in known
        )
        missing = tuple(e for e in entities if e not in shown_ids) + tuple(
            z for z in zones if z not in known
        )
        if not (picked or places or locations):
            raise ToolError(
                "nothing to show: the view shows none of these"
                + (f" ({', '.join(missing)})" if missing else "")
            )
        first = (
            shown_ids[picked[0]].position.floor if picked else places[0].floor if places else None
        )
        shown = ShownOnMap(
            floor=floor or first,
            entities=picked,
            places=places,
            locations=tuple(EmbedLocation(code=code) for code in dict.fromkeys(locations)),
            note=note,
        )
        await runtime.agent.show(principal.agent_conversation, granted.view.view_id, shown)
        return Shown(shown=shown, not_in_view=missing)

    @tool(server, annotations=PROPOSES)
    async def propose_action(
        view: ViewArg,
        action: Annotated[
            ProposedAction,
            Field(
                description="One action, by `kind`: `alarm` (`alarm`: its id; `do`: "
                "`acknowledge` with a `note`, `silence`, `shelve` for a `duration` of a day at "
                "most, `unshelve`); `entity_action` (`entity`, `action`, `fields`, as "
                "`view_actions` lists them); `stop_reason` (`entity`, `stop`, `reason`); "
                "`assignment` (`do`: `assign` a `person` reference to a `target` "
                "`{kind, id}` for a `shift` on a `date`, or from `start` to `end`; `end` an "
                "`assignment` by id)."
            ),
        ],
        why: Annotated[
            str | None,
            Field(max_length=300, description="A line on why, shown to the person as yours."),
        ] = None,
    ) -> ProposalOutcome:
        """Propose to the person you talk with an action they could take in the view, and
        wait for their answer, up to 2 minutes unless the instance says otherwise. FloorMesh
        shows it to them in its own words, with what it acts on highlighted; on yes it
        carries it out as them, with their permissions; on no, nothing happens. You get how
        it ended. One at a time, only what they asked for or agreed to (`view_actions` says
        what they may do), never an evacuation, never again after a no. What they could not
        do is refused at once, with why. For FloorMesh's agent in a live view only."""
        principal = caller()
        if principal.agent_conversation is None or runtime.agent is None:
            raise ToolError(ONLY_THE_VIEW_S_AGENT_ACTS)
        granted = await grant(view)
        proposed = await runtime.agent.propose(
            principal.agent_conversation, granted.view.view_id, action, why
        )
        return ProposalOutcome(
            proposal=str(proposed.proposal.id),
            status=proposed.proposal.status,
            did=proposed.told,
            outcome=proposed.outcome,
        )

    @tool(server, annotations=READ_ONLY)
    async def view_actions(
        view: ViewArg,
        entity: Annotated[
            str | None,
            Field(
                description="An entity, by the id the view shows: the actions its widget "
                "offers them now, its stops without a reason, its assignments."
            ),
        ] = None,
    ) -> ViewActions:
        """What the person you talk with may do in the view, for you to propose: whether
        proposals are on here, their permissions (`alarms:ack`, `alarms:shelve`,
        `entities:operate`, `assignments:edit`) and, for an entity, the actions its widget
        offers them now with their fields, its stops of the last 7 days with no reason and
        the reasons it may be given, and its assignments of today and tomorrow, people as
        references; for whoever may assign, the view's shifts of today and tomorrow. For
        FloorMesh's agent in a live view only."""
        principal = caller()
        if principal.agent_conversation is None or runtime.agent is None:
            raise ToolError(ONLY_THE_VIEW_S_AGENT_ACTS)
        granted = await grant(view)
        return await runtime.agent.abilities(
            principal.agent_conversation, granted.view.view_id, entity
        )

    @tool(server, annotations=READ_ONLY)
    async def find_people(
        view: ViewArg,
        query: Annotated[
            str,
            Field(
                min_length=2,
                max_length=100,
                description="What the person wrote of who it is: a surname, a department.",
            ),
        ],
    ) -> PeopleFound:
        """The registry's active people matching what the person you talk with wrote, at
        most 10, each as a reference (`who-…`) with their department, never by name: who to
        name in an assignment you propose. Needs their `assignments:edit` in the view. For
        FloorMesh's agent in a live view only."""
        principal = caller()
        if principal.agent_conversation is None or runtime.agent is None:
            raise ToolError(ONLY_THE_VIEW_S_AGENT_ACTS)
        granted = await grant(view)
        found = await runtime.agent.find_people(
            principal.agent_conversation, granted.view.view_id, query
        )
        return PeopleFound(people=found)

    @tool(server, annotations=READ_ONLY)
    async def route(
        map: MapArg,
        start: Annotated[Vec2, Field(description="Where from, `[x, y]` in metres.")],
        goal: Annotated[Vec2, Field(description="Where to, `[x, y]` in metres.")],
        floor: FloorArg = None,
        to_floor: Annotated[
            str | None, Field(description="The floor `goal` is on, when not `floor`.")
        ] = None,
        avoid: Annotated[
            tuple[Avoid, ...],
            Field(
                description="What not to take: `stairs` (and ramps too steep for a "
                "wheelchair), `elevators`."
            ),
        ] = (),
        version: VersionArg = "published",
        profile: Annotated[
            str | None,
            Field(
                description="Whose way it is: `person` (the default), `wheelchair`, or "
                "another of the map's profiles (`describe_map` lists them), a vehicle's."
            ),
        ] = None,
    ) -> Journey:
        """The quickest way people walk between two points, of a floor or of two, or a
        vehicle goes (`profile`): walks along the walkways (a vehicle's lanes) and around
        what stands in the way, and the stairs, ramps or elevators between floors that it
        takes. Each leg with its points (at each turn), its metres and its seconds."""
        if runtime.maps is None:
            raise ToolError("maps need a database")
        principal = caller()
        info = await runtime.maps.get(principal, map)
        shown = info.draft if version == "draft" else info.published
        if shown is None:
            raise NotFoundError(f"map {map!r} has no {version} version")
        chosen = one_floor(floor, shown.floors)
        reached = one_floor(to_floor, shown.floors) if to_floor is not None else chosen
        return await journey_on_map(
            runtime,
            runtime.maps,
            principal,
            map,
            FloorPoint(floor=chosen, x=start[0], y=start[1]),
            FloorPoint(floor=reached, x=goal[0], y=goal[1]),
            avoid,
            draft=version == "draft",
            profile=profile,
        )


def _summary(entity: LiveEntity, zones: frozenset[str]) -> LiveSummary:
    name = entity.attributes.get("name")
    return LiveSummary(
        id=entity.id,
        kind=entity.kind,
        name=name if isinstance(name, str) else None,
        floor=entity.position.floor,
        x=round(entity.position.x, 3),
        y=round(entity.position.y, 3),
        theta=round(entity.position.theta, 4) if entity.position.theta is not None else None,
        status=entity.status,
        zones=tuple(sorted(zones)),
        alarm=entity.alarm.priority if entity.alarm is not None else None,
        offline=entity.presence is not None and entity.presence.offline_since is not None,
        attributes=_simple(entity.attributes),
        metrics=dict(entity.metrics),
    )


def _simple(attributes: Mapping[str, Any]) -> dict[str, str | float | bool | None]:
    """The attributes an agent reads at a glance: numbers, flags and texts (cut short), the
    first `MAX_ATTRIBUTES`; lists and objects are left to the entity's own tools."""
    simple: dict[str, str | float | bool | None] = {}
    for key, value in attributes.items():
        if len(simple) == MAX_ATTRIBUTES:
            break
        if value is None or isinstance(value, bool | int | float):
            simple[key] = value
        elif isinstance(value, str):
            simple[key] = value[:MAX_TEXT_ATTRIBUTE]
    return simple


def _events_cursor(offset: int, since: datetime, until: datetime, question: str) -> str:
    """A page of events: its range is pinned, so that "now" moving on shifts no page."""
    text = json.dumps([offset, since.isoformat(), until.isoformat(), question])
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _events_page(cursor: str | None, question: str) -> tuple[datetime, datetime, int] | None:
    """The range and the offset a cursor of `view_events` pinned."""
    if cursor is None:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        offset, since, until, of = json.loads(base64.urlsafe_b64decode(padded))
        pinned = datetime.fromisoformat(since), datetime.fromisoformat(until), int(offset)
    except (ValueError, TypeError):
        raise ToolError("the cursor cannot be read: start again without one") from None
    if of != question:
        raise ToolError("the cursor is of another question: start again without one")
    return pinned

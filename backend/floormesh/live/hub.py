"""Live subscriptions: one hub per process, one session per WebSocket connection.

The hub drains the bus and the widget engine once per tick and tells every
session which entities changed. Each session sends at its own pace: it keeps
the set of changed ids, so a slow client gets fewer, larger deltas instead of
a growing backlog. Sessions are closed as soon as their access ends: a share
link revoked, a view or one of its maps changed, and (checked periodically) a
session signed out or a permission withdrawn.
"""

import asyncio
import contextlib
import json
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

import structlog
from pydantic import ValidationError

from floormesh.alarms.models import AlarmOccurrence
from floormesh.auth.access import (
    Access,
    Resource,
    access_to,
)
from floormesh.auth.changes import AccessChange
from floormesh.auth.issuers import looks_like_jwt
from floormesh.auth.tokens import is_api_token
from floormesh.core.aio import finish
from floormesh.core.bus import EventBus, Subscription
from floormesh.core.containment import MAX_DEPTH, anchor
from floormesh.core.events import (
    ALARM_EVENTS,
    AlarmClosed,
    AlarmEvent,
    EntityRemoved,
    EntityUpdated,
    LinkRemoved,
    LinkUpdated,
    LocationStates,
    ZoneEntered,
    ZoneExited,
)
from floormesh.core.locations import LocationIndex, LocationState
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.links.service import LinkService
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.links import CableLinks, RelationLinks
from floormesh.live.privacy import count_people, pseudonym
from floormesh.live.protocol import (
    CLOSE_CODES,
    MAX_CLIENT_MESSAGE,
    PROTOCOL_VERSION,
    LiveEntity,
    LiveEvent,
    LiveLocationState,
    LocationRef,
    PersonCount,
    WsAlarms,
    WsDelta,
    WsDraft,
    WsError,
    WsErrorCode,
    WsEvent,
    WsLocations,
    WsRemoved,
    WsSnapshot,
    WsSubscribe,
    WsWidgets,
)
from floormesh.live.view import Counted
from floormesh.views.errors import NotFoundError, PasswordRequiredError
from floormesh.widgets.engine import WidgetEngine

if TYPE_CHECKING:
    from floormesh.live.drafts import DraftFollowers
log = structlog.get_logger(__name__)

type ZoneEvent = ZoneEntered | ZoneExited
type Message = WsSnapshot | WsDelta | WsRemoved | WsEvent | WsAlarms | WsLocations | WsWidgets
type LocationKey = tuple[str, str]
"""A storage location: its map and code."""


class AlarmFeed(Protocol):
    """The open alarms, and which a view shows (ADR-0027; `alarms.lifecycle`)."""

    @property
    def open(self) -> list[AlarmOccurrence]: ...

    def occurrence(self, rule: str, subject: str) -> AlarmOccurrence | None: ...

    def shown(self, grant: Grant, occurrence: AlarmOccurrence) -> bool: ...


class LocationFeed(Protocol):
    """The storage locations' state (ADR-0040; `views.location_states`)."""

    @property
    def index(self) -> LocationIndex: ...

    def states(self, map_slug: str, codes: Iterable[str] | None = None) -> list[LocationState]: ...


class TransportClosedError(Exception):
    """The client is gone; nothing more can be sent."""


class Transport(Protocol):
    """A WebSocket, seen from the hub (the API layer adapts the framework's)."""

    async def receive(self) -> str | None:
        """The next text message, or `None` once the client has left."""
        ...

    async def send(self, text: str) -> None:
        """Send a text message; raises `TransportClosedError` when the client has left."""
        ...

    async def close(self, code: int, reason: str) -> None: ...


class LiveError(Exception):
    """Ends a connection: reported as an `error` message, then as the close code."""

    def __init__(self, code: WsErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: WsErrorCode = code
        self.message = message

    @property
    def close_code(self) -> int:
        return int(CLOSE_CODES[self.code])


@dataclass(frozen=True, slots=True)
class LiveConfig:
    tick: float = 0.1
    """Seconds between two rounds of deltas."""

    revalidate: float = 30.0
    """Seconds between two checks that each subscriber may still watch its view."""

    subscribe_timeout: float = 10.0
    max_per_share: int = 50
    """Open connections per share link."""

    max_per_user: int = 20
    """Open connections per user."""

    subscribe_rate: int = 30
    """Connections per client address and `subscribe_window`."""

    subscribe_window: float = 60.0
    max_sessions: int = 0
    """Open connections in all; 0: no limit."""

    max_events: int = 256
    """Zone events kept for a session that falls behind; older ones are dropped."""

    def __post_init__(self) -> None:
        if self.tick <= 0 or self.revalidate <= 0:
            raise ValueError("tick and revalidate must be positive")


class RateLimiter:
    """At most `limit` hits per key in a sliding `window` (seconds)."""

    def __init__(
        self, limit: int, window: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = self._clock()
        if len(self._hits) > 10_000:
            self._forget_before(now - self._window)
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True

    def _forget_before(self, cutoff: float) -> None:
        self._hits = {k: h for k, h in self._hits.items() if h and h[-1] > cutoff}


FeedKey = tuple[object, ...]


def feed_key(grant: Grant) -> FeedKey:
    """Subscribers who see the same thing share one feed: the same view at the same
    revision and maps, with the same privacy and the same abilities (DL2)."""
    view = grant.view
    return (
        view.view_id,
        grant.revision,
        view.spec.model_dump_json(),  # the revision says it; a view made in memory may not
        tuple(sorted(grant.map_versions.items(), key=lambda item: item[0])),
        view.persons,
        view.floors,
        view.zone_filter,
        view.anonymous,
        view.can_move,
        view.can_edit_links,
        view.can_operate,
        view.can_acknowledge_alarms,
        view.can_shelve_alarms,
        view.can_call_evacuation,
    )


class LiveFeed:
    """What one view shows its subscribers alike (`feed_key`): worked out once at each
    tick, serialized once, and handed to each of them (DL2). It knows what they
    were sent: a subscriber who joins gets it as its snapshot, then the same changes as
    the others."""

    def __init__(
        self, hub: "LiveHub", grant: Grant, key: FeedKey, only: frozenset[str] | None = None
    ) -> None:
        self.hub = hub
        self.grant = grant
        """The first subscriber's: what the view is and whom its alarms are shown to."""

        self.key = key
        self.view = grant.view
        self.only = only
        """Only these entities, by the ids the view shows (`subscribe` with `entities`)."""

        self._aggregates = self.view.aggregates_people and only is None
        """Head counts: never for a few entities, which could tell where someone is."""
        self.sessions: set[LiveSession] = set()
        self._sent: dict[str, LiveEntity] = {}
        """What the subscribers know, by original entity id."""

        self._people: dict[str, Counted] = {}
        """Aggregated people: floor and zones, by original entity id."""

        self._counts: tuple[PersonCount, ...] | None = None
        self._dirty: set[str] = set()
        self._events: deque[ZoneEvent] = deque(maxlen=hub.config.max_events)
        self._resync = False
        self._wake = asyncio.Event()
        self._seq = 0
        self._library: str | None = None
        """The checksum of new widgets to announce before the next snapshot."""

        self._relations = RelationLinks(self.view)
        """Links derived from what the subscribers were sent (ADR-0021)."""

        self._cables = CableLinks(self.view)
        self._dirty_links: set[str] = set()
        """Cables that changed since the last message."""

        self._alarms: dict[uuid.UUID, AlarmOccurrence] = {}
        """The alarms the subscribers know (ADR-0027); never for share links."""

        self._dirty_alarms: dict[uuid.UUID, AlarmOccurrence | None] = {}
        """Alarms that changed since the last message (`None`: closed)."""

        self._locations: dict[LocationKey, LiveLocationState] = {}
        """The storage locations' states the subscribers know (ADR-0040)."""

        self._dirty_locations: dict[LocationKey, LocationState | None] = {}
        """States that changed since the last message (`None`: cleared)."""

        self._task: asyncio.Task[None] | None = None
        self._started = False

    # --- called by the hub ---------------------------------------------------------------

    def notify(
        self,
        changed: Iterable[str],
        events: Iterable[ZoneEvent],
        links: Iterable[str] = (),
        alarms: dict[uuid.UUID, AlarmOccurrence | None] | None = None,
        locations: dict[LocationKey, LocationState | None] | None = None,
    ) -> None:
        self._dirty.update(changed)
        self._events.extend(events)
        self._dirty_links.update(links)
        if alarms and self._shows_alarms:
            self._dirty_alarms.update(alarms)
        if locations and self._shows_locations:
            self._dirty_locations.update(locations)
        self._wake.set()

    @property
    def _shows_alarms(self) -> bool:
        return self.hub.alarms is not None and not self.view.anonymous

    @property
    def _shows_locations(self) -> bool:
        return self.hub.locations is not None and self.view.spec.locations

    def _location_shown(self, map_slug: str, code: str) -> bool:
        """A location of one of the view's maps, on one of its floors."""
        feed = self.hub.locations
        if feed is None or map_slug not in self.view.spec.maps:
            return False
        location = feed.index.get(map_slug, code)
        return location is not None and location.floor in self.view.floors

    def resync(self) -> None:
        """Send every subscriber a fresh snapshot: changes were lost."""
        self._resync = True
        self._wake.set()

    def widgets_changed(self, checksum: str) -> None:
        """Tell the subscribers to reload their widgets, then send every entity's new look."""
        self._library = checksum
        self.resync()

    # --- subscribers ---------------------------------------------------------------------

    def join(self, session: "LiveSession") -> str:
        """The subscriber's snapshot, serialized. The first one's is worked out; the next
        ones get what the others were sent, and from then on the same changes."""
        if not self._started:
            self._started = True
            snapshot = self._snapshot()
            self.hub.view_updates += len(snapshot.entities)  # worked out, not known already
            self._task = asyncio.create_task(self._run(), name=f"live-feed:{self.view.spec.id}")
        else:
            snapshot = self._known()
        self.sessions.add(session)
        self.hub.updates_sent += len(snapshot.entities)
        return snapshot.model_dump_json()

    def leave(self, session: "LiveSession") -> bool:
        """Whether the feed has no subscriber left (it stops then)."""
        self.sessions.discard(session)
        if self.sessions:
            return False
        if self._task is not None:
            self._task.cancel()
        return True

    def known(self) -> str:
        """What the subscribers know now, as a snapshot: for one that fell behind."""
        snapshot = self._known()
        self.hub.updates_sent += len(snapshot.entities)
        return snapshot.model_dump_json()

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            messages = self._messages()
            texts = [message.model_dump_json() for message in messages]
            if texts:
                sessions = list(self.sessions)
                for session in sessions:
                    session.deliver(texts)
                entities = sum(len(getattr(m, "entities", None) or ()) for m in messages)
                self.hub.view_updates += entities
                self.hub.updates_sent += entities * len(sessions)

    def _messages(self) -> list[Message]:
        if self._resync:
            self._resync = False
            self._dirty.clear()
            self._events.clear()
            self._dirty_links.clear()
            self._dirty_alarms.clear()
            self._dirty_locations.clear()
            messages: list[Message] = []
            if self._library is not None:
                messages.append(WsWidgets(seq=self._next(), checksum=self._library))
                self._library = None
            messages.append(self._snapshot())
            return messages
        dirty, self._dirty = self._dirty, set()
        links, self._dirty_links = self._dirty_links, set()
        events = list(self._events)
        self._events.clear()
        return self._changes(dirty, events, links)

    def _known(self) -> WsSnapshot:
        return WsSnapshot(
            seq=self._seq,
            view=self.view.info(),
            entities=tuple(self._sent.values()),
            persons=self._counts,
            links=(*self._cables.shown, *self._relations.shown),
            alarms=tuple(self._alarms.values()),
            locations=tuple(self._locations.values()),
        )

    # --- what to send --------------------------------------------------------------------

    def _next(self) -> int:
        self._seq += 1
        return self._seq

    def _snapshot(self) -> WsSnapshot:
        self._alarms.clear()
        self._sent.clear()
        self._people.clear()
        for entity in self.hub.store.snapshot():
            if self._wanted(entity.id):
                self._update(entity.id)
        self._counts = (
            count_people(self._people.values(), self.view.min_count) if self._aggregates else None
        )
        self._relations.clear()
        self._relations.update(self._sent, self._sent, self.hub.store, self.hub.widgets)
        self._cables.clear()
        if self.hub.cables is not None:
            ids = [r.spec.id for r in self.hub.cables.records()]
            self._cables.update(ids, self._sent, self.hub.cables, self.hub.store, self.hub.widgets)
        feed = self.hub.alarms
        if feed is not None and self._shows_alarms:
            self._alarms = {o.id: o for o in feed.open if feed.shown(self.grant, o)}
        self._locations.clear()
        if self.hub.locations is not None and self._shows_locations:
            for map_slug in self.view.spec.maps:
                for state in self.hub.locations.states(map_slug):
                    if self._location_shown(map_slug, state.code):
                        self._locations[map_slug, state.code] = _live(map_slug, state)
        return WsSnapshot(
            seq=self._next(),
            view=self.view.info(),
            entities=tuple(self._sent.values()),
            persons=self._counts,
            links=(*self._cables.shown, *self._relations.shown),
            alarms=tuple(self._alarms.values()),
            locations=tuple(self._locations.values()),
        )

    def _wanted(self, entity_id: str) -> bool:
        """Whether an entity may be one of those the subscribers asked for."""
        only = self.only
        if only is None or entity_id in only:
            return True
        view = self.view
        return view.persons == "anonymized" and (
            pseudonym(view.pseudonym_key, view.view_id, entity_id) in only
        )

    def _update(self, entity_id: str) -> tuple[LiveEntity | None, str | None]:
        """Re-evaluate one entity: (payload to send, presented id to remove)."""
        entity = self.hub.store.get(entity_id)
        outcome = None
        if entity is not None:
            # Inside a container without a position of its own: shown where the container is.
            placed = anchor(self.hub.store, entity) if entity.position is None else entity
            where = placed or entity
            outcome = self.view.evaluate(
                entity,
                self.hub.zones.membership(where.id),
                self.hub.widgets,
                where.position if where is not entity else None,
            )
        if self.only is not None and not (
            isinstance(outcome, LiveEntity) and outcome.id in self.only
        ):
            outcome = None  # asked for by its original id, an anonymized person stays unknown
        self._people.pop(entity_id, None)
        if isinstance(outcome, Counted):
            self._people[entity_id] = outcome
        elif outcome is not None:
            previous = self._sent.get(entity_id)
            self._sent[entity_id] = outcome
            return (outcome if outcome != previous else None), None
        gone = self._sent.pop(entity_id, None)
        return None, gone.id if gone is not None else None

    def _changes(
        self, dirty: set[str], events: list[ZoneEvent], cables: set[str] | None = None
    ) -> list[Message]:
        known = {
            entity_id: self._sent[entity_id].id
            for entity_id in dirty | {event.entity_id for event in events}
            if entity_id in self._sent
        }
        upserts: list[LiveEntity] = []
        removed: list[str] = []
        for entity_id in sorted(filter(self._wanted, dirty)):
            payload, gone = self._update(entity_id)
            if payload is not None:
                upserts.append(payload)
            if gone is not None:
                removed.append(gone)
        counts = None
        if self._aggregates:
            fresh = count_people(self._people.values(), self.view.min_count)
            if fresh != self._counts:
                self._counts = counts = fresh
        links, unlinked = self._relations.update(
            self._relations.affected(dirty), self._sent, self.hub.store, self.hub.widgets
        )
        if self.hub.cables is not None:
            touched = (cables or set()) | self.hub.cables.affected(dirty)
            wired, unwired = self._cables.update(
                touched, self._sent, self.hub.cables, self.hub.store, self.hub.widgets
            )
            links, unlinked = [*wired, *links], [*unwired, *unlinked]
        messages: list[Message] = []
        if upserts or counts is not None or links:
            messages.append(
                WsDelta(
                    seq=self._next(), entities=tuple(upserts), persons=counts, links=tuple(links)
                )
            )
        if removed or unlinked:
            messages.append(WsRemoved(seq=self._next(), ids=tuple(removed), links=tuple(unlinked)))
        for event in events:
            shown = self._sent[event.entity_id].id if event.entity_id in self._sent else None
            presented = shown or known.get(event.entity_id)
            if presented is None:
                continue
            live = LiveEvent(name=event.type, ts=event.ts, entity_id=presented, zone=event.zone)
            messages.append(WsEvent(seq=self._next(), event=live))
        if (alarms := self._alarm_changes(dirty)) is not None:
            messages.append(alarms)
        if (locations := self._location_changes()) is not None:
            messages.append(locations)
        return messages

    def _alarm_changes(self, dirty: set[str]) -> WsAlarms | None:
        """The alarms that changed, and those of entities that came into the view or left
        it: shown now, or gone."""
        feed = self.hub.alarms
        if feed is None or not self._shows_alarms:
            return None
        candidates, self._dirty_alarms = self._dirty_alarms, {}
        for alarm in feed.open:
            if alarm.subject_type == "entity" and alarm.subject in dirty:
                candidates.setdefault(alarm.id, alarm)
        shown: list[AlarmOccurrence] = []
        gone: list[uuid.UUID] = []
        for alarm_id, occurrence in candidates.items():
            if occurrence is not None and feed.shown(self.grant, occurrence):
                if self._alarms.get(alarm_id) != occurrence:
                    self._alarms[alarm_id] = occurrence
                    shown.append(occurrence)
            elif self._alarms.pop(alarm_id, None) is not None:
                gone.append(alarm_id)
        if not shown and not gone:
            return None
        return WsAlarms(seq=self._next(), alarms=tuple(shown), gone=tuple(gone))

    def _location_changes(self) -> WsLocations | None:
        """The storage locations whose state changed, of those the view shows; and those
        whose state was cleared."""
        candidates, self._dirty_locations = self._dirty_locations, {}
        if not candidates or not self._shows_locations:
            return None
        states: list[LiveLocationState] = []
        cleared: list[LocationRef] = []
        for (map_slug, code), state in candidates.items():
            if state is not None and self._location_shown(map_slug, code):
                live = _live(map_slug, state)
                if self._locations.get((map_slug, code)) != live:
                    self._locations[map_slug, code] = live
                    states.append(live)
            elif self._locations.pop((map_slug, code), None) is not None:
                cleared.append(LocationRef(map=map_slug, code=code))
        if not states and not cleared:
            return None
        return WsLocations(seq=self._next(), states=tuple(states), cleared=tuple(cleared))


def _live(map_slug: str, state: LocationState) -> LiveLocationState:
    return LiveLocationState.model_construct(**dict(state), map=map_slug)


MAX_BEHIND: Final = 64
"""Messages a subscriber may have waiting; past them, it gets a fresh snapshot instead."""


class LiveSession:
    """One subscriber: its connection and what it may see; what it is sent comes from
    the feed of its view (`LiveFeed`), shared with the subscribers who see the same."""

    def __init__(self, hub: "LiveHub", transport: Transport, grant: Grant) -> None:
        self.hub = hub
        self.transport = transport
        self.grant = grant
        self.view = grant.view
        self.feed: LiveFeed | None = None
        self._outbox: deque[str] = deque()
        self._wake = asyncio.Event()
        self._closing: LiveError | None = None
        self._tasks: tuple[asyncio.Task[None], ...] = ()

    def deliver(self, texts: list[str]) -> None:
        """Messages to send, from the feed. One that cannot keep up gets a snapshot
        of what the others know instead of what it missed."""
        self._outbox.extend(texts)
        if len(self._outbox) > MAX_BEHIND and self.feed is not None:
            self._outbox.clear()
            self._outbox.append(self.feed.known())
        self._wake.set()

    def close(self, error: LiveError) -> None:
        """Stop sending at once, then say why and close."""
        if self._closing is None:
            self._closing = error
        for task in self._tasks:
            task.cancel()

    @property
    def closing(self) -> LiveError | None:
        return self._closing

    # --- connection ----------------------------------------------------------------------

    async def run(self, snapshot: str) -> None:
        """Serve the subscriber until it leaves or the hub closes the session."""
        writer = asyncio.create_task(self._write(snapshot), name="live-writer")
        reader = asyncio.create_task(self._read(), name="live-reader")
        self._tasks = (writer, reader)
        if self._closing is not None:  # closed before it started
            writer.cancel()
            reader.cancel()
        try:
            await asyncio.wait(self._tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        error = self._closing or self._failure(writer) or self._failure(reader)
        if error is not None:
            await goodbye(self.transport, error)

    @staticmethod
    def _failure(task: asyncio.Task[None]) -> LiveError | None:
        if task.cancelled() or task.exception() is None:
            return None
        exception = task.exception()
        if isinstance(exception, LiveError):
            return exception
        if isinstance(exception, TransportClosedError):
            return None
        log.error("live session failed", exc_info=exception)
        return LiveError("unavailable", "internal error")

    async def _read(self) -> None:
        if await self.transport.receive() is None:
            return
        raise LiveError(
            "bad_request", "already subscribed: open another connection for another view"
        )

    async def _write(self, snapshot: str) -> None:
        await self.transport.send(snapshot)
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._outbox:
                await self.transport.send(self._outbox.popleft())


async def goodbye(transport: Transport, error: LiveError) -> None:
    """Tell the client why (if it still listens), then close with the matching code."""
    message = WsError(code=error.code, message=error.message).model_dump_json()
    with contextlib.suppress(TransportClosedError, TimeoutError):
        async with asyncio.timeout(1.0):
            await transport.send(message)
    with contextlib.suppress(TransportClosedError):
        await transport.close(error.close_code, error.code)


class LiveHub:
    def __init__(
        self,
        *,
        store: EntityStore,
        zones: ZoneEngine,
        bus: EventBus,
        widgets: WidgetEngine,
        access: ViewAccess | None = None,
        config: LiveConfig | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        cables: LinkService | None = None,
        alarms: AlarmFeed | None = None,
        locations: LocationFeed | None = None,
        drafts: "DraftFollowers | None" = None,
    ) -> None:
        self.store = store
        self.cables = cables
        self.alarms = alarms
        """The open alarms (ADR-0027), when there is a database."""
        self.locations = locations
        """The storage locations' state (ADR-0040), when there is a database."""
        """The workspace's cables (ADR-0021), when there is a database."""
        self.zones = zones
        self.bus = bus
        self.on_tick: Callable[[float], None] | None = None
        """Told how long each tick took, in seconds (`/metrics`)."""
        self.widgets = widgets
        self.config = config or LiveConfig()
        self._access = access
        self.drafts = drafts
        """Connections following maps' drafts (iteration 16)."""
        self._services = access.services if access is not None else None
        self._limiter = RateLimiter(
            self.config.subscribe_rate, self.config.subscribe_window, clock=monotonic
        )
        self._sessions: set[LiveSession] = set()
        self._feeds: dict[FeedKey, LiveFeed] = {}
        self.updates_sent = 0
        """Entity updates handed to sessions so far: the load they make (ADR-0033)."""
        self.view_updates = 0
        """Entity updates the feeds worked out so far, once a feed whatever its sessions."""
        self.busy: Callable[[], bool] = lambda: False
        """Whether the server has more work than time: new sessions wait (ADR-0033)."""
        """One per view as its subscribers see it (DL2)."""
        self._subscription: Subscription | None = None
        self._dropped = 0
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def sessions(self) -> frozenset[LiveSession]:
        return frozenset(self._sessions)

    # --- lifecycle -----------------------------------------------------------------------

    async def start(self) -> None:
        self._subscription = self.bus.subscribe(
            EntityUpdated,
            EntityRemoved,
            ZoneEntered,
            ZoneExited,
            LinkUpdated,
            LinkRemoved,
            *ALARM_EVENTS,
            LocationStates,
            maxsize=16384,
            name="live",
        )
        self._dropped = 0
        self._tasks = [
            asyncio.create_task(self._every(self.config.tick, self._tick_async), name="live-tick"),
            asyncio.create_task(
                self._every(self.config.revalidate, self.revalidate), name="live-revalidate"
            ),
        ]

    async def stop(self) -> None:
        for session in list(self._sessions):
            session.close(LiveError("shutdown", "the server is stopping"))
        feeds = [feed._task for feed in self._feeds.values() if feed._task is not None]
        self._feeds.clear()
        for task in [*self._tasks, *feeds]:
            task.cancel()
        for task in feeds:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        if self._subscription is not None:
            self._subscription.close()
            self._subscription = None

    @staticmethod
    async def _every(seconds: float, action: Callable[[], Awaitable[None]]) -> None:
        while True:
            await asyncio.sleep(seconds)
            try:
                await finish(action())  # checks may query the database
            except Exception:
                log.exception("live hub task failed")

    async def _tick_async(self) -> None:
        started = time.perf_counter()
        self.tick()
        if self.on_tick is not None:
            self.on_tick(time.perf_counter() - started)

    def tick(self) -> None:
        """Gather what changed since the last tick and tell every session."""
        if self._subscription is None:
            return
        changed = self.widgets.drain_changed()
        events: list[ZoneEvent] = []
        links: set[str] = set()
        alarms: dict[uuid.UUID, AlarmOccurrence | None] = {}
        locations: dict[LocationKey, LocationState | None] = {}
        for event in self._subscription.drain():
            if isinstance(event, EntityUpdated | EntityRemoved):
                changed.add(event.entity.id)
            elif isinstance(event, ZoneEntered | ZoneExited):
                changed.add(event.entity_id)
                events.append(event)
            elif isinstance(event, LinkUpdated | LinkRemoved):
                links.add(event.link.id)
            elif isinstance(event, AlarmEvent) and self.alarms is not None:
                current = self.alarms.occurrence(event.rule, event.subject)
                closed = isinstance(event, AlarmClosed) or current is None
                if closed or (current is not None and current.id != event.occurrence):
                    alarms[event.occurrence] = None
                if current is not None and not isinstance(event, AlarmClosed):
                    alarms[current.id] = current
            elif isinstance(event, LocationStates):
                for change in event.changes:
                    locations[event.map, change.code] = change.state
        changed |= self._contained(changed)
        if self._subscription.dropped != self._dropped:
            self._dropped = self._subscription.dropped
            for feed in self._feeds.values():
                feed.resync()
            return
        if changed or events or links or alarms or locations:
            for feed in self._feeds.values():
                feed.notify(changed, events, links, alarms, locations)

    def _contained(self, changed: set[str]) -> set[str]:
        """What is inside the changed entities: shown where they are, it moves with them."""
        found: set[str] = set()
        level = changed
        for _ in range(MAX_DEPTH):
            level = {c for parent in level for c in self.store.children(parent)} - found - changed
            if not level:
                break
            found |= level
        return found

    # --- connections ---------------------------------------------------------------------

    async def serve(
        self,
        transport: Transport,
        *,
        session_token: str | None,
        origin_allowed: bool,
        address: str,
    ) -> None:
        """Handle one connection, from its `subscribe` to its close."""
        try:
            if not self._limiter.allow(address):
                raise LiveError("rate_limited", "too many connections from this address")
            request = await self._read_subscribe(transport)
            if request.map is not None:
                await self._follow_draft(transport, request.map, session_token, origin_allowed)
                return
            grant = await self.authorize(
                request, session_token=session_token, origin_allowed=origin_allowed
            )
            only = frozenset(request.entities) if request.entities is not None else None
            await self.watch(transport, grant, only)
        except LiveError as error:
            await goodbye(transport, error)
        except TransportClosedError:
            pass

    async def _follow_draft(
        self, transport: Transport, slug: str, session_token: str | None, origin_allowed: bool
    ) -> None:
        """Tell an editor of the map each change of its draft until it leaves."""
        access, drafts = self._access, self.drafts
        if access is None or drafts is None:
            raise LiveError("unavailable", "drafts need a database")
        if not origin_allowed:
            raise LiveError("forbidden_origin", "this origin may not use the session")
        principal = await access.services.auth.principal(session_token) if session_token else None
        if principal is None:
            raise LiveError("unauthenticated", "sign in to follow a draft")
        try:
            info = await access.services.maps.get(principal, slug)
        except NotFoundError:
            raise LiveError("not_found", f"unknown map {slug!r}") from None
        if info.access not in ("write", "admin"):
            raise LiveError("not_found", f"you do not edit the map {slug!r}")
        draft = info.draft
        etag = f"{draft.number}.{draft.revision}" if draft is not None else None
        now = WsDraft(
            map=slug, change="current", etag=etag, by=None, via=None, at=utc_now(),
            agent=drafts.agent(slug),
        )  # fmt: skip
        await drafts.follow(transport, now)

    async def watch(
        self, transport: Transport, grant: Grant, only: frozenset[str] | None = None
    ) -> None:
        """Stream a view to an authorized subscriber until it leaves or is closed; with
        `only`, just those of its entities."""
        session = LiveSession(self, transport, grant)
        self._attach(session)
        key = (*feed_key(grant), only)
        feed = self._feeds.get(key)
        if feed is None:
            feed = self._feeds[key] = LiveFeed(self, grant, key, only)
        session.feed = feed
        snapshot = feed.join(session)
        log.info(
            "live subscription",
            view=grant.view.spec.id,
            user=grant.username,
            share_link=str(grant.link_id) if grant.link_id else None,
            persons=grant.view.persons,
            entities=len(only) if only is not None else None,
        )
        try:
            await session.run(snapshot)
        finally:
            self._sessions.discard(session)
            if feed.leave(session) and self._feeds.get(key) is feed:
                del self._feeds[key]
            if session.closing is not None:
                log.info(
                    "live subscription closed", view=grant.view.spec.id, reason=session.closing.code
                )

    def _attach(self, session: LiveSession) -> None:
        grant, config = session.grant, self.config
        if config.max_sessions and len(self._sessions) >= config.max_sessions:
            raise LiveError(
                "server_busy", f"this server shows {config.max_sessions} live views at most"
            )
        if self.busy():
            raise LiveError(
                "server_busy", "the server has more work than time: it tries again in a moment"
            )
        link, user = grant.link_id, grant.user_id
        if link is not None and self._count("link_id", link) >= config.max_per_share:
            raise LiveError("too_many_connections", "too many connections for this share link")
        if user is not None and self._count("user_id", user) >= config.max_per_user:
            raise LiveError("too_many_connections", "too many connections for this user")
        self._sessions.add(session)

    def _count(self, field: str, value: uuid.UUID) -> int:
        return sum(1 for session in self._sessions if getattr(session.grant, field) == value)

    async def _read_subscribe(self, transport: Transport) -> WsSubscribe:
        try:
            async with asyncio.timeout(self.config.subscribe_timeout):
                text = await transport.receive()
        except TimeoutError:
            raise LiveError("timeout", "expected a subscribe message") from None
        if text is None:
            raise TransportClosedError
        if len(text) > MAX_CLIENT_MESSAGE:
            raise LiveError("bad_request", "message too long")
        try:
            data = json.loads(text)
        except ValueError:
            raise LiveError("bad_request", "messages are JSON objects") from None
        if isinstance(data, dict) and data.get("protocol", PROTOCOL_VERSION) != PROTOCOL_VERSION:
            raise LiveError(
                "unsupported_protocol", f"this server speaks protocol {PROTOCOL_VERSION}"
            )
        try:
            return WsSubscribe.model_validate(data)
        except ValidationError as error:
            raise LiveError("bad_request", _describe(error)) from None

    # --- access --------------------------------------------------------------------------

    async def authorize(
        self, request: WsSubscribe, *, session_token: str | None, origin_allowed: bool
    ) -> Grant:
        """Check who may watch what, and compile the view for them."""
        access = self._access
        if access is None:
            raise LiveError("unavailable", "live views need a database")
        if request.share is not None:
            try:
                return await access.for_share(request.share, request.password)
            except PasswordRequiredError as error:
                raise LiveError("password_required", str(error)) from None
            except NotFoundError:
                raise LiveError("not_found", "unknown or expired share link") from None
        if not origin_allowed:
            raise LiveError("forbidden_origin", "this origin may not use the session")
        principal = await access.services.auth.principal(session_token) if session_token else None
        if principal is None:
            raise LiveError("unauthenticated", "sign in, or use a share link")
        slug = request.view or ""
        try:
            return await access.for_user(principal, slug, session_token=session_token)
        except NotFoundError:
            raise LiveError("not_found", f"unknown view {slug!r}") from None

    # --- closing -------------------------------------------------------------------------

    async def link_revoked(self, link_id: uuid.UUID) -> None:
        for session in list(self._sessions):
            if session.grant.link_id == link_id:
                session.close(LiveError("access_ended", "the share link was revoked"))

    async def view_changed(self, view_id: uuid.UUID) -> None:
        for session in [s for s in self._sessions if s.view.view_id == view_id]:
            link = session.grant.link_id
            if link is not None and not await self._link_active(link):
                session.close(LiveError("access_ended", "the share link is no longer active"))
            else:
                session.close(LiveError("view_changed", "the view changed: subscribe again"))

    async def _link_active(self, link_id: uuid.UUID) -> bool:
        return self._services is not None and await self._services.shares.is_active(link_id)

    async def widgets_changed(self, checksum: str) -> None:
        """The widgets changed: every subscriber reloads them and gets a fresh snapshot."""
        for feed in list(self._feeds.values()):
            feed.widgets_changed(checksum)

    async def maps_changed(self) -> None:
        if self._services is None or not self._sessions:
            return
        versions = await self._services.maps.published_versions()
        for session in list(self._sessions):
            if any(versions.get(slug) != v for slug, v in session.grant.map_versions.items()):
                session.close(
                    LiveError("view_changed", "a map of the view changed: subscribe again")
                )

    async def access_changed(self, change: AccessChange) -> None:
        """Someone's access changed (DS3): check the subscriptions concerned at once, and
        close those whose credential ended without asking the database."""
        for session in list(self._sessions):
            grant = session.grant
            if grant.link_id is not None:
                continue
            if change.credential is not None and grant.session_token == change.credential:
                session.close(_ended(grant))
            elif change.concerns(grant.user_id):
                try:
                    error = await self._recheck(grant)
                except Exception:
                    log.exception("live access check failed", view=session.view.spec.id)
                    continue
                if error is not None:
                    session.close(error)

    async def revalidate(self) -> None:
        """Close sessions whose access ended: links, sessions, permissions."""
        for session in list(self._sessions):
            try:
                error = await self._recheck(session.grant)
            except Exception:
                log.exception("live access check failed", view=session.view.spec.id)
                continue
            if error is not None:
                session.close(error)

    async def _recheck(self, grant: Grant) -> LiveError | None:
        services = self._services
        if services is None:
            return None
        if grant.link_id is not None:
            if await services.shares.is_active(grant.link_id):
                return None
            return LiveError("access_ended", "the share link is no longer active")
        principal = await services.auth.principal(grant.session_token)
        if principal is None:
            return _ended(grant)
        found = await services.views.spec_of(grant.view.view_id)
        if found is None:
            return LiveError("view_changed", "the view changed: subscribe again")
        row, spec = found
        resource = Resource("view", row.id, row.visibility)  # type: ignore[arg-type]
        if access_to(principal, resource) is Access.NONE:
            return LiveError("access_ended", "you can no longer see this view")
        abilities = ViewAccess.abilities(principal, resource)
        if (
            row.revision != grant.revision
            or ViewAccess.persons_for(principal, spec, resource) != grant.view.persons
            or any(getattr(grant.view, name) != value for name, value in abilities.items())
        ):
            return LiveError("view_changed", "the view changed: subscribe again")
        return None


def _ended(grant: Grant) -> LiveError:
    if grant.session_token is not None and is_api_token(grant.session_token):
        return LiveError("access_ended", "the API token was revoked or expired")
    if grant.session_token is not None and looks_like_jwt(grant.session_token):
        return LiveError("access_ended", "the token expired")
    return LiveError("access_ended", "the session ended")


def _describe(error: ValidationError) -> str:
    """Validation problems, without echoing the input (it may hold a password)."""
    problems = [
        f"{'.'.join(str(part) for part in e['loc']) or 'message'}: {e['msg']}"
        for e in error.errors(include_input=False, include_url=False)
    ]
    return "; ".join(problems)[:500]

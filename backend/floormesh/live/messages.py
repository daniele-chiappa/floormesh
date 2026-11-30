"""Entities' messages through a view (iteration 11, DN4): posting one, and reading the
entity's journal.

Messages are `entity.message` events: their sources are connectors (an MQTT mapping's
`message`, the simulator's faults), widgets' actions that call an integration, and this
API. The history keeps them (ADR-0023), which is the journal: as long as the history is
kept, the last `MAX_JOURNAL` of an entity at a time.

Anyone the view shows the entity to reads its journal; posting needs `entities:operate`
on the view (people, and API tokens with it). People never have messages: the view
does not show them as themselves.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Final

from pydantic import Field, JsonValue, StringConstraints

from floormesh.auth.access import Principal
from floormesh.core.events import EntityMessage, MessageSeverity
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.timeline import HistoryReader
from floormesh.core.types import utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.live.access import ViewAccess
from floormesh.live.actions import reach
from floormesh.live.moves import RateLimit
from floormesh.views.errors import ForbiddenError
from floormesh.widgets.engine import WidgetEngine

MAX_JOURNAL: Final = 1000
"""Messages of an entity one read gives at most."""

MESSAGES_A_MINUTE: Final = 120


class MessagePost(ContractModel):
    """A message about an entity, posted through the API."""

    severity: MessageSeverity = "info"
    code: Annotated[str, StringConstraints(max_length=64)] | None = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    data: dict[str, JsonValue] = Field(default_factory=dict)


class MessageJournal(ContractModel):
    """An entity's messages, the newest first."""

    messages: tuple[EntityMessage, ...]
    more: bool
    """Older ones are left: ask again `before` the oldest of these."""


class MessageService:
    def __init__(
        self,
        access: ViewAccess,
        store: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        publish: Callable[[EntityMessage], None],
        history: HistoryReader | None,
        *,
        clock: Callable[[], datetime] = utc_now,
        rate: RateLimit | None = None,
    ) -> None:
        self._access = access
        self._store = store
        self._zones = zones
        self._widgets = widgets
        self._publish = publish
        self._history = history
        self._clock = clock
        self._rate = rate or RateLimit(limit=MESSAGES_A_MINUTE, window=60.0)

    async def post(
        self, principal: Principal, view: str, entity_id: str, body: MessagePost
    ) -> EntityMessage:
        grant = await self._access.for_user(principal, view)
        if not grant.view.can_operate:
            raise ForbiddenError(
                "posting messages in this view needs the permission entities:operate"
            )
        self._rate.check(str(principal.user_id))
        entity, _ = reach(grant, self._store, self._zones, self._widgets, entity_id)
        message = EntityMessage(
            ts=self._clock(),
            entity_id=entity.id,
            severity=body.severity,
            code=body.code,
            text=body.text,
            source=f"api:{principal.username}",
            data=body.data,
        )
        self._publish(message)
        return message

    async def journal(
        self,
        principal: Principal,
        view: str,
        entity_id: str,
        *,
        limit: int = 50,
        before: datetime | None = None,
    ) -> MessageJournal:
        grant = await self._access.for_user(principal, view)
        entity, _ = reach(grant, self._store, self._zones, self._widgets, entity_id)
        if self._history is None:
            return MessageJournal(messages=(), more=False)
        limit = max(1, min(limit, MAX_JOURNAL))
        rows = await self._history.events_of(entity.id, "entity.message", limit + 1, before)
        messages = tuple(EntityMessage.model_validate(row.data) for row in rows[:limit])
        return MessageJournal(messages=messages, more=len(rows) > limit)

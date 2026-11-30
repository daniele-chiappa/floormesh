"""The gateway between map editors, live views and the agent service (ADR-0071, ADR-0072).

An editor opens one of its person's conversations on a map, on the WebSocket
`/api/maps/{slug}/agent`, and a live view one on the view, on `/api/views/{slug}/agent`;
each message it says is a turn, which the gateway passes on to the conversation's session
in the agent service and whose events it sends back to every page showing the
conversation. The turn belongs to the gateway, not to a page: it goes on when the page
closes, and a page opening the conversation again finds it. A view's conversation reads
only: it has no draft to lock, snapshot or undo.

A session is opened for a conversation's first message, with a delegated token of its
own (`floormesh.agent.tokens`), and let go (the token revoked) once no editor has shown
the conversation for `FLOORMESH_AGENT_IDLE`, or to make room for another: its next
message resumes it. Sessions are few (`FLOORMESH_AGENT_MAX_CONVERSATIONS`, and
`_PER_PERSON` each); one turn at a time works on a map's draft.
"""

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal

import structlog
from pydantic import ValidationError

from floormesh.agent.prompt import (
    facts,
    system_prompt,
    turn_text,
    view_facts,
    view_system_prompt,
    view_turn_text,
)
from floormesh.agent.proposals import PersonFound, Proposals, Proposed, ViewActions
from floormesh.agent.protocol import (
    MAX_EDITOR_MESSAGE,
    AgentConversation,
    AgentConversationSummary,
    AgentDecide,
    AgentError,
    AgentErrorCode,
    AgentFromEditor,
    AgentFromView,
    AgentLimits,
    AgentOpen,
    AgentProposal,
    AgentProposed,
    AgentSay,
    AgentServiceEvent,
    AgentShow,
    AgentStatus,
    AgentStop,
    AgentText,
    AgentTool,
    AgentToolRecord,
    AgentToolResult,
    AgentTurnEnded,
    AgentTurnRecord,
    AgentTurnStarted,
    AgentUndo,
    AgentUndone,
    AgentViewSay,
    ConversationStatus,
    ProposedAction,
    ServiceEnd,
    ServiceReady,
    ServiceSay,
    ServiceStart,
    ServiceStop,
    ShownOnMap,
    TurnStatus,
)
from floormesh.agent.service import AgentService, AgentUnavailableError, ServiceLink
from floormesh.agent.store import ConversationStore
from floormesh.agent.tokens import LIFETIME, AgentTokens
from floormesh.auth.access import Principal
from floormesh.auth.service import AuthService
from floormesh.core.model import ContractModel
from floormesh.core.types import utc_now
from floormesh.live.drafts import DraftFollowers
from floormesh.live.hub import Transport, TransportClosedError
from floormesh.live.privacy import effective_privacy
from floormesh.live.protocol import CloseCode, WsDraftAgent
from floormesh.settings import Settings
from floormesh.storage import audit
from floormesh.storage.tables import Conversation, ConversationTurn
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
)
from floormesh.views.maps import DraftSnapshot, DraftState, MapService
from floormesh.views.models import MapInfo, ViewInfo
from floormesh.views.views import ViewService

log = structlog.get_logger(__name__)

FLOORMESH_TOOLS: Final = "mcp__floormesh__"
STOP_GRACE: Final = 30.0
"""Seconds a turn has to end once stopped, before its session is closed."""

FORGET_EVERY: Final = 3600.0
RENEW_BEFORE: Final = timedelta(hours=1)
"""A session whose token has less left than this is opened again, with a new token."""

TITLE: Final = 120

VIEW_OFF: Final = "the agent is off in this view"

ACTIONS_OFF: Final = (
    "actions are off in this view: say where in the view the person does it, and show it"
)

ONLY_THE_VIEW_S_AGENT: Final = "only the agent of a conversation in this view does this"

PUBLISHED: Final = "the turn published the map or rolled it back: Undo cannot take that back"
THROWN_AWAY: Final = "the turn threw the draft away: Undo cannot take that back"

_CLOSES: Final[dict[AgentErrorCode, CloseCode]] = {
    "bad_request": CloseCode.BAD_REQUEST,
    "unsupported_protocol": CloseCode.BAD_REQUEST,
    "unauthenticated": CloseCode.UNAUTHORIZED,
    "forbidden_origin": CloseCode.FORBIDDEN,
    "forbidden": CloseCode.FORBIDDEN,
    "not_found": CloseCode.NOT_FOUND,
    "too_many_conversations": CloseCode.TOO_MANY,
    "agent_unavailable": CloseCode.UNAVAILABLE,
    "shutdown": CloseCode.SHUTDOWN,
}
"""The errors that close the editor's connection, with their close codes."""


async def _refuse(transport: Transport, code: AgentErrorCode, message: str) -> None:
    with contextlib.suppress(TransportClosedError):
        await transport.send(AgentError(code=code, message=message).model_dump_json())
    await transport.close(_CLOSES[code], message[:120])


class _RefusedError(Exception):
    def __init__(self, code: AgentErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: AgentErrorCode = code
        self.message = message


type SubjectKind = Literal["map", "view"]


@dataclass(frozen=True, slots=True)
class _Subject:
    """What a conversation is on: a map, in its editor, or a live view."""

    kind: SubjectKind
    id: uuid.UUID
    slug: str


@dataclass(eq=False)
class _Editor:
    """A page showing a conversation: a map's editor, or a live view."""

    transport: Transport
    principal: Principal
    subject: _Subject
    conversation: "_Conversation | None" = None
    closed: bool = False

    async def send(self, message: ContractModel) -> bool:
        if self.closed:
            return False
        try:
            await self.transport.send(message.model_dump_json())
        except TransportClosedError:
            self.closed = True
            return False
        return True

    async def fail(self, code: AgentErrorCode, message: str) -> None:
        if code not in _CLOSES:
            await self.send(AgentError(code=code, message=message))
        elif not self.closed:
            self.closed = True
            await _refuse(self.transport, code, message)


@dataclass(eq=False)
class _Live:
    """A conversation's session, open in the service."""

    link: ServiceLink
    issued: datetime
    reader: "asyncio.Task[None] | None" = None
    closing: bool = False


@dataclass(eq=False)
class _Turn:
    number: int
    said: str
    at: datetime
    before: DraftSnapshot | None = None
    reply: list[str] = field(default_factory=list)
    tools: dict[str, AgentToolRecord] = field(default_factory=dict)
    why_stopped: str | None = None
    watchdog: "asyncio.Task[None] | None" = None
    shown: ShownOnMap | None = None
    """What it showed last on the person's map, in a live view."""

    time_zone: str | None = None
    """The person's, in a live view: what proposals tell times in."""

    proposals: dict[uuid.UUID, AgentProposal] = field(default_factory=dict)
    """What the agent proposed in it, in a live view, each as it is now (ADR-0073)."""

    def record(self) -> AgentTurnRecord:
        return AgentTurnRecord(
            turn=self.number,
            said=self.said,
            reply="".join(self.reply),
            tools=tuple(self.tools.values()),
            shown=self.shown,
            proposals=tuple(self.proposals.values()),
            at=self.at,
        )


@dataclass(eq=False)
class _Conversation:
    id: uuid.UUID
    user_id: uuid.UUID
    map_id: uuid.UUID | None
    view_id: uuid.UUID | None
    """Its map, or its view: one of the two."""

    slug: str
    status: ConversationStatus
    cost_usd: float
    turns: int
    session_id: str | None
    by: str = ""
    """The person's name, for the draft's other editors."""

    editors: set[_Editor] = field(default_factory=set)
    live: _Live | None = None
    turn: _Turn | None = None
    used: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    idle: "asyncio.Task[None] | None" = None

    @classmethod
    def of(cls, row: Conversation, slug: str) -> "_Conversation":
        return cls(
            id=row.id,
            user_id=row.user_id,
            map_id=row.map_id,
            view_id=row.view_id,
            slug=slug,
            status=row.status,  # type: ignore[arg-type]
            cost_usd=row.cost_usd,
            turns=row.turns,
            session_id=row.session_id,
        )

    @property
    def on_view(self) -> bool:
        return self.view_id is not None

    def is_on(self, subject: _Subject) -> bool:
        return (self.view_id if subject.kind == "view" else self.map_id) == subject.id


def _where(subject: _Subject) -> dict[str, uuid.UUID]:
    """The store's arguments for conversations on `subject`."""
    return {"view_id": subject.id} if subject.kind == "view" else {"map_id": subject.id}


def _may_edit(site: MapInfo) -> bool:
    return site.access in ("write", "admin")


def _cancel(task: "asyncio.Task[None] | None") -> None:
    if task is not None and task is not asyncio.current_task():
        task.cancel()


async def _stopped(task: "asyncio.Task[None] | None") -> None:
    """Cancel a task and wait for it to have stopped."""
    if task is None or task is asyncio.current_task():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task


class AgentGateway:
    def __init__(
        self,
        *,
        settings: Settings,
        store: ConversationStore,
        tokens: AgentTokens,
        maps: MapService,
        auth: AuthService,
        service: AgentService | None,
        views: ViewService | None = None,
        drafts: DraftFollowers | None = None,
        proposals: Proposals | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.settings = settings
        self._views = views
        self._proposals = proposals
        """What the agent proposes in live views (ADR-0073); `None` without the services."""
        """The live views; without them, the agent is in map editors only."""
        self._drafts = drafts
        """The drafts' editors, told whose agent is at work on a draft."""
        self.store = store
        self.service = service
        """The agent service; `None` when the agent is off."""
        self._tokens = tokens
        self._maps = maps
        self._auth = auth
        self._clock = clock
        self._conversations: dict[uuid.UUID, _Conversation] = {}
        self._editors: set[_Editor] = set()
        self._working: dict[uuid.UUID, uuid.UUID] = {}
        """A map's draft, and the conversation with a turn on it."""
        self._forgetting: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def limits(self) -> AgentLimits:
        s = self.settings
        return AgentLimits(
            model=s.agent_model, max_turns=s.agent_max_turns, max_budget_usd=s.agent_max_budget_usd
        )

    # --- lifecycle ---------------------------------------------------------------------------

    async def start(self) -> None:
        await self.recover()
        self._forgetting = asyncio.create_task(self._forget())

    async def recover(self) -> None:
        """End the turns a stopped server left under way."""
        unfinished = await self.store.recover()
        for turn in unfinished:
            if turn.map_id is None:
                continue  # a live view's: nothing to undo
            # Undo may take it back while the draft is as the turn left it.
            before = DraftSnapshot.model_validate(turn.before) if turn.before else None
            state = await self._maps.draft_state(turn.map_id)
            after, _ = _undoable(state, before)
            if after is not None:
                await self.store.may_undo(turn.conversation_id, turn.number, after)
        if unfinished:
            log.warning("agent turns ended by a restart", turns=len(unfinished))

    async def stop(self) -> None:
        await _stopped(self._forgetting)
        self._forgetting = None
        for conversation in list(self._conversations.values()):
            if conversation.turn is not None:
                if conversation.live is not None:
                    await conversation.live.link.send(ServiceStop())
                await self._end_turn(conversation, "error", None, "the server is stopping")
            await self._release(conversation)
        for editor in list(self._editors):
            await editor.fail("shutdown", "the server is stopping")
        for task in list(self._tasks):
            await _stopped(task)  # before the database goes: none holds a connection

    async def _forget(self) -> None:
        while True:
            try:
                forgotten = await self.store.forget(self._clock() - self.settings.agent_history)
                if forgotten:
                    log.info("agent conversations forgotten", conversations=forgotten)
            except Exception:
                log.exception("agent conversations not forgotten")
            await asyncio.sleep(FORGET_EVERY)

    def _later(self, work: Coroutine[Any, Any, None]) -> "asyncio.Task[None]":
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # --- the REST status ---------------------------------------------------------------------

    async def status(self, principal: Principal, slug: str) -> AgentStatus:
        site = await self._maps.get(principal, slug)
        if not _may_edit(site):
            raise ForbiddenError(f"the agent needs map.edit on map {slug!r}")
        rows = await self.store.of(principal.user_id, map_id=site.id)
        return await self._status(rows, enabled=self.service is not None)

    async def view_status(self, principal: Principal, slug: str) -> AgentStatus:
        """Whether the agent is on in the view, and the person's conversations there:
        anyone who may read the view (`NotFoundError` otherwise)."""
        view = await self._view(principal, slug)
        rows = await self.store.of(principal.user_id, view_id=view.id)
        on = self._on_in(view)
        status = await self._status(rows, enabled=on)
        return status.model_copy(update={"actions": on and self._acts_in(view)})

    def _on_in(self, view: ViewInfo) -> bool:
        return self.service is not None and self.settings.agent_views and view.spec.agent

    def _acts_in(self, view: ViewInfo) -> bool:
        """Whether the agent proposes actions in the view (ADR-0073)."""
        return (
            self._proposals is not None and self.settings.agent_actions and view.spec.agent_actions
        )

    async def _view(self, principal: Principal, slug: str) -> ViewInfo:
        if self._views is None:
            raise NotFoundError("views need a database")
        return await self._views.get(principal, slug)

    async def _status(self, rows: Sequence[Conversation], *, enabled: bool) -> AgentStatus:
        firsts = await self.store.firsts([row.id for row in rows])
        held = self._conversations
        return AgentStatus(
            enabled=enabled,
            limits=self.limits if enabled else None,
            conversations=tuple(
                AgentConversationSummary(
                    id=row.id,
                    status=held[row.id].status if row.id in held else row.status,  # type: ignore[arg-type]
                    title=" ".join(firsts.get(row.id, "").split())[:TITLE],
                    turns=row.turns,
                    cost_usd=row.cost_usd,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ),
        )

    # --- an editor ---------------------------------------------------------------------------

    async def serve(
        self,
        transport: Transport,
        slug: str,
        *,
        token: str | None,
        origin_allowed: bool,
        on: SubjectKind = "map",
    ) -> None:
        """A map editor's connection, or a live view's (`on`), until it closes."""
        if not origin_allowed:
            await _refuse(transport, "forbidden_origin", "a page FloorMesh does not trust")
            return
        principal = await self._auth.principal(token) if token else None
        if principal is None:
            await _refuse(transport, "unauthenticated", "sign in first")
            return
        try:
            subject = await self._subject(principal, slug, on)
        except _RefusedError as refused:
            await _refuse(transport, refused.code, refused.message)
            return
        editor = _Editor(transport, principal, subject)
        self._editors.add(editor)
        try:
            while not editor.closed and (raw := await transport.receive()) is not None:
                message = await self._read(editor, raw)
                if message is None:
                    return
                await self._handle(editor, message)
        finally:
            self._editors.discard(editor)
            self._detach(editor)

    async def _subject(self, principal: Principal, slug: str, on: SubjectKind) -> _Subject:
        """What an editor or a view may talk with the agent on; `_RefusedError` if not."""
        if on == "map":
            try:
                site = await self._maps.get(principal, slug)
            except NotFoundError:
                raise _RefusedError("not_found", f"no map {slug!r}") from None
            if not _may_edit(site):
                raise _RefusedError("forbidden", "the agent works for people who may edit the map")
            subject = _Subject("map", site.id, site.slug)
        else:
            try:
                view = await self._view(principal, slug)
            except NotFoundError:
                raise _RefusedError("not_found", f"no view {slug!r}") from None
            if self.service is not None and not self._on_in(view):
                raise _RefusedError("agent_unavailable", VIEW_OFF)
            subject = _Subject("view", view.id, view.slug)
        if self.service is None:
            raise _RefusedError("agent_unavailable", "the agent is off on this instance")
        return subject

    @staticmethod
    async def _read(
        editor: _Editor, raw: str
    ) -> AgentOpen | AgentSay | AgentViewSay | AgentStop | AgentUndo | AgentDecide | None:
        if len(raw) > MAX_EDITOR_MESSAGE:
            await editor.fail("bad_request", "the message is too long")
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            await editor.fail("bad_request", "a message is a JSON object")
            return None
        if isinstance(data, dict) and data.get("v") != 1:
            await editor.fail("unsupported_protocol", "this server speaks version 1")
            return None
        try:
            if editor.subject.kind == "view":
                return AgentFromView.model_validate(data).root
            return AgentFromEditor.model_validate(data).root
        except ValidationError as error:
            first = error.errors(include_url=False)[0]
            where = ".".join(str(part) for part in first["loc"])
            await editor.fail("bad_request", f"{where}: {first['msg']}" if where else first["msg"])
            return None

    async def _handle(
        self,
        editor: _Editor,
        message: AgentOpen | AgentSay | AgentViewSay | AgentStop | AgentUndo | AgentDecide,
    ) -> None:
        if isinstance(message, AgentOpen):
            await self._open(editor, message.conversation)
        elif editor.conversation is None:
            await editor.fail("bad_request", "open a conversation first")
        elif isinstance(message, AgentSay | AgentViewSay):
            await self._say(editor, editor.conversation, message)
        elif isinstance(message, AgentStop):
            await self._stop(editor.conversation)
        elif isinstance(message, AgentDecide):
            await self._decide(editor, editor.conversation, message)
        else:
            await self._undo(editor, editor.conversation)

    async def _decide(
        self, editor: _Editor, conversation: _Conversation, decided: AgentDecide
    ) -> None:
        """The person's answer to a proposal (ADR-0073). The first answer counts: the
        conversation's pages hear how it ends. Too late, the page gets it back as it is."""
        late = None
        if self._proposals is not None:
            try:
                late = self._proposals.decide(conversation.id, decided.proposal, decided.yes)
            except NotFoundError:
                pass  # ended before a restart, or never this conversation's
            else:
                if late is None:
                    return
        turn = conversation.turn
        if turn is not None and decided.proposal in turn.proposals:
            proposal = turn.proposals[decided.proposal]
            await editor.send(AgentProposed(turn=turn.number, proposal=proposal))
            return
        kept = await self.store.proposal(conversation.id, decided.proposal)
        if kept is not None:
            number, proposal = kept
            await editor.send(AgentProposed(turn=number, proposal=late or proposal))
        elif late is not None:
            await editor.send(AgentProposed(turn=conversation.turns, proposal=late))
        else:
            await editor.fail("bad_request", f"no proposal {decided.proposal} in this conversation")

    async def _open(self, editor: _Editor, conversation_id: uuid.UUID | None) -> None:
        user, subject = editor.principal.user_id, editor.subject
        self._detach(editor)
        if conversation_id is None:
            mine = [
                c
                for c in self._conversations.values()
                if c.user_id == user and c.is_on(subject) and c.status != "ended"
            ]
            if any(c.turn is not None for c in mine):
                await editor.send(
                    AgentError(code="busy", message="your agent is at work: stop it first")
                )
                return
            row = await self.store.create(user, **_where(subject))
            for old in mine:
                old.status = "ended"
                await self._release(old)
                await self._broadcast(old, await self._snapshot(old))
            conversation = _Conversation.of(row, subject.slug)
            self._conversations[conversation.id] = conversation
        else:
            found = await self._find(conversation_id, subject.slug)
            if found is None or found.user_id != user or not found.is_on(subject):
                await editor.fail(
                    "not_found", f"no such conversation of yours on this {subject.kind}"
                )
                return
            conversation = found
            self._conversations[conversation.id] = conversation
        editor.conversation = conversation
        conversation.editors.add(editor)
        _cancel(conversation.idle)
        conversation.idle = None
        await editor.send(await self._snapshot(conversation))

    async def _find(self, conversation_id: uuid.UUID, slug: str) -> _Conversation | None:
        if (held := self._conversations.get(conversation_id)) is not None:
            return held
        row = await self.store.get(conversation_id)
        return None if row is None else _Conversation.of(row, slug)

    def _detach(self, editor: _Editor) -> None:
        conversation, editor.conversation = editor.conversation, None
        if conversation is None:
            return
        conversation.editors.discard(editor)
        if not conversation.editors:
            self._idle_later(conversation)

    async def _snapshot(self, conversation: _Conversation) -> AgentConversation:
        turns = await self.store.turns(conversation.id)
        undoable = None
        if conversation.turn is not None:
            running = conversation.turn.record()
            turns = [t for t in turns if t.turn != running.turn] + [running]
        elif conversation.status != "ended" and conversation.map_id is not None:
            last = await self.store.last_turn(conversation.id)
            if last is not None and last.after_etag is not None:
                state = await self._maps.draft_state(conversation.map_id)
                undoable = last.number if state.etag == last.after_etag else None
        return AgentConversation(
            id=conversation.id,
            map=None if conversation.on_view else conversation.slug,
            view=conversation.slug if conversation.on_view else None,
            status=conversation.status,
            turns=tuple(turns),
            cost_usd=conversation.cost_usd,
            limits=self.limits,
            undoable=undoable,
        )

    async def _broadcast(self, conversation: _Conversation, message: ContractModel) -> None:
        for editor in list(conversation.editors):
            if not await editor.send(message):
                conversation.editors.discard(editor)

    # --- a turn ------------------------------------------------------------------------------

    async def _say(
        self, editor: _Editor, conversation: _Conversation, said: AgentSay | AgentViewSay
    ) -> None:
        async with conversation.lock:
            if conversation.status == "ended":
                await editor.fail("bad_request", "this conversation has ended: open a new one")
                return
            try:
                about = await self._still(editor.principal, conversation)
            except _RefusedError as refused:
                await editor.fail(refused.code, refused.message)
                return
            if conversation.turn is not None:
                await editor.send(AgentError(code="busy", message="a turn is under way"))
                return
            draft = conversation.map_id
            if draft is not None and self._working.get(draft, conversation.id) != conversation.id:
                await editor.send(
                    AgentError(
                        code="busy",
                        message="an agent is at work on this map's draft: wait for it to finish",
                    )
                )
                return
            budget = self.settings.agent_max_budget_usd
            if conversation.cost_usd >= budget:
                await editor.send(
                    AgentError(
                        code="limit",
                        message=f"this conversation has spent its budget (${budget:.2f}):"
                        " open a new one",
                    )
                )
                return
            if draft is not None:
                self._working[draft] = conversation.id
            try:
                live = await self._session(conversation, editor.principal, about)
            except _RefusedError as refused:
                self._unlock(conversation)
                await editor.fail(refused.code, refused.message)
                return
            except BaseException:
                self._unlock(conversation)
                raise
            number = conversation.turns + 1
            before = None
            if isinstance(said, AgentSay):
                before = await self._maps.snapshot_draft(editor.principal, conversation.slug)
            at = await self.store.start_turn(
                conversation.id,
                number,
                said.text,
                before=before.model_dump(mode="json") if before is not None else None,
            )
            conversation.turns = number
            conversation.status = "working"
            conversation.used = time.monotonic()
            zone = (
                said.context.time_zone if isinstance(said, AgentViewSay) and said.context else None
            )
            turn = _Turn(number=number, said=said.text, at=at, before=before, time_zone=zone)
            conversation.turn = turn
            conversation.by = editor.principal.display_name
            await self._broadcast(
                conversation, AgentTurnStarted(turn=number, at=at, said=said.text)
            )
            if isinstance(said, AgentViewSay):
                told = view_turn_text(said.text, said.context, now=self._clock())
            else:
                files: set[str] = set()
                if before is not None:
                    await self._at_work(conversation, before.etag, editor.principal.user_id)
                    files = {f.path for f in before.files}
                missing = [a.path for a in said.attachments if a.path not in files]
                told = turn_text(said.text, said.context, said.attachments, missing=missing)
            await live.link.send(ServiceSay(turn=number, text=told))
            turn.watchdog = self._later(self._watch(conversation, turn))
            log.info("agent turn started", conversation=str(conversation.id), turn=number)

    async def _still(self, principal: Principal, conversation: _Conversation) -> MapInfo | ViewInfo:
        """The map the person may still edit, or the view they may still read with the agent
        on in it; `_RefusedError` if not."""
        if conversation.on_view:
            try:
                view = await self._view(principal, conversation.slug)
            except NotFoundError:
                raise _RefusedError("forbidden", "you may no longer read this view") from None
            if not self._on_in(view):
                raise _RefusedError("agent_unavailable", VIEW_OFF)
            return view
        try:
            site = await self._maps.get(principal, conversation.slug)
        except NotFoundError:
            site = None
        if site is None or not _may_edit(site):
            raise _RefusedError("forbidden", "you may no longer edit this map")
        return site

    def _unlock(self, conversation: _Conversation) -> None:
        """The map's draft is no longer the conversation's to work on."""
        draft = conversation.map_id
        if draft is not None and self._working.get(draft) == conversation.id:
            del self._working[draft]

    async def _watch(self, conversation: _Conversation, turn: _Turn) -> None:
        await asyncio.sleep(self.settings.agent_turn_timeout.total_seconds())
        if conversation.turn is turn:
            minutes = self.settings.agent_turn_timeout.total_seconds() / 60
            await self._stop(conversation, f"the turn took longer than {minutes:g} minutes")

    async def _stop(self, conversation: _Conversation, why: str | None = None) -> None:
        turn = conversation.turn
        if turn is None or turn.why_stopped is not None:
            return
        turn.why_stopped = why or ""
        if conversation.live is not None:
            await conversation.live.link.send(ServiceStop())
        if self._proposals is not None:
            # After the service hears of it: the call that waits ends a stopped turn.
            self._proposals.stop(conversation.id)  # what waits is carried out never
        self._later(self._stopped_or_closed(conversation, turn))

    async def _stopped_or_closed(self, conversation: _Conversation, turn: _Turn) -> None:
        await asyncio.sleep(STOP_GRACE)
        if conversation.turn is turn:
            await self._release(conversation)
            await self._end_turn(
                conversation, "stopped", None, "the agent did not stop in time: its session closed"
            )

    async def _event(self, conversation: _Conversation, event: AgentServiceEvent) -> None:
        if isinstance(event, AgentError):
            log.warning("the agent service refused", code=event.code, message=event.message)
            return
        turn = conversation.turn
        if not isinstance(event, AgentText | AgentTool | AgentToolResult | AgentTurnEnded):
            return
        if turn is None or event.turn != turn.number:
            log.warning("an agent event out of its turn", turn=event.turn, type=event.type)
            return
        if isinstance(event, AgentText):
            turn.reply.append(event.delta)
        elif isinstance(event, AgentTool):
            turn.tools[event.call] = AgentToolRecord(
                call=event.call, name=event.name, summary=event.summary
            )
        elif isinstance(event, AgentToolResult):
            if (called := turn.tools.get(event.call)) is not None:
                turn.tools[event.call] = called.model_copy(
                    update={"ok": event.ok, "result": event.summary}
                )
        else:
            message = event.message
            if event.status == "stopped" and turn.why_stopped:
                message = turn.why_stopped
            await self._end_turn(conversation, event.status, event.cost_usd, message)
            return
        await self._broadcast(conversation, event)

    async def _end_turn(
        self,
        conversation: _Conversation,
        status: TurnStatus,
        cost: float | None,
        message: str | None,
    ) -> None:
        turn, conversation.turn = conversation.turn, None
        if turn is None:
            return
        if self._proposals is not None:
            self._proposals.stop(conversation.id)
        _cancel(turn.watchdog)
        self._unlock(conversation)
        tools = tuple(
            t if t.ok is not None else t.model_copy(update={"ok": False, "result": "not finished"})
            for t in turn.tools.values()
        )
        after: str | None = None
        refused: str | None = None
        state: DraftState | None = None
        try:
            if conversation.map_id is not None:
                state = await self._maps.draft_state(conversation.map_id)
                after, refused = _undoable(state, turn.before)
            conversation.cost_usd = await self.store.end_turn(
                conversation.id,
                turn.number,
                reply="".join(turn.reply),
                tools=tools,
                status=status,
                cost_usd=cost,
                message=message,
                after_etag=after,
                undo_refused=refused,
                shown=turn.shown,
            )
        except Exception:
            log.exception("an agent turn not recorded", conversation=str(conversation.id))
        if conversation.status == "working":
            conversation.status = "idle"
        conversation.used = time.monotonic()
        log.info(
            "agent turn ended", conversation=str(conversation.id), turn=turn.number,
            status=status, cost=cost,
        )  # fmt: skip
        await self._broadcast(
            conversation,
            AgentTurnEnded(
                turn=turn.number,
                status=status,
                cost_usd=cost,
                message=message,
                undoable=after is not None,
            ),
        )
        await self._at_work(conversation, state.etag if state else None, None)
        if not conversation.editors:
            self._idle_later(conversation)

    async def show(self, conversation_id: uuid.UUID, view_id: uuid.UUID, shown: ShownOnMap) -> None:
        """What the agent shows on the map of the person it talks with, in a live view
        (`show_on_view`): the pages showing the conversation highlight it, in place of what
        the turn showed before, and the turn keeps it."""
        conversation = self._conversations.get(conversation_id)
        if conversation is None or conversation.view_id != view_id:
            raise ForbiddenError("only the agent of a conversation in this view shows things on it")
        turn = conversation.turn
        if turn is None:
            raise InvalidError("no turn is under way: show things while you answer")
        turn.shown = shown
        await self._broadcast(conversation, AgentShow(turn=turn.number, shown=shown))

    # --- proposals in a live view (ADR-0073) ---------------------------------------------------

    async def propose(
        self,
        conversation_id: uuid.UUID,
        view_id: uuid.UUID,
        action: ProposedAction,
        why: str | None,
    ) -> Proposed:
        """What the agent proposes (`propose_action`): the pages showing the conversation
        show it, the turn keeps it, and it is carried out once the person says yes."""
        conversation = self._viewing(conversation_id, view_id)
        turn = conversation.turn
        if turn is None:
            raise InvalidError("no turn is under way: propose while you answer")
        proposals = await self._acting(conversation)

        async def publish(proposal: AgentProposal) -> None:
            turn.proposals[proposal.id] = proposal
            await self._broadcast(conversation, AgentProposed(turn=turn.number, proposal=proposal))
            try:
                await self.store.keep_proposal(conversation.id, turn.number, proposal)
            except Exception:
                log.exception("a proposal not kept", conversation=str(conversation.id))

        return await proposals.propose(
            person=conversation.user_id,
            conversation=conversation.id,
            view=conversation.slug,
            action=action,
            why=why,
            time_zone=turn.time_zone,
            publish=publish,
        )

    async def abilities(
        self, conversation_id: uuid.UUID, view_id: uuid.UUID, entity: str | None
    ) -> ViewActions:
        """What the person may do in the view, and on the entity (`view_actions`)."""
        conversation = self._viewing(conversation_id, view_id)
        if self._proposals is None:
            raise ConflictError(ACTIONS_OFF)
        try:
            await self._acting(conversation)
            on = True
        except ConflictError:
            on = False
        return await self._proposals.abilities(
            person=conversation.user_id,
            conversation=conversation.id,
            view=conversation.slug,
            entity=entity,
            on=on,
            time_zone=conversation.turn.time_zone if conversation.turn else None,
        )

    async def find_people(
        self, conversation_id: uuid.UUID, view_id: uuid.UUID, query: str
    ) -> tuple[PersonFound, ...]:
        """The registry's people matching what the person wrote, as references."""
        conversation = self._viewing(conversation_id, view_id)
        proposals = await self._acting(conversation)
        can = await proposals.can_assign(conversation.user_id, conversation.slug)
        return proposals.find_people(conversation.id, can, query)

    def _viewing(self, conversation_id: uuid.UUID, view_id: uuid.UUID) -> _Conversation:
        conversation = self._conversations.get(conversation_id)
        if conversation is None or conversation.view_id != view_id:
            raise ForbiddenError(ONLY_THE_VIEW_S_AGENT)
        return conversation

    async def _acting(self, conversation: _Conversation) -> Proposals:
        """The proposals, where the instance and the view (as it is now) allow them."""
        if self._proposals is None or not self.settings.agent_actions or self._views is None:
            raise ConflictError(ACTIONS_OFF)
        person = await self._auth.directory.principal(conversation.user_id)
        if person is None:
            raise ForbiddenError("the person may no longer act here")
        try:
            view = await self._views.get(person, conversation.slug)
        except NotFoundError:
            raise ForbiddenError("the person may no longer read this view") from None
        if not self._acts_in(view):
            raise ConflictError(ACTIONS_OFF)
        return self._proposals

    async def _at_work(
        self, conversation: _Conversation, etag: str | None, user: uuid.UUID | None
    ) -> None:
        """Tell the draft's editors that the person's agent is at work on it, or no more."""
        if self._drafts is None or conversation.on_view:
            return
        agent = WsDraftAgent(user=user, by=conversation.by) if user is not None else None
        try:
            await self._drafts.agent_at_work(conversation.slug, agent, etag=etag, at=self._clock())
        except Exception:
            log.exception("the draft's editors not told", conversation=str(conversation.id))

    # --- Undo --------------------------------------------------------------------------------

    @staticmethod
    def _not_undoable(conversation: _Conversation, last: ConversationTurn | None) -> str | None:
        if conversation.status == "ended":
            return "this conversation has ended"
        if last is None:
            return "nothing to undo"
        if last.undone_at is not None:
            return "the last turn is taken back already"
        if last.after_etag is None or last.before is None:
            return last.undo_refused or "the last turn changed nothing"
        return None

    async def _undo(self, editor: _Editor, conversation: _Conversation) -> None:
        async with conversation.lock:
            if conversation.turn is not None:
                await editor.send(AgentError(code="busy", message="a turn is under way"))
                return
            last = await self.store.last_turn(conversation.id)
            refused = self._not_undoable(conversation, last)
            if last is None or last.after_etag is None or last.before is None or refused:
                await editor.send(AgentError(code="not_undoable", message=refused or "nothing"))
                return
            snapshot = DraftSnapshot.model_validate(last.before)
            try:
                with audit.through(undid=f"{conversation.id}#{last.number}"):
                    restored = await self._maps.restore_draft(
                        editor.principal, conversation.slug, snapshot, if_match=last.after_etag
                    )
            except StaleRevisionError:
                await editor.send(
                    AgentError(
                        code="not_undoable",
                        message="the draft changed after the turn: Undo would lose those changes",
                    )
                )
                return
            except (NotFoundError, ForbiddenError):
                await editor.fail("forbidden", "you may no longer edit this map")
                return
            await self.store.undone(conversation.id, last.number)
            log.info("agent turn undone", conversation=str(conversation.id), turn=last.number)
            await self._broadcast(conversation, AgentUndone(turn=last.number, etag=restored.etag))

    # --- sessions ----------------------------------------------------------------------------

    async def _session(
        self, conversation: _Conversation, principal: Principal, about: MapInfo | ViewInfo
    ) -> _Live:
        live = conversation.live
        if live is not None:
            if self._clock() - live.issued < LIFETIME - RENEW_BEFORE:
                return live
            await self._release(conversation)
        assert self.service is not None  # noqa: S101 - serve() refuses editors when it is off
        await self._make_room(conversation)
        token = await self._tokens.issue(
            user_id=conversation.user_id,
            conversation_id=conversation.id,
            map_id=conversation.map_id,
            view_id=conversation.view_id,
        )
        issued = self._clock()
        start = ServiceStart(
            conversation=conversation.id,
            resume=conversation.session_id,
            system_prompt=await self._system_prompt(principal, about),
            mcp_url=self.settings.agent_mcp_url,
            mcp_token=token,
            model=self.settings.agent_model,
            effort=self.settings.agent_effort,
            max_turns=self.settings.agent_max_turns,
            max_budget_usd=max(self.settings.agent_max_budget_usd - conversation.cost_usd, 0.01),
        )
        try:
            ready, link = await self._open_session(start)
        except AgentUnavailableError as error:
            await self._tokens.revoke(conversation.id)
            raise _RefusedError("agent_unavailable", str(error)[:500]) from error
        foreign = sorted(t for t in ready.tools if not t.startswith(FLOORMESH_TOOLS))
        if foreign:
            await link.send(ServiceEnd())
            await link.close()
            await self._tokens.revoke(conversation.id)
            log.error("the agent has tools it must not", tools=foreign)
            raise _RefusedError(
                "agent_unavailable", f"the agent has tools it must not: {', '.join(foreign)}"
            )
        if ready.session_id != conversation.session_id:
            conversation.session_id = ready.session_id
            await self.store.set_session(conversation.id, ready.session_id)
        live = _Live(link=link, issued=issued)
        live.reader = self._later(self._listen(conversation, live))
        conversation.live = live
        log.info(
            "agent session open", conversation=str(conversation.id),
            resumed=start.resume == ready.session_id,
        )  # fmt: skip
        return live

    async def _system_prompt(self, principal: Principal, about: MapInfo | ViewInfo) -> str:
        person = principal.display_name or principal.username
        if isinstance(about, ViewInfo):
            maps: list[tuple[str, str | None]] = []
            for slug in about.spec.maps:
                try:
                    maps.append((slug, (await self._maps.get(principal, slug)).title))
                except NotFoundError:
                    maps.append((slug, None))
            return view_system_prompt(
                person=person,
                title=about.title,
                slug=about.slug,
                # As anyone who opens the view sees people: the token holds no persons:full.
                persons=effective_privacy(
                    about.spec.privacy.persons, may_see_people=about.visibility == "public"
                ),
                view_facts=view_facts(maps=maps, floors=about.spec.floors),
                acting=self._acts_in(about),
            )
        draft = await self._maps.draft(principal, about.slug)
        return system_prompt(
            person=person,
            title=about.title,
            slug=about.slug,
            publish=self.settings.agent_publish,
            map_facts=facts(
                published=about.published.number if about.published else None,
                draft_etag=draft.etag,
                manifest=draft.manifest,
            ),
        )

    async def _open_session(self, start: ServiceStart) -> tuple[ServiceReady, ServiceLink]:
        assert self.service is not None  # noqa: S101
        try:
            return await self.service.open(start)
        except AgentUnavailableError:
            if start.resume is None:
                raise
            # Its transcript may be gone (the service's volume): the conversation goes on
            # in a session of its own, which knows its earlier turns no more.
            log.warning("an agent session not resumed", conversation=str(start.conversation))
            return await self.service.open(start.model_copy(update={"resume": None}))

    async def _make_room(self, conversation: _Conversation) -> None:
        """Let other sessions go, the idlest first, until this one fits; refuse when the
        others are all at work."""
        live = [
            c for c in self._conversations.values() if c.live is not None and c is not conversation
        ]
        mine = [c for c in live if c.user_id == conversation.user_id]
        while len(mine) >= self.settings.agent_per_person:
            victim = _idlest(mine)
            if victim is None:
                raise _RefusedError(
                    "too_many_conversations",
                    "your agent is at work in another conversation: wait for it, or stop it",
                )
            await self._release(victim)
            mine.remove(victim)
            live.remove(victim)
        while len(live) >= self.settings.agent_max_conversations:
            victim = _idlest(live)
            if victim is None:
                raise _RefusedError(
                    "too_many_conversations",
                    "the agent is at work in as many conversations as it may: try again soon",
                )
            await self._release(victim)
            live.remove(victim)

    async def _listen(self, conversation: _Conversation, live: _Live) -> None:
        async for event in live.link.events():
            try:
                await self._event(conversation, event)
            except Exception:
                log.exception("an agent event not handled", conversation=str(conversation.id))
        if live.closing:
            return
        log.warning("the agent service closed a session", conversation=str(conversation.id))
        if conversation.live is live:
            conversation.live = None
            await self._tokens.revoke(conversation.id)
        if conversation.turn is not None:
            await self._end_turn(
                conversation, "error", None,
                "the agent's session closed: say it again to go on",
            )  # fmt: skip
        self._drop(conversation)

    async def _release(self, conversation: _Conversation) -> None:
        """Let the conversation's session go; its next message resumes it."""
        live, conversation.live = conversation.live, None
        if live is None:
            return
        live.closing = True
        await self._tokens.revoke(conversation.id)  # first: no call more
        await live.link.send(ServiceEnd())
        with contextlib.suppress(Exception):
            await live.link.close()
        _cancel(live.reader)
        log.info("agent session closed", conversation=str(conversation.id))
        self._drop(conversation)

    def _idle_later(self, conversation: _Conversation) -> None:
        _cancel(conversation.idle)
        if conversation.live is None and conversation.turn is None:
            conversation.idle = None
            self._drop(conversation)
            return

        async def idle() -> None:
            await asyncio.sleep(self.settings.agent_idle.total_seconds())
            if not conversation.editors and conversation.turn is None:
                await self._release(conversation)

        conversation.idle = self._later(idle())

    def _drop(self, conversation: _Conversation) -> None:
        """Forget a conversation no editor shows and nothing runs for."""
        if conversation.editors or conversation.live is not None or conversation.turn is not None:
            return
        if self._conversations.get(conversation.id) is conversation:
            del self._conversations[conversation.id]


def _undoable(state: DraftState, before: DraftSnapshot | None) -> tuple[str | None, str | None]:
    """The draft's ETag if Undo may take the turn back to `before`, and why not if not."""
    if before is None:
        return None, None
    if state.published != before.published:
        return None, PUBLISHED
    if state.version != before.version:
        return None, THROWN_AWAY
    if state.etag == before.etag:
        return None, None  # it changed nothing
    return state.etag, None


def _idlest(candidates: list[_Conversation]) -> _Conversation | None:
    """The session to let go first: no turn, then no editor, then the longest unused."""
    idle = [c for c in candidates if c.turn is None]
    if not idle:
        return None
    return min(idle, key=lambda c: (bool(c.editors), c.used))

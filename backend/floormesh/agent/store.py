"""Conversations with the agent and their turns, as the chat shows them again (ADR-0071).

Each person sees their own only; they are forgotten `FLOORMESH_AGENT_HISTORY` after their
last message.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import ColumnElement, case, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.agent.protocol import (
    AgentProposal,
    AgentToolRecord,
    AgentTurnRecord,
    ShownOnMap,
    TurnStatus,
)
from floormesh.core.types import utc_now
from floormesh.storage.tables import Conversation, ConversationTurn

MAX_SHOWN: Final = 200
"""Turns a conversation shows again, its latest."""

RESTARTED: Final = "the server restarted during this turn"


def turn_record(row: ConversationTurn) -> AgentTurnRecord:
    return AgentTurnRecord(
        turn=row.number,
        said=row.said,
        reply=row.reply,
        tools=tuple(AgentToolRecord.model_validate(tool) for tool in row.tools),
        status=row.status,  # type: ignore[arg-type]
        cost_usd=row.cost_usd,
        undone=row.undone_at is not None,
        shown=ShownOnMap.model_validate(row.shown) if row.shown is not None else None,
        proposals=tuple(
            _proposal(raw, ended=row.status is not None) for raw in row.proposals or ()
        ),
        at=row.started_at,
    )


def _proposal(raw: dict[str, Any], *, ended: bool) -> AgentProposal:
    """As kept; one still waiting in a turn that ended (the server restarted) never was
    carried out: stopped."""
    proposal = AgentProposal.model_validate(raw)
    if ended and proposal.status == "waiting":
        return proposal.model_copy(update={"status": "stopped", "outcome": RESTARTED})
    return proposal


@dataclass(frozen=True, slots=True)
class Unfinished:
    """A turn a stopped server left under way, ended now."""

    conversation_id: uuid.UUID
    number: int
    map_id: uuid.UUID | None
    """Its map, in an editor; `None` in a live view, where there is nothing to undo."""

    before: dict[str, Any] | None


def _on(map_id: uuid.UUID | None, view_id: uuid.UUID | None) -> ColumnElement[bool]:
    """Conversations on this map, or on this view: one of the two."""
    if (map_id is None) == (view_id is None):
        raise ValueError("a conversation is on a map or on a view, one of the two")
    if map_id is not None:
        return Conversation.map_id == map_id
    return Conversation.view_id == view_id


class ConversationStore:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._clock = clock

    async def create(
        self,
        user_id: uuid.UUID,
        *,
        map_id: uuid.UUID | None = None,
        view_id: uuid.UUID | None = None,
    ) -> Conversation:
        """A new conversation on a map or on a view, which replaces the person's others
        there: they end."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(
                    Conversation.user_id == user_id,
                    _on(map_id, view_id),
                    Conversation.status != "ended",
                )
                .values(status="ended")
            )
            row = Conversation(
                user_id=user_id, map_id=map_id, view_id=view_id, updated_at=self._clock()
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
            return row

    async def get(self, conversation_id: uuid.UUID) -> Conversation | None:
        async with self._sessions() as session:
            return await session.get(Conversation, conversation_id)

    async def of(
        self,
        user_id: uuid.UUID,
        *,
        map_id: uuid.UUID | None = None,
        view_id: uuid.UUID | None = None,
    ) -> Sequence[Conversation]:
        """The person's conversations on the map or on the view, the latest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(Conversation)
                .where(Conversation.user_id == user_id, _on(map_id, view_id))
                .order_by(Conversation.updated_at.desc())
            )
            return rows.all()

    async def firsts(self, conversation_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        """What each conversation began with."""
        if not conversation_ids:
            return {}
        async with self._sessions() as session:
            rows = await session.execute(
                select(ConversationTurn.conversation_id, ConversationTurn.said).where(
                    ConversationTurn.conversation_id.in_(conversation_ids),
                    ConversationTurn.number == 1,
                )
            )
            return {conversation: said for conversation, said in rows.all()}

    async def turns(self, conversation_id: uuid.UUID) -> list[AgentTurnRecord]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ConversationTurn)
                .where(ConversationTurn.conversation_id == conversation_id)
                .order_by(ConversationTurn.number.desc())
                .limit(MAX_SHOWN)
            )
            return [turn_record(row) for row in reversed(rows.all())]

    async def set_session(self, conversation_id: uuid.UUID, session_id: str | None) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(session_id=session_id)
            )

    async def start_turn(
        self,
        conversation_id: uuid.UUID,
        number: int,
        said: str,
        *,
        before: dict[str, Any] | None = None,
    ) -> datetime:
        """A turn begins, with the draft as it is (`before`): the conversation is `working`.
        When it began."""
        now = self._clock()
        async with self._sessions.begin() as session:
            session.add(
                ConversationTurn(
                    conversation_id=conversation_id,
                    number=number,
                    said=said,
                    started_at=now,
                    before=before,
                )
            )
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(status="working", turns=number, updated_at=now)
            )
        return now

    async def proposal(
        self, conversation_id: uuid.UUID, proposal_id: uuid.UUID
    ) -> tuple[int, AgentProposal] | None:
        """A proposal of the conversation as its turn keeps it, and the turn's number."""
        async with self._sessions() as session:
            row = await session.scalar(
                select(ConversationTurn).where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.proposals.contains([{"id": str(proposal_id)}]),
                )
            )
        if row is None:
            return None
        ended = row.status is not None
        for raw in row.proposals or ():
            if raw.get("id") == str(proposal_id):
                return row.number, _proposal(raw, ended=ended)
        return None

    async def keep_proposal(
        self, conversation_id: uuid.UUID, number: int, proposal: AgentProposal
    ) -> None:
        """A proposal of the turn as it is now (ADR-0073): added, or put in place of what
        it was."""
        async with self._sessions.begin() as session:
            row = await session.scalar(
                select(ConversationTurn)
                .where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.number == number,
                )
                .with_for_update()
            )
            if row is None:
                return
            kept = [p for p in row.proposals or () if p.get("id") != str(proposal.id)]
            row.proposals = [*kept, proposal.model_dump(mode="json")]

    async def end_turn(
        self,
        conversation_id: uuid.UUID,
        number: int,
        *,
        reply: str,
        tools: Sequence[AgentToolRecord],
        status: TurnStatus,
        cost_usd: float | None,
        message: str | None,
        after_etag: str | None = None,
        undo_refused: str | None = None,
        shown: ShownOnMap | None = None,
    ) -> float:
        """A turn ended: the conversation is `idle` again. What it has cost in all."""
        now = self._clock()
        async with self._sessions.begin() as session:
            await session.execute(
                update(ConversationTurn)
                .where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.number == number,
                )
                .values(
                    reply=reply,
                    tools=[tool.model_dump(mode="json") for tool in tools],
                    status=status,
                    cost_usd=cost_usd,
                    message=message,
                    ended_at=now,
                    after_etag=after_etag,
                    undo_refused=undo_refused,
                    shown=shown.model_dump(mode="json") if shown is not None else None,
                )
            )
            total = await session.scalar(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(
                    status=case(
                        (Conversation.status == "working", "idle"), else_=Conversation.status
                    ),
                    cost_usd=Conversation.cost_usd + (cost_usd or 0.0),
                    updated_at=now,
                )
                .returning(Conversation.cost_usd)
            )
        return float(total or 0.0)

    async def last_turn(self, conversation_id: uuid.UUID) -> ConversationTurn | None:
        async with self._sessions() as session:
            turn: ConversationTurn | None = await session.scalar(
                select(ConversationTurn)
                .where(ConversationTurn.conversation_id == conversation_id)
                .order_by(ConversationTurn.number.desc())
                .limit(1)
            )
            return turn

    async def undone(self, conversation_id: uuid.UUID, number: int) -> None:
        """The turn is taken back: it stays, marked so, and no more Undo takes it back."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(ConversationTurn)
                .where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.number == number,
                )
                .values(undone_at=self._clock(), after_etag=None)
            )

    async def may_undo(self, conversation_id: uuid.UUID, number: int, after_etag: str) -> None:
        """A turn a restart ended may be taken back, the draft being as it left it."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(ConversationTurn)
                .where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.number == number,
                )
                .values(after_etag=after_etag, undo_refused=None)
            )

    async def recover(self) -> list[Unfinished]:
        """At start: the turns a stopped server left under way end in error."""
        now = self._clock()
        async with self._sessions.begin() as session:
            ended = await session.execute(
                update(ConversationTurn)
                .where(ConversationTurn.status.is_(None))
                .values(status="error", message=RESTARTED, ended_at=now)
                .returning(
                    ConversationTurn.conversation_id,
                    ConversationTurn.number,
                    ConversationTurn.before,
                )
            )
            rows = ended.all()
            maps = dict(
                (
                    await session.execute(
                        select(Conversation.id, Conversation.map_id).where(
                            Conversation.id.in_([row[0] for row in rows])
                        )
                    )
                ).all()
            )
            await session.execute(
                update(Conversation).where(Conversation.status == "working").values(status="idle")
            )
        return [
            Unfinished(conversation, number, maps[conversation], before)
            for conversation, number, before in rows
            if conversation in maps
        ]

    async def forget(self, before: datetime) -> int:
        """Forget the conversations whose last message is older than `before`."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(Conversation).where(Conversation.updated_at < before)
            )
        return int(result.rowcount)  # type: ignore[attr-defined]

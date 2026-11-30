"""Connections following maps' drafts (iteration 16): each told when its map's draft
changes, so that an editor open on it follows what an agent, or another person, did."""

import contextlib
from collections.abc import Sequence
from datetime import datetime

import structlog

from floormesh.live.hub import Transport, TransportClosedError
from floormesh.live.protocol import MAX_ELEMENTS, WsDraft, WsDraftAgent, WsDraftElements

log = structlog.get_logger(__name__)


def touched(
    floor: str,
    *,
    added: Sequence[str] = (),
    changed: Sequence[str] = (),
    removed: Sequence[str] = (),
    shown: Sequence[str] = (),
    hidden: Sequence[str] = (),
    limit: int = MAX_ELEMENTS,
) -> WsDraftElements:
    """What an edit touched, `limit` ids at most, the sketch's first."""
    left = limit
    kept: dict[str, tuple[str, ...]] = {}
    for name, ids in (
        ("added", added),
        ("changed", changed),
        ("removed", removed),
        ("shown", shown),
        ("hidden", hidden),
    ):
        kept[name] = tuple(ids[: max(left, 0)])
        left -= len(kept[name])
    more = sum(map(len, (added, changed, removed, shown, hidden))) - (limit - left)
    return WsDraftElements(floor=floor, more=more, **kept)


class DraftFollowers:
    def __init__(self) -> None:
        self._following: dict[str, set[Transport]] = {}
        self._agents: dict[str, WsDraftAgent] = {}
        """Whose agent is at work on a map's draft, by the map's slug."""

    def agent(self, slug: str) -> WsDraftAgent | None:
        return self._agents.get(slug)

    async def agent_at_work(
        self, slug: str, agent: WsDraftAgent | None, *, etag: str | None, at: datetime
    ) -> None:
        """An agent's turn began on the draft (`agent`), or ended (`None`): its editors are
        told, and those who follow it from now on."""
        before = self._agents.pop(slug, None)
        if agent is not None:
            self._agents[slug] = agent
        who = agent or before
        await self.changed(
            WsDraft(
                map=slug,
                change="agent",
                etag=etag,
                by=who.by if who else None,
                via="agent",
                at=at,
                agent=agent,
            )
        )

    async def follow(self, transport: Transport, now: WsDraft) -> None:
        """Until the client leaves, `now` first: what it sends is not read further."""
        slug = now.map
        followers = self._following.setdefault(slug, set())
        followers.add(transport)
        log.info("draft followed", map=slug)
        try:
            await transport.send(now.model_dump_json())
            while await transport.receive() is not None:
                pass
        finally:
            followers.discard(transport)
            if not followers and self._following.get(slug) is followers:
                del self._following[slug]

    async def changed(self, message: WsDraft) -> None:
        text = message.model_dump_json()
        for transport in list(self._following.get(message.map, ())):
            with contextlib.suppress(TransportClosedError):
                await transport.send(text)

    def count(self, slug: str) -> int:
        return len(self._following.get(slug, ()))

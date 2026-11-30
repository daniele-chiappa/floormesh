"""Subscribers who see the same share one feed (DL2)."""

import asyncio
from typing import Any

from floormesh.live import hub as hub_module
from floormesh.live.hub import LiveFeed
from tests.live.conftest import FakeTransport, World, live_view


def ids(message: dict[str, Any]) -> list[str]:
    return sorted(entity["id"] for entity in message["entities"])


async def test_subscribers_of_a_view_share_its_feed_and_its_messages(world: World) -> None:
    world.put("agv-01", "agv", 3, 3)
    first = world.watch(live_view())
    second = world.watch(live_view())
    assert ids(await first.next()) == ["agv-01"]
    assert ids(await second.next()) == ["agv-01"]
    assert len(world.hub._feeds) == 1

    world.put("agv-02", "agv", 4, 4)
    await world.tick()
    one, two = await first.next(), await second.next()
    assert one == two  # the same message, the same seq
    assert ids(one) == ["agv-02"]


async def test_one_who_joins_later_is_sent_what_the_others_know(world: World) -> None:
    world.put("agv-01", "agv", 3, 3)
    early = world.watch(live_view())
    await early.next()
    world.put("agv-02", "agv", 4, 4)
    await world.tick()
    await early.next()

    late = world.watch(live_view())
    snapshot = await late.next()
    assert snapshot["type"] == "snapshot"
    assert ids(snapshot) == ["agv-01", "agv-02"]
    world.put("agv-01", "agv", 5, 5)
    await world.tick()
    assert await late.next() == await early.next()


async def test_other_privacy_other_feed_and_the_last_to_leave_ends_it(world: World) -> None:
    world.put("p-1", "person", 3, 3)
    hidden = world.watch(live_view(persons="hidden"))
    shown = world.watch(live_view(persons="full"))
    assert ids(await hidden.next()) == []
    assert ids(await shown.next()) == ["p-1"]
    assert len(world.hub._feeds) == 2
    hidden.leave()
    shown.leave()
    for _ in range(50):
        if not world.hub._feeds:
            break
        await asyncio.sleep(0.01)
    assert world.hub._feeds == {}


class Stuck(FakeTransport):
    """A client that stopped reading: sending to it never ends."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()
        self.sent = 0

    async def send(self, text: str) -> None:
        self.sent += 1
        if self.sent > 1:  # the snapshot goes; then it hangs
            await self.release.wait()
        await super().send(text)


async def test_a_subscriber_that_cannot_keep_up_holds_back_no_one(world: World) -> None:
    stuck = Stuck()
    world.tasks.append(asyncio.create_task(world.hub.watch(stuck, _grant())))
    reader = world.watch(live_view())
    await stuck.next()
    await reader.next()
    for n in range(hub_module.MAX_BEHIND + 10):
        world.put(f"agv-{n:03d}", "agv", 3, 3)
        await world.tick()
        assert ids(await reader.next()) == [f"agv-{n:03d}"]  # at once, for the others
    [session] = [s for s in world.hub.sessions if s.transport is stuck]
    # A snapshot of what the others know, then what changed since: never the backlog.
    assert len(session._outbox) <= hub_module.MAX_BEHIND
    assert '"type":"snapshot"' in session._outbox[0]
    stuck.release.set()
    await asyncio.sleep(0.05)
    last = [m for m in stuck.pending() if m["type"] == "snapshot"][-1]
    assert len(last["entities"]) >= hub_module.MAX_BEHIND


async def test_a_change_is_worked_out_once_whatever_the_subscribers(
    world: World, monkeypatch: Any
) -> None:
    calls = 0
    changes = LiveFeed._changes

    def counted(self: LiveFeed, *args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return changes(self, *args, **kwargs)

    monkeypatch.setattr(LiveFeed, "_changes", counted)
    clients = [world.watch(live_view()) for _ in range(50)]
    for client in clients:
        await client.next()
    world.put("agv-01", "agv", 3, 3)
    await world.tick()
    for client in clients:
        assert ids(await client.next()) == ["agv-01"]
    assert calls == 1


def _grant() -> Any:
    from floormesh.live.access import Grant

    return Grant(view=live_view(), revision=1, map_versions={})

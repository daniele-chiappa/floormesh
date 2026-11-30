import asyncio
import json
import uuid
from typing import Any

import pytest

from floormesh.live.access import Grant
from floormesh.live.hub import LiveConfig, LiveError, LiveHub
from floormesh.live.privacy import pseudonym
from floormesh.live.protocol import CLOSE_CODES, CloseCode
from floormesh.live.view import LiveView
from tests.live.conftest import KEY, FakeTransport, World, live_view
from tests.support import FakeClock

AGV_ATTRIBUTES = {"battery": 80, "load": False, "lift_height": 0.0}


def ids(message: dict[str, Any]) -> set[str]:
    return {entity["id"] for entity in message["entities"]}


async def test_a_snapshot_first_then_only_changes(world: World) -> None:
    world.put("agv-01", "agv", 1, 1, attributes=AGV_ATTRIBUTES)
    world.put("agv-02", "agv", 2, 2, attributes=AGV_ATTRIBUTES)
    world.put("fork-01", "forklift", 3, 3)
    client = world.watch(live_view(filters={"kinds": ["agv"]}))

    snapshot = await client.next()
    world.put("agv-01", "agv", 5, 1)
    world.put("fork-01", "forklift", 6, 3)  # outside the filters: nothing to send
    await world.tick()
    delta = await client.next()

    assert snapshot["type"] == "snapshot"
    assert (snapshot["protocol"], snapshot["seq"]) == (1, 1)
    assert snapshot["view"] == {
        "view": "test-view",
        "title": "Test",
        "maps": ["plant"],
        "floors": ["A1"],
        "elevations": {},
        "persons": "anonymized",
        "can_move": False,
        "can_edit_links": False,
        "can_operate": False,
        "can_acknowledge_alarms": False,
        "can_shelve_alarms": False,
        "can_assign": False,
    }
    assert ids(snapshot) == {"agv-01", "agv-02"}
    assert snapshot["persons"] is None
    assert (delta["type"], delta["seq"]) == ("delta", 2)
    assert ids(delta) == {"agv-01"}
    assert delta["entities"][0]["position"]["x"] == 5
    assert delta["entities"][0]["widget"]["widget"] == "agv-generic"
    assert client.pending() == []


async def test_nothing_is_sent_without_changes(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    client = world.watch(live_view())
    await client.next()

    await world.tick()

    assert client.pending() == []


async def test_entities_leaving_the_view_are_removed(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    world.put("agv-02", "agv", 2, 2)
    world.put("agv-03", "agv", 3, 3, status="idle")
    client = world.watch(live_view(filters={"where": "status != 'offline'"}))
    await client.next()

    world.put("agv-01", "agv", 1, 1, floor="B1")  # another floor
    world.remove("agv-02")  # gone
    world.put("agv-03", "agv", 3, 3, status="offline")  # out of the filter
    await world.tick()
    removed = await client.next()
    world.put("agv-03", "agv", 3, 4, status="idle")  # back
    await world.tick()
    back = await client.next()

    assert removed == {
        "type": "removed",
        "seq": 2,
        "ids": ["agv-01", "agv-02", "agv-03"],
        "links": [],
    }
    assert (back["type"], ids(back)) == ("delta", {"agv-03"})


async def test_the_zone_filter_follows_entities(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    client = world.watch(live_view(filters={"zones": ["press-area"]}))
    snapshot = await client.next()

    world.put("agv-01", "agv", 15, 5)  # into the press area
    await world.tick()
    entered = [await client.next(), await client.next()]
    world.put("agv-01", "agv", 25, 5)  # out again
    await world.tick()
    left = [await client.next(), await client.next()]

    assert ids(snapshot) == set()
    assert [m["type"] for m in entered] == ["delta", "event"]
    assert entered[1]["event"]["name"] == "zone.entered"
    assert entered[1]["event"]["zone"] == {
        "id": "press-area",
        "type": "danger",
        "name": "Press area",
    }
    assert [m["type"] for m in left] == ["removed", "event"]
    assert left[1]["event"] | {"ts": None} == {
        "name": "zone.exited",
        "ts": None,
        "entity_id": "agv-01",
        "zone": {"id": "press-area", "type": "danger", "name": "Press area"},
    }  # a subscriber hears how an entity it saw left


async def test_events_of_entities_outside_the_view_are_not_sent(world: World) -> None:
    world.put("fork-01", "forklift", 1, 1)
    client = world.watch(live_view(filters={"kinds": ["agv"]}))
    await client.next()

    world.put("fork-01", "forklift", 15, 5)
    await world.tick()

    assert client.pending() == []


async def test_widget_changes_without_entity_changes_are_sent(
    world: World, clock: FakeClock
) -> None:
    world.put("agv-01", "agv", 1, 1, attributes=AGV_ATTRIBUTES)
    client = world.watch(live_view())
    await client.next()
    world.put("agv-01", "agv", 15, 5)  # enters the danger zone: 10 s of pulsing beacon
    await world.tick()
    pulsing = await client.next()
    await client.next()  # the zone event

    clock.advance(11)
    await world.tick()
    calm = await client.next()

    assert pulsing["entities"][0]["widget"]["events"] == ["danger-zone"]
    assert calm["type"] == "delta"
    assert calm["entities"][0]["widget"]["events"] == []


async def test_anonymized_people_under_pseudonyms_everywhere(world: World) -> None:
    world.put("badge-4711", "person", 1, 1, attributes={"name": "Ada", "badge": "4711"})
    view = live_view("anonymized")
    client = world.watch(view)
    alias = pseudonym(KEY, view.view_id, "badge-4711")

    snapshot = await client.next()
    world.put("badge-4711", "person", 15, 5)
    await world.tick()
    messages = [snapshot, await client.next(), await client.next()]
    world.remove("badge-4711")
    await world.tick()
    messages.append(await client.next())

    assert ids(snapshot) == {alias}
    assert snapshot["entities"][0]["attributes"] == {}
    assert messages[2]["event"]["entity_id"] == alias
    assert messages[3] == {"type": "removed", "seq": 4, "ids": [alias], "links": []}
    assert "4711" not in json.dumps(messages)
    assert "Ada" not in json.dumps(messages)


async def test_zones_with_too_few_people_are_not_counted(world: World) -> None:
    for n in range(3):
        world.put(f"badge-{n}", "person", 15, 5)  # three in the press area
    world.put("badge-9", "person", 35, 5)  # one alone in the picking area
    client = world.watch(live_view("aggregated"))  # at least 3 by default

    snapshot = await client.next()
    world.put("badge-0", "person", 1, 1)  # leaves: two are too few to be told
    await world.tick()
    delta = await client.next()

    assert snapshot["persons"] == [
        {"floor": "A1", "zone": None, "count": 4},
        {"floor": "A1", "zone": "press-area", "count": 3},
    ]
    assert delta["persons"] == [{"floor": "A1", "zone": None, "count": 4}]


async def test_hidden_people_are_never_sent(world: World) -> None:
    world.put("badge-4711", "person", 1, 1)
    client = world.watch(live_view("hidden"))

    snapshot = await client.next()
    world.put("badge-4711", "person", 15, 5)
    await world.tick()

    assert snapshot["entities"] == []
    assert client.pending() == []


async def test_aggregated_people_are_only_counted(world: World) -> None:
    world.put("badge-1", "person", 1, 1, attributes={"name": "Ada"})
    world.put("badge-2", "person", 15, 5, attributes={"name": "Grace"})
    world.put("agv-01", "agv", 2, 2)
    client = world.watch(live_view("aggregated", privacy={"min_count": 1}))

    snapshot = await client.next()
    world.put("badge-1", "person", 16, 5)  # also into the press area
    await world.tick()
    delta = await client.next()
    world.put("badge-1", "person", 17, 5)  # moves, the counts stay the same
    await world.tick()

    assert ids(snapshot) == {"agv-01"}
    assert snapshot["persons"] == [
        {"floor": "A1", "zone": None, "count": 2},
        {"floor": "A1", "zone": "press-area", "count": 1},
    ]
    assert delta == {
        "type": "delta",
        "seq": 2,
        "entities": [],
        "persons": [
            {"floor": "A1", "zone": None, "count": 2},
            {"floor": "A1", "zone": "press-area", "count": 2},
        ],
        "links": [],
    }
    assert client.pending() == []  # no events, no deltas: people are not individually visible
    everything = json.dumps([snapshot, delta])
    assert "badge-" not in everything
    assert "person-" not in everything


async def test_a_subscription_to_a_few_entities_gets_only_those(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    world.put("agv-02", "agv", 2, 2)
    world.put("fork-01", "forklift", 3, 3)
    view = live_view(filters={"kinds": ["agv"]})
    few = world.watch(view, only=["agv-01", "fork-01"])  # the forklift: not in the view
    none = world.watch(view, only=[])
    everything = world.watch(view)

    snapshots = [await few.next(), await none.next(), await everything.next()]
    world.put("agv-02", "agv", 5, 2)
    await world.tick()
    world.put("agv-01", "agv", 5, 1)
    world.remove("agv-02")
    await world.tick()

    assert [ids(s) for s in snapshots] == [{"agv-01"}, set(), {"agv-01", "agv-02"}]
    [delta] = few.pending()
    assert (delta["type"], ids(delta)) == ("delta", {"agv-01"})
    assert none.pending() == []
    assert len(everything.pending()) == 3  # agv-02 moved; agv-01 moved, agv-02 removed


async def test_anonymized_people_are_asked_for_by_their_pseudonym(world: World) -> None:
    world.put("badge-4711", "person", 1, 1)
    view = live_view("anonymized")
    alias = pseudonym(KEY, view.view_id, "badge-4711")
    by_name = world.watch(view, only=["badge-4711"])
    by_alias = world.watch(view, only=[alias])

    named, aliased = await by_name.next(), await by_alias.next()
    world.put("badge-4711", "person", 15, 5)  # into the press area
    await world.tick()

    assert named["entities"] == []  # its real id finds nobody
    assert by_name.pending() == []
    assert ids(aliased) == {alias}
    delta, event = by_alias.pending()
    assert ids(delta) == {alias}
    assert event["event"]["entity_id"] == alias


async def test_a_few_entities_get_no_head_counts(world: World) -> None:
    world.put("badge-1", "person", 15, 5)
    world.put("agv-01", "agv", 2, 2)
    client = world.watch(live_view("aggregated", privacy={"min_count": 1}), only=["badge-1"])

    snapshot = await client.next()
    world.put("badge-1", "person", 35, 5)  # from the press area to the picking area
    await world.tick()

    assert snapshot["entities"] == []
    assert snapshot["persons"] is None  # where badge-1 is would show in the counts
    assert client.pending() == []


async def test_a_lagging_hub_sends_a_fresh_snapshot(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    client = world.watch(live_view())
    await client.next()
    assert world.hub._subscription is not None
    world.hub._subscription.dropped += 1  # events were lost

    await world.tick()
    fresh = await client.next()

    assert (fresh["type"], fresh["seq"], ids(fresh)) == ("snapshot", 2, {"agv-01"})


# --- closing ------------------------------------------------------------------------------


async def closed(client: FakeTransport, world: World) -> tuple[int, str]:
    for _ in range(50):
        if client.closed is not None:
            return client.closed
        await asyncio.sleep(0.01)
    raise AssertionError("the connection was not closed")


async def test_revoking_a_link_closes_its_connections_at_once(world: World) -> None:
    link, other = uuid.uuid4(), uuid.uuid4()
    world.put("agv-01", "agv", 1, 1)
    revoked = world.watch(live_view(), link_id=link)
    kept = world.watch(live_view(), link_id=other)
    await revoked.next()
    await kept.next()

    await world.hub.link_revoked(link)
    code = await closed(revoked, world)
    world.put("agv-01", "agv", 2, 1)
    await world.tick()

    assert code == (CloseCode.ACCESS_ENDED, "access_ended")
    assert revoked.pending() == [
        {"type": "error", "code": "access_ended", "message": "the share link was revoked"}
    ]
    assert [m["type"] for m in kept.pending()] == ["delta"]
    assert len(world.hub.sessions) == 1


async def test_a_changed_view_asks_to_subscribe_again(world: World) -> None:
    view = live_view()
    client = world.watch(view)
    await client.next()

    await world.hub.view_changed(view.view_id)

    assert await closed(client, world) == (CloseCode.VIEW_CHANGED, "view_changed")


async def test_a_second_message_is_a_protocol_error(world: World) -> None:
    client = world.watch(live_view())
    await client.next()

    client.incoming.put_nowait('{"type": "subscribe", "view": "other"}')

    assert await closed(client, world) == (CloseCode.BAD_REQUEST, "bad_request")


async def test_clients_that_leave_are_forgotten(world: World) -> None:
    client = world.watch(live_view())
    await client.next()

    client.leave()
    await world.settle()

    assert world.hub.sessions == frozenset()
    assert client.closed is None


async def test_connections_per_share_link_and_user_are_limited(clock: FakeClock) -> None:
    world = World(clock, LiveConfig(tick=3600, revalidate=3600, max_per_share=1, max_per_user=1))
    await world.hub.start()
    link, user = uuid.uuid4(), uuid.uuid4()
    first = world.watch(live_view(), link_id=link)
    world.watch(live_view(), user_id=user)
    await first.next()
    await world.settle()

    with pytest.raises(LiveError) as by_link:
        await world.hub.watch(FakeTransport(), _grant(live_view(), link_id=link))
    with pytest.raises(LiveError) as by_user:
        await world.hub.watch(FakeTransport(), _grant(live_view(), user_id=user))
    await world.hub.stop()

    assert by_link.value.code == by_user.value.code == "too_many_connections"


async def test_past_its_capacity_new_sessions_wait(clock: FakeClock) -> None:
    world = World(clock, LiveConfig(tick=3600, revalidate=3600, max_sessions=2))
    await world.hub.start()
    first = world.watch(live_view())
    world.watch(live_view(), user_id=uuid.uuid4())
    await first.next()
    await world.settle()
    with pytest.raises(LiveError) as full:  # past the fixed limit
        await world.hub.watch(FakeTransport(), _grant(live_view()))
    first.leave()
    await world.settle()
    world.hub.busy = lambda: True  # more work than time (ADR-0033)
    with pytest.raises(LiveError) as busy:
        await world.hub.watch(FakeTransport(), _grant(live_view()))
    world.hub.busy = lambda: False
    third = world.watch(live_view())
    assert (await third.next())["type"] == "snapshot"
    await world.hub.stop()

    assert full.value.code == busy.value.code == "server_busy"
    assert "2 live views at most" in full.value.message
    assert CLOSE_CODES["server_busy"] == CloseCode.UNAVAILABLE  # the client tries again


def _grant(view: LiveView, **who: Any) -> Grant:
    return Grant(view=view, revision=1, map_versions={}, **who)


async def test_stopping_the_hub_closes_every_connection(world: World) -> None:
    client = world.watch(live_view())
    await client.next()

    await world.hub.stop()

    assert await closed(client, world) == (CloseCode.SHUTDOWN, "shutdown")


# --- the subscribe handshake ---------------------------------------------------------------


async def serve(hub: LiveHub, *messages: str | None, **options: Any) -> FakeTransport:
    client = FakeTransport(*messages)
    await hub.serve(
        client,
        session_token=options.get("session_token"),
        origin_allowed=options.get("origin_allowed", True),
        address=options.get("address", "10.0.0.1"),
    )
    return client


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("not json", "bad_request"),
        ('{"type": "hello"}', "bad_request"),
        ('{"type": "subscribe"}', "bad_request"),  # neither view nor share
        ('{"type": "subscribe", "view": "a", "share": "b"}', "bad_request"),
        ('{"type": "subscribe", "protocol": 2, "view": "a"}', "unsupported_protocol"),
        ("x" * 17_000, "bad_request"),
        (json.dumps({"type": "subscribe", "view": "a", "entities": ["e"] * 101}), "bad_request"),
        ('{"type": "subscribe", "view": "a"}', "unavailable"),  # no database in this world
    ],
)
async def test_bad_subscriptions_are_refused(world: World, message: str, code: str) -> None:
    client = await serve(world.hub, message)

    [error] = client.pending()
    assert error["code"] == code
    assert client.closed is not None
    assert client.closed[1] == code


async def test_errors_never_echo_the_password(world: World) -> None:
    message = json.dumps({"type": "subscribe", "share": "t", "password": "hunter2", "extra": 1})

    client = await serve(world.hub, message)

    [error] = client.pending()
    assert error["code"] == "bad_request"
    assert "hunter2" not in error["message"]


async def test_a_silent_client_is_disconnected(world: World) -> None:
    client = await serve(world.hub)  # sends nothing within the subscribe timeout

    assert client.closed == (CloseCode.TIMEOUT, "timeout")


async def test_connection_attempts_are_rate_limited_per_address(clock: FakeClock) -> None:
    world = World(clock, LiveConfig(subscribe_rate=2, subscribe_timeout=0.01))

    attempts = [await serve(world.hub, "bad", address="10.0.0.9") for _ in range(3)]
    other = await serve(world.hub, "bad", address="10.0.0.10")

    assert [a.pending()[0]["code"] for a in attempts] == [
        "bad_request",
        "bad_request",
        "rate_limited",
    ]
    assert other.pending()[0]["code"] == "bad_request"

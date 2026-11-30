"""Incoming MQTT messages coalesce past a backlog (ADR-0033)."""

import asyncio

import aiomqtt
import pytest

from floormesh.connectors.mqtt import BrokerConfig, CoalescingQueue, client


def message(topic: str, n: int) -> aiomqtt.Message:
    return aiomqtt.Message(topic, str(n).encode(), qos=0, retain=False, mid=n, properties=None)


def drain(queue: CoalescingQueue) -> list[tuple[str, bytes]]:
    out = []
    while not queue.empty():
        got = queue.get_nowait()
        out.append((got.topic.value, bytes(got.payload)))
    return out


def test_below_the_backlog_every_message_is_kept_in_order() -> None:
    queue = CoalescingQueue(maxsize=100, above=10)
    for n in range(6):
        queue.put_nowait(message(f"t/{n % 2}", n))
    assert drain(queue) == [(f"t/{n % 2}", str(n).encode()) for n in range(6)]


def test_past_it_the_latest_of_a_topic_takes_the_place_of_the_one_waiting() -> None:
    counted: list[int] = []
    queue = CoalescingQueue(maxsize=100, above=3, coalesced=lambda: counted.append(1))
    for n, topic in enumerate(["a", "b", "c", "a", "d", "b"]):
        queue.put_nowait(message(topic, n))
    # a, b, c: 3 waiting; the second a replaces the first; d is new; the second b replaces.
    assert drain(queue) == [("a", b"3"), ("b", b"5"), ("c", b"2"), ("d", b"4")]
    assert counted == [1, 1]
    queue.put_nowait(message("a", 9))  # a topic no longer waiting comes in anew
    assert drain(queue) == [("a", b"9")]


def test_a_full_queue_still_takes_the_latest_of_a_topic_waiting() -> None:
    queue = CoalescingQueue(maxsize=2, above=1)
    queue.put_nowait(message("a", 0))
    queue.put_nowait(message("b", 1))
    queue.put_nowait(message("a", 2))  # full, but a is waiting: replaced
    with pytest.raises(asyncio.QueueFull):
        queue.put_nowait(message("c", 3))  # a new topic, and no room
    assert drain(queue) == [("a", b"2"), ("b", b"1")]


async def test_it_is_the_clients_queue() -> None:
    counted: list[int] = []
    mqtt = client(BrokerConfig(), "in", coalesced=lambda: counted.append(1))
    assert isinstance(mqtt._queue, CoalescingQueue)
    assert mqtt._queue.maxsize == 10_000

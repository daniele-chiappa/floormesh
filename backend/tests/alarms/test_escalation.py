"""Escalation and notifications (ADR-0027): levels, repeats, the outbox, the channels."""

import asyncio
import json
import secrets
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.channels import Deliveries, body_of
from floormesh.alarms.config import AlarmsFile, EmailChannel, MqttChannel, WebhookChannel
from floormesh.alarms.escalation import Dispatcher, Escalator, due, retry_after
from floormesh.alarms.models import AlarmOccurrence
from floormesh.connectors.mqtt import BrokerConfig, client
from tests.alarms.test_engine import MONDAY_9, Site, rule
from tests.support import FakeClock

CONFIG: dict[str, Any] = {
    "channels": [
        {"id": "control-room", "type": "webhook", "url": "http://hooks.test/alarms",
         "headers": {"authorization": "Bearer ${HOOK_TOKEN}"},
         "body": {"text": "{alarm.title} ({alarm.priority}), level {level}",
                  "id": "{notification}"}},
        {"id": "shift-lead", "type": "email", "host": "smtp.test", "sender": "fm@plant.test",
         "to": ["lead@plant.test"]},
    ],
    "escalation": [
        {
            "priorities": ["urgent", "high"],
            "levels": [
                {"after": "0s", "notify": ["control-room"]},
                {"after": "60s", "notify": ["control-room", "shift-lead"], "repeat": "120s"},
            ],
        }
    ],
}  # fmt: skip


HOOK: dict[str, Any] = CONFIG["channels"][0]
LEAD = {"after": "1m", "notify": ["shift-lead"]}


def config(**changes: Any) -> AlarmsFile:
    return AlarmsFile.model_validate({**CONFIG, **changes})


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"channels": [CONFIG["channels"][0]] * 2}, "duplicate channel"),
        ({"channels": CONFIG["channels"][1:]}, "unknown channel"),
        ({"escalation": [*CONFIG["escalation"], {"priorities": ["high"], "levels": [LEAD]}]},
         "two escalation policies"),
        ({"escalation": [{"priorities": ["low"], "levels": [{**LEAD, "after": "5m"}, LEAD]}]},
         "one after the other"),
        ({"channels": [{**HOOK, "body": "{alarm.title} {who}"}]}, "unknown placeholder"),
        ({"channels": [{**HOOK, "url": "ftp://x"}]}, "url"),
    ],
)  # fmt: skip
def test_the_alarms_file_is_checked(changes: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        config(**changes)


def test_the_alarms_file_takes_secrets_from_the_environment(tmp_path: Path) -> None:
    path = tmp_path / "alarms.yaml"
    path.write_text(json.dumps(CONFIG), encoding="utf-8")
    loaded = AlarmsFile.load(path, {"HOOK_TOKEN": "s3cret"})
    hook = loaded.channel("control-room")
    assert isinstance(hook, WebhookChannel)
    assert hook.headers == {"authorization": "Bearer s3cret"}
    assert loaded.policy("high") is loaded.policy("urgent")
    assert loaded.policy("low") is None


def test_the_demo_alarms_file_loads() -> None:
    demo = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
    loaded = AlarmsFile.load(demo / "alarms.yaml", {"MQTT_HOST": "mosquitto"})
    assert [c.id for c in loaded.channels] == ["control-room", "shift-lead"]
    room = loaded.channel("control-room")
    assert isinstance(room, MqttChannel)
    assert room.broker.host == "mosquitto"
    assert loaded.policy("low") is None


def occurrence(**fields: Any) -> AlarmOccurrence:
    return AlarmOccurrence.model_validate(
        {
            "id": "0192f0f0-0000-7000-8000-000000000001",
            "rule": "hot",
            "title": "Too hot",
            "priority": "urgent",
            "subject": "s-1",
            "subject_type": "entity",
            "active": True,
            "acknowledged": False,
            "raised_at": MONDAY_9,
            **fields,
        }
    )


def test_when_alarms_escalate() -> None:
    def at(seconds: float) -> datetime:
        return MONDAY_9 + timedelta(seconds=seconds)

    policy = config()
    assert due(occurrence(), policy, at(0)) == (1, False)
    assert due(occurrence(escalation=1, escalated_at=at(0)), policy, at(59)) is None
    assert due(occurrence(escalation=1, escalated_at=at(0)), policy, at(60)) == (2, False)
    reached = occurrence(escalation=2, escalated_at=at(60))
    assert due(reached, policy, at(179)) is None
    assert due(reached, policy, at(180)) == (2, True)  # told again
    assert due(occurrence(acknowledged=True), policy, at(0)) is None
    assert due(occurrence(active=False), policy, at(0)) is None  # returned, latched
    assert due(occurrence(shelved_until=at(30)), policy, at(10)) is None
    assert due(occurrence(priority="low"), policy, at(0)) is None  # no policy for it


def test_retries_are_more_and_more_seldom() -> None:
    assert [retry_after(n).total_seconds() for n in (1, 2, 3, 9, 12)] == [5, 10, 20, 900, 900]


def test_bodies_are_templates_or_the_notification() -> None:
    context = {"alarm": {"title": "Too hot", "level": None}, "level": 2, "notification": "n-1"}
    assert json.loads(body_of(None, context)) == context
    assert body_of("{alarm.title} at {level}", context) == b"Too hot at 2"
    tree = {"text": "{alarm.title}", "level": "{level}", "tags": ["{notification}"]}
    assert json.loads(body_of(tree, context)) == {"text": "Too hot", "level": 2, "tags": ["n-1"]}


class Receivers:
    """A webhook failing its first call, and a mailbox."""

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.mails: list[EmailMessage] = []
        self.fail_next = 1

    def http(self, channel: WebhookChannel) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            if self.fail_next:
                self.fail_next -= 1
                return httpx.Response(503)
            self.posts.append(json.loads(request.content))
            self.headers.append(request.headers)
            return httpx.Response(204)

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))

    def smtp(self, channel: EmailChannel) -> smtplib.SMTP:
        mails = self.mails

        class Smtp:
            def __enter__(self) -> "Smtp":
                return self

            def __exit__(self, *exc: object) -> None:
                return None

            def starttls(self, **kwargs: Any) -> None:
                return None

            def send_message(self, message: EmailMessage) -> None:
                mails.append(message)

        return Smtp()  # type: ignore[return-value]


async def test_unacknowledged_alarms_climb_their_levels_and_are_told_at_least_once(
    site: Site,
) -> None:
    receivers = Receivers()
    policies = config()
    escalator = Escalator(site.alarms, site.engine, site.bus, lambda: policies)
    dispatcher = Dispatcher(
        site.alarms,
        lambda: policies,
        Deliveries(http=receivers.http, smtp=receivers.smtp),
        clock=site.clock,
    )

    async def after(seconds: float) -> list[str]:
        events = []
        for _ in range(int(seconds)):
            events += await site.after(1)
            await escalator.step(site.clock())
            await dispatcher.step()
            events += [e.type for e in site.published.drain()]
        return events

    await site.start(rule(priority="urgent", message="{id} at {attributes.temp}"))
    site.report("s-1", temp=60)
    assert await after(1) == ["alarm.raised", "alarm.escalated"]
    assert receivers.posts == []  # the webhook failed: tried again in 5 s
    assert await after(5) == []
    [first] = receivers.posts
    assert first["text"] == "Too hot (urgent), level 1"
    assert receivers.headers[0]["authorization"] == "Bearer ${HOOK_TOKEN}"  # not loaded here
    (alarm,) = site.engine.open
    assert (alarm.escalation, alarm.escalated_at) == (1, MONDAY_9 + timedelta(seconds=1))

    assert await after(55) == ["alarm.escalated"]  # 60 s after the raise: level 2
    assert len(receivers.posts) == 2
    [mail] = receivers.mails
    assert mail["Subject"] == "[urgent] Too hot"
    assert "s-1 at 60" in mail.get_content()
    assert await after(119) == []
    assert await after(1) == []  # told again, 120 s later: no new level
    assert (len(receivers.posts), len(receivers.mails)) == (3, 2)
    assert len({p["id"] for p in receivers.posts}) == 3  # each notification its own id

    acked = await site.alarms.change(alarm.id, "acknowledged", site.clock(), acknowledged=True)
    site.engine.changed(acked)
    assert await after(300) == []
    assert (len(receivers.posts), len(receivers.mails)) == (3, 2)
    journal = [(e.action, e.data.get("level"), e.data.get("delivered"))
               for e in await site.alarms.journal(alarm.id)]  # fmt: skip
    assert journal == [
        ("raised", None, None),
        ("escalated", 1, None),
        ("notified", 1, True),
        ("escalated", 2, None),
        ("notified", 2, True),
        ("notified", 2, True),
        ("escalated", 2, None),
        ("notified", 2, True),
        ("notified", 2, True),
        ("acknowledged", None, None),
    ]
    outbox = await site.alarms.outbox(alarm.id)
    assert [(n.channel, n.attempts, n.delivered_at is not None) for n in outbox][:2] == [
        ("control-room", 2, True),
        ("control-room", 1, True),
    ]


async def test_notifications_are_given_up_after_many_attempts(site: Site) -> None:
    policies = config(channels=[{**CONFIG["channels"][0]}, CONFIG["channels"][1]])
    calls = 0

    async def broken(channel: Any, context: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        raise ConnectionError("down")

    escalator = Escalator(site.alarms, site.engine, site.bus, lambda: policies)
    dispatcher = Dispatcher(site.alarms, lambda: policies, broken, clock=site.clock)
    await site.start(rule(priority="high"))
    site.report("s-1", temp=60)
    await site.after(1)
    await escalator.step(site.clock())
    for _ in range(40):
        await dispatcher.step()
        site.clock.advance(15 * 60)
    (alarm,) = site.engine.open
    [notification] = await site.alarms.outbox(alarm.id)
    assert (calls, notification.attempts, notification.failed_at is not None) == (12, 12, True)
    assert notification.last_error == "ConnectionError: down"
    last = (await site.alarms.journal(alarm.id))[-1]
    assert (last.action, last.note) == ("notified", "not delivered: ConnectionError: down")


async def test_mqtt_channels_publish(mqtt_broker: BrokerConfig) -> None:
    run = f"test-{secrets.token_hex(4)}"
    channel = MqttChannel.model_validate(
        {"id": "ops", "type": "mqtt", "broker": mqtt_broker.model_dump(),
         "topic": f"{run}/alarms/{{alarm.priority}}/{{alarm.subject}}"}
    )  # fmt: skip
    context = {"alarm": {"priority": "urgent", "subject": "cell/1"}, "level": 1}
    async with client(mqtt_broker, f"listener-{run}") as listener:
        await listener.subscribe(f"{run}/#", qos=1)
        await Deliveries().mqtt(channel, context)
        async with asyncio.timeout(5):
            message = await anext(aiter(listener.messages))
    assert str(message.topic) == f"{run}/alarms/urgent/cell_1"
    assert json.loads(bytes(message.payload)) == context


async def test_notifications_at_once_on_a_channel_all_get_through(
    mqtt_broker: BrokerConfig,
) -> None:
    """Alarms raised together: their deliveries share the channel's client id, so they
    take turns instead of throwing each other off the broker."""
    run = f"test-{secrets.token_hex(4)}"
    channel = MqttChannel.model_validate(
        {"id": f"ops-{run}", "type": "mqtt", "broker": mqtt_broker.model_dump(),
         "topic": f"{run}/alarms/{{alarm.subject}}", "qos": 1}
    )  # fmt: skip
    deliveries = Deliveries()
    subjects = [f"bench-{i}" for i in range(5)]
    async with client(mqtt_broker, f"listener-{run}") as listener:
        await listener.subscribe(f"{run}/#", qos=1)
        await asyncio.gather(
            *(deliveries.mqtt(channel, {"alarm": {"subject": s}}) for s in subjects)
        )
        received = []
        async with asyncio.timeout(5):
            async for message in listener.messages:
                received.append(str(message.topic).rsplit("/", 1)[-1])
                if len(received) == len(subjects):
                    break
    assert sorted(received) == subjects


@pytest.fixture
def site(sessions: async_sessionmaker[AsyncSession]) -> Site:
    return Site(sessions, FakeClock(MONDAY_9))

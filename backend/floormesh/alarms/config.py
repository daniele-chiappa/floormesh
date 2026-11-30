"""Where alarms are told, and when (ADR-0027): the site's `alarms.yaml`.

Channels are where notifications go (an MQTT broker, a webhook, e-mail);
escalation policies say, by priority, which channels hear of an alarm nobody
acknowledged, and when. The file is the operators' (`FLOORMESH_ALARMS_FILE`),
like the connectors': it holds addresses and secrets (`${VARIABLE}`s are
taken from the environment), so it is not in the database with the rules.

    channels:
      - id: control-room
        type: mqtt
        broker: { host: mosquitto }
        topic: "floormesh/alarms/{alarm.priority}/{alarm.rule}"
      - id: maintenance
        type: webhook
        url: ${MAINTENANCE_WEBHOOK}
        body: { text: "{alarm.title}: {alarm.message}" }
    escalation:
      - priorities: [urgent, high]
        levels:
          - { after: 0s, notify: [control-room] }
          - { after: 5m, notify: [maintenance], repeat: 15m }
"""

import os
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr, model_validator

from floormesh.alarms.models import Priority
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.mqtt import BrokerConfig
from floormesh.connectors.templates import TemplateError, placeholders
from floormesh.core.types import Duration, Kind
from floormesh.yamlio import load_yaml

DEFAULT_SUBJECT: Final = "[{alarm.priority}] {alarm.title}"
DEFAULT_TEXT: Final = (
    "{alarm.title} ({alarm.priority}, level {level})\n"
    "{alarm.message}\n\n"
    "About {alarm.subject_type} {alarm.subject}, raised at {alarm.raised_at}.\n"
    "Notification {notification}."
)


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


ROOTS: Final = frozenset({"alarm", "level", "repeat", "notification", "channel", "ts"})
"""What notification templates read: the alarm as it was when it escalated, the level
reached, whether it is told again, the notification's id (for receivers to drop the
same one delivered twice), the channel's id and when."""


def _templates(*texts: str | None) -> None:
    for text in texts:
        if text is None:
            continue
        try:
            names = placeholders(text)
        except TemplateError as error:
            raise ValueError(str(error)) from None
        if unknown := sorted({n.split(".")[0] for n in names} - ROOTS):
            raise ValueError(
                f"unknown placeholder(s) {', '.join(unknown)}: use {', '.join(sorted(ROOTS))}"
            )


def _strings(tree: JsonValue) -> list[str]:
    if isinstance(tree, str):
        return [tree]
    if isinstance(tree, dict):
        return [*tree.keys(), *(s for v in tree.values() for s in _strings(v))]
    if isinstance(tree, list):
        return [s for v in tree for s in _strings(v)]
    return []


class MqttChannel(_Config):
    id: Kind
    type: Literal["mqtt"]
    broker: BrokerConfig = BrokerConfig()
    topic: str = Field(default="floormesh/alarms/{alarm.priority}/{alarm.rule}", min_length=1)
    """A template; substituted values have `/`, `+` and `#` replaced by `_`."""

    payload: JsonValue = None
    """A JSON template, a text template, or nothing for the notification as JSON."""

    qos: Literal[0, 1, 2] = 1
    retain: bool = False
    timeout: Duration = timedelta(seconds=10)

    @model_validator(mode="after")
    def _checked(self) -> Self:
        _templates(self.topic, *_strings(self.payload))
        return self


class WebhookChannel(_Config):
    id: Kind
    type: Literal["webhook"]
    url: Annotated[str, Field(pattern=r"^https?://\S+$")]
    headers: dict[str, str] = Field(default_factory=dict)
    body: JsonValue = None
    """A JSON template, or nothing for the notification as JSON. Posted as
    `application/json`; any 2xx answer counts as delivered."""

    timeout: Duration = timedelta(seconds=10)

    @model_validator(mode="after")
    def _checked(self) -> Self:
        _templates(*_strings(self.body))
        return self


class EmailChannel(_Config):
    id: Kind
    type: Literal["email"]
    host: str
    port: int = Field(default=587, ge=1, le=65535)
    security: Literal["starttls", "tls", "none"] = "starttls"
    username: str | None = None
    password: SecretStr | None = None
    sender: str = Field(min_length=3)
    to: tuple[str, ...] = Field(min_length=1)
    subject: str = DEFAULT_SUBJECT
    text: str = DEFAULT_TEXT
    timeout: Duration = timedelta(seconds=20)

    @model_validator(mode="after")
    def _checked(self) -> Self:
        _templates(self.subject, self.text)
        return self


type Channel = Annotated[MqttChannel | WebhookChannel | EmailChannel, Field(discriminator="type")]


class EscalationLevel(_Config):
    after: Duration = timedelta(0)
    """From when the alarm was raised."""

    notify: tuple[Kind, ...] = Field(min_length=1)
    """The channels told."""

    repeat: Duration | None = None
    """Told again this often while nobody acknowledges it (and no later level is due)."""


class EscalationPolicy(_Config):
    priorities: tuple[Priority, ...] = Field(min_length=1)
    levels: tuple[EscalationLevel, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        afters = [level.after for level in self.levels]
        if afters != sorted(afters):
            raise ValueError("escalation levels come one after the other (`after` increasing)")
        if any(level.repeat is not None and level.repeat <= timedelta(0) for level in self.levels):
            raise ValueError("`repeat` is more than nothing")
        return self


type Tone = Literal["continuous", "intermittent", "evacuation"]

DEFAULT_TONES: Final[dict[Priority, Tone]] = {"urgent": "continuous", "high": "intermittent"}


class SirenPolicy(_Config):
    """Sirens sounded by alarms: those of the alarm's place, with its priority's tone."""

    tones: dict[Priority, Tone] = Field(default_factory=lambda: dict(DEFAULT_TONES))
    """The tone of each priority; a priority not listed sounds no siren."""

    kinds: tuple[Kind, ...] = ("siren",)
    """The kinds of entity that are sirens."""

    answer_within: Duration = timedelta(seconds=10)
    """A siren that does not report the sound (or silence) it was told in this time is
    out of order: `siren.fault`, and an alarm."""

    retry_after: Duration = timedelta(minutes=1)
    """How long a siren out of order is left alone before it is told again."""

    fault_priority: Priority = "high"
    """The priority of the alarm of a siren out of order."""


class AlarmsFile(_Config):
    channels: tuple[Channel, ...] = ()
    escalation: tuple[EscalationPolicy, ...] = ()
    sirens: SirenPolicy | None = None
    """Without it, alarms sound no siren."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [c.id for c in self.channels]
        if twice := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"duplicate channel id(s): {', '.join(twice)}")
        named = {n for p in self.escalation for level in p.levels for n in level.notify}
        if unknown := sorted(named - set(ids)):
            raise ValueError(f"unknown channel(s) {', '.join(unknown)} in the escalation")
        priorities = [p for policy in self.escalation for p in policy.priorities]
        if twice := sorted({p for p in priorities if priorities.count(p) > 1}):
            raise ValueError(f"priority(ies) {', '.join(twice)} in two escalation policies")
        return self

    def channel(self, channel_id: str) -> Channel | None:
        return next((c for c in self.channels if c.id == channel_id), None)

    def policy(self, priority: str) -> EscalationPolicy | None:
        return next((p for p in self.escalation if priority in p.priorities), None)

    @classmethod
    def load(cls, path: Path, environ: Mapping[str, str] | None = None) -> Self:
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
        return cls.model_validate(substitute(data, os.environ if environ is None else environ))

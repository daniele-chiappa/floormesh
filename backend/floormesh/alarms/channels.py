"""Telling a channel of a notification (ADR-0027): MQTT, a webhook, e-mail.

Each delivery raises when the channel did not take it: the outbox retries it.
What a notification tells is its payload (the alarm as it was when it
escalated, the level, whether it is a repeat) with its id, for receivers to
drop one delivered twice.
"""

import asyncio
import json
import smtplib
import ssl
from collections.abc import Awaitable, Callable
from email.message import EmailMessage
from typing import Any, Final

import httpx

from floormesh.alarms.config import Channel, EmailChannel, MqttChannel, WebhookChannel
from floormesh.connectors.mqtt import client
from floormesh.connectors.templates import dotted_lookup, render, render_value

_TOPIC_UNSAFE: Final = str.maketrans("/+#\x00", "____")

type SmtpFactory = Callable[[EmailChannel], smtplib.SMTP]
type HttpFactory = Callable[[WebhookChannel], httpx.AsyncClient]


def _topic_safe(value: str) -> str:
    return value.translate(_TOPIC_UNSAFE)


def _text(template: str, context: dict[str, Any], **kwargs: Any) -> str:
    lookup = dotted_lookup(context)

    def known(name: str) -> Any:
        value = lookup(name)
        return "" if value is None else value

    return str(render(template, known, **kwargs))


def body_of(template: Any, context: dict[str, Any]) -> bytes:
    """The notification as JSON, a rendered text, or a rendered JSON tree."""
    if template is None:
        return json.dumps(context, separators=(",", ":"), default=str).encode()
    if isinstance(template, str):
        return _text(template, context).encode()
    lookup = dotted_lookup(context)

    def build(node: Any) -> Any:
        if isinstance(node, str):
            return render_value(node, lookup)
        if isinstance(node, dict):
            return {_text(key, context): build(value) for key, value in node.items()}
        if isinstance(node, list):
            return [build(value) for value in node]
        return node

    return json.dumps(build(template), separators=(",", ":"), default=str).encode()


def _smtp(channel: EmailChannel) -> smtplib.SMTP:
    timeout = channel.timeout.total_seconds()
    if channel.security == "tls":
        return smtplib.SMTP_SSL(
            channel.host, channel.port, timeout=timeout, context=ssl.create_default_context()
        )
    return smtplib.SMTP(channel.host, channel.port, timeout=timeout)


def _http(channel: WebhookChannel) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=channel.timeout.total_seconds())


class Deliveries:
    """Deliver notifications; `http` and `smtp` make the clients (tests replace them)."""

    def __init__(self, *, http: HttpFactory = _http, smtp: SmtpFactory = _smtp) -> None:
        self._http = http
        self._smtp = smtp
        self._mqtt_turns: dict[str, asyncio.Lock] = {}
        """One MQTT delivery at a time per channel: its client id is the channel's, and
        two connections with the same id throw each other off the broker."""

    def __call__(self, channel: Channel, context: dict[str, Any]) -> Awaitable[None]:
        if isinstance(channel, MqttChannel):
            return self.mqtt(channel, context)
        if isinstance(channel, WebhookChannel):
            return self.webhook(channel, context)
        return self.email(channel, context)

    async def mqtt(self, channel: MqttChannel, context: dict[str, Any]) -> None:
        topic = _text(channel.topic, context, escape=_topic_safe)
        payload = body_of(channel.payload, context)
        turn = self._mqtt_turns.setdefault(channel.id, asyncio.Lock())
        # In turn first: waiting for it is not part of the delivery's timeout.
        async with (
            turn,
            asyncio.timeout(channel.timeout.total_seconds()),
            client(channel.broker, f"alarms-{channel.id}") as mqtt,
        ):
            await mqtt.publish(topic, payload, qos=channel.qos, retain=channel.retain)

    async def webhook(self, channel: WebhookChannel, context: dict[str, Any]) -> None:
        headers = {"content-type": "application/json", **channel.headers}
        async with self._http(channel) as http:
            response = await http.post(
                channel.url, content=body_of(channel.body, context), headers=headers
            )
        if not response.is_success:
            raise ConnectionError(f"the webhook answered {response.status_code}")

    async def email(self, channel: EmailChannel, context: dict[str, Any]) -> None:
        message = EmailMessage()
        message["From"] = channel.sender
        message["To"] = ", ".join(channel.to)
        message["Subject"] = _text(channel.subject, context).replace("\n", " ")
        message["Message-ID"] = f"<{context.get('notification')}@floormesh>"
        message.set_content(_text(channel.text, context))
        await asyncio.to_thread(self._send, channel, message)

    def _send(self, channel: EmailChannel, message: EmailMessage) -> None:
        with self._smtp(channel) as smtp:
            if channel.security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if channel.username:
                password = channel.password.get_secret_value() if channel.password else ""
                smtp.login(channel.username, password)
            smtp.send_message(message)

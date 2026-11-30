"""Instances as written, and the config their connectors get (ADR 0032)."""

from pathlib import Path
from typing import Any

import pytest

from floormesh.connectors.definitions import (
    ConfigProblem,
    DefinitionError,
    build_config,
    check_definition,
    check_problems,
    secret_paths,
)
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.mqtt_generic import MqttOutboundConfig
from floormesh.connectors.registry import ConnectorRegistry

REGISTRY = ConnectorRegistry.discover()


def out(**broker: Any) -> dict[str, Any]:
    """An mqtt-generic-out config whose broker is `broker`."""
    return {
        "broker": {"host": "${MQTT_HOST:-mosquitto}", "port": "${MQTT_PORT:-1883}"} | broker,
        "events": ["zone.entered"],
        "publications": [{"topic": "alerts/{event.entity_id}", "payload": {"at": "{event.ts}"}}],
    }


def password_of(config: Any) -> str | None:
    assert isinstance(config, MqttOutboundConfig)
    secret = config.broker.password
    return secret.get_secret_value() if secret else None


@pytest.mark.parametrize(
    ("written", "environ"),
    [
        ("env:MQTT_PASSWORD", {"MQTT_PASSWORD": "s3cret"}),
        ("${MQTT_PASSWORD}", {"MQTT_PASSWORD": "s3cret"}),
    ],
)
def test_a_secret_is_read_where_its_reference_says(written: str, environ: dict[str, str]) -> None:
    config = build_config("mqtt-generic-out", out(password=written), REGISTRY, environ)
    assert password_of(config) == "s3cret"
    assert isinstance(config, MqttOutboundConfig)
    assert (config.broker.host, config.broker.port) == ("mosquitto", 1883)


def test_a_secret_can_be_a_docker_secrets_file(tmp_path: Path) -> None:
    secret = tmp_path / "mqtt_password"
    secret.write_text("from a file\n")  # as `echo` writes it
    config = build_config("mqtt-generic-out", out(password=f"file:{secret}"), REGISTRY, {})
    assert password_of(config) == "from a file"


def test_a_secret_written_as_is_is_refused_without_saying_it() -> None:
    problems = check_definition("mqtt-generic-out", out(password="s3cret"), REGISTRY, {})
    assert problems == [
        "broker.password is a secret: write where to read it (env:NAME, "
        "file:/run/secrets/name or ${NAME}), not the secret itself"
    ]
    assert not any("s3cret" in p for p in problems)


@pytest.mark.parametrize(
    ("written", "problem"),
    [
        ("env:MQTT_PASSWORD", "broker.password: environment variable MQTT_PASSWORD not set"),
        ("file:/run/secrets/nowhere", "broker.password: /run/secrets/nowhere: No such file"),
        ("${MQTT_PASSWORD}", "environment variable(s) not set: MQTT_PASSWORD"),
        ("file:relative/path", "broker.password is a secret"),
    ],
)
def test_a_reference_that_leads_nowhere_says_so(written: str, problem: str) -> None:
    [found] = check_definition("mqtt-generic-out", out(password=written), REGISTRY, {})
    assert problem in found


def test_invalid_configs_are_described_without_their_values() -> None:
    config = out(password="env:P") | {"events": "not-a-list", "surprise": "s3cret"}
    with pytest.raises(DefinitionError) as caught:
        build_config("mqtt-generic-out", config, REGISTRY, {"P": "x"})
    text = "; ".join(caught.value.problems)
    assert "events:" in text
    assert "surprise: Extra inputs are not permitted" in text
    assert "s3cret" not in text
    assert "not-a-list" not in text
    assert check_definition("no-such-type", {}, REGISTRY, {})[0].startswith("unknown connector")


def test_each_problem_is_said_where_it_is_and_of_what_kind() -> None:
    """For a form to say it beside its field, in the person's language: the path into the
    definition, pydantic's kind of error and its values, never the input."""
    config = out(password="s3cret")
    problems, issues = check_problems("mqtt-generic-out", config, REGISTRY, {})
    assert problems == check_definition("mqtt-generic-out", config, REGISTRY, {})
    assert issues == [
        ConfigProblem(
            path=("config", "broker", "password"), type="secret_literal",
            message=problems[0],
        )
    ]  # fmt: skip
    _, [short] = check_problems("mqtt-generic-out", out(password="env:P") | {"events": []},
                                REGISTRY, {"P": "x"})  # fmt: skip
    assert (short.path, short.type) == (("config", "events"), "too_short")
    assert short.params["min_length"] == 1
    assert "Value error" not in short.message
    _, [missing] = check_problems("mqtt-generic-out", out(password="env:NOPE"), REGISTRY, {})
    assert missing.type == "environment_missing"
    assert missing.params == {"name": "NOPE"}


def test_secrets_are_found_wherever_the_model_has_them() -> None:
    config = MqttOutboundConfig.model_validate(substitute(out(password="x"), {}))
    assert list(secret_paths(config)) == [("broker", "password")]
    assert list(secret_paths(MqttOutboundConfig.model_validate(substitute(out(), {})))) == []

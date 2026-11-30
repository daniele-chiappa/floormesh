from pathlib import Path

import pytest

from floormesh.connectors.envsubst import MissingVariablesError, substitute
from floormesh.connectors.manager import ConnectorsFile


def test_references_are_replaced_in_strings_only() -> None:
    data = {
        "host": "${MQTT_HOST}",
        "port": "${MQTT_PORT:-1883}",
        "url": "mqtt://${MQTT_HOST}:${MQTT_PORT:-1883}/x",
        "keep": 12,
        "list": ["${MQTT_HOST}", True, None],
        "${NOT_A_KEY}": "keys are left alone",
    }

    result = substitute(data, {"MQTT_HOST": "broker"})

    assert result == {
        "host": "broker",
        "port": "1883",
        "url": "mqtt://broker:1883/x",
        "keep": 12,
        "list": ["broker", True, None],
        "${NOT_A_KEY}": "keys are left alone",
    }


def test_an_empty_variable_is_set() -> None:
    assert substitute("${EMPTY:-default}", {"EMPTY": ""}) == ""
    assert substitute("${EMPTY:-}", {}) == ""


def test_dollar_dollar_is_a_literal_dollar() -> None:
    assert substitute("price: $$5, $${NAME}", {"NAME": "x"}) == "price: $5, ${NAME}"
    assert substitute("$ alone and $NAME", {"NAME": "x"}) == "$ alone and $NAME"


def test_every_missing_variable_is_reported() -> None:
    with pytest.raises(MissingVariablesError) as error:
        substitute({"a": "${B_VAR}", "b": ["${A_VAR}", "${B_VAR}"]}, {})

    assert error.value.names == ["A_VAR", "B_VAR"]
    assert "A_VAR, B_VAR" in str(error.value)


def test_values_cannot_change_the_files_structure(tmp_path: Path) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(
        "connectors:\n  - id: out\n    type: log\n    config: { events: ['${EVENT}'] }\n"
    )

    environ = {"EVENT": "zone.entered\n  - id: injected"}
    [instance] = ConnectorsFile.load(path, environ).connectors

    assert instance.config == {"events": ["${EVENT}"]}  # kept as written, read when built
    assert substitute(instance.config, environ) == {"events": ["zone.entered\n  - id: injected"]}


def test_the_connectors_file_reads_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text("connectors:\n  - { id: sim, type: '${CONNECTOR_TYPE:-simulator}' }\n")
    monkeypatch.setenv("CONNECTOR_TYPE", "log")

    assert ConnectorsFile.load(path).connectors[0].type == "log"
    assert ConnectorsFile.load(path, {}).connectors[0].type == "simulator"

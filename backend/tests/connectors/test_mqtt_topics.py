import inspect
import logging

import aiomqtt.client
import pytest
from pydantic import ValidationError

from floormesh.connectors.mqtt import DISCARDING, BrokerConfig, TopicPattern, _logger


def test_named_levels_capture_and_become_plus() -> None:
    pattern = TopicPattern.parse("site/{site}/badge/{badge}/position")

    assert pattern.filter == "site/+/badge/+/position"
    assert pattern.captures == ("site", "badge")
    assert pattern.match("site/north/badge/4711/position") == {"site": "north", "badge": "4711"}
    assert pattern.match("site/north/badge/4711") is None
    assert pattern.match("site/north/tag/4711/position") is None
    assert pattern.match("site/north/badge/4711/position/extra") is None


def test_plus_and_hash_work_as_in_mqtt() -> None:
    anything = TopicPattern.parse("fleet/{vehicle}/#")
    plus = TopicPattern.parse("fleet/+/{vehicle}")

    assert anything.filter == "fleet/+/#"
    assert anything.match("fleet/agv-1") == {"vehicle": "agv-1"}
    assert anything.match("fleet/agv-1/state/battery") == {"vehicle": "agv-1"}
    assert anything.match("other/agv-1") is None
    assert plus.match("fleet/a/b") == {"vehicle": "b"}
    assert TopicPattern.parse("#").match("any/thing") == {}


@pytest.mark.parametrize(
    "pattern",
    ["", "a/#/b", "a/x{y}", "a/{y}/{y}", "a/b+", "a/{9bad}"],
)
def test_bad_patterns_are_refused(pattern: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        TopicPattern.parse(pattern)


def test_broker_settings() -> None:
    assert BrokerConfig().port == 1883
    with pytest.raises(ValidationError, match="need tls"):
        BrokerConfig(ca_file="ca.pem")  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="go together"):
        BrokerConfig(tls=True, cert_file="c.pem")  # type: ignore[arg-type]
    secret = BrokerConfig(password="hunter2")  # type: ignore[arg-type]
    assert "hunter2" not in repr(secret)
    assert "hunter2" not in secret.model_dump_json()


def test_the_clients_discards_are_counted_not_written(caplog: pytest.LogCaptureFixture) -> None:
    counted: list[int] = []
    logger = _logger("in", lambda: counted.append(1))
    with caplog.at_level(logging.WARNING, logger="mqtt"):
        logger.warning(DISCARDING)
        logger.warning(DISCARDING)
        logger.warning("There are %d pending publish calls.", 3)
    assert counted == [1, 1]
    assert [r.getMessage() for r in caplog.records] == ["There are 3 pending publish calls."]


def test_aiomqtt_still_says_it_that_way() -> None:
    assert f'"{DISCARDING}"' in inspect.getsource(aiomqtt.client)

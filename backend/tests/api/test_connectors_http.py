"""The connectors' API (DC1 and DC2, criteria 8 and 9): instances over HTTP."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from floormesh.connectors.mqtt import BrokerConfig
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ConnectorLost
from tests.api.conftest import AppFactory
from tests.api.test_connectors_api import CONNECTORS, sources, until
from tests.api.test_ws_api import runtime_of

INSTANCES = "/api/connectors/instances"
SECRET = "the-broker-password-9f3c"


def yard(agvs: int = 2, **fields: Any) -> dict[str, Any]:
    route = [[0, 0], [10, 0], [10, 10]]
    config = {"floor": "A1", "tick": "10ms", "seed": 1, "agvs": {"count": agvs, "route": route}}
    return {"id": "yard", "type": "simulator", "config": config} | fields


def alerts(password: str = "env:FM_TEST_BROKER_PASSWORD", **broker: Any) -> dict[str, Any]:
    return {
        "id": "alerts",
        "type": "mqtt-generic-out",
        "config": {
            "broker": {"host": "127.0.0.1", "port": 1, "password": password} | broker,
            "events": ["zone.entered"],
            "publications": [{"topic": "alerts/{event.entity_id}", "payload": {}}],
        },
    }


async def test_instances_are_made_changed_and_removed_with_revisions(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await api.login("admin")
        made = await api.post(INSTANCES, yard())
        assert (made.status_code, made.headers["etag"]) == (201, '"1"'), made.text
        assert made.json()["managed_by"] == "database"
        await until(lambda: sources(api).get("yard") == 2)

        got = await api.get(f"{INSTANCES}/yard")
        assert got.headers["etag"] == '"1"'
        headers = {"If-Match": '"1"', "X-FloorMesh-Request": "1"}
        changed = await api.client.put(f"{INSTANCES}/yard", json=yard(3), headers=headers)
        assert (changed.status_code, changed.headers["etag"]) == (200, '"2"')
        await until(lambda: sources(api).get("yard") == 3)
        stale = await api.client.put(f"{INSTANCES}/yard", json=yard(4), headers=headers)
        assert stale.status_code == 412
        other = await api.put(f"{INSTANCES}/yard", yard(4) | {"id": "elsewhere"})
        assert other.status_code == 409
        assert (await api.post(INSTANCES, yard())).status_code == 409  # already exists

        listed = (await api.get(INSTANCES)).json()
        assert [(i["definition"]["id"], i["revision"]) for i in listed] == [("yard", 2)]
        exported = yaml.safe_load((await api.get(f"{INSTANCES}/yard/yaml")).text)
        assert exported["config"]["agvs"]["count"] == 3

        gone = await api.client.delete(
            f"{INSTANCES}/yard", headers={"If-Match": '"2"', "X-FloorMesh-Request": "1"}
        )
        assert gone.status_code == 204
        assert sources(api).get("yard") is None
        assert (await api.get(f"{INSTANCES}/yard")).status_code == 404


async def test_a_definition_may_be_yaml(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("admin")
        text = yaml.safe_dump(yard())
        made = await api.send("POST", INSTANCES, text, "application/yaml")
        assert made.status_code == 201, made.text
        check = await api.send("POST", f"{INSTANCES}/check", "id: x\ntype: nope\n", "text/yaml")
        assert check.json() == {
            "valid": False,
            "problems": [check.json()["problems"][0]],
            "issues": [
                {
                    "path": ["type"],
                    "type": "type_unknown",
                    "params": {"type": "nope"},
                    "message": check.json()["problems"][0],
                }
            ],
        }
        assert "unknown connector type 'nope'" in check.json()["problems"][0]
        assert (await api.post(f"{INSTANCES}/check", yard())).json() == {
            "valid": True, "problems": [], "issues": [],
        }  # fmt: skip
        # Each problem where it is, for the form: a missing broker list, a bad id.
        empty = await api.post(f"{INSTANCES}/check", {"id": "a b", "type": "mqtt-generic"})
        assert empty.json()["issues"][0]["path"] == ["id"]
        assert empty.json()["issues"][0]["type"] == "string_pattern_mismatch"
        none = await api.post(f"{INSTANCES}/check", {"id": "dev", "type": "mqtt-generic"})
        assert [(i["path"], i["type"]) for i in none.json()["issues"]] == [
            (["config", "subscriptions"], "missing")
        ]


async def test_without_connectors_manage_the_instances_are_read_only(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        await api.login("viewer")
        assert [i["definition"]["id"] for i in (await api.get(INSTANCES)).json()] == [
            "event-log", "sim",
        ]  # fmt: skip
        assert (await api.get(f"{INSTANCES}/sim/log")).status_code == 200
        for method, url, body in [
            ("POST", INSTANCES, yard()),
            ("PUT", f"{INSTANCES}/sim", yard() | {"id": "sim"}),
            ("DELETE", f"{INSTANCES}/sim", None),
            ("POST", f"{INSTANCES}/test", yard()),
            ("POST", f"{INSTANCES}/sim/restart", None),
            ("POST", f"{INSTANCES}/sim/take-over", None),
        ]:
            refused = await api.client.request(
                method, url, json=body, headers={"X-FloorMesh-Request": "1"}
            )
            assert refused.status_code == 403, (method, url)
            assert "connectors:manage" in refused.text
        # Nor from another site: the CSRF header is required.
        await api.as_user("admin")
        assert (await api.client.post(INSTANCES, json=yard())).status_code == 403


async def test_a_token_with_connectors_manage_writes_instances(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("admin")
        token = await api.post(
            "/api/tokens",
            {"name": "Provisioning", "permissions": ["connectors:manage"]},
        )
        secret = token.json()["secret"]
        await api.logout()
        made = await api.client.post(
            INSTANCES, json=yard(), headers={"Authorization": f"Bearer {secret}"}
        )
        assert made.status_code == 201, made.text


async def test_secrets_never_come_back(
    running_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FM_TEST_BROKER_PASSWORD", SECRET)
    async with running_app() as api:
        await api.login("admin")
        refused = await api.post(INSTANCES, alerts(password=SECRET))
        assert refused.status_code == 422
        assert "broker.password is a secret" in refused.text
        assert SECRET not in refused.text

        assert (await api.post(INSTANCES, alerts())).status_code == 201
        await until(lambda: any(h.id == "alerts" for h in runtime_of(api).connectors.health()))
        seen = [
            await api.get(INSTANCES),
            await api.get(f"{INSTANCES}/alerts"),
            await api.get(f"{INSTANCES}/alerts/yaml"),
            await api.get(f"{INSTANCES}/alerts/log"),
            await api.get("/api/connectors"),
            await api.post(f"{INSTANCES}/test", alerts()),
        ]
        for response in seen:
            assert response.status_code == 200, response.request.url
            assert SECRET not in response.text, response.request.url
        stored = (await api.get(f"{INSTANCES}/alerts")).json()
        assert stored["definition"]["config"]["broker"]["password"] == "env:FM_TEST_BROKER_PASSWORD"


async def test_a_connection_is_tried_before_saving(
    running_app: AppFactory, mqtt_broker: BrokerConfig
) -> None:
    async with running_app() as api:
        await api.login("admin")
        broker = {"host": mqtt_broker.host, "port": mqtt_broker.port}
        test_broker = alerts() | {"config": alerts()["config"] | {"broker": broker}}
        reached = await api.post(f"{INSTANCES}/test", test_broker)
        assert reached.json() == {
            "ok": True,
            "message": f"connected to the MQTT broker {mqtt_broker.host}:{mqtt_broker.port}",
            "certificate": None,
        }
        refused = (await api.post(f"{INSTANCES}/test", alerts(password="env:NOT_SET"))).json()
        assert refused == {
            "ok": False,
            "message": "broker.password: environment variable NOT_SET not set",
            "certificate": None,
        }
        down = (await api.post(f"{INSTANCES}/test", alerts(password="${PATH}"))).json()
        assert down == {
            "ok": False,
            "message": "MqttError: [Errno 111] Connection refused",
            "certificate": None,
        }
        assert (await api.post(f"{INSTANCES}/test", yard())).json() == {
            "ok": True, "message": "nothing to connect to", "certificate": None,
        }  # fmt: skip
        assert (await api.get(INSTANCES)).json() == []  # nothing saved


async def test_the_files_instances_are_taken_over_to_change_them(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        await api.login("admin")
        sim = (await api.get(f"{INSTANCES}/sim")).json()
        assert sim["managed_by"] == "file"
        definition = sim["definition"] | {"enabled": False}
        refused = await api.put(f"{INSTANCES}/sim", definition)
        assert (refused.status_code, "take it over" in refused.text) == (409, True)

        taken = await api.post(f"{INSTANCES}/sim/take-over")
        assert (taken.json()["managed_by"], taken.headers["etag"]) == ("database", '"2"')
        lost = runtime_of(api).bus.subscribe(ConnectorLost)
        stopped = await api.put(f"{INSTANCES}/sim", definition)
        assert stopped.status_code == 200
        assert "sim" not in [h.id for h in runtime_of(api).connectors.health()]
        assert lost.drain() == []

        restarted = await api.post(f"{INSTANCES}/event-log/restart")
        assert restarted.status_code == 200
        log = [e["message"] for e in (await api.get(f"{INSTANCES}/event-log/log")).json()]
        assert log == ["starting", "connected", "restart asked", "stopped", "starting", "connected"]
        sim_log = (await api.get(f"{INSTANCES}/sim/log")).json()
        assert [(e["level"], e["message"]) for e in sim_log][-2:] == [
            ("info", "disabled"), ("info", "stopped"),
        ]  # fmt: skip


# --- trying a mapping on a sample message (DC3, criterion 8) ------------------------------

TRY = f"{INSTANCES}/try-mapping"


def badges(**subscription: Any) -> dict[str, Any]:
    return {
        "id": "badges",
        "type": "mqtt-generic",
        "config": {
            "broker": {"host": "${MQTT_HOST:-mosquitto}"},
            "subscriptions": [
                {
                    "topic": "site/{zone}/badge/{badge}",
                    "mapping": {
                        "id": "badge-{badge}",
                        "kind": "person",
                        "position": {"x": "$.pos.x", "y": "$.pos.y", "floor": "A1"},
                        "attributes": {"battery": "$.batt", "zone": "{zone}"},
                    },
                }
                | subscription
            ],
        },
    }


async def test_a_sample_message_shows_the_patch_it_would_become(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        await api.login("viewer")  # nothing is saved: anyone signed in may try
        payload = '{"pos": {"x": 12.5, "y": 3}, "batt": 81}'
        trial = await api.post(
            TRY, {"definition": badges(), "topic": "site/north/badge/B7", "payload": payload}
        )
        assert trial.status_code == 200, trial.text
        body = trial.json()
        assert (body["subscription"], body["captures"]) == (0, {"zone": "north", "badge": "B7"})
        [patch] = body["patches"]
        assert (patch["id"], patch["source"], patch["kind"]) == ("badge-B7", "badges", "person")
        assert (patch["position"]["x"], patch["position"]["y"]) == (12.5, 3.0)
        assert patch["attributes"] == {"battery": 81, "zone": "north"}
        assert (body["problems"], body["notes"], body["removes"]) == ([], [], None)
        assert (await api.get(INSTANCES)).json() == []  # nothing saved


@pytest.mark.parametrize(
    ("topic", "payload", "problem"),
    [
        ("elsewhere/B7", "{}", "no subscription's pattern matches 'elsewhere/B7'"),
        ("site/north/badge/B7", "not json", "site/north/badge/B7: "),
        (
            "site/north/badge/B7",
            '{"pos": {"x": "far", "y": 1}}',
            "position.x: Input should be a valid number",
        ),
    ],
)
async def test_what_goes_wrong_with_a_message_is_said(
    running_app: AppFactory, topic: str, payload: str, problem: str
) -> None:
    async with running_app() as api:
        await api.login("viewer")
        body = (await api.post(TRY, {"definition": badges(), "topic": topic,
                                     "payload": payload})).json()  # fmt: skip
        assert body["patches"] == []
        assert any(problem in p for p in body["problems"]), body["problems"]


async def test_an_empty_message_may_remove_and_owners_are_told(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("admin")
        removing = badges(remove_on_empty=True)
        cleared = await api.post(
            TRY, {"definition": removing, "topic": "site/n/badge/B7", "payload": ""}
        )
        assert cleared.json()["removes"] == "badge-B7"

        runtime_of(api).ingestor.ingest(EntityPatch(id="badge-B7", source="sim", kind="person"))
        taken = await api.post(
            TRY, {"definition": badges(), "topic": "site/n/badge/B7",
                  "payload": '{"pos": {"x": 1, "y": 1}}'},
        )  # fmt: skip
        assert taken.json()["notes"] == [
            "badge-B7 belongs to the source sim: this patch would be refused"
        ]


async def test_only_mqtt_connectors_map_messages(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("admin")
        other = await api.post(TRY, {"definition": yard(), "topic": "x", "payload": "{}"})
        assert other.status_code == 422
        broken = badges() | {"config": {"subscriptions": []}}
        body = (await api.post(TRY, {"definition": broken, "topic": "x", "payload": "{}"})).json()
        assert body["problems"] == ["subscriptions: Tuple should have at least 1 item after "
                                    "validation, not 0"]  # fmt: skip

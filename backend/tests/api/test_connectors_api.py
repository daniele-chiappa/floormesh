import asyncio
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.auth.access import Principal
from floormesh.connectors.manager import ConnectorConfigError, ConnectorInstance
from floormesh.connectors.store import FileManagedError
from floormesh.core.events import ConnectorLost
from floormesh.views.errors import ForbiddenError
from tests.api.conftest import AppFactory
from tests.api.test_ws_api import runtime_of

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
CONNECTORS = """
connectors:
  - id: sim
    type: simulator
    config:
      floor: A1
      tick: 10ms
      agvs: {count: 2, route: [[0, 0], [10, 0], [10, 10]]}
  - id: event-log
    type: log
    config: {events: [connector.lost]}
"""


async def test_signed_in_users_see_connector_health(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        assert (await api.get("/api/connectors")).status_code == 401

        await api.login("viewer")
        await asyncio.sleep(0.05)  # let the simulator tick a few times
        response = await api.get("/api/connectors")

    assert response.status_code == 200
    health = {item["id"]: item for item in response.json()}
    assert health["sim"]["state"] == "connected"
    assert health["sim"]["messages_total"] >= 2
    assert health["event-log"]["direction"] == "outbound"


async def test_connector_types_are_for_signed_in_users(running_app: AppFactory) -> None:
    async with running_app() as api:
        assert (await api.get("/api/connectors/types")).status_code == 401
        await api.login("viewer")  # the forms of the connectors page, read-only for them
        response = await api.get("/api/connectors/types")

    assert response.status_code == 200
    types = {item["type"]: item for item in response.json()}
    assert types["simulator"]["config_schema"]["title"] == "SimulatorConfig"


# --- instances in the database (ADR 0032) ----------------------------------------------

OUT = {
    "type": "mqtt-generic-out",
    "config": {
        "broker": {"host": "127.0.0.1", "port": 1, "password": "env:FM_TEST_MQTT_PASSWORD"},
        "events": ["zone.entered"],
        "publications": [{"topic": "alerts/{event.entity_id}", "payload": {}}],
    },
}


async def admin_principal(api: Any) -> Principal:
    await api.login("admin")
    me = (await api.get("/api/auth/me")).json()
    runtime = runtime_of(api)
    assert runtime.auth is not None
    principal = await runtime.auth.directory.principal(uuid.UUID(me["id"]))
    assert principal is not None
    return principal


async def test_the_files_instances_go_into_the_database_and_follow_it(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        service = runtime_of(api).connector_service
        assert service is not None
        stored = {i.definition.id: i for i in await service.store.list_instances()}
        assert {k: v.managed_by for k, v in stored.items()} == {"event-log": "file", "sim": "file"}
    path.write_text(CONNECTORS.split("  - id: event-log")[0], encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        service = runtime_of(api).connector_service
        assert service is not None
        assert [i.definition.id for i in await service.store.list_instances()] == ["sim"]
        assert [h.id for h in runtime_of(api).connectors.health()] == ["sim"]


async def test_the_demo_seeds_instances_managed_in_the_database(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(demo_site_dir=DEMO) as api:  # without a file, none of the demo's
        service = runtime_of(api).connector_service
        assert service is not None
        assert await service.store.list_instances() == []
    async with running_app(demo_site_dir=DEMO, connectors_file=path) as api:
        service = runtime_of(api).connector_service
        assert service is not None
        seeded = await service.store.get("sim-yard")
        assert seeded.managed_by == "database"
        assert "sim-yard" in {h.id for h in runtime_of(api).connectors.health()}
        await service.delete(await admin_principal(api), "sim-yard", revision=seeded.revision)
    async with running_app(demo_site_dir=DEMO, connectors_file=path) as api:  # deleted: back
        service = runtime_of(api).connector_service
        assert service is not None
        assert (await service.store.get("sim-yard")).revision == 1


async def test_a_secret_written_in_the_file_refuses_the_start_without_telling_it(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    broker = '{host: localhost, password: "hunter2"}'
    path.write_text(
        "connectors:\n  - id: out\n    type: mqtt-generic-out\n"
        f"    config: {{broker: {broker}, events: [zone.entered],\n"
        "              publications: [{topic: alerts, payload: {}}]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConnectorConfigError) as refused:
        async with running_app(connectors_file=path):
            pass
    assert "out: broker.password is a secret" in str(refused.value)
    assert "hunter2" not in str(refused.value)


async def test_instances_of_the_database_are_built_at_start_and_one_broken_stops_none(
    running_app: AppFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    monkeypatch.setenv("FM_TEST_MQTT_PASSWORD", "from the environment")
    async with running_app(connectors_file=path) as api:
        service = runtime_of(api).connector_service
        assert service is not None
        definition = ConnectorInstance.model_validate({"id": "alerts", **OUT})
        await service.create(await admin_principal(api), definition)
    monkeypatch.delenv("FM_TEST_MQTT_PASSWORD")  # gone at the next start
    async with running_app(connectors_file=path) as api:
        await asyncio.sleep(0.05)
        health = {h.id: h for h in runtime_of(api).connectors.health()}
        assert health["sim"].state == "connected"  # the others run
        alerts = health["alerts"]
        assert alerts.state == "error"
        assert alerts.last_error == (
            "cannot be built: broker.password: environment variable FM_TEST_MQTT_PASSWORD not set"
        )
        await api.login("viewer")
        listed = {h["id"]: h for h in (await api.get("/api/connectors")).json()}
        assert listed["alerts"]["state"] == "error"


# --- changed while running (DC2) --------------------------------------------------------


def simulator(agvs: int) -> dict[str, Any]:
    route = [[0, 0], [10, 0], [10, 10]]
    config = {"floor": "A1", "tick": "10ms", "seed": 1, "agvs": {"count": agvs, "route": route}}
    return {"type": "simulator", "config": config}


def sources(api: Any) -> dict[str, int]:
    found: dict[str, int] = {}
    for entity in runtime_of(api).store.snapshot():
        found[entity.source] = found.get(entity.source, 0) + 1
    return found


async def until(condition: Any, seconds: float = 2.0) -> None:
    """Wait for `condition`, `seconds` at most (criterion 8: entities within 2 s)."""
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"not within {seconds} s")


async def test_an_instance_made_changed_stopped_and_removed_while_running(
    running_app: AppFactory, engine: AsyncEngine
) -> None:
    async with running_app() as api:
        runtime = runtime_of(api)
        service = runtime.connector_service
        assert service is not None
        admin = await admin_principal(api)
        lost = runtime.bus.subscribe(ConnectorLost)

        # Made: its entities come within 2 s, no restart.
        await service.create(
            admin, ConnectorInstance.model_validate({"id": "yard", **simulator(2)})
        )
        await until(lambda: sources(api).get("yard") == 2)

        # Changed: it restarts by itself, with its new definition.
        before = runtime.connectors.connectors[0]
        await service.update(
            admin, ConnectorInstance.model_validate({"id": "yard", **simulator(3)})
        )
        assert runtime.connectors.connectors[0] is not before
        await until(lambda: sources(api).get("yard") == 3)

        # Stopped: its entities stay, and are not offline, now or in the history.
        info = await service.set_enabled(admin, "yard", False)
        assert info.definition.enabled is False
        assert [h.id for h in runtime.connectors.health()] == []
        assert sources(api).get("yard") == 3
        await runtime.events.flush()
        assert lost.drain() == []

        # Started again, then removed: the source is gone.
        await service.set_enabled(admin, "yard", True, revision=info.revision)
        assert [h.id for h in runtime.connectors.health()] == ["yard"]
        await service.delete(admin, "yard")
        assert sources(api).get("yard") is None
        assert runtime.connectors.health() == []
    async with engine.connect() as connection:
        offline = await connection.scalar(
            text("SELECT count(*) FROM event_history WHERE type = 'connector.lost'")
        )
    assert offline == 0


async def test_the_files_instances_restart_but_do_not_change_here(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    async with running_app(connectors_file=path) as api:
        runtime = runtime_of(api)
        service = runtime.connector_service
        assert service is not None
        admin = await admin_principal(api)
        before = next(c for c in runtime.connectors.connectors if c.id == "sim")
        await service.restart(admin, "sim")
        after = next(c for c in runtime.connectors.connectors if c.id == "sim")
        assert after is not before
        with pytest.raises(FileManagedError):
            await service.set_enabled(admin, "sim", False)
        await api.sign_in_as("viewer")
        viewer = await runtime.auth.principal(api.client.cookies.get("floormesh_session"))  # type: ignore[union-attr]
        assert viewer is not None
        with pytest.raises(ForbiddenError):
            await service.restart(viewer, "sim")

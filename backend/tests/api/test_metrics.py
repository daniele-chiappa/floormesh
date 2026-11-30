"""`GET /metrics` for Prometheus (DO1, criterion 10)."""

import asyncio
import re
from pathlib import Path

from prometheus_client.parser import text_string_to_metric_families
from pydantic import SecretStr

from floormesh import __version__
from tests.api.conftest import AppFactory
from tests.api.test_ws_api import ws

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
CONNECTORS = """
connectors:
  - id: sim
    type: simulator
    config: {floor: A1, tick: 10ms, agvs: {count: 2, route: [[0, 0], [10, 0], [10, 10]]}}
  - id: down
    type: mqtt-generic-out
    config:
      broker: {host: 127.0.0.1, port: 1}
      events: [zone.entered]
      publications: [{topic: alerts, payload: {}}]
"""
TOKEN = "a-token-for-prometheus"
OBSERVABILITY = Path(__file__).resolve().parents[3] / "deploy" / "observability"
RULES = OBSERVABILITY / "prometheus" / "floormesh.rules.yml"
DASHBOARD = OBSERVABILITY / "grafana" / "dashboards" / "floormesh.json"


Samples = dict[tuple[str, tuple[tuple[str, str], ...]], float]


def samples(text: str) -> Samples:
    found: Samples = {}
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            found[(sample.name, tuple(sorted(sample.labels.items())))] = sample.value
    return found


def value(found: Samples, name: str, **labels: str) -> float:
    return found[(name, tuple(sorted(labels.items())))]


async def test_there_are_no_metrics_without_a_token_or_asking_for_them(
    running_app: AppFactory,
) -> None:
    async with running_app() as api:
        assert (await api.get("/metrics")).status_code == 404
    async with running_app(metrics_token=SecretStr(TOKEN)) as api:
        assert (await api.get("/metrics")).status_code == 401
        wrong = await api.client.get("/metrics", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        await api.login("admin")  # a session is not enough either
        assert (await api.get("/metrics")).status_code == 401
    async with running_app(metrics_public=True) as api:
        assert (await api.get("/metrics")).status_code == 200


async def test_prometheus_reads_what_the_backend_does(
    running_app: AppFactory, tmp_path: Path
) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(CONNECTORS, encoding="utf-8")
    settings = {
        "metrics_token": SecretStr(TOKEN),
        "connectors_file": path,
        "demo_site_dir": DEMO,
        "ws_tick": 0.02,
        "capacity_check": True,
    }
    async with running_app(**settings) as api:
        await api.login("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            await client.receive()
            await asyncio.sleep(0.3)  # ticks, the simulator's messages, the connector's failure
            scraped = await api.client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
        assert scraped.status_code == 200
        assert scraped.headers["content-type"].startswith("text/plain")
        found = samples(scraped.text)

        assert value(found, "floormesh_ready") == 1
        assert value(found, "floormesh_build_info", version=__version__) == 1
        assert value(found, "floormesh_connector_up", connector="sim", type="simulator",
                     direction="inbound") == 1  # fmt: skip
        # A connector that cannot reach its broker: what the example alert fires on.
        assert value(found, "floormesh_connector_up", connector="down",
                     type="mqtt-generic-out", direction="outbound") == 0  # fmt: skip
        assert value(found, "floormesh_connector_state", connector="down", state="error") == 1
        assert value(found, "floormesh_connector_messages_total", connector="sim") >= 2
        assert value(found, "floormesh_entities", source="sim") == 2
        assert value(found, "floormesh_live_sessions", view="logistics-agv") == 1
        assert value(found, "floormesh_tick_seconds_count", loop="live") >= 3
        assert ("floormesh_bus_queue_depth", (("subscriber", "live"),)) in found
        assert value(found, "floormesh_alarm_notifications_undelivered") == 0
        assert value(found, "floormesh_history_pending", kind="positions") >= 0
        assert any(name.startswith("process_") for name, _ in found)
        assert value(found, "floormesh_capacity_messages_per_second") > 0
        assert value(found, "floormesh_live_updates_sent_total") >= 1  # the snapshot's entities
        assert ("floormesh_event_loop_lag_seconds_count", ()) in found
        assert value(found, "floormesh_overloaded") == 0
        assert value(found, "floormesh_live_view_updates_total") >= 1
        # The demo's maps, built from their drafts as they were published at start.
        assert value(found, "floormesh_map_job_seconds_count", kind="draft") >= 1

        # The examples of deploy/observability name only metrics there are.
        names = {name for name, _ in found}
        for example in (RULES, DASHBOARD):
            named = set(re.findall(r"floormesh_[a-z_]+", example.read_text(encoding="utf-8")))
            assert named <= names, (example.name, named - names)

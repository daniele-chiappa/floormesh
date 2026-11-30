"""An OPC UA server browsed, and its certificate accepted, over HTTP (ADR-0054): for those
who manage connectors."""

from typing import Any

from tests.api.conftest import AppFactory
from tests.connectors.opcua_support import add_press, opcua_server

BROWSE = "/api/connectors/opcua/browse"
TEST = "/api/connectors/instances/test"


async def test_a_server_tested_browsed_and_its_certificate_given(running_app: AppFactory) -> None:
    async with opcua_server() as server, running_app() as api:
        await add_press(server, "Press1")
        definition: dict[str, Any] = {
            "id": "presses",
            "type": "opcua",
            "config": {"endpoint": server.endpoint},
        }
        await api.login("admin")
        refused = (await api.post(TEST, definition)).json()
        assert refused["ok"] is False
        assert refused["certificate"]["sha256"] == server.key.sha256
        assert refused["certificate"]["subject"].startswith("CN=FloorMesh test server")
        assert (await api.post(BROWSE, {"definition": definition})).status_code == 422

        definition["config"]["trusted"] = [refused["certificate"]["sha256"]]
        tested = (await api.post(TEST, definition)).json()
        assert tested["ok"] is True, tested
        assert tested["certificate"] is None
        listed = await api.post(BROWSE, {"definition": definition})
        assert listed.status_code == 200, listed.text
        names = [child["browse_name"] for child in listed.json()["children"]]
        assert "Press1" in names
        press = next(c for c in listed.json()["children"] if c["browse_name"] == "Press1")
        inside = (await api.post(BROWSE, {"definition": definition, "node": press["node"]})).json()
        assert {c["browse_name"] for c in inside["children"]} >= {"Pieces", "Temperature"}

        missing = await api.post(BROWSE, {"definition": definition, "node": "nsu=urn:no;i=1"})
        assert missing.status_code == 422
        other = {"id": "x", "type": "simulator", "config": {"floor": "A1"}}
        assert (await api.post(BROWSE, {"definition": other})).status_code == 422

        await api.as_user("viewer")
        assert (await api.post(BROWSE, {"definition": definition})).status_code == 403

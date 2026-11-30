"""`webhook-in` (ADR-0042): another system pushes JSON, mapped as MQTT messages are, with
an API token holding `connectors:push` whose account the instance names."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.api.conftest import Api, AppFactory
from tests.api.test_assignments_api import DEMO, ROOT
from tests.api.test_tokens import bearer, new_token
from tests.api.test_ws_api import runtime_of

ROUTES = [
    {
        "path": "entities/{kind}",
        "mapping": {"id": "$.id", "kind": "{kind}", "attributes": {"load": "$.load"}},
        "message": {"text": "$.note"},
    },
    {
        "path": "assignments",
        "assignment": {
            "external_id": "$.id",
            "person": "$.person",
            "target": "$.bench",
            "shift": "$.shift",
            "date": "$.date",
            "ended": "$.cancelled",
        },
    },
    {
        "path": "docks",
        "location": {"map": "demo-warehouse", "code": "$.dock", "occupancy": "$.state"},
    },
]


@pytest.fixture
async def plant(running_app: AppFactory) -> AsyncIterator[Api]:
    settings = {
        "demo_site_dir": DEMO,
        "widgets_dir": ROOT / "widgets",
        "shifts_file": DEMO / "shifts.yaml",
    }
    async with running_app(**settings) as api:
        yield api


async def mes_with_token(api: Api, *permissions: str) -> tuple[str, str]:
    """A token for the system, and the instance naming its account."""
    created = await new_token(api, name="MES", permissions=list(permissions))
    account = created["token"]["account"]["username"]
    await api.as_user("admin")
    instance = {
        "id": "mes",
        "type": "webhook-in",
        "config": {"accounts": [account], "routes": ROUTES},
    }
    made = await api.post("/api/connectors/instances", instance)
    assert made.status_code == 201, made.text
    return created["secret"], account


async def push(api: Api, secret: str, path: str, body: Any) -> Any:
    return await api.client.post(
        f"/api/connectors/mes/push/{path}", json=body, headers=bearer(secret)
    )


async def test_a_system_pushes_entities_assignments_and_locations(plant: Api) -> None:
    secret, _ = await mes_with_token(plant, "connectors:push")
    runtime = runtime_of(plant)

    told = await push(
        plant, secret, "entities/forklift", {"id": "fl-9", "load": 3, "note": "low tyre"}
    )
    assert told.status_code == 200, told.text
    assert told.json() | {"problems": []} == {
        "route": 0, "entities": 1, "messages": 1, "locations": 0, "assignments": 0, "problems": []
    }  # fmt: skip
    forklift = runtime.store.get("fl-9")
    assert forklift is not None
    assert (forklift.source, forklift.kind, forklift.attributes) == ("mes", "forklift", {"load": 3})

    shift = {
        "id": "A-1",
        "person": "HR-0021",
        "bench": "wb-a1",
        "shift": "morning",
        "date": "2026-10-05",
    }
    assert (await push(plant, secret, "assignments", shift)).json()["assignments"] == 1
    assert (await push(plant, secret, "assignments", shift)).json()["problems"] == []  # the same
    await plant.as_user("planner")
    listed = (await plant.get("/api/views/production/assignments?from=2026-10-05T00:00:00Z")).json()
    [mine] = listed["assignments"]
    assert (mine["source"], mine["external_id"], mine["revision"], mine["updated_by"]) == (
        "mes", "A-1", 1, "mes"
    )  # fmt: skip

    wrong = await push(plant, secret, "assignments", shift | {"id": "A-2", "person": "HR-9"})
    assert wrong.json()["problems"] == ["A-2: no one in the registry has the external_id 'HR-9'"]
    cancelled = await push(plant, secret, "assignments", {"id": "A-1", "cancelled": True})
    assert cancelled.json()["problems"] == []
    listed = (await plant.get("/api/views/production/assignments?from=2026-10-05T00:00:00Z")).json()
    assert listed["assignments"] == []

    docked = await push(plant, secret, "docks", {"dock": "DOCK-1", "state": "full"})
    assert docked.json()["locations"] == 1
    states = runtime.location_states
    assert states is not None
    await states.flush()
    dock = states.state("demo-warehouse", "DOCK-1")
    assert dock is not None
    assert (dock.occupancy, dock.source) == ("full", "mes")

    nowhere = await push(plant, secret, "elsewhere", {})
    assert (nowhere.status_code, nowhere.json()["detail"]) == (404, "no route for 'elsewhere'")


async def test_only_the_accounts_it_names_push_with_the_permission(plant: Api) -> None:
    secret, _ = await mes_with_token(plant)  # named, but without connectors:push
    assert (await push(plant, secret, "entities/forklift", {"id": "fl-1"})).status_code == 403

    other = (await new_token(plant, name="Other", permissions=["connectors:push"]))["secret"]
    assert (await push(plant, other, "entities/forklift", {"id": "fl-1"})).status_code == 403
    gone = await plant.client.post(
        "/api/connectors/nope/push/entities/x", json={}, headers=bearer(other)
    )
    assert gone.status_code == 404

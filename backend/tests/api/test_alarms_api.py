"""Alarms through the API (ADR-0027): a view's alarms, what people do with them, rules."""

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.events import ALARM_EVENTS
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import AppFactory
from tests.api.test_ws_api import share, ws

ROOT = Path(__file__).resolve().parents[3] / "examples"
DEMO = ROOT / "sites" / "demo-plant"
WIDGETS = ROOT / "widgets"
PLANT = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "workspace"}
FORKLIFTS = {**PLANT, "id": "forklifts", "title": "Forklifts", "filters": {"kinds": ["forklift"]}}
SEEDED = {
    "bench-unattended",
    "device-error",
    "device-offline",
    "door-forced",
    "electricity-off-work",
    "oee-low",
    "power-peak",
    "slow-bench",
    "stop-unexplained",
}
"""The demo's own rules (`examples/sites/demo-plant/alarm-rules`)."""

STUCK = {
    "id": "agv-stuck",
    "title": "An AGV stuck",
    "priority": "high",
    "kinds": ["agv"],
    "when": "attributes.fault == 'stuck'",
    "latched": True,
    "message": "{id} is stuck",
}


def fault(runtime: Runtime, fault: str | None) -> None:
    now = utc_now()
    runtime.ingestor.ingest(
        EntityPatch(
            id="agv-77",
            source="fleet",
            kind="agv",
            status="moving",
            position=Position(x=5, y=5, floor="A1", ts_source=now, ts_received=now),
            attributes={"fault": fault},
        )
    )


async def step(runtime: Runtime) -> None:
    assert runtime.alarms is not None
    await runtime.alarms.step(utc_now())


async def test_taking_care_of_a_views_alarms(
    running_app: AppFactory, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        published = runtime.bus.subscribe(*ALARM_EVENTS, name="test")
        await api.as_user("editor")
        for view in (PLANT, FORKLIFTS):
            assert (await api.post("/api/views", view)).status_code == 201
        created = await api.post("/api/alarm-rules", STUCK)
        assert created.status_code == 201, created.text
        fault(runtime, "stuck")
        await step(runtime)

        await api.as_user("viewer")
        seen = (await api.get("/api/views/plant/alarms")).json()
        [alarm] = seen["alarms"]
        base = f"/api/views/plant/alarms/{alarm['id']}"
        refused = await api.post(f"{base}/acknowledge", {"note": "on it"})
        not_theirs = (await api.get("/api/views/forklifts/alarms")).json()
        elsewhere = await api.get(f"/api/views/forklifts/alarms/{alarm['id']}")

        await api.as_user("operator")
        rights = (await api.get("/api/views/plant/alarms")).json()
        shelved = await api.post(f"{base}/shelve", {"duration": "30m", "note": "maintenance"})
        too_long = await api.post(f"{base}/shelve", {"duration": "2d"})
        unshelved = await api.post(f"{base}/unshelve")
        not_shelved = await api.post(f"{base}/unshelve")
        assigned = await api.post(f"{base}/assign", {"to": "editor"})
        nobody = await api.post(f"{base}/assign", {"to": "ghost"})
        commented = await api.post(f"{base}/comments", {"note": "wheel blocked"})
        acked = await api.post(f"{base}/acknowledge", {"note": "sending someone"})
        twice = await api.post(f"{base}/acknowledge")
        query = f'query {{ view(slug: "plant") {{ alarms alarm(id: "{alarm["id"]}") }} }}'
        graphql = (await api.post("/graphql", {"query": query})).json()["data"]["view"]

        fault(runtime, None)
        await step(runtime)
        after = (await api.get("/api/views/plant/alarms")).json()
        detail = (await api.get(base)).json()
        events = published.drain()

    assert (alarm["rule"], alarm["subject"], alarm["priority"]) == ("agv-stuck", "agv-77", "high")
    assert (alarm["active"], alarm["acknowledged"], alarm["message"]) == (
        True,
        False,
        "agv-77 is stuck",
    )
    assert (seen["can_acknowledge"], seen["can_shelve"]) == (False, False)
    assert refused.status_code == 403
    assert "alarms:ack" in refused.json()["detail"]
    assert not_theirs["alarms"] == []  # that view does not show the AGV
    assert elsewhere.status_code == 404
    assert (rights["can_acknowledge"], rights["can_shelve"]) == (True, True)
    assert shelved.status_code == 200, shelved.text
    assert shelved.json()["shelved_until"] is not None
    assert too_long.status_code == 422
    assert unshelved.json()["shelved_until"] is None
    assert not_shelved.status_code == 409
    assert assigned.json()["assigned_to"] == "Editor"
    assert nobody.status_code == 422
    assert commented.status_code == 201
    assert acked.status_code == 200, acked.text
    taken = acked.json()
    assert (taken["acknowledged_by"], taken["note"]) == ("Operator", "sending someone")
    assert twice.status_code == 409
    assert graphql["alarms"]["alarms"][0]["id"] == alarm["id"]
    assert graphql["alarm"]["journal"][0]["action"] == "raised"

    assert after["alarms"] == []  # returned and acknowledged: closed
    assert detail["alarm"]["closed_at"] is not None
    assert [(e["action"], e["actor"]) for e in detail["journal"]] == [
        ("raised", None),
        ("shelved", "Operator"),
        ("unshelved", "Operator"),
        ("assigned", "Operator"),
        ("commented", "Operator"),
        ("acknowledged", "Operator"),
        ("returned", None),
    ]
    assert [e.type for e in events] == [
        "alarm.raised",
        "alarm.shelved",
        "alarm.unshelved",
        "alarm.assigned",
        "alarm.acknowledged",
        "alarm.returned",
        "alarm.closed",
    ]
    assert [getattr(e, "actor", None) for e in events][1:5] == ["Operator"] * 4
    async with sessions() as session:
        entries = (
            await session.scalars(
                select(AuditEntry)
                .where(AuditEntry.resource_type.in_(["alarm", "alarm_rule"]))
                .order_by(AuditEntry.id)
            )
        ).all()
    assert [e.action for e in entries] == [
        "alarm_rule.created",
        "alarm.shelved",
        "alarm.unshelved",
        "alarm.assigned",
        "alarm.commented",
        "alarm.acknowledged",
    ]


async def test_rules_are_documents_written_with_alarms_manage(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("operator")
        refused = await api.post("/api/alarm-rules", STUCK)
        await api.as_user("editor")
        yaml_rule = "id: gate-forced\ntitle: A door forced\nscope: event\non: door.forced\n"
        created = await api.send("POST", "/api/alarm-rules", yaml_rule, "application/yaml")
        invalid = await api.post("/api/alarm-rules", {**STUCK, "kinds": ["person"]})
        unknown_place = await api.post("/api/alarm-rules/check", {**STUCK, "places": ["mars"]})
        valid = await api.post("/api/alarm-rules/check", STUCK)
        fetched = await api.get("/api/alarm-rules/gate-forced")
        exported = await api.get("/api/alarm-rules/gate-forced/yaml")
        changed = {"id": "gate-forced", "title": "Forced", "scope": "event", "on": "door.forced"}
        body = json.dumps(changed)
        updated = await api.send(
            "PUT", "/api/alarm-rules/gate-forced", body, "application/json", **{"if-match": '"1"'}
        )
        stale = await api.send(
            "PUT", "/api/alarm-rules/gate-forced", body, "application/json", **{"if-match": '"1"'}
        )
        in_service = set(runtime.alarms.rules) if runtime.alarms else set()
        await api.as_user("viewer")
        listed = [r["id"] for r in (await api.get("/api/alarm-rules")).json()]
        query = "query { alarmRules }"
        graphql = (await api.post("/graphql", {"query": query})).json()["data"]["alarmRules"]
        await api.as_user("editor")
        deleted = await api.delete("/api/alarm-rules/gate-forced")
        gone = await api.get("/api/alarm-rules/gate-forced")
        left = set(runtime.alarms.rules) if runtime.alarms else set()

    assert refused.status_code == 403
    assert "alarms:manage" in refused.json()["detail"]
    assert created.status_code == 201, created.text
    assert created.headers["etag"] == '"1"'
    assert invalid.status_code == 422
    assert "never watch people" in invalid.json()["detail"]
    assert unknown_place.json() == {"valid": False, "problems": [_problem("mars")]}
    assert valid.json() == {"valid": True, "problems": []}
    rule: dict[str, Any] = fetched.json()
    assert (rule["scope"], rule["priority"], rule["revision"]) == ("event", "medium", 1)
    assert exported.text.startswith("id: gate-forced\n")
    assert (updated.status_code, updated.json()["title"], stale.status_code) == (200, "Forced", 412)
    assert in_service == {*SEEDED, "gate-forced"}  # the demo's, and this one
    assert listed == sorted({*SEEDED, "gate-forced"})
    assert [r["id"] for r in graphql] == listed
    assert (deleted.status_code, gone.status_code, left) == (204, 404, SEEDED)


def _problem(place: str) -> str:
    return f"unknown places {place}: none of the maps has them"


async def test_silencing_an_alarms_sirens(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        assert (await api.post("/api/alarm-rules", STUCK)).status_code == 201
        fault(runtime, "stuck")
        await step(runtime)
        await api.as_user("viewer")
        [alarm] = (await api.get("/api/views/plant/alarms")).json()["alarms"]
        base = f"/api/views/plant/alarms/{alarm['id']}"
        refused = await api.post(f"{base}/silence")
        await api.as_user("operator")
        silenced = await api.post(f"{base}/silence", {"note": "we know"})
        again = await api.post(f"{base}/silence")
        journal = (await api.get(base)).json()["journal"]

    assert refused.status_code == 403
    assert silenced.status_code == 200, silenced.text
    assert silenced.json()["silenced_at"] is not None
    assert (silenced.json()["acknowledged"], again.status_code) == (False, 409)
    assert [(e["action"], e["note"]) for e in journal][-1] == ("silenced", "we know")


async def until(client: Any, wanted: Any, seconds: float = 5.0) -> dict[str, Any]:
    """The first message for which `wanted(message)` holds."""
    async with asyncio.timeout(seconds):
        while True:
            message = await client.receive()
            if wanted(message):
                return message  # type: ignore[no-any-return]


async def both(client: Any, first: Any, second: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """The first message of each kind, in whichever order they come."""
    found: dict[int, dict[str, Any]] = {}
    async with asyncio.timeout(5):
        while len(found) < 2:
            message = await client.receive()
            for n, wanted in enumerate((first, second)):
                if n not in found and wanted(message):
                    found[n] = message
    return found[0], found[1]


def entity_in(message: dict[str, Any], entity_id: str) -> dict[str, Any] | None:
    return next((e for e in message.get("entities", ()) if e["id"] == entity_id), None)


async def test_views_hear_of_their_alarms_live(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        assert runtime.alarms is not None
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        assert (await api.post("/api/alarm-rules", STUCK)).status_code == 201
        fault(runtime, None)
        token = await share(api)  # the public wallboard: it shows the AGV too
        await api.as_user("operator")
        async with ws(api) as client, ws(api, signed_in=False) as visitor:
            await client.send({"type": "subscribe", "view": "plant"})
            await visitor.send({"type": "subscribe", "share": token})
            snapshot = await until(client, lambda m: m["type"] == "snapshot")
            shared = await until(visitor, lambda m: m["type"] == "snapshot")

            fault(runtime, "stuck")
            await step(runtime)
            runtime._mark_alarms(runtime.alarms)
            raised, marked = await both(
                client,
                lambda m: m["type"] == "alarms",
                lambda m: (e := entity_in(m, "agv-77")) is not None and e["alarm"],
            )
            [alarm] = raised["alarms"]
            await api.post(f"/api/views/plant/alarms/{alarm['id']}/acknowledge", {"note": "ok"})
            acked = await until(client, lambda m: m["type"] == "alarms")

            fault(runtime, None)
            await step(runtime)
            runtime._mark_alarms(runtime.alarms)
            closed, unmarked = await both(
                client,
                lambda m: m["type"] == "alarms",
                lambda m: (e := entity_in(m, "agv-77")) is not None and not e["alarm"],
            )
            # The visitor heard nothing of it.
            await asyncio.sleep(0.3)
            heard = []
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(0.5):
                    while True:
                        heard.append((await visitor.receive())["type"])

    view = snapshot["view"]
    assert (view["can_acknowledge_alarms"], view["can_shelve_alarms"]) == (True, True)
    assert snapshot["alarms"] == []
    assert (shared["alarms"], shared["view"]["can_acknowledge_alarms"]) == ([], False)
    assert (alarm["subject"], alarm["active"], alarm["acknowledged"]) == ("agv-77", True, False)
    assert entity_in(marked, "agv-77")["alarm"] == {  # type: ignore[index]
        "priority": "high",
        "active": True,
        "acknowledged": False,
        "count": 1,
    }
    assert [(a["id"], a["acknowledged"], a["note"]) for a in acked["alarms"]] == [
        (alarm["id"], True, "ok")
    ]
    assert (closed["alarms"], closed["gone"]) == ([], [alarm["id"]])
    assert entity_in(unmarked, "agv-77")["alarm"] is None  # type: ignore[index]
    assert "alarms" not in heard

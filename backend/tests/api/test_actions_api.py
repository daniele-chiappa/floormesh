"""Actions of widgets on entities, through a view (ADR-0025): `entities:operate`, audited."""

from pathlib import Path
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors.base import CommandOutcome
from floormesh.core.entity import Entity, EntityPatch, Position
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory

ROOT = Path(__file__).resolve().parents[3] / "examples"
DEMO = ROOT / "sites" / "demo-plant"
WIDGETS = ROOT / "widgets"
PLANT = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "workspace"}
CART = "/api/views/plant/entities/cart-01/actions"


async def live_cart(api: Api) -> dict[str, Any]:
    query = 'query { view(slug: "plant") { canOperate live { entities { id widget } } } }'
    data = (await api.post("/graphql", {"query": query})).json()["data"]["view"]
    [cart] = [e for e in data["live"]["entities"] if e["id"] == "cart-01"]
    return {
        "can_operate": data["canOperate"],
        "actions": [a["id"] for a in cart["widget"]["actions"]],
    }


async def test_operators_run_the_actions_a_widget_offers(
    running_app: AppFactory, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        await api.as_user("viewer")
        as_viewer = await live_cart(api)
        refused = await api.post(f"{CART}/loaded", {})
        await api.as_user("operator")
        before = await live_cart(api)
        loaded = await api.post(f"{CART}/loaded", {})
        after = await live_cart(api)
        again = await api.post(f"{CART}/loaded", {})
        empty_note = await api.post(f"{CART}/note", {"fields": {}})
        noted = await api.post(f"{CART}/note", {"fields": {"note": "left wheel squeaks"}})
        unknown = await api.post(f"{CART}/explode", {})
        not_shown = await api.post("/api/views/plant/entities/nobody/actions/loaded", {})
        stored = runtime.store.get("cart-01")

    assert as_viewer == {"can_operate": False, "actions": []}  # nothing to offer them
    assert refused.status_code == 403
    assert "entities:operate" in refused.json()["detail"]
    assert before == {"can_operate": True, "actions": ["loaded", "note"]}
    assert loaded.status_code == 200, loaded.text
    assert loaded.json() == {
        "action": "loaded",
        "effect": "set",
        "outcome": "done",
        "attributes": {"load": "full"},
        "values": None,
        "message": None,
    }
    assert after["actions"] == ["emptied", "note"]  # its `when` follows the entity
    assert again.status_code == 409
    assert empty_note.status_code == 422
    assert "Note is required" in empty_note.json()["detail"]
    assert noted.json()["attributes"] == {"note": "left wheel squeaks"}
    assert (unknown.status_code, not_shown.status_code) == (404, 404)
    assert stored is not None
    assert stored.attributes["load"] == "full"
    assert stored.attributes["note"] == "left wheel squeaks"
    async with sessions() as session:
        entries = (
            await session.scalars(select(AuditEntry).where(AuditEntry.action == "entity.action"))
        ).all()
    assert [(e.resource_id, e.details["action"], e.details["fields"]) for e in entries] == [
        ("cart-01", "loaded", {}),
        ("cart-01", "note", {"note": "left wheel squeaks"}),
    ]


async def test_commands_go_to_the_device_through_its_connector(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        now = utc_now()
        runtime.ingestor.ingest(
            EntityPatch(
                id="agv-77",
                source="fleet",
                kind="agv",
                status="moving",
                position=Position(x=5, y=5, floor="A1", ts_source=now, ts_received=now),
            )
        )
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        await api.as_user("operator")
        stop = "/api/views/plant/entities/agv-77/actions/stop"
        nowhere = await api.post(stop, {})
        sent: list[tuple[str, str, dict[str, Any]]] = []

        async def device(
            entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
        ) -> tuple[CommandOutcome, str | None]:
            sent.append((entity.id, name, args))
            return "done", "stopped at the next stop"

        assert runtime.actions is not None
        runtime.actions.commands = device
        done = await api.post(stop, {})

    assert nowhere.status_code == 409
    assert "takes no commands" in nowhere.json()["detail"]
    assert done.json() == {
        "action": "stop",
        "effect": "command",
        "outcome": "done",
        "attributes": None,
        "values": None,
        "message": "stopped at the next stop",
    }
    assert sent == [("agv-77", "stop", {})]


async def test_a_station_s_commands_go_to_its_device_of_that_role(running_app: AppFactory) -> None:
    from floormesh.mapping.primitives import ModelPrimitive

    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        now = utc_now()
        runtime.ingestor.ingest(
            EntityPatch(
                id="CNT-9",
                source="fleet",
                kind="counter",
                status="stopped",
                attributes={"count": 3},
                position=Position(x=5, y=5, floor="A1", ts_source=now, ts_received=now),
            )
        )
        runtime.stations.set_fixtures(
            [
                ModelPrimitive.model_validate(
                    {
                        "id": "wb-9",
                        "floor": "A1",
                        "layer": "fixtures",
                        "kind": "fixture",
                        "ref": "widget:workbench",
                        "transform": {"translation": [6, 6, 0]},
                        "properties": {"widget": "workbench", "sources": "counter:CNT-9"},
                    }
                )
            ]
        )
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        await api.as_user("operator")
        reset = await api.post("/api/views/plant/entities/wb-9/actions/reset", {})
        sent: list[str] = []

        async def device(
            entity: Entity, name: str, args: dict[str, JsonValue]
        ) -> tuple[CommandOutcome, str | None]:
            sent.append(f"{entity.id}:{name}")
            return "done", None

        runtime.connectors.command = device  # type: ignore[method-assign]
        again = await api.post("/api/views/plant/entities/wb-9/actions/reset", {})

    assert reset.status_code == 409
    assert "'CNT-9' takes no commands" in reset.json()["detail"]  # routed to the counter
    assert again.json()["outcome"] == "done"
    assert sent == ["CNT-9:reset"]


async def test_an_order_goes_through_its_own_endpoint(running_app: AppFactory) -> None:
    # ADR-0047: a VDA 5050 order, checked, sent as the vehicle's connector sends it.
    order: dict[str, Any] = {
        "orderId": "o-7",
        "orderUpdateId": 0,
        "nodes": [{"nodeId": "a", "sequenceId": 0, "released": True},
                  {"nodeId": "b", "sequenceId": 2, "released": True}],
        "edges": [{"edgeId": "ab", "sequenceId": 1, "released": True, "startNodeId": "a",
                   "endNodeId": "b"}],
    }  # fmt: skip
    url = "/api/views/plant/entities/agv-77/vda5050/order"
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        now = utc_now()
        runtime.ingestor.ingest(
            EntityPatch(
                id="agv-77",
                source="fleet",
                kind="agv",
                position=Position(x=5, y=5, floor="A1", ts_source=now, ts_received=now),
            )
        )
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        sent: list[tuple[str, str, dict[str, Any]]] = []

        async def device(
            entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
        ) -> tuple[CommandOutcome, str | None]:
            sent.append((entity.id, name, args))
            return "accepted", "order o-7 (0) sent"

        assert runtime.actions is not None
        runtime.actions.commands = device
        await api.as_user("viewer")
        refused = await api.post(url, order)
        await api.as_user("operator")
        astray = await api.post(url, {**order, "edges": [{**order["edges"][0], "endNodeId": "z"}]})
        done = await api.post(url, order)
        sessions: async_sessionmaker[AsyncSession] | None = runtime.sessions
        assert sessions is not None
        async with sessions() as session:
            entries = list(
                await session.scalars(
                    select(AuditEntry).where(AuditEntry.action == "entity.command")
                )
            )

    assert refused.status_code == 403
    assert astray.status_code == 422
    assert done.status_code == 200, done.text
    assert (done.json()["outcome"], done.json()["message"]) == ("accepted", "order o-7 (0) sent")
    [(entity_id, name, args)] = sent
    assert (entity_id, name, args["order"]["orderId"]) == ("agv-77", "order", "o-7")
    [entry] = entries
    assert (entry.resource_id, entry.details["command"]) == ("agv-77", "order")

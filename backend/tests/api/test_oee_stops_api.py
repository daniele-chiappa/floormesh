"""An entity's stops through a view (ADR-0055): read by everyone the view shows it to, given
a reason afterwards with `entities:operate`."""

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import EntityPatch
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import AppFactory
from tests.api.test_actions_api import DEMO, PLANT, WIDGETS

STOPS = "/api/views/plant/entities/PR-1/stops"


def press(status: str, **attributes: Any) -> EntityPatch:
    return EntityPatch.model_validate(
        {
            "id": "PR-1",
            "source": "presses",
            "kind": "machine",
            "status": status,
            "position": {"x": 10, "y": 10, "floor": "A1", "ts_source": "2026-10-11T08:00:00Z"},
            "attributes": attributes,
        }
    )


async def test_a_stop_given_its_reason_afterwards(
    running_app: AppFactory, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        for status in ("executing", "not_executing", "executing", "not_executing"):
            assert runtime.ingestor.ingest(press(status, pieces=1)).entity is not None
            await asyncio.sleep(0.01)
        await asyncio.sleep(1.5)  # the totals' loop reads what changed every second
        await runtime._flush_oee()

        await api.as_user("viewer")
        journal = (await api.get(STOPS)).json()
        assert journal["can_give"] is False
        assert [r["id"] for r in journal["reasons"]] == [
            "material", "tooling", "quality", "breakdown", "other",
        ]  # fmt: skip
        ongoing, ended = journal["stops"]
        assert ongoing["ended_at"] is None
        assert ended["ended_at"] is not None
        assert ended["reason"] is None
        refused = await api.client.put(
            f"{STOPS}/{ended['id']}", json={"reason": "Material"},
            headers={"X-FloorMesh-Request": "1"},
        )  # fmt: skip
        assert refused.status_code == 403

        await api.as_user("operator")
        given = await api.client.put(
            f"{STOPS}/{ended['id']}", json={"reason": "Material"},
            headers={"X-FloorMesh-Request": "1"},
        )  # fmt: skip
        assert given.status_code == 200, given.text
        assert given.json()["reason"] == "material"
        assert given.json()["given_by"] == "operator"
        now = await api.client.put(
            f"{STOPS}/{ongoing['id']}", json={"reason": "tooling"},
            headers={"X-FloorMesh-Request": "1"},
        )  # fmt: skip
        assert now.status_code == 200, now.text
        told = (await api.get(STOPS)).json()["stops"]  # at once, before it is written
        assert (told[0]["id"], told[0]["reason"]) == (ongoing["id"], "tooling")
        await runtime._flush_oee()
        after = (await api.get(STOPS)).json()["stops"]
        assert [(s["reason"], s["given_by"]) for s in after] == [
            ("tooling", "operator"),
            ("material", "operator"),
        ]
        unlisted = await api.client.put(
            f"{STOPS}/{ended['id']}", json={"reason": "Lunch"},
            headers={"X-FloorMesh-Request": "1"},
        )  # fmt: skip
        assert unlisted.status_code == 422  # not among the widget's reasons
        missing = await api.client.put(
            f"{STOPS}/00000000-0000-0000-0000-000000000000", json={"reason": "other"},
            headers={"X-FloorMesh-Request": "1"},
        )  # fmt: skip
        assert missing.status_code == 404
        cart = await api.get("/api/views/plant/entities/cart-01/stops")
        assert cart.status_code == 422  # it does not produce
        operator = await api.get("/api/auth/me")

    async with sessions() as session:
        entries = (
            await session.scalars(
                select(AuditEntry)
                .where(AuditEntry.action == "stop.reason_given")
                .order_by(AuditEntry.id)
            )
        ).all()
    assert [(e.resource_id, e.details, str(e.actor_id)) for e in entries] == [
        (
            "PR-1",
            {"view": "plant", "stop": ended["id"], "reason": "material", "before": None},
            operator.json()["id"],
        ),
        (
            "PR-1",
            {"view": "plant", "stop": ongoing["id"], "reason": "tooling", "before": None},
            operator.json()["id"],
        ),
    ]  # the refused and the unlisted are not

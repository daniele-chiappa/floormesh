"""Placing and moving entities by hand through a view (ADR-0017)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_ws_api import ws

ROOT = Path(__file__).resolve().parents[3] / "examples"
DEMO = ROOT / "sites" / "demo-plant"
WIDGETS = ROOT / "widgets"
VIEW = "/api/views/yard/entities"


def runtime_of(api: Api) -> Runtime:
    runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    return runtime


@pytest.fixture
async def site(running_app: AppFactory) -> AsyncIterator[Api]:
    """The demo site, with its widgets, and a view `yard` showing everything on it."""
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        await api.as_user("admin")
        created = await api.post(
            "/api/views",
            {"id": "yard", "title": "Yard", "maps": ["demo-plant"], "visibility": "workspace"},
        )
        assert created.status_code == 201, created.text
        only_agvs = {
            "id": "agvs-only",
            "title": "AGVs",
            "maps": ["demo-plant"],
            "visibility": "workspace",
            "filters": {"kinds": ["agv"]},
        }
        assert (await api.post("/api/views", only_agvs)).status_code == 201
        yield api


async def place(api: Api, x: float, y: float, **extra: Any) -> Any:
    return await api.post(VIEW, {"widget": "cart", "x": x, "y": y, "floor": "A1", **extra})


async def move(api: Api, entity: str, body: dict[str, Any], revision: int | None = None) -> Any:
    headers = {"if-match": f'"{revision}"'} if revision is not None else {}
    return await api.client.post(
        f"{VIEW}/{entity}/position", json=body, headers={"X-FloorMesh-Request": "1", **headers}
    )


async def test_an_operator_adds_and_moves_a_cart_within_its_zones(site: Api) -> None:
    await site.as_user("operator")

    created = await place(site, 20.2, 15.3, attributes={"load": "full"})
    assert created.status_code == 201, created.text
    cart = created.json()
    assert cart["entity"]["id"] == "cart-1"
    assert cart["entity"]["kind"] == "cart"
    assert cart["entity"]["manual"] is True
    assert cart["entity"]["position"]["x"] == 20.0  # snapped to the widget's 0.5 m grid
    assert cart["entity"]["position"]["y"] == 15.5
    assert cart["entity"]["attributes"]["moved_by"] == "Operator"
    assert cart["entity"]["widget"]["interaction"]["draggable"] is True
    assert cart["entity"]["widget"]["states"] == ["loaded"]
    assert created.headers["etag"] == '"1"'

    moved = await move(site, "cart-1", {"x": 30.1, "y": 12, "theta": 1.5}, revision=1)
    assert moved.status_code == 200, moved.text
    assert moved.json()["revision"] == 2
    assert moved.json()["entity"]["position"] == {
        **moved.json()["entity"]["position"],
        "x": 30.0,
        "y": 12.0,
        "theta": 1.5,
    }
    stale = await move(site, "cart-1", {"x": 25, "y": 12}, revision=1)
    assert stale.status_code == 412

    # Constraints are the server's: zones of the right type, the floor, the view's floors.
    cases: list[tuple[dict[str, Any], str]] = [
        ({"x": 2, "y": 2}, "zone of type picking or storage"),
        ({"x": 500, "y": 500}, "outside the floor"),
        ({"x": 20, "y": 15, "floor": "Z9"}, "not one of this view's floors"),
    ]
    for body, message in cases:
        refused = await move(site, "cart-1", body)
        assert refused.status_code == 422, body
        assert message in refused.json()["detail"]

    runtime = runtime_of(site)
    stored = runtime.store.get("cart-1")
    assert stored is not None
    assert stored.position is not None
    assert (stored.position.x, stored.position.y) == (30.0, 12.0)


async def test_moving_needs_the_permission_whatever_the_access(site: Api) -> None:
    await site.as_user("operator")
    assert (await place(site, 20, 15)).status_code == 201

    for user in ("viewer", "editor", "admin"):  # nor write access, nor administrators
        await site.as_user(user)
        assert (await move(site, "cart-1", {"x": 21, "y": 15})).status_code == 403, user
        assert (await place(site, 20, 15)).status_code == 403, user
    await site.logout()
    assert (await move(site, "cart-1", {"x": 21, "y": 15})).status_code == 401  # share links too


async def test_only_what_the_view_shows_can_be_moved(site: Api) -> None:
    await site.as_user("operator")
    assert (await place(site, 20, 15)).status_code == 201
    runtime = runtime_of(site)
    now = utc_now()
    runtime.ingestor.ingest(
        EntityPatch(
            id="agv-7",
            source="fleet",
            kind="agv",
            position=Position(x=20, y=12, floor="A1", ts_source=now, ts_received=now),
            tags=("draggable",),
        )
    )

    hidden = await site.post("/api/views/agvs-only/entities/cart-1/position", {"x": 21, "y": 15})
    assert hidden.status_code == 404  # the view does not show carts: as if it did not exist
    other = await site.post(
        "/api/views/agvs-only/entities", {"widget": "cart", "x": 20, "y": 15, "floor": "A1"}
    )
    assert other.status_code == 422
    assert "does not show entities of kind 'cart'" in other.json()["detail"]
    located = await move(site, "agv-7", {"x": 21, "y": 12})
    assert located.status_code == 409  # its connector locates it
    assert "located by its connector" in located.json()["detail"]
    assert (await move(site, "nobody", {"x": 21, "y": 12})).status_code == 404


async def test_manual_entities_are_locked_changed_and_removed(site: Api) -> None:
    await site.as_user("operator")
    assert (await place(site, 20, 15)).status_code == 201

    locked = await site.patch(f"{VIEW}/cart-1", {"locked": True, "attributes": {"note": "broken"}})
    assert locked.status_code == 200, locked.text
    assert locked.json()["entity"]["tags"] == ["locked"]
    assert locked.json()["entity"]["widget"]["interaction"] is None
    refused = await move(site, "cart-1", {"x": 21, "y": 15})
    assert refused.status_code == 409
    assert "is locked" in refused.json()["detail"]
    unknown = await site.patch(f"{VIEW}/cart-1", {"attributes": {"speed": 3}})
    assert unknown.status_code == 422
    assert (await site.patch(f"{VIEW}/cart-1", {"locked": False})).status_code == 200
    assert (await move(site, "cart-1", {"x": 21, "y": 15})).status_code == 200

    assert (await site.delete(f"{VIEW}/cart-1")).status_code == 204
    assert runtime_of(site).store.get("cart-1") is None


async def test_too_many_moves_are_slowed_down(site: Api) -> None:
    await site.as_user("operator")
    assert (await place(site, 20, 15)).status_code == 201
    statuses = [
        (await move(site, "cart-1", {"x": 20 + i % 2, "y": 15})).status_code for i in range(35)
    ]

    assert 429 in statuses
    assert statuses[:20] == [200] * 20


async def test_clients_learn_who_may_move_and_anonymous_visitors_never_who_moved(
    site: Api,
) -> None:
    await site.as_user("operator")
    assert (await place(site, 20, 15)).status_code == 201

    async def subscribe(signed_in: bool = True, share: str | None = None) -> dict[str, Any]:
        async with ws(site, signed_in=signed_in) as client:
            await client.send(
                {"type": "subscribe", **({"share": share} if share else {"view": "yard"})}
            )
            snapshot: dict[str, Any] = await client.receive()
        return snapshot

    operator = await subscribe()
    assert operator["view"]["can_move"] is True
    [cart] = [e for e in operator["entities"] if e["id"] == "cart-1"]
    assert cart["attributes"]["moved_by"] == "Operator"
    can_move = 'query { view(slug: "yard") { canMove } }'
    assert (await site.post("/graphql", {"query": can_move})).json()["data"]["view"]["canMove"]

    for user in ("viewer", "admin"):
        await site.as_user(user)
        assert (await subscribe())["view"]["can_move"] is False, user
        answer = (await site.post("/graphql", {"query": can_move})).json()
        assert answer["data"]["view"]["canMove"] is False, user

    public = {"id": "yard-wall", "title": "Yard", "maps": ["demo-plant"], "visibility": "public"}
    assert (await site.post("/api/views", public)).status_code == 201  # still the admin
    shared = await site.post("/api/views/yard-wall/shares", {})
    assert shared.status_code == 201, shared.text
    token = shared.json()["token"]
    await site.logout()
    visitor = await subscribe(signed_in=False, share=token)
    assert visitor["view"]["can_move"] is False
    [seen] = [e for e in visitor["entities"] if e["id"] == "cart-1"]
    assert "moved_by" not in seen["attributes"]
    assert "moved_at" in seen["attributes"]


async def test_the_demo_places_cabinets_access_points_and_carts_once(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime = runtime_of(api)
        placed = {e.id: e for e in runtime.store.snapshot() if e.source == "manual"}
        assert sorted(placed) == [
            "AP-01", "AP-02", "AP-03", "AP-04", "AP-05", "AP-06",
            "CAB-A", "CAB-B", "SW-A1", "SW-B1", "cart-01", "cart-02",
        ]  # fmt: skip
        assert placed["CAB-A"].tags == ("locked",)
        assert (placed["SW-A1"].parent, placed["SW-A1"].position) == ("CAB-A", None)
        assert runtime.links is not None
        cables = {r.spec.id: r for r in runtime.links.records()}
        assert len(cables) == 7  # the fibre between the cabinets, a cable to each access point
        fibre = cables["fibre-cab-a-cab-b"].route
        assert fibre.problem is None
        assert {s.tray for s in fibre.segments} >= {"tray-north"} or {
            s.tray for s in fibre.segments
        } >= {"tray-south"}  # in a tray
        assert placed["AP-02"].position is not None
        assert (placed["AP-02"].position.x, placed["AP-02"].position.y) == (30, 8)
        await api.as_user("operator")
        moved = await api.post("/api/views/network/entities/AP-02/position", {"x": 33, "y": 9})
        assert moved.status_code == 200, moved.text
        # A switch inside its cabinet: changed where it is, moved only with its cabinet.
        ports = {**placed["SW-A1"].attributes["ports"], "ge-0/0/1": {"status": "down"}}  # type: ignore[dict-item]
        changed = await api.patch(
            "/api/views/network/entities/SW-A1", {"attributes": {"ports": ports}}
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["entity"]["position"]["x"] == 2  # shown where CAB-A is
        inside = await api.post("/api/views/network/entities/SW-A1/position", {"x": 5, "y": 5})
        assert inside.status_code == 409
        assert "inside 'CAB-A'" in inside.json()["detail"]

    # Started again: the demo does not place them anew, the moved one stays where it is.
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        again = runtime_of(api).store.get("AP-02")
        assert again is not None
        assert again.position is not None
        assert (again.position.x, again.position.y) == (33, 9)


ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", VIEW, {"widget": "cart", "x": 20, "y": 15, "floor": "A1"}),
    ("POST", f"{VIEW}/cart-01/position", {"x": 21, "y": 15}),
    ("PATCH", f"{VIEW}/cart-01", {"locked": True}),
    ("DELETE", f"{VIEW}/cart-01", None),
]


async def test_every_endpoint_needs_the_permission(site: Api) -> None:
    """Nobody but a holder of `entities:move` changes anything, whatever else they may do."""
    for user in ("viewer", "editor", "admin"):
        await site.as_user(user)
        for method, url, body in ENDPOINTS:
            response = await site.client.request(
                method, url, json=body, headers={"X-FloorMesh-Request": "1"}
            )
            assert response.status_code == 403, (user, method, url)
    await site.logout()
    for method, url, body in ENDPOINTS:
        response = await site.client.request(
            method, url, json=body, headers={"X-FloorMesh-Request": "1"}
        )
        assert response.status_code == 401, (method, url)
    await site.as_user("operator")
    for method, url, body in ENDPOINTS:
        # Without the CSRF header, even the right user is refused.
        assert (await site.client.request(method, url, json=body)).status_code == 403
    assert runtime_of(site).store.get("cart-01") is not None  # still there


async def test_two_operators_moving_the_same_thing_the_last_one_wins(site: Api) -> None:
    await site.as_user("admin")
    users = {u["username"]: u for u in (await site.get("/api/users")).json()}
    teams = {t["name"]: t for t in (await site.get("/api/teams")).json()}
    created = await site.post(
        "/api/users",
        {"username": "operator2", "display_name": "Second", "password": "a-long-password-2"},
    )
    assert created.status_code == 201, created.text
    member = f"/api/teams/{teams['Operators']['id']}/members/{created.json()['id']}"
    assert (await site.put(member)).status_code in (200, 204)
    assert users["operator"]  # the demo's

    await site.as_user("operator")
    first = await move(site, "cart-01", {"x": 20, "y": 12})
    await site.as_user("operator2", "a-long-password-2")
    second = await move(site, "cart-01", {"x": 22, "y": 12})

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json()["revision"] == first.json()["revision"] + 1
    assert second.json()["entity"]["attributes"]["moved_by"] == "Second"
    stale = await site.client.patch(
        f"{VIEW}/cart-01",
        json={"attributes": {"note": "mine"}},
        headers={"X-FloorMesh-Request": "1", "if-match": f'"{first.json()["revision"]}"'},
    )
    assert stale.status_code == 412  # a change made with an old revision is refused


async def test_people_are_never_moved_by_hand(site: Api) -> None:
    runtime = runtime_of(site)
    now = utc_now()
    runtime.ingestor.ingest(
        EntityPatch(
            id="badge-9",
            source="manual",
            kind="person",
            position=Position(x=20, y=12, floor="A1", ts_source=now, ts_received=now),
            tags=("draggable",),
        )
    )
    await site.as_user("operator")

    assert (await move(site, "badge-9", {"x": 21, "y": 12})).status_code == 404


async def test_the_audit_log_says_who_moved_what(
    site: Api, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await site.as_user("operator")
    operator = (await site.get("/api/auth/me")).json()["id"]
    assert (await move(site, "cart-01", {"x": 20, "y": 12})).status_code == 200

    async with sessions() as session:
        entries = (
            await session.scalars(select(AuditEntry).where(AuditEntry.action == "entity.move"))
        ).all()

    [entry] = entries
    assert (str(entry.actor_id), entry.resource_id) == (operator, "cart-01")
    assert entry.details == {"floor": "A1", "x": 20.0, "y": 12.0, "theta": entry.details["theta"]}

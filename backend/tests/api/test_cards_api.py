"""Cards through a view (ADR-0038): placed like entities, their content checked, their
values worked out by the server."""

import asyncio

from tests.api.conftest import AppFactory
from tests.api.test_actions_api import DEMO, PLANT, WIDGETS
from tests.api.test_ws_api import runtime_of

CARD = {
    "widget": "card",
    "id": "card-line-3",
    "x": 10,
    "y": 10,
    "floor": "A1",
    "attributes": {
        "title": "Line 3",
        "template": "<h3>{{title}}</h3><p>{{values.cart}}</p>",
        "sources": {"cart": {"entity": "cart-01", "path": "kind"}, "line": {"value": 3}},
        "buttons": [{"entity": "cart-01", "action": "loaded", "label": "Cart loaded"}],
    },
}


async def test_a_card_is_placed_checked_and_worked_out(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime = runtime_of(api)
        await api.as_user("editor")  # write access to the view, no entities:move
        assert (await api.post("/api/views", PLANT)).status_code == 201
        bad = {**CARD, "attributes": {"sources": {"agv": {"entity": "agv-01"}}}}
        refused = await api.post("/api/views/plant/entities", bad)
        unseen = {**CARD, "attributes": {"sources": {"who": {"entity": "nobody", "path": "x"}}}}
        not_shown = await api.post("/api/views/plant/entities", unseen)
        no_action = {**CARD, "attributes": {"buttons": [{"entity": "cart-01", "action": "fly"}]}}
        no_such_action = await api.post("/api/views/plant/entities", no_action)
        made = await api.post("/api/views/plant/entities", CARD)
        values = None
        for _ in range(50):
            card = runtime.store.get("card-line-3")
            if card is not None and card.values.get("cart"):
                values = dict(card.values)
                break
            await asyncio.sleep(0.1)
        changed = await api.patch(
            "/api/views/plant/entities/card-line-3",
            {"attributes": {"sources": {"line": {"every": "1s"}}}},
        )
        renamed = await api.patch(
            "/api/views/plant/entities/card-line-3", {"attributes": {"title": "Line 3 queue"}}
        )
        query = 'query { view(slug: "plant") { live { entities { id values } } } }'
        live = (await api.post("/graphql", {"query": query})).json()["data"]["view"]["live"]

    assert refused.status_code == 422
    assert "sources.agv" in refused.json()["detail"]
    assert not_shown.status_code == 422
    assert "no entity 'nobody' in this view" in not_shown.json()["detail"]
    assert no_such_action.status_code == 422
    assert "buttons.0: 'cart-01' has no action 'fly'" in no_such_action.json()["detail"]
    assert made.status_code == 201, made.text
    assert made.json()["entity"]["kind"] == "card"
    assert values == {"cart": "cart", "line": 3}
    assert changed.status_code == 422
    assert renamed.status_code == 200, renamed.text
    [card] = [e for e in live["entities"] if e["id"] == "card-line-3"]
    assert card["values"] == {"cart": "cart", "line": 3}


async def test_movers_place_cards_and_writers_write_them(running_app: AppFactory) -> None:
    """Criterion 16: `entities:move` without write access places a card, never more."""
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        assert (await api.post("/api/views/plant/entities", CARD)).status_code == 201
        await api.as_user("operator")  # entities:move, read access
        card = "/api/views/plant/entities/card-line-3"
        moved = await api.post(f"{card}/position", {"x": 12, "y": 11, "floor": "A1"})
        folded = await api.patch(card, {"attributes": {"collapsed": True}, "locked": True})
        written = await api.patch(card, {"attributes": {"title": "Mine"}})
        added = await api.post("/api/views/plant/entities", {**CARD, "id": "card-2"})
        deleted = await api.delete(card)
        await api.as_user("viewer")
        not_moved = await api.post(f"{card}/position", {"x": 1, "y": 1, "floor": "A1"})
        await api.as_user("editor")
        unlocked = await api.patch(card, {"locked": False})
        gone = await api.delete(card)

    assert moved.status_code == 200, moved.text
    assert folded.status_code == 200, folded.text
    assert written.status_code == 403
    assert "cards are written by those who may change the view" in written.json()["detail"]
    assert added.status_code == 403
    assert deleted.status_code == 403
    assert not_moved.status_code == 403
    assert unlocked.status_code == 200, unlocked.text
    assert gone.status_code == 204, gone.text

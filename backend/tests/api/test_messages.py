"""Entities' messages through a view (iteration 11, DN4): posted with `entities:operate`,
read by everyone the view shows the entity to, watched by alarm rules."""

import asyncio
from typing import Any

from floormesh.runtime import Runtime
from tests.api.conftest import Api, AppFactory
from tests.api.test_actions_api import DEMO, PLANT, WIDGETS

CART = "/api/views/plant/entities/cart-01/messages"


async def journal(api: Api, runtime: Runtime, query: str = "") -> dict[str, Any]:
    runtime.events.drain()  # the history keeps them: written now rather than in a moment
    await runtime.events.flush()
    response = await api.get(f"{CART}{query}")
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def test_messages_are_posted_kept_and_watched(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        await api.as_user("viewer")
        refused = await api.post(CART, {"text": "Wheel squeaks"})
        empty = await journal(api, runtime)
        await api.as_user("operator")
        noted = await api.post(CART, {"text": "Wheel squeaks", "code": "W1", "data": {"wheel": 2}})
        error = await api.post(CART, {"text": "Brake fault", "severity": "error"})
        person = await api.post("/api/views/plant/entities/person-01/messages", {"text": "x"})
        await api.as_user("viewer")
        both = await journal(api, runtime)
        older = await journal(api, runtime, f"?limit=1&before={both['messages'][0]['ts']}")
        raised = None
        for _ in range(50):  # the alarm rule `device-error` of the demo
            listed = (await api.get("/api/views/plant/alarms")).json()["alarms"]
            raised = next((a for a in listed if a["rule"] == "device-error"), None)
            if raised:
                break
            await asyncio.sleep(0.1)

    assert refused.status_code == 403
    assert "entities:operate" in refused.json()["detail"]
    assert empty == {"messages": [], "more": False}
    assert noted.status_code == 201, noted.text
    assert noted.json() | {"ts": None} == {
        "type": "entity.message",
        "ts": None,
        "entity_id": "cart-01",
        "severity": "info",
        "code": "W1",
        "text": "Wheel squeaks",
        "source": "api:operator",
        "data": {"wheel": 2},
    }
    assert error.status_code == 201
    assert person.status_code == 404  # people never have messages
    assert [m["text"] for m in both["messages"]] == ["Brake fault", "Wheel squeaks"]
    assert both["more"] is False
    assert [m["text"] for m in older["messages"]] == ["Wheel squeaks"]
    assert raised is not None
    assert (raised["subject"], raised["message"]) == ("cart-01", "cart-01: Brake fault")

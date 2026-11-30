"""Widgets' actions that call an HTTP integration about the entity (ADR-0036): the answer
in the window, its results set as attributes, and why when it did not answer."""

import shutil
from pathlib import Path
from typing import Any

import httpx
import yaml

from floormesh.runtime import Runtime
from tests.api.conftest import AppFactory
from tests.api.test_actions_api import DEMO, PLANT, WIDGETS

ASK = "/api/views/plant/entities/cart-01/actions/check"
CHECK = {
    "id": "cart-check",
    "url": "https://fleet-api.example.com/carts/{entity.id}/check?depth={depth}",
    "params": [{"id": "depth"}],
    "allowed_hosts": ["fleet-api.example.com"],
    "results": {"state": "$.state", "wheels": "$.wheels"},
}


def widgets_with_a_call(root: Path) -> Path:
    """The example widgets, the cart's with an action that calls `cart-check`."""
    widgets = root / "widgets"
    shutil.copytree(WIDGETS, widgets)
    path = widgets / "cart" / "widget.yaml"
    cart: dict[str, Any] = yaml.safe_load(path.read_text())
    cart["attributes_schema"]["checked"] = "string"
    cart["actions"].append(
        {
            "id": "check",
            "label": "Check the cart",
            "fields": [{"id": "depth", "type": "integer", "initial": 1}],
            "call": {
                "integration": "cart-check",
                "args": {"depth": "{depth}"},
                "message": "The cart is {state}",
                "attributes": {"checked": "{state}"},
                "post": {"text": "Checked: {state}, {wheels} wheels", "code": "CHK"},
            },
        }
    )
    path.write_text(yaml.safe_dump(cart))
    return widgets


async def test_an_action_calls_an_integration_about_its_entity(
    running_app: AppFactory, tmp_path: Path
) -> None:
    asked: list[str] = []

    def fleet_api(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if "depth=9" in str(request.url):
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"state": "fine", "wheels": 4})

    async with running_app(demo_site_dir=DEMO, widgets_dir=widgets_with_a_call(tmp_path)) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        runtime.integration_caller._client = httpx.AsyncClient(
            transport=httpx.MockTransport(fleet_api)
        )
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        await api.as_user("operator")
        missing = await api.post(ASK, {"fields": {"depth": 2}})
        await api.as_user("admin")
        assert (await api.post("/api/integrations", CHECK)).status_code == 201
        await api.as_user("operator")
        done = await api.post(ASK, {"fields": {"depth": 2}})
        busy = await api.post(ASK, {"fields": {"depth": 9}})
        stored = runtime.store.get("cart-01")
        runtime.events.drain()
        await runtime.events.flush()
        told = (await api.get("/api/views/plant/entities/cart-01/messages")).json()["messages"]
        await api.as_user("admin")
        log = (await api.get("/api/integrations/cart-check/log")).json()

    assert missing.status_code == 409
    assert "calls the integration 'cart-check', which is gone" in missing.json()["detail"]
    assert done.status_code == 200, done.text
    assert done.json() == {
        "action": "check",
        "effect": "call",
        "outcome": "done",
        "attributes": {"checked": "fine"},
        "values": {"state": "fine", "wheels": 4},
        "message": "The cart is fine",
    }
    assert busy.json() | {"values": None} == {
        "action": "check",
        "effect": "call",
        "outcome": "refused",
        "attributes": None,
        "values": None,
        "message": "HTTP 503",
    }
    assert asked == [
        "https://fleet-api.example.com/carts/cart-01/check?depth=2",
        "https://fleet-api.example.com/carts/cart-01/check?depth=9",
    ]
    assert stored is not None
    assert stored.attributes["checked"] == "fine"
    # Its journal: the answered call only (the refused one sets nothing, says nothing).
    assert [(m["source"], m["code"], m["text"]) for m in told] == [
        ("action:check", "CHK", "Checked: fine, 4 wheels")
    ]
    assert [(c["by"], c["outcome"], c["status"]) for c in log] == [
        ("operator", "ok", 200),
        ("operator", "failed", 503),
    ]

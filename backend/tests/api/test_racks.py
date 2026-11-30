"""Devices moved between the units of a cabinet, and between cabinets (iteration 11, DN2):
`slot` and the container change together, and the cables follow."""

import asyncio

from tests.api.conftest import AppFactory
from tests.api.test_actions_api import DEMO, WIDGETS
from tests.api.test_ws_api import runtime_of

SW_A1 = "/api/views/network/entities/SW-A1/slot"


async def test_a_switch_moves_to_another_unit_and_another_cabinet(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime = runtime_of(api)
        assert runtime.links is not None
        before = runtime.links.get("fibre-cab-a-cab-b")
        await api.as_user("viewer")
        refused = await api.post(SW_A1, {"container": "CAB-A", "slot": 20})
        await api.as_user("operator")
        down = await api.post(SW_A1, {"container": "CAB-A", "slot": 20})
        beyond = await api.post(SW_A1, {"container": "CAB-B", "slot": 13})  # a 12U cabinet
        taken = await api.post(SW_A1, {"container": "CAB-B", "slot": 8})  # SW-B1 is there
        no_units = await api.post(SW_A1, {"container": "AP-01", "slot": 1})
        free = await api.post(
            "/api/views/network/entities/AP-01/slot", {"container": "CAB-A", "slot": 1}
        )
        moved = await api.post(SW_A1, {"container": "CAB-B", "slot": 3})
        after = None
        for _ in range(50):  # the cables' routes follow, debounced
            after = runtime.links.get("fibre-cab-a-cab-b")
            if after is not None and after.route.segments[0].points[0][0] > 50:
                break
            await asyncio.sleep(0.1)
        stored = runtime.store.get("SW-A1")

    assert refused.status_code == 403
    assert down.status_code == 200, down.text
    assert down.json()["entity"]["attributes"]["slot"] == 20
    assert beyond.status_code == 422
    assert "U13 is beyond the 12 units of 'CAB-B'" in beyond.json()["detail"]
    assert taken.status_code == 409
    assert "'SW-B1' is in U8 of 'CAB-B'" in taken.json()["detail"]
    assert no_units.status_code == 422
    assert free.status_code == 409  # an access point on the ceiling, not in a cabinet
    assert moved.status_code == 200, moved.text
    assert stored is not None
    assert (stored.parent, stored.attributes["slot"]) == ("CAB-B", 3)
    assert before is not None
    assert after is not None
    # Both ends in the east cabinet now: a short cable there, not across the hall.
    assert after.route.length < before.route.length / 5

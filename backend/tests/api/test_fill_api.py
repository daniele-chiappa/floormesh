"""Filling an area of a draft's floor from a click (iteration 15)."""

import json
from typing import Any

import pytest

from floormesh.mapping.builder import SitePipeline
from tests.api.conftest import Api
from tests.api.test_map_editing_api import put_sketch, sketch
from tests.api.test_maps_api import make_map

FILL = "/api/maps/hall/draft/floors/B1/fill"


def room() -> dict[str, Any]:
    """Walls 20 cm thick around 30..40 x 20..30, their axis on the outline."""
    return {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[30, 20], [40, 20], [40, 30], [30, 30], [30, 20]]],
        },
        "properties": {
            "layer": "walls",
            "generator": "wall",
            "id": "office",
            "mode": "outline",
            "thickness": 0.2,
        },
    }


async def test_a_click_inside_walls_gives_the_room_between_their_faces(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds: list[str] = []
    build_floor = SitePipeline.build_floor

    def counted(self: SitePipeline, *args: Any) -> Any:
        builds.append(args[1])
        return build_floor(self, *args)

    monkeypatch.setattr(SitePipeline, "build_floor", counted)
    await api.as_user("editor")
    await make_map(api, "hall")

    open_floor = await api.post(FILL, {"point": [35, 25]})
    assert (await put_sketch(api, sketch(room()))).status_code == 200
    preview = await api.post("/api/maps/hall/draft/floors/B1/build")
    filled = await api.post(FILL, {"point": [35, 25]})
    again = await api.post(FILL, {"point": [32, 22], "tolerance": 0.1})

    assert open_floor.status_code == 200, open_floor.text
    assert open_floor.json()["closed"] is False  # zones and the floor bound nothing
    assert preview.status_code == 200
    assert filled.status_code == 200, filled.text
    found = filled.json()
    assert found["closed"] is True
    assert found["area"] == pytest.approx(9.8 * 9.8, abs=0.01)
    xs = sorted({x for x, _ in found["polygon"]})
    assert xs == pytest.approx([30.1, 39.9])
    assert again.json()["area"] == found["area"]
    assert builds == ["B1", "B1"]  # once for each revision: the fills reused the preview's


async def test_only_editors_fill_and_the_tolerance_is_bounded(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")

    wide = await api.post(FILL, {"point": [35, 25], "tolerance": 2})
    missing = await api.post("/api/maps/hall/draft/floors/Z9/fill", {"point": [1, 1]})
    await api.patch("/api/maps/hall", {"visibility": "workspace"})
    await api.as_user("viewer")
    viewer = await api.post(FILL, {"point": [35, 25]})

    assert wide.status_code == 422
    assert missing.status_code == 404
    assert viewer.status_code == 403
    assert json.loads(viewer.text)["detail"]

"""A draft's drawings told before any build: what they hold, what rules make of them
(ADR-0057)."""

import io

import pytest
from ezdxf import units
from ezdxf.filemanagement import new as new_drawing
from structlog.testing import capture_logs

from tests.api.conftest import Api
from tests.api.test_maps_api import make_map

ANALYSIS = "/api/maps/hall/draft/files/maps/plant.dxf/analysis"


def plant() -> bytes:
    doc = new_drawing("R2018", setup=False)
    doc.units = units.MM
    doc.layers.add("FURN").off()
    chair = doc.blocks.new("CHAIR")
    chair.add_line((0, 0), (500, 0))
    msp = doc.modelspace()
    msp.add_line((0, 0), (10000, 0), dxfattribs={"layer": "WALLS"})
    for x in (1000, 2000, 3000):
        msp.add_blockref("CHAIR", (x, 1000), dxfattribs={"layer": "FURN"})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


async def upload(api: Api, path: str, data: bytes) -> None:
    put = await api.put_bytes(f"/api/maps/hall/draft/files/{path}", data, "application/dxf")
    assert put.status_code == 200, put.text


async def test_editors_are_told_what_a_drawing_holds_and_the_answer_is_kept(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await upload(api, "maps/plant.dxf", plant())

    with capture_logs() as logs:
        told = await api.get(ANALYSIS)

    assert told.status_code == 200, told.text
    jobs = [entry for entry in logs if entry["event"] == "map job"]
    assert [(job["kind"], job["outcome"], job["map"]) for job in jobs] == [
        ("analysis", "done", "hall")
    ]
    assert {"analysis.read", "analysis.measure"} <= set(jobs[0]["phases"])
    facts = told.json()
    layers = {layer["name"]: layer for layer in facts["layers"]}
    assert layers["FURN"]["state"] == "off"
    assert layers["FURN"]["entities"] == {"LINE": 3}  # the chairs' lines, where they stand
    assert layers["WALLS"]["entities"] == {"LINE": 1}
    assert facts["blocks"] == [{"name": "CHAIR", "references": 3, "entities": 1, "size": [500, 0]}]
    assert facts["units"] == "mm"
    assert (await api.get(ANALYSIS)).json() == facts  # read once, then kept


async def test_the_same_drawing_under_another_path_is_told_by_that_path(api: Api) -> None:
    """The analysis is kept by the file's content: one read before under another path, by
    another map, still names the path asked for, which the import assistant writes as the
    floor's source."""
    await api.as_user("editor")
    await make_map(api, "hall")
    drawing = plant()
    await upload(api, "drawings/plant.dxf", drawing)
    first = await api.get("/api/maps/hall/draft/files/drawings/plant.dxf/analysis")
    assert first.json()["file"] == "drawings/plant.dxf"
    await upload(api, "maps/plant.dxf", drawing)

    with capture_logs() as logs:
        again = await api.get(ANALYSIS)

    assert not [entry for entry in logs if entry["event"] == "map job"]  # kept, not read again
    assert again.json()["file"] == "maps/plant.dxf"
    assert {**again.json(), "file": None} == {**first.json(), "file": None}


async def test_only_editors_and_only_drawings_of_the_draft(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await upload(api, "maps/plant.dxf", plant())

    missing = await api.get("/api/maps/hall/draft/files/maps/nowhere.dxf/analysis")
    svg = await api.get("/api/maps/hall/draft/files/maps/hall.svg/analysis")
    await api.as_user("viewer")
    viewer = await api.get(ANALYSIS)

    assert missing.status_code == 404
    assert svg.status_code == 422
    assert "only DXF and DWG" in svg.json()["detail"]
    assert viewer.status_code == 403


async def test_an_estimate_tells_what_a_source_s_rules_leave(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    await upload(api, "maps/plant.dxf", plant())

    asis = await api.post("/api/maps/hall/draft/estimate", {"file": "maps/plant.dxf"})
    lighter = await api.post(
        "/api/maps/hall/draft/estimate", {"file": "maps/plant.dxf", "skip_hidden": True}
    )
    wrong = await api.post(
        "/api/maps/hall/draft/estimate", {"file": "maps/plant.dxf", "simplify": -1}
    )

    assert asis.status_code == 200, asis.text
    assert (asis.json()["shapes"], asis.json()["primitives"], asis.json()["skipped"]) == (4, 4, {})
    assert lighter.json()["shapes"] == 1
    assert lighter.json()["skipped"] == {"layer_off": 3}
    assert lighter.json()["scene_bytes"] < asis.json()["scene_bytes"]
    assert wrong.status_code == 422


async def test_a_dwg_without_a_converter_says_what_to_install(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("FLOORMESH_DWG_CONVERTER", raising=False)
    await api.as_user("editor")
    await make_map(api, "hall")
    await upload(api, "maps/plant.dwg", b"AC1032")

    told = await api.get("/api/maps/hall/draft/files/maps/plant.dwg/analysis")

    assert told.status_code == 422
    assert "LibreDWG" in told.json()["detail"]

"""The MCP tools for a map's drawings and draft as a whole: the demo's plan imported as the
assistant does in iteration 15's e2e, checked, thrown away and (not) published
(iteration 16, criterion 9)."""

import asyncio

from tests.api.conftest import Api, AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_editing import PLAN
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import new_token

SOURCE = {
    "file": "maps/c1-plan.dxf",
    "units": "mm",
    "skip_hidden": True,
    "layers": {"exclude": ["(?i)^A-ANNO$", "(?i)^A-ANNO-TEXT$", "(?i)^A-DIMS$"]},
    "blocks": [
        {"match": "(?i)^RACK-2700$", "action": "footprint"},
        {"match": "(?i)^FORKLIFT$", "action": "drop"},
    ],
    "crop": [[-5000, -5000], [135000, 45000]],
}


async def uploaded(api: Api) -> str:
    """A map with the demo's plan uploaded and nothing else: the assistant's start."""
    await api.as_user("admin")
    made = await api.post("/api/maps", {"slug": "plant", "title": "Plant"})
    assert made.status_code == 201, made.text
    data = await asyncio.to_thread(PLAN.read_bytes)
    upload = await api.put_bytes(
        "/api/maps/plant/draft/files/maps/c1-plan.dxf", data, "application/dxf"
    )
    assert upload.status_code == 200, upload.text
    await api.logout()
    return str(made.json()["id"])


async def test_an_agent_imports_the_plan_as_the_assistant_does(running_app: AppFactory) -> None:
    async with running_app() as api:  # no demo: its CAD halls hold the same floor and zones
        plant = await uploaded(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": plant}])
        async with agent(api, writer["secret"]) as client:
            facts = await call(client, "analyse_drawing", map="plant", file="maps/c1-plan.dxf")
            assert facts["units"] == "mm"
            states = {layer["name"]: layer["state"] for layer in facts["layers"]}
            assert (states["FURNITURE"], states["OLD-LAYOUT"]) == ("off", "frozen")
            (rack,) = [b for b in facts["blocks"] if b["name"] == "RACK-2700"]
            assert rack["references"] == 160

            told = await call(client, "estimate_source", map="plant", source=SOURCE)
            left_out = {"layer_off": 6, "layer_frozen": 8, "block_dropped": 4, "outside_crop": 1}
            assert {reason: told["skipped"].get(reason) for reason in left_out} == left_out

            written = await call(client, "write_source", map="plant", floor="C1", source=SOURCE)
            assert [s["file"] for s in written["sources"]] == ["maps/c1-plan.dxf"]
            built = await call(client, "build_floor", map="plant")
            assert (
                sum(built["primitives"].values()) == told["primitives"]
            )  # the estimate is the build
            assert built["layers"]["RACKS"] == 160
            racks = await call(
                client, "find_elements", map="plant", version="draft", layers=["RACKS"], limit=1
            )
            assert racks["total"] == 160

            checked = await call(client, "check_draft", map="plant")
            assert checked["ok"], checked["issues"]

            refused = await client.call_tool("publish_draft", {"map": "plant"})
            assert refused.is_error
            assert "a person publishes" in text(refused)


async def test_an_agent_reads_the_drawing_s_texts(running_app: AppFactory) -> None:
    async with running_app() as api:
        plant = await uploaded(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": plant}])
        async with agent(api, writer["secret"]) as client:
            drawn = await call(client, "drawing_texts", map="plant", file="maps/c1-plan.dxf")
            halls = await call(
                client, "drawing_texts", map="plant", file="maps/c1-plan.dxf", contains="hall "
            )
            north = await call(
                client, "drawing_texts", map="plant", file="maps/c1-plan.dxf", layer="a-anno"
            )
            await call(client, "write_source", map="plant", floor="C1", source=SOURCE)
            placed = await call(
                client, "drawing_texts", map="plant", file="maps/c1-plan.dxf", limit=2
            )
            after = await call(
                client, "drawing_texts", map="plant", file="maps/c1-plan.dxf", limit=2,
                cursor=placed["next_cursor"],
            )  # fmt: skip

    assert drawn["placed"] is False
    assert drawn["total"] == 9
    assert [t["text"] for t in halls["texts"]] == ["HALL A - STORAGE", "HALL B - ASSEMBLY"]
    assert halls["texts"][0]["position"] == [36000, 10800]  # millimetres, as drawn
    ((arrow),) = north["texts"]
    assert (arrow["text"], arrow["block"]) == ("N", "NORTH-ARROW")
    assert placed["placed"] is True
    assert placed["texts"][0]["position"] == [12.0, -1.5]  # metres, as the source has it
    assert placed["next_cursor"] is not None
    assert after["texts"][0]["text"] == "DOCK 3"


async def test_an_agent_publishes_where_the_instance_lets_it(running_app: AppFactory) -> None:
    async with running_app(mcp_publish=True) as api:
        plant = await uploaded(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": plant}])
        async with agent(api, writer["secret"]) as client:
            await call(client, "write_source", map="plant", floor="C1", source=SOURCE)
            published = await call(client, "publish_draft", map="plant", accept_warnings=True)
            assert published["number"] == 1

            square = {"type": "Polygon", "coordinates": [[[2, 2], [6, 2], [6, 6], [2, 6], [2, 2]]]}
            drawn = await call(
                client, "edit_features", map="plant",
                add=[{"geometry": square, "preset": "zone:storage"}], check=False,
            )  # fmt: skip
            (zone,) = drawn["added"]
            discarded = await call(client, "discard_draft", map="plant")
            draft = await call(client, "describe_map", map="plant", version="draft")
            assert draft["etag"] == discarded["etag"]
            found = await call(client, "find_elements", map="plant", version="draft", name=zone)
            assert found["total"] == 0  # back to the published version


async def test_prompts_name_the_tools(running_app: AppFactory) -> None:
    async with running_app() as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            names = {p.name for p in (await client.list_prompts()).prompts}
            assert names == {"trace_drawing", "rack_rows", "answer_on_view", "start_map"}
            got = await client.get_prompt(
                "trace_drawing", {"map": "plant", "file": "maps/c1-plan.dxf", "floor": "C1"}
            )
            said = got.messages[0].content.text  # type: ignore[union-attr]
            assert "analyse_drawing" in said
            assert "Do not publish" in said

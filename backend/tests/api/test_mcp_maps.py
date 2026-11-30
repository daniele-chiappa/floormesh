"""The MCP tools that read maps, on the demo's CAD halls (iteration 16, criterion 3)."""

import base64
import io
import json
import time
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
import shapely
from mcp.shared.exceptions import MCPError
from mcp_types import ImageContent
from PIL import Image

from floormesh.mapping.query import FloorIndex
from floormesh.mapping.render import HIGHLIGHT
from floormesh.mapping.scene import FloorScene
from tests.api.conftest import Api, AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_tokens import DEMO, new_token

DOCS = Path(__file__).resolve().parents[3] / "docs"


async def call(client: Any, tool: str, /, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, text(result)
    return cast(dict[str, Any], result.structured_content)


async def map_id(api: Api, slug: str) -> str:
    await api.as_user("admin")
    found = (await api.get(f"/api/maps/{slug}")).json()
    await api.logout()
    return str(found["id"])


async def test_an_agent_reads_the_cad_halls(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        cad = await map_id(api, "demo-cad")
        secret = (await new_token(api, resources=[{"type": "map", "id": cad}]))["secret"]
        async with agent(api, secret) as client:
            (listed,) = (await call(client, "list_maps"))["maps"]
            assert (listed["slug"], listed["floors"], listed["draft"]) == ("demo-cad", ["C1"], None)

            described = await call(client, "describe_map", map="demo-cad")
            (c1,) = described["floors"]
            assert (c1["id"], c1["kinds"]["rack"], c1["layers"]["RACKS"]) == ("C1", 160, 160)
            assert c1["north"] is not None
            assert described["etag"] is None  # a read token: no draft

            # 160 racks, four pages of 50, none twice (the floor named by default)
            seen: list[str] = []
            cursor = None
            first = None
            pages = 0
            while True:
                page = await call(client, "find_elements", map="demo-cad", kinds=["rack"], limit=50,
                                  **({"cursor": cursor} if cursor else {}))  # fmt: skip
                assert page["total"] == 160
                assert page["kinds"] == {"rack": 160}
                seen += [element["id"] for element in page["elements"]]
                pages += 1
                cursor = page["next_cursor"]
                first = first or cursor
                if cursor is None:
                    break
            assert pages == 4
            assert len(seen) == len(set(seen)) == 160

            # a cursor answers its own question only
            other = await client.call_tool(
                "find_elements", {"map": "demo-cad", "kinds": ["wall"], "cursor": first}
            )
            assert other.is_error
            assert "another question" in text(other)

            rack = await call(client, "get_element", map="demo-cad", id=seen[0])
            assert rack["element"]["kind"] == "rack"
            assert rack["element"]["type"] == "extrusion"
            assert not rack["truncated"]

            # a point in the assembly hall: its zone, inside the hall's floor
            here = await call(client, "elements_at", map="demo-cad", x=100.0, y=20.0)
            inside = [(e["id"], e["kind"]) for e in here["inside"]]
            assert ("cad-assembly-b", "zone") in inside
            assert inside.index(("cad-assembly-b", "zone")) < [k for _, k in inside].index("floor")

            refused = await client.call_tool(
                "describe_map", {"map": "demo-cad", "version": "draft"}
            )
            assert refused.is_error  # a read token sees no draft
            assert "needs more access" in text(refused)


async def test_a_box_finds_exactly_what_touches_it(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        await api.as_user("admin")
        scene = FloorScene.model_validate(
            (await api.get("/api/maps/demo-cad/floors/C1/scene.json")).json()
        )
        await api.logout()
        box = (20.0, 10.0, 40.0, 20.0)
        index = FloorIndex(scene)
        wanted = shapely.box(*box)
        expected = {
            p.id
            for i, p in enumerate(scene.primitives)
            if shapely.distance(index._geometry(i), wanted) <= index._pads[i]
        }
        async with agent(api, secret) as client:
            found = await call(client, "find_elements", map="demo-cad", within=list(box), limit=200)
        assert {e["id"] for e in found["elements"]} == expected
        assert 0 < found["total"] < len(scene.primitives)


async def test_a_writer_reads_the_draft_and_its_etag(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        cad = await map_id(api, "demo-cad")
        token = await new_token(api, access="write", resources=[{"type": "map", "id": cad}])
        async with agent(api, token["secret"]) as client:
            described = await call(client, "describe_map", map="demo-cad", version="draft")
            assert described["etag"].startswith(f"{described['number']}.")
            (sources,) = described["sources"]
            assert sources["floor"] == "C1"
            assert [s["file"] for s in sources["sources"]] == [
                "maps/c1-plan.dxf",
                "maps/c1-sketch.geojson",
            ]
            assert {f["path"] for f in described["files"]} >= {"maps/c1-plan.dxf"}
            racks = await call(
                client, "find_elements", map="demo-cad", version="draft", kinds=["rack"]
            )
            assert racks["total"] == 160
            (listed,) = (await call(client, "list_maps"))["maps"]
            assert listed["draft"]["etag"] == described["etag"]

            wrong = await client.call_tool("find_elements", {"map": "demo-cad", "floor": "Z9"})
            assert wrong.is_error
            assert "C1" in text(wrong)


async def test_an_image_of_the_halls_with_what_was_asked_for_in_its_colour(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            images = {}
            for highlight in ([], ["racks-1", "cad-assembly-b", "nowhere"]):
                started = time.perf_counter()
                result = await client.call_tool(
                    "render_floor", {"map": "demo-cad", "width": 1200, "highlight": highlight}
                )
                assert time.perf_counter() - started < 1.0
                assert not result.is_error, text(result)
                image, _ = result.content
                assert isinstance(image, ImageContent)
                assert image.mime_type == "image/png"
                png = base64.b64decode(image.data)
                assert len(png) < 300_000
                images[len(highlight)] = Image.open(io.BytesIO(png)).convert("RGB")
                info = json.loads(text(result))
        assert images[0].width == 1200
        assert info["highlighted"] == ["cad-assembly-b", "racks-1"]
        assert info["missing"] == ["nowhere"]

        def magenta(image: Any) -> int:
            return int((np.asarray(image) == HIGHLIGHT).all(axis=2).sum())

        assert magenta(images[0]) == 0
        assert magenta(images[3]) > 500


async def test_no_images_where_the_instance_says_so(running_app: AppFactory) -> None:
    async with running_app(mcp_render=False) as api:
        secret = (await new_token(api, includes_all=True))["secret"]
        async with agent(api, secret) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
        assert "render_floor" not in names
        assert "find_elements" in names


async def test_guides_generators_and_a_drafts_manifest_and_sketch(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO, docs_dir=DOCS) as api:
        cad = await map_id(api, "demo-cad")
        reader = (await new_token(api, resources=[{"type": "map", "id": cad}]))["secret"]
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": cad}])
        async with agent(api, writer["secret"]) as client:
            listed = {str(r.uri) for r in (await client.list_resources()).resources}
            assert {"floormesh://guides/cad-plans", "floormesh://generators"} <= listed
            guide = await client.read_resource("floormesh://guides/cad-plans")
            assert "# From a CAD plan to a map" in guide.contents[0].text  # type: ignore[union-attr]
            generators = json.loads(
                (await client.read_resource("floormesh://generators")).contents[0].text  # type: ignore[union-attr]
            )
            assert "rack" in {g["name"] for g in generators}
            manifest = json.loads(
                (await client.read_resource("floormesh://maps/demo-cad/draft/manifest"))
                .contents[0].text  # type: ignore[union-attr]
            )  # fmt: skip
            assert manifest["manifest"]["floors"][0]["id"] == "C1"
            sketch = json.loads(
                (await client.read_resource("floormesh://maps/demo-cad/draft/floors/C1/sketch"))
                .contents[0].text  # type: ignore[union-attr]
            )  # fmt: skip
            assert sketch["etag"] == manifest["etag"]
        async with agent(api, reader) as client:
            with pytest.raises(MCPError, match="needs more access"):
                await client.read_resource("floormesh://maps/demo-cad/draft/manifest")

#!/usr/bin/env python3
"""An agent's work on the demo's CAD plan, scripted: what a model would do through FloorMesh's
MCP server, without a model (iteration 16, criterion 10).

From a map whose draft holds the demo's plan (`examples/sites/demo-plant/cad/maps/
c1-plan.dxf`) and nothing else: the drawing read, its source's rules estimated and
written, the floor built, its 160 rack footprints converted, a row of racks laid out, a
hall's area kept as a floor, the floor drawn and the draft checked. Never publishes.

    cd backend && uv run python ../scripts/mcp/trace_demo.py \\
        --url http://localhost:8000/mcp --token-file ~/token --map plant

The token, an API token with `write` on the map, is read from a file (never an argument:
it would show in the process list). The backend's tests run the same scenario on the app.
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Final

PLAN: Final = "maps/c1-plan.dxf"
SOURCE: Final = {
    "file": PLAN,
    "units": "mm",
    "skip_hidden": True,
    "layers": {"exclude": ["(?i)^A-ANNO$", "(?i)^A-ANNO-TEXT$", "(?i)^A-DIMS$"]},
    "blocks": [
        {"match": "(?i)^RACK-2700$", "action": "footprint"},
        {"match": "(?i)^FORKLIFT$", "action": "drop"},
    ],
    "crop": [[-5000, -5000], [135000, 45000]],
}
HALL_B: Final = (100.0, 20.0)
"""A point inside the plan's second hall, closed by its walls."""

ROW: Final = {"type": "Polygon", "coordinates": [[[84, 6], [118, 6], [118, 16], [84, 16], [84, 6]]]}
"""A rectangle in the second hall, for a row of racks."""

type Call = Callable[..., Awaitable[dict[str, Any]]]


async def trace(call: Call, map_slug: str, floor: str = "C1") -> dict[str, Any]:
    """The scenario, through `call(tool, **arguments)`; what each step found, and its time."""
    steps: dict[str, Any] = {}

    async def step(label: str, tool: str, /, **arguments: Any) -> dict[str, Any]:
        started = time.perf_counter()
        result = await call(tool, **arguments)
        steps[label] = {"seconds": round(time.perf_counter() - started, 2)}
        return result

    facts = await step("analysed", "analyse_drawing", map=map_slug, file=PLAN)
    racks = next(b["references"] for b in facts["blocks"] if b["name"] == "RACK-2700")
    steps["analysed"].update(units=facts["units"], layers=len(facts["layers"]), racks=racks)

    told = await step("estimated", "estimate_source", map=map_slug, source=SOURCE)
    steps["estimated"].update(primitives=told["primitives"], skipped=told["skipped"])

    written = await step("written", "write_source", map=map_slug, floor=floor, source=SOURCE)
    built = await step("built", "build_floor", map=map_slug, floor=floor)
    steps["built"].update(primitives=sum(built["primitives"].values()), warnings=built["warnings"])

    converted = await step(
        "converted", "convert_drawing", map=map_slug, floor=floor, to="rack", layer="RACKS",
        expect=written["etag"], check=False,
    )  # fmt: skip
    steps["converted"].update(racks=len(converted["added"]), hidden=len(converted["hidden"]))

    drawn = await step(
        "drawn", "edit_features", map=map_slug, floor=floor, expect=converted["etag"],
        add=[{"geometry": ROW, "preset": "racks", "properties": {"name": "Row B"}}], check=False,
    )  # fmt: skip
    (row,) = drawn["added"]
    laid = await step(
        "laid out", "arrange", map=map_slug, floor=floor, how="rack_row", ids=[row], count=3,
        aisle=3.0, expect=drawn["etag"], check=False,
    )  # fmt: skip
    steps["laid out"].update(racks=len(laid["added"]) + len(laid["changed"]))

    filled = await step(
        "filled", "fill_area", map=map_slug, floor=floor, x=HALL_B[0], y=HALL_B[1],
        keep_as="floor", name="Hall B", expect=laid["etag"],
    )  # fmt: skip
    steps["filled"].update(area=filled["area"], ok=filled["kept"]["check"]["ok"])

    found = await step(
        "found", "find_elements", map=map_slug, floor=floor, version="draft",
        kinds=["rack"], limit=1,
    )  # fmt: skip
    steps["found"].update(racks=found["total"])

    checked = await step("checked", "check_draft", map=map_slug)
    steps["checked"].update(
        ok=checked["ok"], errors=checked["errors"], warnings=checked["warnings"]
    )
    return steps


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", required=True, help="the MCP endpoint, e.g. http://host/mcp")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--map", required=True, help="the map whose draft holds the plan")
    args = parser.parse_args(argv)

    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    secret = args.token_file.expanduser().read_text().strip()
    headers = {"Authorization": f"Bearer {secret}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=600) as http,
        Client(streamable_http_client(args.url, http_client=http)) as client,
    ):

        async def call(tool: str, /, **arguments: Any) -> dict[str, Any]:
            result = await client.call_tool(tool, arguments)
            if result.is_error:
                raise SystemExit(f"{tool}: {result.content[0].text}")  # type: ignore[union-attr]
            structured: dict[str, Any] = result.structured_content or {}
            return structured

        started = time.perf_counter()
        steps = await trace(call, args.map)
    print(
        json.dumps({"seconds": round(time.perf_counter() - started, 1), "steps": steps}, indent=1)
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

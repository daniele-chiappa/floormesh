"""Iteration 16, criterion 10: the scripted agent (`scripts/mcp/trace_demo.py`) takes the
demo's plan from an uploaded drawing to a traced draft, through MCP alone."""

import importlib.util
from pathlib import Path
from typing import Any

from tests.api.conftest import AppFactory
from tests.api.test_mcp_api import agent, text
from tests.api.test_mcp_lifecycle import uploaded
from tests.api.test_tokens import new_token

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "mcp" / "trace_demo.py"
spec = importlib.util.spec_from_file_location("trace_demo", SCRIPT)
assert spec is not None
assert spec.loader is not None
trace_demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace_demo)


async def test_the_scripted_agent_traces_the_demos_plan(running_app: AppFactory) -> None:
    async with running_app() as api:
        plant = await uploaded(api)
        writer = await new_token(api, access="write", resources=[{"type": "map", "id": plant}])
        async with agent(api, writer["secret"]) as client:

            async def call(tool: str, /, **arguments: Any) -> dict[str, Any]:
                result = await client.call_tool(tool, arguments)
                assert not result.is_error, f"{tool}: {text(result)}"
                found: dict[str, Any] = result.structured_content or {}
                return found

            steps = await trace_demo.trace(call, "plant")

    assert steps["analysed"]["racks"] == 160
    assert steps["estimated"]["skipped"]["block_dropped"] == 4
    assert steps["built"]["primitives"] == steps["estimated"]["primitives"]
    assert (steps["converted"]["racks"], steps["converted"]["hidden"]) == (160, 160)
    assert steps["laid out"]["racks"] == 3
    assert steps["filled"]["area"] > 1000
    assert steps["found"]["racks"] == 163
    assert (steps["checked"]["ok"], steps["checked"]["errors"]) == (True, 0)

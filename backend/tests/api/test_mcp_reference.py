"""`docs/mcp-tools.md` says what the MCP server lists."""

import re
from pathlib import Path

from floormesh.api.mcp.reference import anchor, render, schemas, types_of

REFERENCE = Path(__file__).resolve().parents[3] / "docs" / "mcp-tools.md"


async def test_the_tools_reference_is_up_to_date() -> None:
    assert REFERENCE.read_text(encoding="utf-8") == await render(), (
        "docs/mcp-tools.md is stale: run scripts/generate-contracts.sh"
    )


async def test_each_tool_is_told_by_what_it_does() -> None:
    """Labels that hints alone would confuse: the agent's proposal and highlight in a live
    view, and the draft's writes, whose hints are the same as the proposal's."""
    kinds = dict(re.findall(r"### `(\w+)`\n\n\*([^*]+)\.\*", await render()))
    assert kinds["propose_action"] == "Proposes; the person carries it out with a yes"
    assert kinds["show_on_view"] == "Changes only what one person's map highlights"
    assert kinds["edit_floors"] == kinds["arrange"] == "Changes the draft"
    assert [t for t, k in kinds.items() if k.startswith("Proposes")] == ["propose_action"]


async def test_what_a_parameter_names_is_under_types_once() -> None:
    text = await render()
    tools, types = text.split("\n## Types\n")
    linked = set(re.findall(r"\]\(#([a-z0-9_-]+)\)", text))
    entries = {anchor(name) for name in re.findall(r"### `(\w+)`", types)}
    assert linked - {"types"} <= entries  # every link lands
    assert not entries & {anchor(t) for t in re.findall(r"### `(\w+)`", tools)}
    spelled = types_of(list((await schemas()).values()))
    assert {name: len(ways) for name, ways in spelled.items() if len(ways) > 1} == {}
    floor_fields = types.split("### `FloorFields`")[1].split("\n### ")[0]
    assert "| `drop_sources` | list of string | `[]` | Drawings it no longer draws" in floor_fields

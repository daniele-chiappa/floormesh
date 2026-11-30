"""`docs/mcp-tools.md`: the MCP server's tools, resources and prompts, as the server itself
lists them to clients, rendered for people.

    python -m floormesh.api.mcp.reference ../docs/mcp-tools.md          # write
    python -m floormesh.api.mcp.reference ../docs/mcp-tools.md --check  # verify
"""

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from floormesh.api.mcp.live import PROPOSES, SHOWS
from floormesh.api.mcp.server import create_server
from floormesh.runtime import Runtime
from floormesh.settings import Settings

DOCS = Path(__file__).resolve().parents[4] / "docs"

HEADER = """\
# MCP tools

What FloorMesh's MCP server offers agents ([mcp.md](mcp.md),
[ADR-0060](adr/0060-an-mcp-server-for-maps.md)). Generated from the server by
`python -m floormesh.api.mcp.reference`: do not edit by hand.

Every tool answers within 50 KB of text; lists come a page at a time. Coordinates are the
site's metres, angles radians, unless a parameter says degrees. A tool's refusal (a map
not found, a stale `expect`, too little access) is a tool error with the reason. What a
parameter's type names (`FloorFields`, `ProposedAction`) is under [Types](#types).
"""


def _server() -> Any:
    settings = Settings(mcp_publish=False, mcp_render=True, docs_dir=DOCS)
    return create_server(cast(Runtime, SimpleNamespace(settings=settings)))


async def schemas() -> dict[str, dict[str, Any]]:
    """Each tool's input schema, by name, as the server lists them."""
    return {tool.name: tool.input_schema for tool in await _server().list_tools()}


async def render() -> str:
    server = _server()
    lines = [HEADER]
    lines.append("## Tools\n")
    types: dict[str, dict[str, Any]] = {}
    for tool in sorted(await server.list_tools(), key=lambda t: t.name):
        for name, spec in tool.input_schema.get("$defs", {}).items():
            types.setdefault(name, spec)
        lines.append(f"### `{tool.name}`\n\n*{_kind(tool)}.* {_text(tool.description)}\n")
        rows = _parameters(tool.input_schema)
        if rows:
            lines.append("| Parameter | Type | Default | |\n| --- | --- | --- | --- |")
            lines.extend(rows)
            lines.append("")
    lines.append("## Resources\n")
    lines.append("| URI | |\n| --- | --- |")
    resources = [(str(r.uri), r.description) for r in await server.list_resources()]
    resources += [(t.uri_template, t.description) for t in await server.list_resource_templates()]
    lines.extend(f"| `{uri}` | {_text(about)} |" for uri, about in sorted(resources))
    lines.append("\n## Prompts\n")
    for prompt in sorted(await server.list_prompts(), key=lambda p: p.name):
        arguments = ", ".join(f"`{a.name}`" for a in prompt.arguments or [])
        lines.append(f"- `{prompt.name}` ({arguments}): {_text(prompt.description)}")
    lines.append("\n## Types\n")
    lines.append("What the tools' parameters name, each once: its fields, or what it may be.\n")
    for name in sorted(types, key=str.lower):
        lines.extend(_model(name, types[name]))
    return "\n".join(lines).rstrip() + "\n"


def types_of(schemas: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each model the schemas name, with each way they spell it (for a test: one way)."""
    found: dict[str, list[dict[str, Any]]] = {}
    for schema in schemas:
        for name, spec in schema.get("$defs", {}).items():
            spelled = found.setdefault(name, [])
            if spec not in spelled:
                spelled.append(spec)
    return found


def _model(name: str, spec: dict[str, Any]) -> list[str]:
    lines = [f"### `{name}`\n"]
    about = _text(spec.get("description"))
    if about:
        lines.append(f"{about}\n")
    if spec.get("properties"):
        lines.append("| Field | Type | Default | |\n| --- | --- | --- | --- |")
        lines.extend(_parameters(spec))
        lines.append("")
    else:
        kind = _type(spec, {})
        lines.append(f"{'Any JSON value' if kind == 'any' else kind}.\n")
    return lines


def anchor(name: str) -> str:
    """The anchor Markdown renderers give a heading of `name` in backticks."""
    return re.sub(r"[^a-z0-9_-]", "", name.lower())


def _kind(tool: Any) -> str:
    annotations = tool.annotations
    if annotations is not None and annotations.read_only_hint:
        return "Reads only"
    if annotations is not None and annotations.destructive_hint:
        return "May take things away or publish"
    if annotations == SHOWS:
        return "Changes only what one person's map highlights"
    if annotations == PROPOSES:
        return "Proposes; the person carries it out with a yes"
    return "Changes the draft"


def _text(text: str | None) -> str:
    return " ".join((text or "").split())


def _parameters(schema: dict[str, Any]) -> list[str]:
    required = set(schema.get("required", []))
    defs = schema.get("$defs", {})
    rows = []
    for name, spec in schema.get("properties", {}).items():
        default = "" if name in required else f"`{_json(spec.get('default'))}`"
        rows.append(
            f"| `{name}` | {_type(spec, defs)} | {default} | {_text(spec.get('description'))} |"
        )
    return rows


def _type(spec: dict[str, Any], defs: dict[str, Any]) -> str:
    if "$ref" in spec:
        name = str(spec["$ref"]).rsplit("/", 1)[-1]
        return f"[{name}](#{anchor(name)})"
    if "enum" in spec:
        return " or ".join(f"`{v}`" for v in spec["enum"])
    if "const" in spec:
        return f"`{spec['const']}`"
    if "allOf" in spec and len(spec["allOf"]) == 1:
        return _type(spec["allOf"][0], defs)
    for union in ("anyOf", "oneOf"):
        if union in spec:
            kinds = [_type(s, defs) for s in spec[union] if s.get("type") != "null"]
            null = ", or null" if len(kinds) < len(spec[union]) else ""
            return " or ".join(kinds) + null
    kind = spec.get("type", "any")
    if kind == "array":
        if "prefixItems" in spec:
            return f"[{', '.join(_type(s, defs) for s in spec['prefixItems'])}]"
        return f"list of {_type(spec.get('items', {}), defs)}"
    return str(kind)


def _json(value: Any) -> str:
    return json.dumps(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true", help="fail if the file is stale")
    args = parser.parse_args(argv)
    text = asyncio.run(render())
    if args.check:
        if not args.output.exists() or args.output.read_text(encoding="utf-8") != text:
            print(
                f"{args.output} is out of date: run scripts/generate-contracts.sh", file=sys.stderr
            )
            return 1
        return 0
    args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

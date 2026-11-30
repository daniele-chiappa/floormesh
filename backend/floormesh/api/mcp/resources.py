"""What an agent may read besides the tools: FloorMesh's guides, the generators layer rules
name, and a draft's manifest and sketches."""

import asyncio
import json
from pathlib import Path
from typing import Final

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from floormesh.api.mcp.endpoint import caller
from floormesh.api.mcp.tools import resource
from floormesh.editing.presets import all_presets
from floormesh.mapping.rules import generator_infos
from floormesh.runtime import Runtime
from floormesh.views.maps import MapService

GUIDES: Final = {
    "maps": ("maps.md", "Maps: sources, layer rules, generators, the sketch, publishing."),
    "editor": ("editor.md", "The map editor: drawing, converting a drawing, copies, checks."),
    "cad-plans": ("cad-plans.md", "From a CAD plan to a map, step by step."),
}
"""Guides of `FLOORMESH_DOCS_DIR` an agent may read, by name."""

MAX_SKETCH: Final = 500_000
"""Bytes of a sketch the resource gives at most; `find_elements` pages a larger one."""


def register(server: MCPServer, runtime: Runtime) -> None:
    def service() -> MapService:
        if runtime.maps is None:
            raise ToolError("maps need a database")
        return runtime.maps

    docs = runtime.settings.docs_dir
    for name, (file, description) in GUIDES.items():
        if docs is not None and (docs / file).is_file():
            _guide(server, name, docs / file, description)

    @resource(
        server,
        "floormesh://generators",
        mime_type="application/json",
        description="What layer rules may make of a drawing's layers, with their parameters.",
    )
    async def generators() -> str:
        infos = generator_infos(service().pipeline.generators)
        return json.dumps([info.model_dump(mode="json") for info in infos])

    @resource(
        server,
        "floormesh://presets",
        mime_type="application/json",
        description="What features are drawn as: a layer, a generator, first properties.",
    )
    async def presets() -> str:
        return all_presets().model_dump_json()

    @resource(
        server,
        "floormesh://maps/{map}/draft/manifest",
        mime_type="application/json",
        description="A map's draft manifest: its floors, their drawings and the layer rules.",
    )
    async def draft_manifest(map: str) -> str:
        draft = await service().draft(caller(), map)
        return json.dumps({"etag": draft.etag, "manifest": draft.manifest})

    @resource(
        server,
        "floormesh://maps/{map}/draft/floors/{floor}/sketch",
        mime_type="application/geo+json",
        description="A floor's sketch in the draft, GeoJSON in site metres, with the ETag.",
    )
    async def draft_sketch(map: str, floor: str) -> str:
        sketch, etag = await service().sketch(caller(), map, floor)
        text = json.dumps(
            {"etag": etag, "sketch": sketch.model_dump(mode="json", exclude_none=True)}
        )
        if len(text) > MAX_SKETCH:
            raise ToolError(f"the sketch is {len(text) // 1000} kB: find its elements instead")
        return text


def _guide(server: MCPServer, name: str, path: Path, description: str) -> None:
    @resource(
        server,
        f"floormesh://guides/{name}",
        name=f"guide-{name}",
        mime_type="text/markdown",
        description=description,
    )
    async def guide() -> str:
        return await asyncio.to_thread(path.read_text, encoding="utf-8")

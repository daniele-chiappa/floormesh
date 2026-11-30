"""Tools for a map's drawings and its draft as a whole: what a drawing holds, its source's
rules estimated and written, floors added, changed and taken away, a floor built, the
draft checked, thrown away or published, the map renamed or rolled back, a file taken
away. Files are uploaded through the map's page or the API, never here (Q5 of iteration
16)."""

import asyncio
import time
from typing import Annotated, Any, Final

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field, JsonValue

from floormesh.api.mcp.editing import WRITES, ExpectArg
from floormesh.api.mcp.endpoint import caller
from floormesh.api.mcp.maps import FloorArg, MapArg, one_floor
from floormesh.api.mcp.tools import READ_ONLY, cursor_at, page_start, question_of, tool
from floormesh.auth.access import Principal
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId
from floormesh.editing.sources import with_source
from floormesh.mapping.analysis import BlockFacts, DrawingBox, DrawingEstimate, LayerFacts
from floormesh.mapping.checks import Issue
from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.query import Box
from floormesh.mapping.texts import DrawingText
from floormesh.runtime import Runtime
from floormesh.views.errors import StaleRevisionError
from floormesh.views.maps import MapService
from floormesh.views.models import FloorFields, FloorsEdit, MapUpdate

LISTED: Final = 100
TEXTS_PAGE: Final = 200
"""Texts in a page of `drawing_texts`: a plant's drawing writes thousands."""
"""Layers or blocks a drawing's facts list at most, the heaviest first."""

ISSUES_LISTED: Final = 50
PROGRESS_EVERY: Final = 5.0
"""Seconds between progress reports of a build."""

DISCARDS: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)

FileArg = Annotated[
    str, Field(description="The drawing's path in the draft, e.g. `maps/plan.dxf`.")
]


class FloorListed(ContractModel):
    id: str
    name: str | None
    elevation: float
    sources: tuple[str, ...]


class FloorsEdited(ContractModel):
    map: str
    etag: str
    floors: tuple[FloorListed, ...]
    """The draft's floors now, from the lowest."""

    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    lost: tuple[str, ...]
    """What the floors taken away had: their drawings' sources and their sketches."""


class MapRenamed(ContractModel):
    map: str
    title: str


class RolledBack(ContractModel):
    map: str
    number: int
    """The version views show now."""


class FileDeleted(ContractModel):
    map: str
    path: str
    etag: str


class DrawingTextsPage(ContractModel):
    file: str
    placed: bool
    """Positions and heights in the site's metres, as the draft's source of the file places
    it; else in the drawing's own coordinates and units (no source places it yet)."""

    total: int
    """Texts that match, in all."""

    texts: tuple[DrawingText, ...]
    next_cursor: str | None
    """Give it as `cursor`, with the same question, for the next page."""


class DrawingFacts(ContractModel):
    file: str
    version: str
    units: str | None
    """From the drawing's `$INSUNITS`."""

    extents: DrawingBox | None
    """In the drawing's own units and coordinates."""

    layers: tuple[LayerFacts, ...]
    """The heaviest 100, with their state in CAD."""

    other_layers: int
    blocks: tuple[BlockFacts, ...]
    """The most placed 100."""

    other_blocks: int
    warnings: tuple[str, ...]


class SourceWritten(ContractModel):
    map: str
    floor: str
    etag: str
    sources: tuple[dict[str, JsonValue], ...]
    """The floor's sources now."""

    layer_rules: int


class FloorBuilt(ContractModel):
    map: str
    floor: str
    seconds: float
    primitives: dict[str, int]
    """By kind."""

    zones: int
    layers: dict[str, int]
    """Shapes imported by layer, the heaviest 100."""

    skipped: dict[str, int]
    """What the sources left out, by reason."""

    warnings: tuple[str, ...]


class DraftChecked(ContractModel):
    map: str
    ok: bool
    """No error: publishing would not stop."""

    errors: int
    warnings: int
    issues: tuple[Issue, ...]
    """The first 50, errors first."""


class DraftDiscarded(ContractModel):
    map: str
    etag: str
    number: int


class Published(ContractModel):
    map: str
    number: int


def _may_publish(runtime: Runtime, principal: Principal, what: str, instead: str) -> None:
    """Refuse to publish or roll back unless the instance lets this agent (ADR-0071):
    `what` is off, a person does `instead`."""
    if principal.agent_conversation is not None:  # the editor's agent
        if not runtime.settings.agent_publish:
            raise ToolError(f"{what} by the agent is off on this instance: the person {instead}")
    elif not runtime.settings.mcp_publish:
        raise ToolError(f"{what} through MCP is off on this instance: a person {instead}")


def _listed(floor: dict[str, Any]) -> FloorListed:
    elevation = floor.get("elevation", 0.0)
    return FloorListed(
        id=str(floor["id"]),
        name=floor.get("name"),
        elevation=float(elevation) if isinstance(elevation, int | float) else 0.0,
        sources=tuple(str(s.get("file")) for s in floor.get("sources", []) if isinstance(s, dict)),
    )


def register(server: MCPServer, runtime: Runtime) -> None:
    def service() -> MapService:
        if runtime.maps is None:
            raise ToolError("maps need a database")
        return runtime.maps

    @tool(server, annotations=READ_ONLY)
    async def analyse_drawing(map: MapArg, file: FileArg) -> DrawingFacts:
        """What a DXF or DWG of the draft holds, before any rule: its units and extent, its
        layers with their state in CAD (off, frozen) and what each holds, its blocks with
        how often each is placed and its size. Read once for each content of the file."""
        found = await service().analyse_file(caller(), map, file)
        layers = sorted(found.layers, key=lambda layer: -sum(layer.entities.values()))
        blocks = sorted(found.blocks, key=lambda block: -block.references)
        return DrawingFacts(
            file=found.file, version=found.version, units=found.units, extents=found.extents,
            layers=tuple(layers[:LISTED]), other_layers=max(0, len(layers) - LISTED),
            blocks=tuple(blocks[:LISTED]), other_blocks=max(0, len(blocks) - LISTED),
            warnings=found.warnings,
        )  # fmt: skip

    @tool(server, annotations=READ_ONLY)
    async def drawing_texts(
        map: MapArg,
        file: FileArg,
        layer: Annotated[str | None, Field(description="Only this layer's, in any case.")] = None,
        contains: Annotated[
            str | None, Field(description="Only texts holding this, in any case.")
        ] = None,
        within: Annotated[
            Box | None,
            Field(description="Only those placed in `[min x, min y, max x, max y]`."),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=TEXTS_PAGE)] = TEXTS_PAGE,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the page before.")
        ] = None,
    ) -> DrawingTextsPage:
        """The texts of a DXF or DWG of the draft, a page at a time: its rooms' and halls'
        names, a north arrow's letter, racks' labels; TEXT and MTEXT, block attributes and
        what blocks write, with their layer, insertion point, height and rotation. In the
        site's metres once a source places the file (`write_source`)."""
        found = await service().drawing_texts(caller(), map, file)
        needle = contains.lower() if contains else None
        chosen = [
            text
            for text in found.texts
            if (layer is None or text.layer.lower() == layer.lower())
            and (needle is None or needle in text.text.lower())
            and (within is None or _inside(text.position, within))
        ]
        question = question_of(map, file, found.placed, layer, contains, within)
        start = page_start(cursor, question)
        page = chosen[start : start + limit]
        end = start + len(page)
        return DrawingTextsPage(
            file=found.file, placed=found.placed, total=len(chosen), texts=tuple(page),
            next_cursor=cursor_at(end, question) if end < len(chosen) else None,
        )  # fmt: skip

    @tool(server, annotations=READ_ONLY)
    async def estimate_source(
        map: MapArg,
        source: Annotated[
            SourceSpec,
            Field(description="A drawing's source, as the site manifest has it."),
        ],
    ) -> DrawingEstimate:
        """What a source's rules would make of its drawing, imported as a build imports it:
        shapes, what was left out and why, primitives, and the scene's weight, before
        writing the source or building anything."""
        return await service().estimate_source(caller(), map, source)

    @tool(server, annotations=WRITES)
    async def write_source(
        map: MapArg,
        floor: Annotated[str, Field(description="The floor's id: a new one is added.")],
        source: Annotated[SourceSpec, Field(description="As `estimate_source` takes it.")],
        floor_name: Annotated[str | None, Field(description="A new floor's name.")] = None,
        draw_every_layer: Annotated[
            bool, Field(description="Add a rule drawing layers no rule names, as they are.")
        ] = True,
        north: Annotated[
            float | None,
            Field(description="Degrees counter-clockwise from the plan's up to north."),
        ] = None,
        expect: ExpectArg = None,
    ) -> SourceWritten:
        """Write a drawing's source into the draft's manifest, as the import assistant does:
        in place of the source of the same file on the floor (what it does not manage
        kept), with a rule drawing every other layer as it is unless there is one."""
        principal = caller()
        maps = service()
        info = await maps.get(principal, map)
        draft = await maps.draft(principal, map)
        written = with_source(
            draft.manifest,
            {"id": info.slug, "title": info.title},
            {"id": floor, **({"name": floor_name} if floor_name else {})},
            source.model_dump(mode="json", exclude_defaults=True),
            draw_every_layer,
            north,
        )
        try:
            saved = await maps.set_manifest(principal, map, written, if_match=expect)
        except StaleRevisionError:
            now = (await maps.draft(principal, map)).etag
            raise ToolError(f"the draft changed since {expect}: it is {now} now") from None
        manifest: dict[str, Any] = saved.manifest or {}
        spec = next(f for f in manifest.get("floors", []) if f.get("id") == floor)
        return SourceWritten(
            map=map, floor=floor, etag=saved.etag, sources=tuple(spec.get("sources", [])),
            layer_rules=len(manifest.get("layer_rules", [])),
        )  # fmt: skip

    @tool(server, annotations=WRITES)
    async def edit_floors(
        map: MapArg,
        add: Annotated[
            list[FloorFields], Field(description="New floors, by ids the draft has not.")
        ] = [],  # noqa: B006 - a tool's default, never changed
        change: Annotated[
            list[FloorFields], Field(description="Floors whose name, levels or sources change.")
        ] = [],  # noqa: B006
        remove: Annotated[
            list[FloorId], Field(description="Floors to take away, by their ids.")
        ] = [],  # noqa: B006
        force: Annotated[
            bool,
            Field(description="Take away floors that have drawings or a sketch all the same."),
        ] = False,
        expect: ExpectArg = None,
    ) -> FloorsEdited:
        """Add floors to the draft, change their names, elevations, heights and slabs or the
        drawings they draw, or take them away: one revision. A new floor without an
        elevation goes above the top one. A floor with drawings or a sketch is taken away
        only with `force`, and the answer says what went with it (its sketch; the drawings
        stay in the draft's files). A map has a floor at least: an empty map starts with
        one, then its drawing (`write_source`) or what is drawn on it (`edit_features`)."""
        principal = caller()
        maps = service()
        edit = FloorsEdit(add=tuple(add), change=tuple(change), remove=tuple(remove), force=force)
        try:
            changed = await maps.edit_floors(principal, map, edit, if_match=expect)
        except StaleRevisionError:
            now = (await maps.draft(principal, map)).etag
            raise ToolError(f"the draft changed since {expect}: it is {now} now") from None
        floors = (changed.draft.manifest or {}).get("floors", [])
        return FloorsEdited(
            map=map, etag=changed.draft.etag,
            floors=tuple(_listed(f) for f in floors),  # type: ignore[union-attr, arg-type]
            added=changed.added, changed=changed.changed, removed=changed.removed,
            lost=changed.lost,
        )  # fmt: skip

    @tool(server, annotations=WRITES)
    async def update_map(
        map: MapArg,
        title: Annotated[str, Field(min_length=1, max_length=200, description="Its new title.")],
    ) -> MapRenamed:
        """Give the map a new title, as people see it in lists and views. Its slug stays."""
        info = await service().update(caller(), map, MapUpdate(title=title))
        return MapRenamed(map=map, title=info.title)

    @tool(server, annotations=DISCARDS)
    async def rollback_map(
        map: MapArg,
        version: Annotated[int, Field(ge=1, description="A version published before.")],
    ) -> RolledBack:
        """Publish an earlier version of the map again: every view of it switches to it;
        the draft stays as it is. As publishing, off unless the instance allows it, and
        nothing takes it back but another rollback."""
        principal = caller()
        _may_publish(runtime, principal, "rolling a map back", "rolls it back from its page")
        info = await service().rollback(principal, map, version)
        return RolledBack(map=map, number=info.published.number if info.published else version)

    @tool(server, annotations=DISCARDS)
    async def delete_file(map: MapArg, file: FileArg, expect: ExpectArg = None) -> FileDeleted:
        """Take a file away from the draft: a drawing no floor draws any more. One a floor
        draws is refused: take it out of the floor's sources first (`edit_floors`)."""
        principal = caller()
        maps = service()
        draft = await maps.draft(principal, map)
        users = [
            str(floor.get("id"))
            for floor in (draft.manifest or {}).get("floors", [])  # type: ignore[union-attr]
            if isinstance(floor, dict)
            and any(isinstance(s, dict) and s.get("file") == file for s in floor.get("sources", []))  # type: ignore[union-attr]
        ]
        if users:
            raise ToolError(
                f"floor(s) {', '.join(users)} draw {file}: take it out of their sources first "
                "(`edit_floors` with `drop_sources`)"
            )
        try:
            info = await maps.delete_file(principal, map, file, if_match=expect)
        except StaleRevisionError:
            now = (await maps.draft(principal, map)).etag
            raise ToolError(f"the draft changed since {expect}: it is {now} now") from None
        return FileDeleted(map=map, path=file, etag=info.etag)

    @tool(server, annotations=READ_ONLY)
    async def build_floor(map: MapArg, ctx: Context, floor: FloorArg = None) -> FloorBuilt:
        """Build a floor of the draft as last saved, as the editor's preview does (nothing is
        published): what it holds by kind, its zones, what its sources left out, its
        warnings. A large CAD plan takes a minute or more; progress is reported meanwhile."""
        principal = caller()
        maps = service()
        draft = await maps.draft(principal, map)
        chosen = one_floor(floor, draft.version.floors)
        started = time.perf_counter()
        building = asyncio.ensure_future(maps.floor_report(principal, map, chosen))
        while True:
            try:
                report = await asyncio.wait_for(asyncio.shield(building), PROGRESS_EVERY)
                break
            except TimeoutError:
                elapsed = time.perf_counter() - started
                waiting = maps.jobs.waiting
                queue = f", {waiting} job(s) on drawings waiting their turn" if waiting else ""
                await ctx.report_progress(
                    elapsed, None, f"building {chosen}: {elapsed:.0f} s{queue}"
                )
        layers = dict(sorted(report.layers.items(), key=lambda item: -item[1])[:LISTED])
        return FloorBuilt(
            map=map, floor=chosen, seconds=round(time.perf_counter() - started, 1),
            primitives=report.primitives, zones=len(report.zones), layers=layers,
            skipped=report.skipped, warnings=report.warnings,
        )  # fmt: skip

    @tool(server, annotations=READ_ONLY)
    async def check_draft(map: MapArg) -> DraftChecked:
        """Check the whole draft as publishing will: errors stop it (a floor or zone id
        another map uses, a location code given twice, a draft that does not build),
        warnings are for a person to judge. Builds every floor."""
        checked = await service().check_draft(caller(), map)
        issues = sorted(checked.issues, key=lambda i: i.severity != "error")
        return DraftChecked(
            map=map, ok=checked.ok,
            errors=sum(1 for i in issues if i.severity == "error"),
            warnings=sum(1 for i in issues if i.severity == "warning"),
            issues=tuple(issues[:ISSUES_LISTED]),
        )  # fmt: skip

    @tool(server, annotations=DISCARDS)
    async def discard_draft(map: MapArg) -> DraftDiscarded:
        """Throw the map's draft away, every change made to it since it was published: a
        new one starts from the published version. What views show does not change."""
        draft = await service().discard_draft(caller(), map)
        return DraftDiscarded(map=map, etag=draft.etag, number=draft.version.number)

    @tool(server, annotations=DISCARDS)
    async def publish_draft(
        map: MapArg,
        accept_warnings: Annotated[
            bool, Field(description="Publish though the check found warnings.")
        ] = False,
    ) -> Published:
        """Publish the draft: every view of the map switches to it. Off unless the instance
        allows agents to (`FLOORMESH_MCP_PUBLISH`): a person publishes it from the map's
        page otherwise. The agent in the map's editor publishes as the person it acts for
        may, unless `FLOORMESH_AGENT_PUBLISH` is off. The draft is checked first; errors
        stop it."""
        principal = caller()
        _may_publish(
            runtime,
            principal,
            "publishing",
            "publishes the draft from the map's page, after checking it",
        )
        maps = service()
        checked = await maps.check_draft(principal, map)
        if not checked.ok:
            raise ToolError("the check found errors: run check_draft and fix them first")
        warnings = [i.message for i in checked.issues if i.severity == "warning"]
        if warnings and not accept_warnings:
            raise ToolError(
                f"the check found {len(warnings)} warning(s), such as: {warnings[0]}. Publish "
                "with `accept_warnings` once a person has judged them"
            )
        published = (await maps.publish(principal, map)).published
        return Published(map=map, number=published.number if published is not None else 0)


def _inside(point: tuple[float, float], box: Box) -> bool:
    x, y = point
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]

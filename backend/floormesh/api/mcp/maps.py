"""Tools that read maps: what there is, what a floor holds, an element, what is at a point."""

import asyncio
import base64
from collections import OrderedDict
from datetime import datetime
from itertools import chain
from typing import Annotated, Any, Final, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, ImageContent, TextContent
from pydantic import Field

from floormesh.api.mcp.endpoint import caller
from floormesh.api.mcp.tools import READ_ONLY, cursor_at, page_start, question_of, tool
from floormesh.auth.access import Principal
from floormesh.core.geometry import Vec2
from floormesh.core.locations import Location
from floormesh.core.model import ContractModel
from floormesh.mapping.manifest import Profile, ProfileKind
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    InstancesPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)
from floormesh.mapping.profiles import profiles
from floormesh.mapping.query import Box, ElementSummary, FloorIndex
from floormesh.mapping.render import MAX_SIZE, render
from floormesh.mapping.scene import FloorScene
from floormesh.runtime import Runtime
from floormesh.views.errors import NotFoundError
from floormesh.views.maps import MapService
from floormesh.views.models import MapFileInfo, MapInfo
from floormesh.views.navigation import manifest_profiles

type Version = Literal["published", "draft"]

MAX_PAGE: Final = 200
LAYERS_LISTED: Final = 40
"""Layers a floor's description names, the most numerous; the others are counted."""

MAX_POINTS: Final = 2000
"""Points of an element's outline or line `get_element` gives; past them, the start."""

KEPT_INDEXES: Final = 4

MapArg = Annotated[str, Field(description="The map's slug, as `list_maps` gives it.")]
FloorArg = Annotated[
    str | None, Field(description="The floor's id; may be left out on a map of one floor.")
]
VersionArg = Annotated[
    Version,
    Field(description="`published`, what views show, or `draft`, being edited (needs `write`)."),
]


class PublishedSummary(ContractModel):
    number: int
    published_at: datetime | None


class DraftSummary(ContractModel):
    number: int
    etag: str
    """Give it as `expect` when changing the draft."""

    floors: tuple[str, ...]


class MapSummary(ContractModel):
    slug: str
    title: str
    access: str
    """`read`; `write` changes the draft and publishes it; `admin` manages the map too."""

    floors: tuple[str, ...]
    """The published version's, else the draft's."""

    published: PublishedSummary | None
    draft: DraftSummary | None
    """With `write` only, once the map has one."""


class MapList(ContractModel):
    maps: tuple[MapSummary, ...]


class FloorSummary(ContractModel):
    id: str
    name: str | None
    elevation: float
    bounds: Box
    north: float | None
    """Where geographic north points, radians counter-clockwise from the plan's up; unknown
    without one."""

    elements: int
    kinds: dict[str, int]
    layers: dict[str, int]
    """The most numerous layers, at most 40."""

    other_layers: int
    """Layers left out of `layers`."""


class SourceSummary(ContractModel):
    file: str
    units: str | None
    offset: Vec2
    rotation: float
    """Degrees, as the manifest has it."""


class FloorSources(ContractModel):
    floor: str
    sources: tuple[SourceSummary, ...]
    suppressed: int
    """Elements of the drawings hidden on this floor (converted, or left out)."""


class ProfileSummary(ContractModel):
    """Who or what gets about a map (ADR-0066), with what it does not say taken from its
    kind: `route` takes its id as `profile`."""

    id: str
    name: str | None
    kind: ProfileKind
    speed: float
    """Metres a second on the level."""

    max_slope: float | None
    """The steepest ramp it takes, a fraction; `null`: any."""

    stairs: bool
    width: float | None
    length: float | None
    clearance: float
    """A vehicle's margin on each side, metres: from walls and racks, in a car, through a
    door."""

    goes_on: tuple[str, ...]
    """The types of zone it goes on: a vehicle's lanes (on a floor with none of them,
    wherever there is floor)."""


class MapDescription(ContractModel):
    slug: str
    title: str
    access: str
    version: Version
    number: int
    etag: str | None
    """The draft's: give it as `expect` when changing it."""

    floors: tuple[FloorSummary, ...]
    build_warnings: tuple[str, ...]
    sources: tuple[FloorSources, ...]
    """The draft's drawings on each floor, and how they are placed."""

    layer_rules: int
    """Rules of the draft's manifest saying what a drawing's layers become."""

    files: tuple[MapFileInfo, ...]
    """The draft's files."""

    profiles: tuple[ProfileSummary, ...] = ()
    """Who gets about the map: people and wheelchairs, then its own (its vehicles)."""


class ElementPage(ContractModel):
    map: str
    floor: str
    version: Version
    total: int
    """Elements that match, in all."""

    kinds: dict[str, int]
    """Those that match, by kind."""

    elements: tuple[ElementSummary, ...]
    next_cursor: str | None
    """Give it as `cursor`, with the same question, for the next page."""


class Found(ElementSummary):
    distance: float
    """Metres from the point asked about."""


class ElementDetail(ContractModel):
    map: str
    floor: str
    version: Version
    element: Primitive
    truncated: bool
    """Its points cut to the first 2,000."""


class PointReport(ContractModel):
    map: str
    floor: str
    version: Version
    point: Vec2
    inside: tuple[ElementSummary, ...]
    """The outlines holding the point (zones, rooms, racks, the floor), the smallest first."""

    locations: tuple[Location, ...]
    """Storage locations of the published map whose footprint holds the point."""

    nearest: tuple[Found, ...]
    """Other elements within `radius`, the nearest first."""


class Floors:
    """Floors' indexes, the last few asked for, by the version they were built from: one
    for the tools that read and those that change a draft."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self._kept: OrderedDict[tuple[str, str, str], FloorIndex] = OrderedDict()

    @property
    def maps(self) -> MapService:
        if self.runtime.maps is None:
            raise ToolError("maps need a database")
        return self.runtime.maps

    async def index(
        self, principal: Principal, slug: str, floor: str | None, version: Version
    ) -> tuple[str, FloorIndex, str]:
        """The floor (the only one, when not named), its index, and the version's key."""
        if version == "draft":
            draft = await self.maps.draft(principal, slug)
            floor = one_floor(floor, draft.version.floors)
            index, _, etag = await self.draft(principal, slug, floor)
            return floor, index, f"draft:{etag}"
        info = await self.maps.get(principal, slug)
        if info.published is None:
            raise NotFoundError(f"map {slug!r} is not published yet; its draft is `version: draft`")
        floor = one_floor(floor, info.published.floors)
        key = f"published:{info.published.number}:{info.published.source_hash}"
        kept = self._get((slug, key, floor))
        if kept is None:
            scene = await self.maps.scene(principal, slug, floor)
            kept = await self._put((slug, key, floor), scene)
        return floor, kept, key

    async def draft(
        self, principal: Principal, slug: str, floor: str
    ) -> tuple[FloorIndex, set[str], str]:
        """A floor of the draft as last saved: its index, the ids of its drawings' elements
        (the sketch's aside), and the draft's ETag."""
        scene, sources, etag = await self.maps.draft_build(principal, slug, floor)
        key = (slug, f"draft:{etag}", floor)
        kept = self._get(key) or await self._put(key, scene)
        return kept, set(chain.from_iterable(sources.values())), etag

    def _get(self, key: tuple[str, str, str]) -> FloorIndex | None:
        kept = self._kept.get(key)
        if kept is not None:
            self._kept.move_to_end(key)
        return kept

    async def _put(self, key: tuple[str, str, str], scene: FloorScene) -> FloorIndex:
        index = await asyncio.to_thread(FloorIndex, scene)
        self._kept[key] = index
        while len(self._kept) > KEPT_INDEXES:
            self._kept.popitem(last=False)
        return index


def one_floor(floor: str | None, floors: tuple[str, ...]) -> str:
    if floor is not None:
        if floor not in floors:
            raise ToolError(f"no floor {floor!r}: the floors are {', '.join(floors) or 'none'}")
        return floor
    if len(floors) != 1:
        raise ToolError(f"name a floor: {', '.join(floors) or 'the map has none yet'}")
    return floors[0]


def register(server: MCPServer, runtime: Runtime, floors: Floors) -> None:
    def service() -> MapService:
        if runtime.maps is None:
            raise ToolError("maps need a database")
        return runtime.maps

    def indexes() -> Floors:
        return floors

    @tool(server, annotations=READ_ONLY)
    async def list_maps() -> MapList:
        """The maps you may read: their slug, which other tools name them by, title and
        floors; what you may do on each (`access`); their published version, and with
        `write` their draft and its ETag."""
        return MapList(maps=tuple(_summary(info) for info in await service().list_maps(caller())))

    @tool(server, annotations=READ_ONLY)
    async def describe_map(map: MapArg, version: VersionArg = "published") -> MapDescription:
        """A map's floors (bounds, north, how many elements of each kind and layer), who
        gets about it (its profiles: people, wheelchairs, its vehicles and their sizes), the
        warnings of its last build and, for the draft, its drawings, rules and files."""
        principal = caller()
        maps = service()
        info = await maps.get(principal, map)
        draft = await maps.draft(principal, map) if version == "draft" else None
        if draft is not None:
            described_version, etag = draft.version, draft.etag
        elif info.published is not None:
            described_version, etag = info.published, None
        else:
            raise NotFoundError(f"map {map!r} is not published yet; its draft is `version: draft`")
        described = []
        for name in described_version.floors:
            _, index, _ = await indexes().index(principal, map, name, version)
            described.append(_floor_summary(index))
        manifest = (draft.manifest if draft is not None else None) or {}
        said = manifest if draft is not None else (await maps.published_manifests()).get(map)
        return MapDescription(
            slug=info.slug,
            title=info.title,
            access=info.access,
            version=version,
            number=described_version.number,
            etag=etag,
            floors=tuple(described),
            build_warnings=described_version.build_warnings,
            sources=_sources(manifest),
            layer_rules=len(manifest.get("layer_rules") or []),  # type: ignore[arg-type]
            files=draft.files if draft is not None else (),
            profiles=_profiles(said),
        )

    @tool(server, annotations=READ_ONLY)
    async def find_elements(
        map: MapArg,
        floor: FloorArg = None,
        version: VersionArg = "published",
        kinds: Annotated[
            tuple[str, ...],
            Field(description="Kinds wanted, e.g. `rack`, `zone`, `wall`; any if none."),
        ] = (),
        layers: Annotated[tuple[str, ...], Field(description="Layers wanted; any if none.")] = (),
        name: Annotated[
            str | None, Field(description="Text the id or the name holds, in any case.")
        ] = None,
        within: Annotated[
            Box | None, Field(description="A box `[min x, min y, max x, max y]` they touch.")
        ] = None,
        near: Annotated[
            Vec2 | None, Field(description="A point `[x, y]`: the nearest first, within `radius`.")
        ] = None,
        radius: Annotated[float, Field(gt=0, description="Metres around `near`.")] = 5.0,
        limit: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 50,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the page before.")
        ] = None,
    ) -> ElementPage:
        """Elements of a floor by kind, layer, name, box or nearness, a page at a time: id,
        kind, layer, name, box and a few properties of each, and how many match by kind.
        `get_element` gives one's whole geometry."""
        floor, index, key = await indexes().index(caller(), map, floor, version)
        question = {
            "kinds": sorted(kinds), "layers": sorted(layers), "name": name,
            "within": within, "near": near, "radius": radius if near else None,
        }  # fmt: skip
        fingerprint = question_of(map, floor, key, question)
        start = page_start(cursor, fingerprint)
        near_point = (near, radius) if near is not None else None
        selected = await asyncio.to_thread(
            index.select, kinds=kinds, layers=layers, name=name, within=within, near=near_point
        )
        page = selected[start : start + limit]
        counted: dict[str, int] = {}
        for i in selected:
            counted[index.primitives[i].kind] = counted.get(index.primitives[i].kind, 0) + 1
        elements = tuple(index.summary(i) for i in page)
        end = start + len(page)
        return ElementPage(
            map=map,
            floor=floor,
            version=version,
            total=len(selected),
            kinds=dict(sorted(counted.items(), key=lambda item: -item[1])),
            elements=elements,
            next_cursor=cursor_at(end, fingerprint) if end < len(selected) else None,
        )

    @tool(server, annotations=READ_ONLY)
    async def get_element(
        map: MapArg,
        id: Annotated[str, Field(description="The element's id, as `find_elements` gives it.")],
        floor: FloorArg = None,
        version: VersionArg = "published",
    ) -> ElementDetail:
        """One element of a floor whole: its geometry in site metres, kind, layer, tags,
        properties and style."""
        floor, index, _ = await indexes().index(caller(), map, floor, version)
        primitive = index.find(id)
        if primitive is None:
            raise ToolError(f"no element {id!r} on floor {floor!r}")
        element, truncated = _cut(primitive)
        return ElementDetail(
            map=map, floor=floor, version=version, element=element, truncated=truncated
        )

    @tool(server, annotations=READ_ONLY)
    async def elements_at(
        map: MapArg,
        x: float,
        y: float,
        floor: FloorArg = None,
        version: VersionArg = "published",
        radius: Annotated[float, Field(gt=0, le=100, description="Metres to look around.")] = 3.0,
        limit: Annotated[int, Field(ge=1, le=50, description="Nearest elements at most.")] = 10,
    ) -> PointReport:
        """What is at a point of a floor: the outlines holding it (zones, rooms, racks, the
        floor), the smallest first; the published map's storage locations there; and the
        other elements nearest to it."""
        floor, index, _ = await indexes().index(caller(), map, floor, version)
        point = (x, y)
        inside = await asyncio.to_thread(index.containing, point)
        held = set(inside)
        around = await asyncio.to_thread(index.select, near=(point, radius))
        nearest = [i for i in around if i not in held][:limit]
        locations: tuple[Location, ...] = ()
        if version == "published":
            locations = tuple(
                location
                for location in runtime.locations.find(map, floor=floor, limit=100_000).locations
                if _holds(location.footprint, point)
            )[:20]
        return PointReport(
            map=map,
            floor=floor,
            version=version,
            point=point,
            inside=tuple(index.summary(i) for i in inside[:20]),
            locations=locations,
            nearest=tuple(
                Found(**index.summary(i).model_dump(), distance=round(index.distance(i, point), 3))
                for i in nearest
            ),
        )

    if not runtime.settings.mcp_render:
        return

    @tool(server, annotations=READ_ONLY, structured_output=False)
    async def render_floor(
        map: MapArg,
        floor: FloorArg = None,
        version: VersionArg = "published",
        width: Annotated[int, Field(ge=200, le=MAX_SIZE, description="Pixels.")] = 1200,
        highlight: Annotated[
            tuple[str, ...], Field(description="Ids of elements to draw on top, in magenta.")
        ] = (),
        box: Annotated[
            Box | None, Field(description="Part of the floor `[min x, min y, max x, max y]`.")
        ] = None,
        labels: Annotated[bool, Field(description="Names of zones and rooms written.")] = True,
    ) -> CallToolResult:
        """An image of a floor's plan, the plan's up at the top, with a scale bar and an
        arrow to north: to see what a floor holds, or what you changed. Then, as text,
        the part drawn, metres per pixel, and the ids highlighted or not found."""
        floor, index, _ = await indexes().index(caller(), map, floor, version)
        png, rendering = await asyncio.to_thread(
            render, index, width=width, box=box, highlight=highlight, labels=labels
        )
        image = ImageContent(
            type="image", data=base64.b64encode(png).decode(), mime_type="image/png"
        )
        return CallToolResult(
            content=[image, TextContent(type="text", text=rendering.model_dump_json())]
        )


def _summary(info: MapInfo) -> MapSummary:
    published = info.published
    draft = info.draft
    shown = published or draft
    return MapSummary(
        slug=info.slug,
        title=info.title,
        access=info.access,
        floors=shown.floors if shown is not None else (),
        published=(
            PublishedSummary(number=published.number, published_at=published.published_at)
            if published is not None
            else None
        ),
        draft=(
            DraftSummary(
                number=draft.number, etag=f"{draft.number}.{draft.revision}", floors=draft.floors
            )
            if draft is not None
            else None
        ),
    )


def _profiles(manifest: Any) -> tuple[ProfileSummary, ...]:
    """A manifest's profiles, the built-in ones while it does not read."""
    try:
        found = manifest_profiles(manifest)
    except ValueError:
        found = profiles()
    return tuple(_profile(p) for p in found.values())


def _profile(profile: Profile) -> ProfileSummary:
    return ProfileSummary(
        id=profile.id,
        name=profile.name,
        kind=profile.kind,
        speed=profile.pace,
        max_slope=profile.steepest,
        stairs=profile.takes_stairs,
        width=profile.width,
        length=profile.length,
        clearance=profile.margin,
        goes_on=profile.goes_on,
    )


def _floor_summary(index: FloorIndex) -> FloorSummary:
    scene = index.scene
    kinds, layers = index.counts()
    listed = dict(list(layers.items())[:LAYERS_LISTED])
    return FloorSummary(
        id=scene.floor.id,
        name=scene.floor.name,
        elevation=scene.floor.elevation,
        bounds=(*scene.bounds.min, *scene.bounds.max),
        north=scene.north,
        elements=len(index),
        kinds=kinds,
        layers=listed,
        other_layers=len(layers) - len(listed),
    )


def _sources(manifest: dict[str, Any]) -> tuple[FloorSources, ...]:
    floors = []
    for spec in manifest.get("floors") or []:
        sources = tuple(
            SourceSummary(
                file=str(source.get("file")),
                units=source.get("units"),
                offset=tuple(source.get("offset") or (0.0, 0.0)),
                rotation=float(source.get("rotation") or 0.0),
            )
            for source in spec.get("sources") or []
        )
        floors.append(
            FloorSources(
                floor=str(spec.get("id")),
                sources=sources,
                suppressed=len(spec.get("suppress") or []),
            )
        )
    return tuple(floors)


def _cut(primitive: Primitive) -> tuple[Primitive, bool]:
    match primitive:
        case PolylinePrimitive() if len(primitive.points) > MAX_POINTS:
            return primitive.model_copy(update={"points": primitive.points[:MAX_POINTS]}), True
        case PolygonPrimitive() | ExtrusionPrimitive() if len(primitive.shape) > MAX_POINTS:
            return primitive.model_copy(update={"shape": primitive.shape[:MAX_POINTS]}), True
        case InstancesPrimitive() if len(primitive.transforms) > MAX_POINTS:
            cut = primitive.transforms[:MAX_POINTS]
            return primitive.model_copy(update={"transforms": cut}), True
    return primitive, False


def _holds(ring: tuple[Vec2, ...], point: Vec2) -> bool:
    """Whether the point is inside the ring (even-odd), or on it."""
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, (*ring[1:], ring[0]), strict=True):
        if (y1 > y) != (y2 > y):
            crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if crossing == x:
                return True
            if crossing > x:
                inside = not inside
    return inside

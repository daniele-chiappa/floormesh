"""Shapes of maps, views and share links, as the API exposes them (shared contracts)."""

import fnmatch
import uuid
from datetime import datetime
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveFloat,
    StringConstraints,
    model_validator,
)

from floormesh.core.expressions import ENTITY_ROOTS, Expression, allowed_roots
from floormesh.core.geometry import Vec2, Vec3
from floormesh.core.model import ContractModel
from floormesh.core.phrases import Phrase
from floormesh.core.types import FloorId, Identifier, Kind, Tag, WidgetId
from floormesh.mapping.manifest import WallType
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sketch import SketchDocument, SketchFeature
from floormesh.widgets.models import Variant

type Visibility = Literal["private", "workspace", "public"]
type AccessLevel = Literal["none", "read", "write", "admin"]
type PersonsPrivacy = Literal["hidden", "anonymized", "aggregated", "full"]

Slug = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._-]*$")
]
"""Lower-case id used in URLs and definitions, e.g. `demo-plant` or `logistics-agv`."""

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

EntityCondition = Annotated[Expression, allowed_roots(*ENTITY_ROOTS)]


# --- maps ------------------------------------------------------------------------------


class MapVersionInfo(ContractModel):
    number: int
    status: Literal["draft", "published", "archived"]
    floors: tuple[FloorId, ...]
    """Floors declared by the version's manifest."""

    source_hash: str | None
    """Hash of the last build; `null` if the version was never built."""

    build_warnings: tuple[str, ...]
    revision: int
    """Edits made while the version was the draft."""

    created_at: datetime
    published_at: datetime | None


class MapInfo(ContractModel):
    id: uuid.UUID
    slug: Slug
    title: str
    visibility: Visibility
    access: AccessLevel
    """What the caller may do: `read` sees it, `write` edits and publishes, `admin` manages it."""

    published: MapVersionInfo | None
    draft: MapVersionInfo | None
    """Only shown to callers with `write` access."""

    created_at: datetime
    updated_at: datetime


class MapFileInfo(ContractModel):
    path: str
    size: int
    sha256: str
    content_type: str


class DraftInfo(ContractModel):
    version: MapVersionInfo
    manifest: dict[str, JsonValue] | None
    """The draft's site manifest, or `null` until one is saved."""

    files: tuple[MapFileInfo, ...]
    etag: str
    """Send it back as `If-Match` when changing the draft, to avoid overwriting someone
    else's change (also in the `ETag` header)."""


class FloorEdit(ContractModel):
    """Changes to a floor of the draft, made at once (ADR-0060): the editor saves its whole
    sketch with the drawings' elements it hides or shows, an agent sends features. One
    revision of the draft, one entry in the audit log."""

    sketch: SketchDocument | None = None
    """The floor's whole sketch, in place of the one saved."""

    upsert: tuple[SketchFeature, ...] = ()
    """Features with an id: in place of the sketch's of that id, else added at its end."""

    remove: tuple[Identifier, ...] = ()
    """Features of the sketch, by id."""

    hide: tuple[Identifier, ...] = ()
    """Elements of the floor's drawings to hide (its `suppress`), converted or left out."""

    show: tuple[Identifier, ...] = ()
    """Elements of the floor's drawings to show again."""

    wall_types: tuple[WallType, ...] | None = None
    """The map's own kinds of walls (ADR-0062), in place of those it had."""

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.sketch is not None and (self.upsert or self.remove):
            raise ValueError("send the whole sketch, or the features to change, not both")
        if any(feature.properties.id is None for feature in self.upsert):
            raise ValueError("every feature to add or replace needs an id")
        if set(self.remove) & {f.properties.id for f in self.upsert}:
            raise ValueError("a feature cannot be both replaced and removed")
        return self


class TakenIds(ContractModel):
    """Ids other published maps use, which a map's new zones must not take: zone ids are
    unique across published maps (iteration 17)."""

    zones: tuple[Identifier, ...]


class FloorFields(ContractModel):
    """A floor of the draft, as editing the floors adds or changes it: only what it gives."""

    id: FloorId
    name: str | None = None
    elevation: float | None = None
    """Metres above the site's level. A new floor without it goes above the top one."""

    height: PositiveFloat | None = None
    """Metres to the floor above: walls drawn to the storey reach it."""

    slab: NonNegativeFloat | None = None
    """Metres of the slab under its level."""

    drop_sources: tuple[str, ...] = ()
    """Drawings it no longer draws, by their paths (its sketch stays)."""


class FloorsEdit(ContractModel):
    """`POST /api/maps/{slug}/draft/floors`: floors added, changed or taken away, in one
    revision of the draft (agents: the MCP tool `edit_floors`)."""

    add: tuple[FloorFields, ...] = ()
    """New floors, by ids the draft has not."""

    change: tuple[FloorFields, ...] = ()
    """Floors whose name, levels or sources change."""

    remove: tuple[FloorId, ...] = ()
    """Floors to take away, by their ids: a map keeps one at least."""

    force: bool = False
    """Take away floors that have drawings or a sketch all the same: their sketches go with
    them, their drawings stay in the draft's files."""


class FloorsChanged(ContractModel):
    draft: DraftInfo
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    lost: tuple[str, ...]
    """What the floors taken away had: their drawings' sources and their sketches."""


class MapViewInfo(ContractModel):
    view: str
    title: str
    floors: tuple[str, ...]
    """The floors it lists; none: all the map's."""


class MapViews(ContractModel):
    """`GET /api/maps/{slug}/views`: the views showing the map."""

    views: tuple[MapViewInfo, ...]
    """Those the caller may read."""

    others: int
    """Those the caller may not read: counted, never named."""


class FloorEdited(ContractModel):
    draft: DraftInfo
    added: tuple[str, ...]
    """Ids of the features the sketch did not have."""

    changed: tuple[str, ...]
    removed: tuple[str, ...]
    hidden: tuple[str, ...]
    """Elements of the drawings hidden now, that were not."""

    shown: tuple[str, ...]


class FloorBuildInfo(ContractModel):
    floor: FloorId
    primitives: dict[str, int]
    """Primitive count by semantic kind."""

    zones: tuple[Identifier, ...]
    warnings: tuple[str, ...]
    warning_phrases: tuple[Phrase | None, ...] = ()
    """Each of `warnings` as a phrase, when its generator gave one, for clients to write it
    in the person's language (ADR-0074); shorter than `warnings` for a build stored before."""

    layers: dict[str, int] = Field(default_factory=dict)
    """Shapes imported per layer, before the layer rules."""

    skipped: dict[str, int] = Field(default_factory=dict)
    """What the sources asked to leave out, by reason: `layer_off`, `layer_frozen`,
    `invisible`, `layer_excluded`, `block_dropped`, `outside_crop`, `under_min_size`
    (ADR-0057). A block reference left out whole counts once."""


class BuildReport(ContractModel):
    source_hash: str
    floors: tuple[FloorBuildInfo, ...]


class DrawingPrimitives(ContractModel):
    """What one drawing of a floor made, for the editor to show or hide it (iteration 15)."""

    file: str
    primitives: int
    ids: tuple[str, ...] | None = None
    """Their ids; `None` when it is the floor's only drawing: every primitive of the scene
    that is not the sketch's is then its own."""


class FloorPreview(ContractModel):
    """One floor of the draft, built for a quick preview; nothing is stored."""

    report: FloorBuildInfo
    scene: FloorScene
    sources: tuple[DrawingPrimitives, ...] = ()
    """The floor's drawings, in the manifest's order."""


class MapCreate(ContractModel):
    slug: Slug
    title: Title
    visibility: Visibility = "private"


class MapUpdate(ContractModel):
    title: Title | None = None
    visibility: Visibility | None = None


class Rollback(ContractModel):
    version: int
    """Number of an earlier published (now archived) version to publish again."""


# --- views -------------------------------------------------------------------------------


class Camera(ContractModel):
    """Where a view opens. In 2D, `center` and `zoom` (relative to fitting the floor);
    in 3D, also `position`, `target` and `fov` (ADR-0019)."""

    center: Vec2
    zoom: PositiveFloat = 1.0
    position: Vec3 | None = None
    """3D: the camera, in site metres (z up)."""

    target: Vec3 | None = None
    """3D: the point it looks at."""

    fov: float | None = Field(default=None, ge=10, le=120)
    """3D: vertical field of view, degrees."""

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.position is None) != (self.target is None):
            raise ValueError("a 3D camera needs both position and target")
        return self


class ViewWalls(ContractModel):
    """How a view draws walls in 3D (iteration 19): whole (`high`), cut down to the plinth
    where the camera looks into a building (`cut`), or all down (`low`). Walls or their
    types may keep themselves whole, or down whenever walls are cut."""

    mode: Literal["high", "cut", "low"] = "cut"
    locked: bool = False
    """Viewers keep the view's mode, and a page embedding it cannot change it: an
    operators' monitor always cut down."""

    plinth: float = Field(default=0.3, gt=0, le=2)
    """Metres above the floor that walls cut down keep."""


class LayerSelection(ContractModel):
    """Which scene layers to draw. Patterns match layer names or semantic kinds, `*` as wildcard."""

    show: tuple[str, ...] = ()
    """Empty: every layer."""

    hide: tuple[str, ...] = ()

    def visible(self, layer: str, kind: str) -> bool:
        def matches(patterns: tuple[str, ...]) -> bool:
            return any(fnmatch.fnmatchcase(v, p) for p in patterns for v in (layer, kind))

        return (not self.show or matches(self.show)) and not matches(self.hide)


class ViewFilters(ContractModel):
    """Which entities the view shows. Applied by the server, never by the client."""

    kinds: tuple[Kind, ...] = ()
    """Empty: every kind."""

    tags_any: tuple[Tag, ...] = ()
    where: EntityCondition | None = None
    zones: tuple[Identifier, ...] = ()
    """Only entities currently inside one of these zones."""


class Privacy(ContractModel):
    persons: PersonsPrivacy = "anonymized"
    """How people are shown: not at all, under pseudonyms, as counts per zone, or as they are
    (the last one only to users holding `persons:full`)."""

    min_count: int = Field(default=3, ge=1, le=100)
    """Fewer people than this are never told apart: a zone's head count below it is
    left out (the floor's stays), and heatmaps show nothing of them in such a cell."""


class WidgetOverride(ContractModel):
    base: Variant
    """Merged onto the widget's base, before its states and events."""


class ViewLinks(ContractModel):
    """Which links a view draws (ADR-0021). The server applies it: others are never sent."""

    show: tuple[Kind, ...] = ()
    """Cable kinds and relation ids drawn (`ethernet`, `ap`); empty: every one."""

    hide: tuple[Kind, ...] = ()
    """Cable kinds and relation ids never drawn (`ap_candidates`)."""

    def draws(self, kind: str) -> bool:
        return (not self.show or kind in self.show) and kind not in self.hide


type DockArea = Literal["left", "right", "bottom"]

MAX_LAYOUT_WINDOWS: Final = 12


class LayoutRect(ContractModel):
    """Where a floating window lies, in pixels from the map's top left corner."""

    x: float = Field(ge=0)
    y: float = Field(ge=0)
    width: float = Field(gt=0, le=10000)
    height: float = Field(gt=0, le=10000)


class LayoutArea(ContractModel):
    mode: Literal["column", "tabs"] = "column"
    """Windows one above the other (side by side at the bottom), or one at a time."""

    size: int | None = Field(default=None, ge=100, le=4000)
    """Width of a side area, height of the bottom one, in pixels; `None`: the default."""


class LayoutWindow(ContractModel):
    """A window a view opens with: an entity's popup, or a tool panel."""

    entity: Identifier | None = None
    template: Identifier = "popup"
    """The entity's template shown."""

    tool: Slug | None = None
    """A tool panel instead (`places`, `alarms`, `rollcall`); unknown ones are left out."""

    dock: DockArea | None = None
    """The dock area holding it, in the order of the list; `None`: floating at `rect`."""

    rect: LayoutRect | None = None
    collapsed: bool = False
    active: bool = False
    """The tab shown, in an area of tabs."""

    @model_validator(mode="after")
    def _one_subject(self) -> Self:
        if (self.entity is None) == (self.tool is None):
            raise ValueError("a window shows an `entity` or a `tool`, one of the two")
        return self


class ViewLayout(ContractModel):
    """The windows a view opens with, for viewers who have not laid it out their own way
    (ADR-0024): wall screens, control rooms, share links and embeds. Never people."""

    areas: dict[DockArea, LayoutArea] = Field(default_factory=dict)
    windows: tuple[LayoutWindow, ...] = ()
    """At most 12, each entity (and template) or tool once."""

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if len(self.windows) > MAX_LAYOUT_WINDOWS:
            raise ValueError(f"at most {MAX_LAYOUT_WINDOWS} windows")
        seen: set[str] = set()
        for window in self.windows:
            name = f"{window.entity}/{window.template}" if window.entity else f"tool {window.tool}"
            if name in seen:
                raise ValueError(f"two windows show {name}")
            seen.add(name)
        return self


ParamName = Annotated[
    str, StringConstraints(min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9_]*$")
]
"""The name of an integration's parameter or result (ADR-0036)."""


class ArticleSearch(ContractModel):
    """Where a view looks for articles (ADR-0040): in the items of its locations' state, or,
    with `integration`, by asking the warehouse system."""

    integration: Identifier | None = None
    """An HTTP integration (ADR-0036) answering with the locations that hold an article."""

    param: ParamName = "q"
    """Its parameter that gets what was typed."""

    result: ParamName = "codes"
    """Its result: a list of location codes, or of objects with a `code` (and maybe `map`,
    `article`, `description`, `qty`, `unit`, `lot`)."""


class ViewSearch(ContractModel):
    """What the view's viewers may look for (ADR-0040)."""

    entities: bool = True
    """The ids and names of the entities it shows, as it shows them."""

    locations: bool = False
    """The codes of its floors' storage locations."""

    articles: ArticleSearch | None = None
    """The articles its floors' locations hold."""


class ViewSpec(ContractModel):
    """A saved view, as written in YAML (spec §10.2)."""

    id: Slug
    title: Title
    maps: tuple[Slug, ...] = Field(min_length=1)
    floors: tuple[FloorId, ...] = ()
    """Empty: every floor of the maps."""

    mode: Literal["2d", "3d"] = "2d"
    camera: Camera | None = None
    walls: ViewWalls = ViewWalls()
    """How walls are drawn in 3D: cut down where the camera looks in, unless it says."""

    layers: LayerSelection = LayerSelection()
    filters: ViewFilters = ViewFilters()
    widget_overrides: dict[WidgetId, WidgetOverride] = Field(default_factory=dict)
    """Per-view tweaks by widget id, e.g. `agv-generic: {base: {view2d: {trail: 60s}}}`."""
    links: ViewLinks = ViewLinks()
    privacy: Privacy = Field(default_factory=Privacy)
    """Defaults to `anonymized`, or to `hidden` for public views."""

    locations: bool = False
    """Show the storage locations of the view's floors and their state (ADR-0040)."""

    search: ViewSearch = ViewSearch()

    replay: bool = False
    """Visitors of its share links may replay its past too (ADR-0023); signed-in users who
    can read the view always can."""

    agent: bool = True
    """Signed-in people may ask the agent about what it shows (ADR-0072), where the
    instance has the agent; `false` keeps the view's data from it."""

    agent_actions: bool = True
    """The agent may propose actions here, carried out once the person says yes
    (ADR-0073); `false`: it only reads."""

    layout: ViewLayout | None = None
    """The windows it opens with (ADR-0024), unless a viewer laid it out otherwise."""

    visibility: Visibility = "private"

    @model_validator(mode="before")
    @classmethod
    def _public_default_privacy(cls, data: Any) -> Any:
        if (
            isinstance(data, dict)
            and data.get("privacy") is None
            and data.get("visibility") == "public"
        ):
            return {**data, "privacy": {"persons": "hidden"}}
        return data


class ViewInfo(ContractModel):
    id: uuid.UUID
    slug: Slug
    title: str
    visibility: Visibility
    access: AccessLevel
    revision: int
    """Send it back as `If-Match` when saving, to avoid overwriting someone else's change."""

    spec: ViewSpec
    created_at: datetime
    updated_at: datetime


class ViewCheck(ContractModel):
    """Whether a view definition would be accepted, and why not."""

    valid: bool
    problems: tuple[str, ...]


# --- share links -----------------------------------------------------------------------------


class ShareCreate(ContractModel):
    label: Annotated[str, StringConstraints(max_length=200)] | None = None
    expires_at: datetime | None = None
    password: Annotated[str, StringConstraints(min_length=1, max_length=1024)] | None = None
    embed: bool = False
    """Embed mode: the viewer opens without navigation, for iframes and wall screens."""


class TeamGrant(ContractModel):
    """A team that sees a view, and how: `every` when it has every view rather than this
    one by name (iteration 27)."""

    name: str
    access: Literal["read", "write", "admin"]
    every: bool
    members: int


class ViewTeams(ContractModel):
    """The teams that see a view, for whoever may change it to know who that is."""

    teams: tuple[TeamGrant, ...]


class ShareLinkInfo(ContractModel):
    id: uuid.UUID
    label: str | None
    embed: bool
    has_password: bool
    status: Literal["active", "expired", "revoked"]
    expires_at: datetime | None
    created_at: datetime
    last_access_at: datetime | None
    access_count: int


class ShareCreated(ContractModel):
    link: ShareLinkInfo
    token: str
    """Shown once: only its hash is stored."""

    path: str
    """Relative URL of the public page, `/s/<token>` (with `?embed=1` for embed links)."""


class ShareOpen(ContractModel):
    password: Annotated[str, StringConstraints(max_length=1024)] | None = None


class SharedView(ContractModel):
    """What an anonymous visitor of a share link learns about the view."""

    title: str
    maps: tuple[Slug, ...]
    floors: tuple[FloorId, ...]
    mode: Literal["2d", "3d"]
    camera: Camera | None
    walls: ViewWalls = ViewWalls()
    """How the view draws walls in 3D."""

    layers: LayerSelection
    embed: bool
    replay: bool = False
    """Whether the visitor may replay the view's past."""

    layout: ViewLayout | None = None
    """The windows the view opens with."""

    locations: bool = False
    """Whether the view shows its storage locations and their state."""

    search: ViewSearch = ViewSearch()

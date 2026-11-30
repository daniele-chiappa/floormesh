"""Maps: versions, source files, builds, publishing, and their scenes.

A map has at most one draft. Editors change the draft (manifest, source files),
build it to preview, and publish it: the draft becomes the published version and
the previous one is archived, so it can be published again (rollback). Views and
the zone engine only ever see published versions.

Floor ids and zone ids are unique across the published maps of a workspace:
an entity's `floor` therefore tells which map it is on (ADR-0009).
"""

import asyncio
import contextlib
import dataclasses
import hashlib
import time
import uuid
import zlib
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

import structlog
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.attributes import set_committed_value

from floormesh.auth.access import (
    Access,
    Action,
    Principal,
    Resource,
    ResourceType,
    access_to,
    can,
    can_create_maps,
)
from floormesh.core.types import utc_now
from floormesh.core.zones import Zone
from floormesh.mapping.analysis import ANALYSIS_REVISION, DrawingAnalysis, DrawingEstimate
from floormesh.mapping.builder import (
    SiteBuildError,
    SitePipeline,
    pipeline_fingerprint,
    source_hash_of,
    wall_params,
    zones_of,
)
from floormesh.mapping.buildings import RoomsError, RoomsRequest, RoomsResult, rooms_of
from floormesh.mapping.cache import SceneCache
from floormesh.mapping.check_phrases import CHECKS
from floormesh.mapping.checks import (
    DraftCheck,
    Issue,
    ViewOnMap,
    gone_zones,
    layer_of,
    view_floor_issues,
    view_zone_issues,
)
from floormesh.mapping.fill import AreaFiller, FillRequest, FillResult
from floormesh.mapping.importers import SourceImportError
from floormesh.mapping.importers.geojson import parse as parse_sketch
from floormesh.mapping.jobs import (
    BuiltFloor,
    BuiltSite,
    JobError,
    JobLimits,
    Jobs,
    analyse_drawing,
    build_floor,
    build_site,
    estimate_source,
)
from floormesh.mapping.manifest import FloorSpec, SiteManifest, SourceSpec
from floormesh.mapping.phases import phase, timing
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sitedir import load_site_directory
from floormesh.mapping.sketch import SketchDocument, describe_errors, sketch_path
from floormesh.mapping.texts import TEXTS_REVISION, DrawingTexts, read_texts
from floormesh.mapping.unions import UnionError, UnionRequest, UnionResult, zone_from_union
from floormesh.mapping.wall_types import wall_types
from floormesh.storage import audit
from floormesh.storage.assets import AssetNotFoundError, AssetStorage
from floormesh.storage.tables import Collaborator, Map, MapFile, MapVersion
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
    TooLargeError,
)
from floormesh.views.models import (
    AccessLevel,
    BuildReport,
    DraftInfo,
    DrawingPrimitives,
    FloorBuildInfo,
    FloorEdit,
    FloorEdited,
    FloorsChanged,
    FloorsEdit,
    MapCreate,
    MapFileInfo,
    MapInfo,
    MapUpdate,
    MapVersionInfo,
    MapViewInfo,
    MapViews,
    TakenIds,
)

log = structlog.get_logger(__name__)

DEFAULT_MAX_FILE_SIZE: Final = 100 * 1024 * 1024

STOREY: Final = 3.0
"""Metres a new floor goes above the top one when it says no elevation (or its height)."""

KEPT_FLOORS: Final = 2
"""Floors of drafts built for the editor and kept in memory, the last ones asked for."""

KEPT_SCENES: Final = 16
"""Scenes read for the backend's own use (routes around walls, bounds, an agent's queries),
kept in memory, the last ones asked for: reading a plant's scene takes seconds. The runtime
holds every published floor's scene (cables are routed on them), so as many as a site has
published floors cost nothing more, and each reload of the floors reads none again."""

_SOURCES: Final = TypeAdapter(tuple[DrawingPrimitives, ...])

_CONTRACT: Final = (
    f'{{"schema_version":{FloorScene.model_fields["schema_version"].default},'.encode()
)
"""How the JSON of a scene of this contract starts: an earlier FloorMesh's scene that
starts so is one this one reads, and its clients too."""


@dataclass(frozen=True, slots=True)
class StoredScene:
    """A floor's scene as the store keeps it, for a response: its bytes, gzipped when the
    client takes it, and an ETag naming the build it comes from."""

    etag: str
    content: bytes | None
    """`None`: the client has it already (its `If-None-Match`)."""

    encoding: str | None = None


Listener = Callable[[], Awaitable[None]]


def with_collaboration(
    principal: Principal, resource_type: ResourceType, resource_id: uuid.UUID
) -> Principal:
    """The principal as it is once it collaborates, as admin, on a resource it just created."""
    collaborations = {**principal.collaborations, (resource_type, resource_id): Access.ADMIN}
    return replace(principal, collaborations=collaborations)


def access_label(access: Access) -> AccessLevel:
    labels: dict[Access, AccessLevel] = {
        Access.NONE: "none",
        Access.READ: "read",
        Access.WRITE: "write",
        Access.ADMIN: "admin",
    }
    return labels[access]


def _floors(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(str(f["id"]) for f in manifest.get("floors", ()) if isinstance(f, dict))


def _elevation(floor: Mapping[str, Any]) -> float:
    """A manifest's floor's elevation, as stored (0 when it says none)."""
    elevation = floor.get("elevation", 0.0)
    return float(elevation) if isinstance(elevation, int | float) else 0.0


def _version_info(version: MapVersion) -> MapVersionInfo:
    return MapVersionInfo(
        number=version.number,
        status=version.status,  # type: ignore[arg-type]
        floors=_floors(version.manifest),
        source_hash=version.source_hash,
        build_warnings=tuple(version.build_warnings),
        revision=version.revision,
        created_at=version.created_at,
        published_at=version.published_at,
    )


def draft_etag(version: MapVersion) -> str:
    """Changes with every edit, and when a new draft replaces a published one."""
    return f"{version.number}.{version.revision}"


def _floor_info(floor_id: str, floor: BuiltFloor) -> FloorBuildInfo:
    return FloorBuildInfo(
        floor=floor_id,
        primitives=floor.kinds,
        zones=tuple(zone.id for zone in floor.zones),
        warnings=tuple(floor.warnings),
        warning_phrases=tuple(floor.warning_phrases),
        layers=floor.layers,
        skipped=floor.skipped,
    )


def _warning_issues(floor_id: str, floor: BuiltFloor) -> list[Issue]:
    """A floor's build warnings as issues of a check, each with its phrase if it has one."""
    phrases = floor.warning_phrases
    return [
        Issue(
            code="build-warning",
            severity="warning",
            floor=floor_id,
            layer=layer_of(warning),
            message=warning,
            phrase=phrases[i] if i < len(phrases) else None,
        )
        for i, warning in enumerate(floor.warnings)
    ]


def _build_report(build: BuiltSite) -> BuildReport:
    return BuildReport(
        source_hash=build.source_hash,
        floors=tuple(_floor_info(floor_id, floor) for floor_id, floor in build.floors.items()),
    )


type DraftChangeKind = Literal["edited", "discarded", "published"]


@dataclass(frozen=True, slots=True)
class DraftChange:
    """A draft's change, committed: for its editors to follow (iteration 16)."""

    slug: str
    change: DraftChangeKind
    etag: str | None
    by: str
    via: str | None
    """`mcp` for an agent's (`audit.through`)."""

    at: datetime
    touched: "Touched | None" = None
    """What an edit of a floor touched."""


@dataclass(frozen=True, slots=True)
class Touched:
    """A floor's features added, changed and removed by an edit, and its drawings' elements
    shown and hidden."""

    floor: str
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    shown: tuple[str, ...]
    hidden: tuple[str, ...]


class SnapshotFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str
    asset_key: str
    sha256: str
    size: int
    content_type: str


class DraftSnapshot(BaseModel):
    """A draft as it was (an agent's turn begins, ADR-0071): its manifest and its files by
    their hash, which the asset storage never deletes. `restore_draft` puts it back."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: uuid.UUID
    """The draft's row: one published or thrown away is another draft's."""

    etag: str
    published: int | None
    """The map's published version then."""

    manifest: dict[str, Any]
    source_hash: str | None
    build_warnings: tuple[str, ...]
    files: tuple[SnapshotFile, ...]


@dataclass(frozen=True, slots=True)
class DraftState:
    """A map's draft and published version, now."""

    version: uuid.UUID | None
    etag: str | None
    published: int | None


@dataclass(frozen=True, slots=True)
class _Version:
    """A version as a build needs it, read in a transaction over before the build starts:
    builds take minutes, and no transaction stays open meanwhile."""

    id: uuid.UUID
    map_id: uuid.UUID
    number: int
    status: str
    revision: int
    manifest: dict[str, Any]
    source_hash: str | None

    @classmethod
    def of(cls, version: MapVersion) -> "_Version":
        return cls(
            id=version.id,
            map_id=version.map_id,
            number=version.number,
            status=version.status,
            revision=version.revision,
            manifest=dict(version.manifest),
            source_hash=version.source_hash,
        )

    def unchanged(self, version: MapVersion | None) -> bool:
        """Whether `version`, read again, is still this one: a draft edited meanwhile is not."""
        return (
            version is not None
            and version.number == self.number
            and version.revision == self.revision
            and version.status == self.status
        )


@dataclass
class _DraftFloor:
    """A floor of a draft built for the editor; its scene read, and what fills its areas,
    once asked."""

    build: BuiltFloor
    etag: str
    """The draft's, as it was built from."""

    scene: "asyncio.Task[FloorScene] | None" = None
    filler: AreaFiller | None = None

    async def read(self) -> FloorScene:
        """The scene, read once, in a thread: a large one takes seconds."""
        if self.scene is None:
            data = self.build.scene_json
            if data is None:  # pragma: no cover - floors kept for the editor carry their bytes
                raise RuntimeError("a draft's floor without its scene")
            self.scene = asyncio.ensure_future(
                asyncio.to_thread(FloorScene.model_validate_json, data)
            )
        return await asyncio.shield(self.scene)


class MapService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        assets: AssetStorage,
        *,
        pipeline: SitePipeline | None = None,
        widgets: Callable[[], Collection[str]] | None = None,
        jobs: Jobs | None = None,
        workspace_id: str = "default",
        max_file_size: int = DEFAULT_MAX_FILE_SIZE,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._assets = assets
        self.cache = SceneCache(assets)
        self._pipeline = pipeline
        self._widgets = widgets
        self.jobs = jobs or Jobs(JobLimits(workers=0))
        """Where analyses, estimates and builds run: processes of their own (ADR-0061)."""
        self.workspace_id = workspace_id
        self.max_file_size = max_file_size
        self._clock = clock
        self._listeners: list[Listener] = []
        self._draft_listeners: list[Callable[[DraftChange], Awaitable[None]]] = []
        self._read: OrderedDict[tuple[str, str], asyncio.Task[FloorScene]] = OrderedDict()
        """Scenes read, by build and floor (`KEPT_SCENES`)."""
        self._rebuilds: dict[uuid.UUID, asyncio.Task[None]] = {}
        """Published versions an earlier FloorMesh built, built again in the background."""
        self._flights: dict[str, asyncio.Future[Any]] = {}
        """Jobs running, by what they make: who asks for the same waits for the same."""
        self._floors: OrderedDict[tuple[uuid.UUID, str, str], asyncio.Task[_DraftFloor]] = (
            OrderedDict()
        )
        """Floors of drafts built for the editor, by draft, revision and floor: filling
        areas after a preview builds nothing again."""
        self.on_job: Callable[[str, float], None] | None = None
        """Told of each heavy job (analyses, estimates, builds) once over: its kind and how
        long it took, for the backend's metrics."""
        self.views_on: Callable[[Principal, str], Awaitable[Sequence[ViewOnMap]]] | None = None
        """The views on a map, as who asks may see them: the views' service tells, for the
        checks before publishing and for the map's page."""

    @property
    def pipeline(self) -> SitePipeline:
        if self._pipeline is None:  # discovering plugins is deferred until first needed
            self._pipeline = SitePipeline(widgets=self._widgets)
        return self._pipeline

    def _for_job(self) -> tuple[SitePipeline | None, frozenset[str] | None]:
        """The pipeline a job builds with, and the widgets it knows: a job's process
        discovers its own, a job in this process uses this one's."""
        if self.jobs.in_processes:
            return None, frozenset(self._widgets()) if self._widgets is not None else None
        return self.pipeline, None

    async def _once[T](self, key: str, work: Callable[[], Awaitable[T]]) -> T:
        """`work()`, once for all who ask with the same `key` while it runs; one who stops
        waiting does not stop it for the others."""
        flight = self._flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(work())
            self._flights[key] = flight
            flight.add_done_callback(lambda _: self._flights.pop(key, None))
        return await asyncio.shield(flight)

    @contextlib.asynccontextmanager
    async def _job(self, kind: str, **context: Any) -> AsyncIterator[None]:
        """Heavy work on drawings (`kind`: `analysis`, `estimate`, `floor`, or the status of
        the version built), logged with its phases once over and told to `on_job`."""
        started = time.perf_counter()
        outcome = "done"
        with timing() as phases:
            try:
                yield
            except BaseException:
                outcome = "failed"
                raise
            finally:
                seconds = time.perf_counter() - started
                log.info(
                    "map job", kind=kind, outcome=outcome, seconds=round(seconds, 2),
                    phases=phases.rounded(), **context,
                )  # fmt: skip
                if self.on_job is not None:
                    self.on_job(kind, seconds)

    async def close(self) -> None:
        """Stop what runs in the background: builds after an upgrade, jobs' processes."""
        for task in list(self._rebuilds.values()):
            task.cancel()
        await asyncio.gather(*self._rebuilds.values(), return_exceptions=True)
        await self.jobs.close()

    def on_published_change(self, listener: Listener) -> None:
        """Be told when the set of published versions changes (publish, rollback, delete)."""
        self._listeners.append(listener)

    def on_draft_change(self, listener: Callable[[DraftChange], Awaitable[None]]) -> None:
        """Call `listener` after each change of a draft is committed (iteration 16)."""
        self._draft_listeners.append(listener)

    async def _drafted(
        self,
        principal: Principal,
        slug: str,
        change: DraftChangeKind,
        etag: str | None,
        touched: Touched | None = None,
    ) -> None:
        via = audit.channel().get("via")
        event = DraftChange(slug, change, etag, principal.display_name, via, self._clock(), touched)
        for listener in self._draft_listeners:
            try:
                await listener(event)
            except Exception:  # a listener's failure never undoes a committed change
                log.exception("draft listener failed", map=slug)

    # --- reading -------------------------------------------------------------------------

    async def list_maps(self, principal: Principal) -> list[MapInfo]:
        async with self._sessions() as session:
            maps = (
                await session.scalars(
                    select(Map).where(Map.workspace_id == self.workspace_id).order_by(Map.slug)
                )
            ).all()
            infos = [await self._info(session, m, principal) for m in maps]
        return [info for info in infos if info.access != "none"]

    async def get(self, principal: Principal, slug: str) -> MapInfo:
        async with self._sessions() as session:
            site = await self._map(session, principal, slug, "map.read")
            return await self._info(session, site, principal)

    async def versions(self, principal: Principal, slug: str) -> list[MapVersionInfo]:
        async with self._sessions() as session:
            site = await self._map(session, principal, slug, "map.edit")
            rows = (
                await session.scalars(
                    select(MapVersion)
                    .where(MapVersion.map_id == site.id)
                    .order_by(MapVersion.number)
                )
            ).all()
        return [_version_info(row) for row in rows]

    # --- lifecycle -------------------------------------------------------------------------

    async def create(self, principal: Principal, body: MapCreate) -> MapInfo:
        if not can_create_maps(principal):
            raise ForbiddenError("you may not create maps")
        site = Map(
            workspace_id=self.workspace_id,
            slug=body.slug,
            title=body.title,
            visibility=body.visibility,
            created_by=principal.user_id,
        )
        try:
            async with self._sessions.begin() as session:
                session.add(site)
                await session.flush()
                session.add(
                    MapVersion(map_id=site.id, number=1, status="draft", revision=1, manifest={})
                )
                session.add(
                    Collaborator(
                        workspace_id=self.workspace_id,
                        resource_type="map",
                        resource_id=site.id,
                        user_id=principal.user_id,
                        access="admin",
                    )
                )
                self._audit(session, principal, "map.create", site.id, {"slug": body.slug})
        except IntegrityError:
            raise ConflictError(f"a map with id {body.slug!r} already exists") from None
        # The principal was loaded before the creator became the map's admin.
        return await self.get(with_collaboration(principal, "map", site.id), body.slug)

    async def update(self, principal: Principal, slug: str, body: MapUpdate) -> MapInfo:
        changes = body.model_dump(exclude_unset=True, exclude_none=True)
        async with self._sessions.begin() as session:
            action: Action = "map.manage" if "visibility" in changes else "map.edit"
            site = await self._map(session, principal, slug, action)
            for name, value in changes.items():
                setattr(site, name, value)
            self._audit(session, principal, "map.update", site.id, changes)
        return await self.get(principal, slug)

    async def delete(self, principal: Principal, slug: str) -> None:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.manage")
            map_id = site.id
            await session.execute(
                delete(Collaborator).where(
                    Collaborator.resource_type == "map", Collaborator.resource_id == map_id
                )
            )
            await session.delete(site)
            self._audit(session, principal, "map.delete", map_id, {"slug": slug})
        for key in await self._assets.keys(f"maps/{map_id}/"):
            await self._assets.delete(key)
        await self._notify()

    # --- the draft ---------------------------------------------------------------------------

    async def draft(self, principal: Principal, slug: str) -> DraftInfo:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            return await self._draft_info(session, draft)

    async def set_manifest(
        self,
        principal: Principal,
        slug: str,
        document: Mapping[str, Any],
        *,
        if_match: str | None = None,
        drop_files: Collection[str] = (),
    ) -> DraftInfo:
        """Replace the draft's manifest, and take `drop_files` away from its files in the
        same revision (floors' sketches, with their floors). Its `site` is always the
        map's id."""
        try:
            manifest = SiteManifest.model_validate({**document, "site": slug})
        except ValidationError as error:
            raise InvalidError(f"invalid site manifest: {error}") from None
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            await self._edit(session, draft, if_match)
            draft.manifest = manifest.model_dump(mode="json")
            draft.source_hash = None
            if drop_files:
                await session.execute(
                    delete(MapFile).where(
                        MapFile.version_id == draft.id, MapFile.path.in_(list(drop_files))
                    )
                )
            details: dict[str, Any] = {"version": draft.number}
            if drop_files:
                details["dropped"] = sorted(drop_files)
            self._audit(session, principal, "map.manifest", site.id, details)
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "edited", info.etag)
        return info

    async def edit_floors(
        self, principal: Principal, slug: str, edit: FloorsEdit, *, if_match: str | None = None
    ) -> FloorsChanged:
        """Add floors to the draft, change their names, elevations, heights and slabs or the
        drawings they draw, or take them away: one revision. A new floor without an
        elevation goes above the top one. A floor with drawings or a sketch is taken away
        only with `force`, and the answer says what went with it (its sketch; the drawings
        stay in the draft's files). A map keeps a floor at least."""
        draft = await self.draft(principal, slug)
        manifest: dict[str, Any] = dict(draft.manifest or {})
        floors = [dict(f) for f in manifest.get("floors", []) if isinstance(f, dict)]
        ids = {f["id"] for f in floors}
        new = [f.id for f in edit.add]
        if clash := sorted({i for i in new if i in ids or new.count(i) > 1}):
            raise InvalidError(f"the draft has floor(s) {', '.join(clash)} already")
        if unknown := sorted({f.id for f in edit.change} - ids | set(edit.remove) - ids):
            raise InvalidError(f"the draft has no floor(s) {', '.join(unknown)}")
        lost: list[str] = []
        dropped: list[str] = []
        for floor in floors:
            if floor["id"] not in edit.remove:
                continue
            sources = [s.get("file") for s in floor.get("sources", []) if isinstance(s, dict)]
            if sources and not edit.force:
                raise InvalidError(
                    f"floor {floor['id']} draws {', '.join(str(s) for s in sources)}: take it "
                    "away with `force: true`, which takes its sketch with it"
                )
            own = sketch_path(str(floor["id"]))
            if own in sources:
                sketch, _ = await self.sketch(principal, slug, str(floor["id"]))
                lost.append(f"floor {floor['id']}: its sketch, {len(sketch.features)} feature(s)")
                dropped.append(own)
            lost.extend(f"floor {floor['id']}: the source {s}" for s in sources if s != own)
        floors = [f for f in floors if f["id"] not in edit.remove]
        for fields in edit.change:
            floor = next(f for f in floors if f["id"] == fields.id)
            floor.update(fields.model_dump(exclude_unset=True, exclude={"id", "drop_sources"}))
            if fields.drop_sources:
                floor["sources"] = [
                    s for s in floor.get("sources", []) if s.get("file") not in fields.drop_sources
                ]
        top = max(floors, key=_elevation, default=None)
        for fields in edit.add:
            floor = fields.model_dump(exclude_unset=True, exclude={"drop_sources"})
            if floor.get("elevation") is None:
                floor["elevation"] = (
                    _elevation(top) + float(top.get("height") or STOREY) if top is not None else 0.0
                )
            floors.append(floor)
            top = floor if top is None or _elevation(floor) >= _elevation(top) else top
        manifest["floors"] = sorted(floors, key=_elevation)
        manifest.setdefault("title", (await self.get(principal, slug)).title)
        saved = await self.set_manifest(
            principal, slug, manifest, if_match=if_match, drop_files=dropped
        )
        return FloorsChanged(
            draft=saved,
            added=tuple(new),
            changed=tuple(f.id for f in edit.change),
            removed=tuple(edit.remove),
            lost=tuple(lost),
        )

    async def put_file(
        self,
        principal: Principal,
        slug: str,
        path: str,
        data: bytes,
        content_type: str,
        *,
        if_match: str | None = None,
    ) -> DraftInfo:
        try:
            path = SourceSpec(file=path).file
        except ValidationError:
            raise InvalidError(f"invalid file path {path!r}") from None
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            await self._edit(session, draft, if_match)
            await self._store_file(session, principal, site, draft, path, data, content_type)
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "edited", info.etag)
        return info

    async def delete_file(
        self, principal: Principal, slug: str, path: str, *, if_match: str | None = None
    ) -> DraftInfo:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            existing = await session.get(MapFile, (draft.id, path))
            if existing is None:
                raise NotFoundError(f"the draft has no file {path!r}")
            await self._edit(session, draft, if_match)
            await session.delete(existing)
            draft.source_hash = None
            self._audit(session, principal, "map.file_delete", site.id, {"path": path})
            await session.flush()
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "edited", info.etag)
        return info

    async def sketch(
        self, principal: Principal, slug: str, floor: str
    ) -> tuple[SketchDocument, str]:
        """A floor's sketch in the draft (empty if none yet), and the draft's ETag."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            self._floor_spec(draft, floor)
            row = await session.get(MapFile, (draft.id, sketch_path(floor)))
            etag = draft_etag(draft)
            if row is None:
                return SketchDocument(), etag
            data = await self._assets.get(row.asset_key)
        try:
            return parse_sketch(data, row.path), etag
        except SourceImportError as error:
            raise InvalidError(f"the stored sketch cannot be read: {error}") from None

    async def put_sketch(
        self,
        principal: Principal,
        slug: str,
        floor: str,
        document: Any,
        *,
        if_match: str | None = None,
    ) -> DraftInfo:
        """Save a floor's sketch; it becomes one of the floor's sources if it is not yet."""
        try:
            sketch = SketchDocument.model_validate(document)
        except ValidationError as error:
            raise InvalidError(f"invalid sketch: {describe_errors(error)}") from None
        path = sketch_path(floor)
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            spec = self._floor_spec(draft, floor)
            await self._edit(session, draft, if_match)
            data = sketch.to_bytes()
            await self._store_file(
                session, principal, site, draft, path, data, "application/geo+json"
            )
            if path not in {source.file for source in spec.sources}:
                manifest = SiteManifest.model_validate(draft.manifest)
                floors = tuple(
                    f.model_copy(update={"sources": (*f.sources, SourceSpec(file=path))})
                    if f.id == floor
                    else f
                    for f in manifest.floors
                )
                draft.manifest = manifest.model_copy(update={"floors": floors}).model_dump(
                    mode="json"
                )
            self._audit(
                session,
                principal,
                "map.sketch",
                site.id,
                {"floor": floor, "features": len(sketch.features)},
            )
            await session.flush()
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "edited", info.etag)
        return info

    async def edit_floor(
        self,
        principal: Principal,
        slug: str,
        floor: str,
        edit: FloorEdit,
        *,
        if_match: str | None = None,
    ) -> FloorEdited:
        """Change a floor's sketch and what its drawings hide in one transaction: one
        revision of the draft, one entry in the audit log (ADR-0060)."""
        path = sketch_path(floor)
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            spec = self._floor_spec(draft, floor)
            await self._edit(session, draft, if_match)
            row = await session.get(MapFile, (draft.id, path))
            before = SketchDocument()
            if row is not None:
                try:
                    before = parse_sketch(await self._assets.get(row.asset_key), row.path)
                except SourceImportError as error:
                    raise InvalidError(f"the stored sketch cannot be read: {error}") from None
            after = edit.sketch if edit.sketch is not None else _changed_sketch(before, edit)
            added, changed, removed = _sketch_diff(before, after)
            manifest = SiteManifest.model_validate(draft.manifest)
            sources = tuple(spec.sources)
            if added or changed or removed or edit.sketch is not None:
                await self._store_file(
                    session, principal, site, draft, path, after.to_bytes(),
                    "application/geo+json", audited=False,
                )  # fmt: skip
                if path not in {source.file for source in sources}:
                    sources = (*sources, SourceSpec(file=path))
            suppressed = set(spec.suppress)
            hidden = sorted({i for i in edit.hide if i not in suppressed})
            shown = sorted({i for i in edit.show if i in suppressed} - set(hidden))
            suppress = tuple(sorted((suppressed | set(hidden)) - set(shown)))
            types = edit.wall_types if edit.wall_types is not None else manifest.wall_types
            if sources != spec.sources or suppress != spec.suppress or types != manifest.wall_types:
                floors = tuple(
                    f.model_copy(update={"sources": sources, "suppress": suppress})
                    if f.id == floor
                    else f
                    for f in manifest.floors
                )
                changed_manifest = manifest.model_copy(
                    update={"floors": floors, "wall_types": types}
                )
                # As a manifest sent whole would be checked (unique types and floors).
                try:
                    checked = SiteManifest.model_validate(changed_manifest.model_dump(mode="json"))
                except ValidationError as error:
                    raise InvalidError(
                        "; ".join(e["msg"].removeprefix("Value error, ") for e in error.errors())
                    ) from None
                draft.manifest = checked.model_dump(mode="json")
                draft.source_hash = None
            self._audit(
                session,
                principal,
                "map.edit",
                site.id,
                {
                    "floor": floor, "added": len(added), "changed": len(changed),
                    "removed": len(removed), "hidden": len(hidden), "shown": len(shown),
                },
            )  # fmt: skip
            await session.flush()
            edited = FloorEdited(
                draft=await self._draft_info(session, draft),
                added=added,
                changed=changed,
                removed=removed,
                hidden=tuple(hidden),
                shown=tuple(shown),
            )
        touched = Touched(floor, added, changed, removed, tuple(shown), tuple(hidden))
        await self._drafted(principal, slug, "edited", edited.draft.etag, touched)
        return edited

    async def discard_draft(self, principal: Principal, slug: str) -> DraftInfo:
        """Throw the draft away: a new one starts from the published version. Its revision
        goes on from the old one's, so that an ETag of the old draft fits no request."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            await session.execute(select(Map.id).where(Map.id == site.id).with_for_update())
            if site.published_version_id is None:
                raise ConflictError(f"map {slug!r} was never published: its draft is all it has")
            old = await self._current_draft(session, site)
            if old is not None:
                number, revision = old.number, old.revision
                await session.delete(old)
                await session.flush()
            draft = await self._ensure_draft(session, site)
            if old is not None:
                draft.revision = revision + 1
                self._audit(session, principal, "map.draft_discard", site.id, {"version": number})
            await session.flush()
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "discarded", info.etag)
        return info

    async def snapshot_draft(self, principal: Principal, slug: str) -> DraftSnapshot:
        """The draft as it is, to be put back by `restore_draft` (ADR-0071)."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            files = await session.scalars(
                select(MapFile).where(MapFile.version_id == draft.id).order_by(MapFile.path)
            )
            return DraftSnapshot(
                version=draft.id,
                etag=draft_etag(draft),
                published=await self._published_number(session, site),
                manifest=dict(draft.manifest),
                source_hash=draft.source_hash,
                build_warnings=tuple(draft.build_warnings),
                files=tuple(
                    SnapshotFile(
                        path=f.path,
                        asset_key=f.asset_key,
                        sha256=f.sha256,
                        size=f.size,
                        content_type=f.content_type,
                    )
                    for f in files.all()
                ),
            )

    async def draft_state(self, map_id: uuid.UUID) -> DraftState:
        """A map's draft and published version, for whoever already holds the right."""
        async with self._sessions() as session:
            site = await session.get(Map, map_id)
            if site is None:
                return DraftState(version=None, etag=None, published=None)
            draft = await self._current_draft(session, site)
            return DraftState(
                version=draft.id if draft is not None else None,
                etag=draft_etag(draft) if draft is not None else None,
                published=await self._published_number(session, site),
            )

    async def restore_draft(
        self, principal: Principal, slug: str, snapshot: DraftSnapshot, *, if_match: str
    ) -> DraftInfo:
        """Put the draft back as `snapshot` holds it, a revision of its own; refused
        (`StaleRevisionError`) unless the draft is the snapshot's and still at `if_match`."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._current_draft(session, site)
            if draft is None or draft.id != snapshot.version:
                raise StaleRevisionError("the draft was published or thrown away since")
            await self._edit(session, draft, if_match)
            draft.manifest = dict(snapshot.manifest)
            draft.source_hash = snapshot.source_hash
            draft.build_warnings = list(snapshot.build_warnings)
            await session.execute(delete(MapFile).where(MapFile.version_id == draft.id))
            session.add_all(
                MapFile(version_id=draft.id, **file.model_dump()) for file in snapshot.files
            )
            self._audit(
                session, principal, "map.restore", site.id,
                {"version": draft.number, "to": snapshot.etag},
            )  # fmt: skip
            await session.flush()
            info = await self._draft_info(session, draft)
        await self._drafted(principal, slug, "edited", info.etag)
        return info

    @staticmethod
    async def _published_number(session: AsyncSession, site: Map) -> int | None:
        if site.published_version_id is None:
            return None
        published = await session.get(MapVersion, site.published_version_id)
        return published.number if published is not None else None

    async def preview_floor(self, principal: Principal, slug: str, floor: str) -> bytes:
        """One floor of the draft built for the editor's preview, nothing stored: a
        `FloorPreview` as JSON, made around the scene's bytes rather than by reading them."""
        kept = await self._draft_floor(principal, slug, floor)
        build = kept.build
        alone = len(build.sources) == 1
        sources = tuple(
            DrawingPrimitives(file=file, primitives=len(ids), ids=None if alone else ids)
            for file, ids in build.sources.items()
        )
        if build.scene_json is None:  # pragma: no cover - floors kept for the editor carry it
            raise RuntimeError("a draft's floor without its scene")
        report = FloorBuildInfo.__pydantic_serializer__.to_json(_floor_info(floor, build))
        return b"".join(
            (b'{"report":', report, b',"scene":', build.scene_json, b',"sources":',
             _SOURCES.dump_json(sources), b"}")
        )  # fmt: skip

    async def floor_report(self, principal: Principal, slug: str, floor: str) -> FloorBuildInfo:
        """What building a floor of the draft makes, without its scene."""
        return _floor_info(floor, (await self._draft_floor(principal, slug, floor)).build)

    async def draft_scene(
        self, principal: Principal, slug: str, floor: str
    ) -> tuple[FloorScene, str]:
        """A floor of the draft as last saved, built as the editor's preview is, and the
        draft's ETag it was built from."""
        scene, _, etag = await self.draft_build(principal, slug, floor)
        return scene, etag

    async def draft_build(
        self, principal: Principal, slug: str, floor: str
    ) -> tuple[FloorScene, Mapping[str, tuple[str, ...]], str]:
        """`draft_scene` with what else the build knows: which ids each drawing made."""
        kept = await self._draft_floor(principal, slug, floor)
        return await kept.read(), kept.build.sources, kept.etag

    async def fill_area(
        self, principal: Principal, slug: str, floor: str, request: FillRequest
    ) -> FillResult:
        """The area a click lands in on a floor of the draft as last saved, closed by what is
        drawn around it, gaps up to the request's tolerance closed (iteration 15)."""
        kept = await self._draft_floor(principal, slug, floor)
        if kept.filler is None:
            kept.filler = await asyncio.to_thread(AreaFiller, (await kept.read()).primitives)
        return await asyncio.to_thread(kept.filler.fill, request.point, request.tolerance)

    async def building_rooms(
        self, principal: Principal, slug: str, floor: str, request: RoomsRequest
    ) -> RoomsResult:
        """A building's rooms and floor from its walls, as the editor has them now
        (ADR-0062): the draft's kinds of walls give the walls' thickness. New rooms take no
        zone id another published map uses, since publishing would refuse it."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            self._floor_spec(draft, floor)
            manifest = SiteManifest.model_validate(draft.manifest)
            others = await self._published_versions(session, exclude=site.id)
        taken = await self._zone_ids([_Version.of(v) for v in others])
        try:
            return await asyncio.to_thread(
                rooms_of,
                request.features,
                request.building,
                wall_types(manifest),
                lambda layer: wall_params(manifest, layer),
                taken,
            )
        except RoomsError as error:
            raise InvalidError(str(error)) from None

    async def zone_from_union(
        self, principal: Principal, slug: str, floor: str, request: UnionRequest
    ) -> UnionResult:
        """Areas united into zones of a use (ADR-0062), for one who may edit the map."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            self._floor_spec(draft, floor)
        try:
            return await asyncio.to_thread(
                zone_from_union, request.features, request.use, request.name, request.gap
            )
        except UnionError as error:
            raise InvalidError(str(error)) from None

    async def _draft_floor(self, principal: Principal, slug: str, floor: str) -> _DraftFloor:
        """One floor of the draft, built once for each of its revisions: the last
        `KEPT_FLOORS` stay in memory, and requests arriving while one builds wait for it."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            spec = self._floor_spec(draft, floor)
            key = (draft.id, draft_etag(draft), floor)
            task = self._floors.get(key)
            if task is not None:
                self._floors.move_to_end(key)
            else:
                manifest = SiteManifest.model_validate(draft.manifest)
                rows = (
                    await session.scalars(select(MapFile).where(MapFile.version_id == draft.id))
                ).all()
                files = [(row.path, row.sha256, row.asset_key) for row in rows]
                # The other floors' sketches too: their stairs and shafts may reach this one.
                needed = {source.file for source in spec.sources} | {
                    source.file
                    for other in manifest.floors
                    for source in other.sources
                    if source.file == sketch_path(other.id)
                }
                task = asyncio.ensure_future(self._floor_of(manifest, floor, files, needed, key[1]))
                self._floors[key] = task
                while len(self._floors) > KEPT_FLOORS:
                    self._floors.popitem(last=False)
        try:
            # Shielded: a request given up does not stop a build others wait for.
            return await asyncio.shield(task)
        except Exception:
            if self._floors.get(key) is task:
                del self._floors[key]
            raise

    async def _floor_of(
        self,
        manifest: SiteManifest,
        floor: str,
        files: list[tuple[str, str, str]],
        needed: set[str],
        etag: str,
    ) -> _DraftFloor:
        """A floor of the draft: from the draft's whole build when it was built as it is now,
        else built alone. `files` are the draft's: path, SHA-256, asset key."""
        identity = source_hash_of(manifest, {path: bytes.fromhex(sha) for path, sha, _ in files})
        report = await self.cache.report(identity)
        if report is not None and floor in report.floors:
            scene = await self.cache.scene_json(identity, floor)
            if scene is not None:
                return _DraftFloor(
                    dataclasses.replace(report.floors[floor], scene_json=scene), etag
                )
        data = {path: await self._assets.get(key) for path, _, key in files if path in needed}
        return await self._build_floor(manifest, floor, data, etag)

    async def _build_floor(
        self, manifest: SiteManifest, floor: str, files: Mapping[str, bytes], etag: str
    ) -> _DraftFloor:
        try:
            async with self._job("floor", map=manifest.site, floor=floor):
                build = await self.jobs.run(build_floor, *self._for_job(), manifest, floor, files)
        except (SiteBuildError, SourceImportError, JobError) as error:
            raise InvalidError(f"the floor cannot be built: {error}") from None
        return _DraftFloor(build, etag)

    async def analyse_file(self, principal: Principal, slug: str, path: str) -> DrawingAnalysis:
        """What a DXF or DWG file of the draft holds, before any rule (ADR-0057): read once
        for each content of the file, then kept in the asset storage. The same content may
        be kept under another path, of this draft or another map's: the answer names the
        path asked for, which is what an import of it writes."""
        sha256, data = await self._drawing(principal, slug, path)
        key = f"analyses/{sha256}/{ANALYSIS_REVISION}.json"
        if (kept := await self._kept(key)) is not None:
            return DrawingAnalysis.model_validate_json(kept).model_copy(update={"file": path})

        async def analysed() -> DrawingAnalysis:
            try:
                async with self._job("analysis", map=slug, file=path):
                    analysis = await self.jobs.run(analyse_drawing, data, path)
            except (SourceImportError, JobError) as error:
                raise InvalidError(str(error)) from None
            await self._assets.put(key, analysis.model_dump_json().encode(), "application/json")
            return analysis

        return await self._once(key, analysed)

    async def estimate_source(
        self, principal: Principal, slug: str, source: SourceSpec
    ) -> DrawingEstimate:
        """What a source's rules would make of its file, imported as a build imports it
        (ADR-0057); kept for the file, the rules and the pipeline."""
        sha256, data = await self._drawing(principal, slug, source.file)
        identity = f"{sha256}\n{source.model_dump_json()}\n{pipeline_fingerprint()}"
        key = f"estimates/{hashlib.sha256(identity.encode()).hexdigest()}.json"
        if (kept := await self._kept(key)) is not None:
            return DrawingEstimate.model_validate_json(kept)

        async def estimated() -> DrawingEstimate:
            try:
                async with self._job("estimate", map=slug, file=source.file):
                    pipeline, _ = self._for_job()
                    told = await self.jobs.run(estimate_source, pipeline, source, data)
            except (SiteBuildError, SourceImportError, JobError) as error:
                raise InvalidError(f"the source cannot be imported: {error}") from None
            await self._assets.put(key, told.model_dump_json().encode(), "application/json")
            return told

        return await self._once(key, estimated)

    async def taken_ids(self, principal: Principal, slug: str) -> TakenIds:
        """The zone ids other published maps use: the editor's new zones avoid them, as
        agents' do, since publishing refuses a zone id another map has."""
        async with self._sessions() as session:
            site = await self._map(session, principal, slug, "map.edit")
            others = [
                _Version.of(v) for v in await self._published_versions(session, exclude=site.id)
            ]
        return TakenIds(zones=tuple(sorted(await self._zone_ids(others))))

    async def drawing_texts(self, principal: Principal, slug: str, path: str) -> DrawingTexts:
        """The texts of a DXF or DWG file of the draft (room names, a north arrow's letter):
        placed in the site's metres as the draft's source of that file places it, if one
        does; read once for each content and source, then kept in the asset storage."""
        sha256, data = await self._drawing(principal, slug, path)
        async with self._sessions() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._current_draft(session, site)
            manifest = draft.manifest if draft is not None else {}
        sources = SiteManifest.model_validate(manifest).floors if manifest else ()
        source = next((s for f in sources for s in f.sources if s.file == path), None)
        placed = source.model_dump_json() if source is not None else "as drawn"
        key = (
            f"texts/{sha256}/{hashlib.sha256(placed.encode()).hexdigest()[:16]}/"
            f"{TEXTS_REVISION}.json"
        )
        if (kept := await self._kept(key)) is not None:
            return DrawingTexts.model_validate_json(kept)

        async def read() -> DrawingTexts:
            try:
                async with self._job("texts", map=slug, file=path):
                    texts = await self.jobs.run(read_texts, data, path, source)
            except (SourceImportError, JobError) as error:
                raise InvalidError(str(error)) from None
            await self._assets.put(key, texts.model_dump_json().encode(), "application/json")
            return texts

        return await self._once(key, read)

    async def _drawing(self, principal: Principal, slug: str, path: str) -> tuple[str, bytes]:
        """A DXF or DWG file of the draft: its hash and its bytes."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = await self._ensure_draft(session, site)
            row = await session.get(MapFile, (draft.id, path))
            if row is None:
                raise NotFoundError(f"the draft has no file {path!r}")
            if Path(path).suffix.lower() not in (".dxf", ".dwg"):
                raise InvalidError(f"{path}: only DXF and DWG drawings can be analysed")
            return row.sha256, await self._assets.get(row.asset_key)

    async def _kept(self, key: str) -> bytes | None:
        try:
            return await self._assets.get(key)
        except AssetNotFoundError:
            return None

    async def check_floor(self, principal: Principal, slug: str, floor: str) -> DraftCheck:
        """A floor of the draft as last saved, checked as publishing checks it, but for the
        clashes with other maps (`check_draft`): built once for each revision, as the
        editor's preview is."""
        try:
            kept = await self._draft_floor(principal, slug, floor)
        except InvalidError as error:
            issue = Issue(code="build-error", severity="error", floor=floor, message=str(error))
            return DraftCheck(issues=(issue,), ok=False)
        issues = _warning_issues(floor, kept.build)
        issues += kept.build.issues
        issues += kept.build.codes
        return DraftCheck(issues=tuple(issues), ok=not any(i.severity == "error" for i in issues))

    async def check_draft(self, principal: Principal, slug: str) -> DraftCheck:
        """Everything publishing would refuse, and what editors should look at first."""
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = _Version.of(await self._ensure_draft(session, site))
            published = site.published_version_id
        try:
            build = await self._build(draft)
        except InvalidError as error:
            issue = Issue(code="build-error", severity="error", message=str(error))
            return DraftCheck(issues=(issue,), ok=False)
        issues: list[Issue] = []
        for floor_id, floor in build.floors.items():
            issues += _warning_issues(floor_id, floor)
            issues += floor.issues
        issues += build.codes
        issues += await self._clashes(draft.map_id, build)
        issues += await self._views_losing_zones(principal, slug, published, build)
        issues += await self._views_losing_floors(principal, slug, published, draft)
        return DraftCheck(issues=tuple(issues), ok=not any(i.severity == "error" for i in issues))

    async def _views_losing_zones(
        self,
        principal: Principal,
        slug: str,
        published: uuid.UUID | None,
        build: BuiltSite,
    ) -> list[Issue]:
        """The views on the map filtering zones its published version has and the draft no
        longer has: once it is published, they would show nothing of them."""
        if self.views_on is None or published is None:
            return []
        async with self._sessions() as session:
            row = await session.get(MapVersion, published)
        if row is None:
            return []
        gone = gone_zones(await self._zones_of(_Version.of(row)), build.zones)
        if not gone:
            return []
        return view_zone_issues(gone, await self.views_on(principal, slug))

    async def _views_losing_floors(
        self, principal: Principal, slug: str, published: uuid.UUID | None, draft: _Version
    ) -> list[Issue]:
        """The views showing floors of the published version that the draft no longer has."""
        if self.views_on is None or published is None:
            return []
        async with self._sessions() as session:
            row = await session.get(MapVersion, published)
        if row is None:
            return []
        kept = set(_floors(draft.manifest or {}))
        gone = [floor for floor in _floors(row.manifest or {}) if floor not in kept]
        if not gone:
            return []
        return view_floor_issues(gone, await self.views_on(principal, slug))

    async def views(self, principal: Principal, slug: str) -> MapViews:
        """The views showing the map: those `principal` may read, and how many others."""
        await self.get(principal, slug)  # unknown to who may not read it
        found = await self.views_on(principal, slug) if self.views_on is not None else []
        return MapViews(
            views=tuple(
                MapViewInfo(view=v.view, title=v.title, floors=v.floors)
                for v in found
                if v.readable
            ),
            others=sum(1 for v in found if not v.readable),
        )

    async def build_draft(self, principal: Principal, slug: str) -> BuildReport:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.edit")
            draft = _Version.of(await self._ensure_draft(session, site))
        return _build_report(await self._build(draft))

    async def publish(self, principal: Principal, slug: str) -> MapInfo:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.publish")
            current = await self._current_draft(session, site)
            if current is None:
                raise ConflictError("there is no draft to publish")
            draft = _Version.of(current)
        build = await self._build(draft)
        await self._check_unique(draft.map_id, build)
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.publish")
            current = await self._current_draft(session, site)
            if current is None or current.id != draft.id or not draft.unchanged(current):
                raise ConflictError("the draft changed while it was built: publish it again")
            self._record(current, build)
            await self._switch_published(session, site, current)
            self._audit(session, principal, "map.publish", site.id, {"version": draft.number})
        await self._notify()
        await self._drafted(principal, slug, "published", None)
        return await self.get(principal, slug)

    async def rollback(self, principal: Principal, slug: str, number: int) -> MapInfo:
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.publish")
            archived = await self._archived(session, site, number)
            version = _Version.of(archived)
        build = await self._build(version)
        await self._check_unique(version.map_id, build)
        async with self._sessions.begin() as session:
            site = await self._map(session, principal, slug, "map.publish")
            archived = await self._archived(session, site, number)
            self._record(archived, build)
            await self._switch_published(session, site, archived)
            self._audit(session, principal, "map.rollback", site.id, {"version": number})
        await self._notify()
        return await self.get(principal, slug)

    async def _archived(self, session: AsyncSession, site: Map, number: int) -> MapVersion:
        version = await session.scalar(
            select(MapVersion).where(MapVersion.map_id == site.id, MapVersion.number == number)
        )
        if version is None or version.status != "archived":
            raise ConflictError(f"version {number} is not an archived version of this map")
        return version

    # --- scenes --------------------------------------------------------------------------------

    async def scene(
        self, principal: Principal | None, slug: str, floor: str, *, draft: bool = False
    ) -> FloorScene:
        """A floor scene. `principal=None` is for callers that checked access themselves
        (share links, which only ever see published versions)."""
        async with self._sessions.begin() as session:
            version = _Version.of(await self._version_for_scene(session, principal, slug, draft))
        return await self._cached_scene(version, floor)

    async def glb(
        self, principal: Principal | None, slug: str, floor: str, *, draft: bool = False
    ) -> bytes:
        async with self._sessions.begin() as session:
            version = _Version.of(await self._version_for_scene(session, principal, slug, draft))
        if floor not in _floors(version.manifest):
            raise NotFoundError(f"unknown floor {floor!r}")
        data = None
        if version.source_hash is not None:
            data = await self.cache.glb(version.source_hash, floor)
        if data is None:  # not built yet, or its cache was lost
            build = await self._build(version)
            data = build.floors[floor].glb or await self.cache.glb(build.source_hash, floor)
        if data is None:
            raise NotFoundError(f"no 3D scene for floor {floor!r}")
        return data

    # --- for the runtime ---------------------------------------------------------------------

    async def published_zones(self) -> list[Zone]:
        """Zones of every published version (rebuilding a scene whose cache was lost)."""
        zones: list[Zone] = []
        async with self._sessions() as session:
            versions = [_Version.of(v) for v in await self._published_versions(session)]
        for version in versions:
            zones.extend(await self._zones_of(version))
        return zones

    async def _zone_ids(self, versions: Collection[_Version]) -> set[str]:
        """The ids of the published versions' zones."""
        return {zone.id for version in versions for zone in await self._zones_of(version)}

    async def _zones_of(self, version: _Version) -> list[Zone]:
        """A published version's zones: from its build by this FloorMesh; after an upgrade,
        while it builds again in the background, from an earlier FloorMesh's (its report,
        or its scenes when it kept none)."""
        identity, _ = await self._identity(version)
        report = await self.cache.report(identity)
        if report is not None:
            return report.zones
        earlier = await self._earlier(version)
        if earlier is not None and version.source_hash is not None:
            kept = await earlier.report(version.source_hash)
            if kept is not None:
                self._rebuild_later(version)
                return kept.zones
            zones: list[Zone] = []
            for floor in _floors(version.manifest):
                data = await earlier.scene_json(version.source_hash, floor)
                if data is None or not data.startswith(_CONTRACT):
                    break
                scene = await asyncio.to_thread(FloorScene.model_validate_json, data)
                zones.extend(zones_of(scene))
            else:
                self._rebuild_later(version)
                return zones
        return (await self._build(version)).zones

    async def _earlier(self, version: _Version) -> SceneCache | None:
        """Where an earlier FloorMesh stored a published version's build, if it did."""
        if version.status != "published" or version.source_hash is None:
            return None
        return await self.cache.earlier(version.source_hash)

    def _rebuild_later(self, version: _Version) -> None:
        """Build a published version again, in the background, in the jobs' queue; tell
        the listeners once those queued so are built (zones and floors are read again
        once, not after each of a dozen maps)."""
        if version.id in self._rebuilds:
            return

        async def rebuilt() -> None:
            try:
                await self._build(version)
            except Exception:
                log.exception("published map not built again", version=version.number)
            else:
                log.info("published map built again", version=version.number)
            if all(task is mine or task.done() for task in self._rebuilds.values()):
                await self._notify()

        task = mine = asyncio.ensure_future(rebuilt())
        self._rebuilds[version.id] = task
        task.add_done_callback(lambda _: self._rebuilds.pop(version.id, None))

    async def floor_maps(self) -> dict[str, str]:
        """Floor id → slug of the published map it belongs to."""
        return {floor: slug for floor, (slug, _) in (await self.published_floors()).items()}

    async def published_floors(self) -> dict[str, tuple[str, float]]:
        """Floor id → slug of the published map it belongs to, and its elevation (metres)."""
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(Map.slug, MapVersion.manifest)
                    .join(MapVersion, MapVersion.id == Map.published_version_id)
                    .where(Map.workspace_id == self.workspace_id)
                )
            ).all()
        return {
            str(floor["id"]): (slug, _elevation(floor))
            for slug, manifest in rows
            for floor in manifest.get("floors", ())
            if isinstance(floor, dict)
        }

    async def published_manifests(self) -> dict[str, SiteManifest]:
        """Slug → the manifest of the map's published version: how its people and vehicles
        get about (ADR-0066), among the rest."""
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(Map.slug, MapVersion.manifest)
                    .join(MapVersion, MapVersion.id == Map.published_version_id)
                    .where(Map.workspace_id == self.workspace_id)
                )
            ).all()
        found: dict[str, SiteManifest] = {}
        for slug, manifest in rows:
            try:
                found[slug] = SiteManifest.model_validate(manifest)
            except ValueError:
                log.warning("a published manifest no longer reads", map=slug)
        return found

    async def published_versions(self) -> dict[str, uuid.UUID | None]:
        """Map slug → id of its published version (`None` while it has none)."""
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(Map.slug, Map.published_version_id).where(
                        Map.workspace_id == self.workspace_id
                    )
                )
            ).all()
        return {slug: version for slug, version in rows}

    async def seed_directory(
        self, principal: Principal, root: Path, *, title: str, visibility: str = "workspace"
    ) -> bool:
        """Create and publish a map from a site directory, unless it already exists."""
        manifest, files = load_site_directory(root)
        async with self._sessions() as session:
            exists = await session.scalar(
                select(func.count())
                .select_from(Map)
                .where(Map.workspace_id == self.workspace_id, Map.slug == manifest.site)
            )
        if exists:
            return False
        await self.create(
            principal,
            MapCreate(slug=manifest.site, title=title, visibility=visibility),  # type: ignore[arg-type]
        )
        for path, data in files.items():
            content_type = "image/svg+xml" if path.endswith(".svg") else "application/octet-stream"
            await self.put_file(principal, manifest.site, path, data, content_type)
        await self.set_manifest(principal, manifest.site, manifest.model_dump(mode="json"))
        await self.publish(principal, manifest.site)
        log.info("seeded map", map=manifest.site, files=len(files))
        return True

    # --- internals ---------------------------------------------------------------------

    async def _map(
        self, session: AsyncSession, principal: Principal | None, slug: str, action: Action
    ) -> Map:
        site = await session.scalar(
            select(Map).where(Map.workspace_id == self.workspace_id, Map.slug == slug)
        )
        if site is None:
            raise NotFoundError(f"unknown map {slug!r}")
        if principal is None:
            return site
        resource = Resource("map", site.id, site.visibility)  # type: ignore[arg-type]
        if access_to(principal, resource) is Access.NONE:
            raise NotFoundError(f"unknown map {slug!r}")
        if not can(principal, action, resource):
            raise ForbiddenError(f"{action} needs more access to map {slug!r}")
        return site

    async def _info(self, session: AsyncSession, site: Map, principal: Principal) -> MapInfo:
        access = access_to(principal, Resource("map", site.id, site.visibility))  # type: ignore[arg-type]
        published = (
            await session.get(MapVersion, site.published_version_id)
            if site.published_version_id is not None
            else None
        )
        draft = await self._current_draft(session, site) if access >= Access.WRITE else None
        return MapInfo(
            id=site.id,
            slug=site.slug,
            title=site.title,
            visibility=site.visibility,  # type: ignore[arg-type]
            access=access_label(access),
            published=_version_info(published) if published is not None else None,
            draft=_version_info(draft) if draft is not None else None,
            created_at=site.created_at,
            updated_at=site.updated_at,
        )

    @staticmethod
    async def _current_draft(session: AsyncSession, site: Map) -> MapVersion | None:
        return await session.scalar(
            select(MapVersion).where(MapVersion.map_id == site.id, MapVersion.status == "draft")
        )

    async def _ensure_draft(self, session: AsyncSession, site: Map) -> MapVersion:
        draft = await self._current_draft(session, site)
        if draft is not None:
            return draft
        # Two requests may both find none (a page reading the draft and its preview right
        # after a publication): the map's row, locked, lets one make it and the other find it.
        await session.execute(select(Map.id).where(Map.id == site.id).with_for_update())
        draft = await self._current_draft(session, site)
        if draft is not None:
            return draft
        number = await session.scalar(
            select(func.coalesce(func.max(MapVersion.number), 0)).where(
                MapVersion.map_id == site.id
            )
        )
        published = (
            await session.get(MapVersion, site.published_version_id)
            if site.published_version_id is not None
            else None
        )
        draft = MapVersion(
            map_id=site.id,
            number=(number or 0) + 1,
            status="draft",
            revision=1,
            manifest=dict(published.manifest) if published is not None else {},
            source_hash=published.source_hash if published is not None else None,
            build_warnings=list(published.build_warnings) if published is not None else [],
        )
        session.add(draft)
        await session.flush()
        if published is not None:
            for row in (
                await session.scalars(select(MapFile).where(MapFile.version_id == published.id))
            ).all():
                session.add(
                    MapFile(
                        version_id=draft.id,
                        path=row.path,
                        asset_key=row.asset_key,
                        sha256=row.sha256,
                        size=row.size,
                        content_type=row.content_type,
                    )
                )
            await session.flush()
        return draft

    @staticmethod
    async def _edit(session: AsyncSession, draft: MapVersion, if_match: str | None) -> None:
        """Count one more edit of the draft, refusing it if `if_match` is not the current ETag.

        The check and the increment are one conditional UPDATE, so of two editors
        saving at once, the second gets 412 even if both read the same ETag.
        """
        if if_match is not None and if_match != draft_etag(draft):
            raise StaleRevisionError(
                "the draft changed since you loaded it: reload it before saving"
            )
        statement = update(MapVersion).where(MapVersion.id == draft.id)
        if if_match is not None:
            statement = statement.where(MapVersion.revision == draft.revision)
        revision = await session.scalar(
            statement.values(revision=MapVersion.revision + 1).returning(MapVersion.revision)
        )
        if revision is None:
            raise StaleRevisionError(
                "the draft changed since you loaded it: reload it before saving"
            )
        set_committed_value(draft, "revision", revision)

    async def _store_file(
        self,
        session: AsyncSession,
        principal: Principal,
        site: Map,
        draft: MapVersion,
        path: str,
        data: bytes,
        content_type: str,
        *,
        audited: bool = True,
    ) -> None:
        """`audited=False` for a change audited as a whole by its caller."""
        if len(data) > self.max_file_size:
            raise TooLargeError(f"files are limited to {self.max_file_size // (1024 * 1024)} MiB")
        digest = hashlib.sha256(data).hexdigest()
        key = f"maps/{site.id}/files/{digest}"
        if not await self._assets.exists(key):
            await self._assets.put(key, data, content_type)
        existing = await session.get(MapFile, (draft.id, path))
        if existing is not None:
            await session.delete(existing)
            await session.flush()
        session.add(
            MapFile(
                version_id=draft.id,
                path=path,
                asset_key=key,
                sha256=digest,
                size=len(data),
                content_type=content_type[:128],
            )
        )
        draft.source_hash = None
        if audited:
            self._audit(
                session, principal, "map.file_put", site.id, {"path": path, "sha256": digest}
            )
        await session.flush()

    @staticmethod
    def _floor_spec(draft: MapVersion, floor: str) -> FloorSpec:
        if not draft.manifest:
            raise InvalidError("the draft has no site manifest yet")
        manifest = SiteManifest.model_validate(draft.manifest)
        spec = next((f for f in manifest.floors if f.id == floor), None)
        if spec is None:
            raise NotFoundError(f"the draft has no floor {floor!r}")
        return spec

    async def _draft_info(self, session: AsyncSession, draft: MapVersion) -> DraftInfo:
        files = (
            await session.scalars(
                select(MapFile).where(MapFile.version_id == draft.id).order_by(MapFile.path)
            )
        ).all()
        return DraftInfo(
            version=_version_info(draft),
            manifest=draft.manifest or None,
            files=tuple(
                MapFileInfo(path=f.path, size=f.size, sha256=f.sha256, content_type=f.content_type)
                for f in files
            ),
            etag=draft_etag(draft),
        )

    async def _build(self, version: _Version) -> BuiltSite:
        """`version` built (by whoever asks for the same while it builds) and its scenes
        stored, outside any transaction; what it is built from is noted on the version
        unless the version changed meanwhile."""
        identity, rows = await self._identity(version)  # an empty manifest is refused here
        manifest = SiteManifest.model_validate(version.manifest)

        async def built() -> BuiltSite:
            async with self._job(version.status, map=manifest.site, version=version.number):
                with phase("files"):
                    files = {row.path: await self._assets.get(row.asset_key) for row in rows}
                try:
                    build = await self.jobs.run(build_site, *self._for_job(), manifest, files)
                except (SiteBuildError, SourceImportError, JobError) as error:
                    raise InvalidError(f"the map cannot be built: {error}") from None
                with phase("store"):
                    await self.cache.store_built(build)
            return build

        # Built before (a check before a publication, an upgrade back): its report is kept.
        build = await self.cache.report(identity)
        if build is None:
            build = await self._once(f"build:{identity}", built)
        async with self._sessions.begin() as session:
            current = await session.get(MapVersion, version.id)
            if current is not None and version.unchanged(current):
                self._record(current, build)
        return build

    async def _identity(self, version: _Version) -> tuple[str, list[MapFile]]:
        """What a build of `version` by this FloorMesh is known by (its source hash, from
        the files' digests), and its files."""
        if not version.manifest:
            raise InvalidError("the draft has no site manifest yet")
        manifest = SiteManifest.model_validate(version.manifest)
        async with self._sessions() as session:
            rows = list(
                (
                    await session.scalars(select(MapFile).where(MapFile.version_id == version.id))
                ).all()
            )
        return source_hash_of(manifest, {row.path: bytes.fromhex(row.sha256) for row in rows}), rows

    @staticmethod
    def _record(version: MapVersion, build: BuiltSite) -> None:
        version.source_hash = build.source_hash
        version.build_warnings = build.warnings

    async def _check_unique(self, map_id: uuid.UUID, build: BuiltSite) -> None:
        """Ids other maps use, and location codes given twice (ADR-0040), stop publishing;
        the site's warnings (an opening id taken, floors left apart) do not."""
        errors = [issue for issue in build.codes if issue.severity == "error"]
        clashes = errors + await self._clashes(map_id, build)
        if clashes:
            raise ConflictError(clashes[0].message)

    async def _clashes(self, map_id: uuid.UUID, build: BuiltSite) -> list[Issue]:
        """Floor and zone ids other published maps already use (ids are unique across maps)."""
        floors = set(build.floors)
        zones = {zone.id: zone.floor for zone in build.zones}
        issues: list[Issue] = []
        async with self._sessions() as session:
            others = [
                (
                    await session.scalar(select(Map.slug).where(Map.id == other.map_id)),
                    _Version.of(other),
                )
                for other in await self._published_versions(session, exclude=map_id)
            ]
        for other_slug, other in others:
            for floor in sorted(floors & set(_floors(other.manifest))):
                issues.append(
                    Issue.said(
                        CHECKS.say("check.floorTaken", floor=floor, map=other_slug),
                        code="floor-taken",
                        severity="error",
                        floor=floor,
                    )
                )
            taken = {zone.id for zone in await self._zones_of(other)}
            for zone in sorted(set(zones) & taken):
                issues.append(
                    Issue.said(
                        CHECKS.say("check.zoneTaken", zone=zone, map=other_slug),
                        code="zone-taken",
                        severity="error",
                        floor=zones[zone],
                        ids=(zone,),
                    )
                )
        return issues

    async def _switch_published(
        self, session: AsyncSession, site: Map, version: MapVersion
    ) -> None:
        if site.published_version_id is not None and site.published_version_id != version.id:
            previous = await session.get(MapVersion, site.published_version_id)
            if previous is not None:
                previous.status = "archived"
        await session.flush()  # the single-draft index must not see two drafts meanwhile
        version.status = "published"
        version.published_at = self._clock()
        site.published_version_id = version.id

    async def _published_versions(
        self, session: AsyncSession, *, exclude: uuid.UUID | None = None
    ) -> list[MapVersion]:
        statement = (
            select(MapVersion)
            .join(Map, Map.published_version_id == MapVersion.id)
            .where(Map.workspace_id == self.workspace_id)
            .order_by(Map.slug)
        )
        if exclude is not None:
            statement = statement.where(Map.id != exclude)
        return list((await session.scalars(statement)).all())

    async def _version_for_scene(
        self, session: AsyncSession, principal: Principal | None, slug: str, draft: bool
    ) -> MapVersion:
        site = await self._map(session, principal, slug, "map.edit" if draft else "map.read")
        if draft:
            version = await self._current_draft(session, site)
            if version is None:
                raise NotFoundError("the map has no draft")
            return version
        if site.published_version_id is None:
            raise NotFoundError(f"map {slug!r} is not published yet")
        version = await session.get(MapVersion, site.published_version_id)
        if version is None:  # pragma: no cover - guarded by the foreign key
            raise NotFoundError(f"map {slug!r} is not published yet")
        return version

    async def _cached_scene(self, version: _Version, floor: str) -> FloorScene:
        """A floor's scene for the backend's own use: read once, in a thread, and kept
        (`KEPT_SCENES`); built first if it was not."""
        if floor not in _floors(version.manifest):
            raise NotFoundError(f"unknown floor {floor!r}")
        source_hash = version.source_hash or (await self._build(version)).source_hash
        key = (source_hash, floor)
        task = self._read.get(key)
        if task is not None:
            self._read.move_to_end(key)
        else:
            task = asyncio.ensure_future(self._read_scene(version, source_hash, floor))
            self._read[key] = task
            while len(self._read) > KEPT_SCENES:
                self._read.popitem(last=False)
        try:
            return await asyncio.shield(task)
        except Exception:
            if self._read.get(key) is task:
                del self._read[key]
            raise

    async def _read_scene(self, version: _Version, source_hash: str, floor: str) -> FloorScene:
        data = await self.cache.scene_json(source_hash, floor)
        if data is None and (earlier := await self._earlier(version)) is not None:
            # After an upgrade: an earlier FloorMesh's scene, while this one builds it again.
            kept = await earlier.scene_json(source_hash, floor)
            if kept is not None and kept.startswith(_CONTRACT):
                self._rebuild_later(version)
                data = kept
        if data is None:  # not built by this pipeline, or its store was lost
            build = await self._build(version)
            data = build.floors[floor].scene_json or await self.cache.scene_json(
                build.source_hash, floor
            )
        if data is None:  # pragma: no cover - a report is stored after its scenes
            raise NotFoundError(f"the scene of floor {floor!r} is missing from the store")
        return await asyncio.to_thread(FloorScene.model_validate_json, data)

    async def stored_scene(
        self,
        principal: Principal | None,
        slug: str,
        floor: str,
        *,
        draft: bool = False,
        gz: bool = False,
        unless: str | None = None,
    ) -> StoredScene:
        """A floor's scene as stored, for a response, built first if it was not: gzipped
        when `gz`, no bytes when `unless` is its ETag. `principal=None` as for `scene`."""
        async with self._sessions.begin() as session:
            version = _Version.of(await self._version_for_scene(session, principal, slug, draft))
        if floor not in _floors(version.manifest):
            raise NotFoundError(f"unknown floor {floor!r}")
        if version.source_hash is not None:
            found = await self._stored(version.source_hash, floor, gz=gz, unless=unless)
            if found is None and (earlier := await self._earlier(version)) is not None:
                # After an upgrade: an earlier FloorMesh's scene, while this one builds again.
                found = await self._stored(
                    version.source_hash, floor, gz=gz, unless=unless, store=earlier
                )
                if found is not None:
                    self._rebuild_later(version)
            if found is not None:
                return found
        build = await self._build(version)
        found = await self._stored(build.source_hash, floor, gz=gz, unless=unless)
        if found is None:  # pragma: no cover - a report is stored after its scenes
            raise NotFoundError(f"the scene of floor {floor!r} is missing from the store")
        return found

    async def _stored(
        self,
        source_hash: str,
        floor: str,
        *,
        gz: bool,
        unless: str | None,
        store: SceneCache | None = None,
    ) -> StoredScene | None:
        """The scene as `store` (this FloorMesh's by default) keeps it; an earlier
        FloorMesh's only when its clients read it (the same contract)."""
        cache = store or self.cache
        etag = f'"{source_hash}-{floor}"'
        if store is None and unless == etag:
            return StoredScene(etag, None)
        zipped = await cache.scene_json(source_hash, floor, gz=True) if gz else None
        if zipped is not None and (store is None or _readable(zipped, zipped=True)):
            return StoredScene(etag, None if unless == etag else zipped, "gzip")
        data = await cache.scene_json(source_hash, floor)
        if data is None or (store is not None and not _readable(data, zipped=False)):
            return None
        return StoredScene(etag, None if unless == etag else data)

    async def _notify(self) -> None:
        for listener in self._listeners:
            await listener()

    def _audit(
        self,
        session: AsyncSession,
        principal: Principal,
        action: str,
        map_id: uuid.UUID,
        details: dict[str, Any] | None = None,
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type="map",
            resource_id=map_id,
            details=details,
        )


def _readable(scene: bytes, *, zipped: bool) -> bool:
    """Whether a stored scene is of this FloorMesh's contract, from its first bytes."""
    head = zlib.decompressobj(wbits=31).decompress(scene[:1024], 64) if zipped else scene[:64]
    return head.startswith(_CONTRACT)


def _changed_sketch(sketch: SketchDocument, edit: FloorEdit) -> SketchDocument:
    """The sketch with `edit`'s features in place of those of the same id, or at its end,
    and without those it removes; an id to remove that it does not hold is an error."""
    held = {f.properties.id for f in sketch.features}
    unknown = sorted(set(edit.remove) - held)
    if unknown:
        raise NotFoundError(f"the sketch has no feature {', '.join(map(repr, unknown))}")
    replacing = {f.properties.id: f for f in edit.upsert}
    features = [
        replacing.pop(f.properties.id, f)
        for f in sketch.features
        if f.properties.id not in edit.remove
    ]
    features.extend(replacing.values())
    try:
        return SketchDocument.model_validate({"features": [f.model_dump() for f in features]})
    except ValidationError as error:
        raise InvalidError(f"invalid sketch: {describe_errors(error)}") from None


def _sketch_diff(
    before: SketchDocument, after: SketchDocument
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Ids of the features added, changed and removed between two sketches."""
    old = {f.properties.id: f for f in before.features if f.properties.id}
    new = {f.properties.id: f for f in after.features if f.properties.id}
    added = tuple(i for i in new if i not in old)
    changed = tuple(i for i in new if i in old and new[i] != old[i])
    removed = tuple(i for i in old if i not in new)
    return added, changed, removed

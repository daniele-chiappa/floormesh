"""Heavy work on drawings in processes of their own (iteration 17, ADR-0061).

Analysing, estimating and building a plant's CAD plan takes a minute and a gigabyte or
two. In a thread it could be neither stopped nor kept within bounds, it held Python's lock
against the event loop that serves every live view, and the memory it took stayed with the
backend. Each job now runs in a process of its own, used once: one is always ready, so a
job does not wait for Python to start, and the next gets ready as a job begins. A job past
its time is killed, one past its memory fails; either way the backend says so and goes on,
and what the job took goes back to the system with its process.

What a build gives back crosses as bytes: each floor's scene as the JSON it is stored as,
and what the backend reads of it without the scene (zones, what checks find, primitives
by kind), so that the backend does not parse a scene it only stores and serves.
"""

import asyncio
import gzip
import multiprocessing
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from multiprocessing.context import SpawnContext, SpawnProcess
from typing import Any, Final

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.core.zones import Zone
from floormesh.mapping.analysis import DrawingAnalysis, DrawingEstimate, analyse, estimate
from floormesh.mapping.builder import FloorBuild, SitePipeline
from floormesh.mapping.checks import (
    Issue,
    code_issues,
    floor_issues,
    opening_issues,
    scene_issues,
    vehicle_issues,
)
from floormesh.mapping.gltf import scene_to_glb
from floormesh.mapping.importers.dwg import convert_to_dxf
from floormesh.mapping.manifest import SiteManifest, SourceSpec
from floormesh.mapping.phases import record
from floormesh.mapping.profiles import vehicles
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.worker import serve

KILLED_WITHIN: Final = 5.0
"""Seconds a job's process has to end once killed."""

STARTING_WITHIN: Final = 120.0
"""Seconds a job's process has to start (Python, FloorMesh and its plugins loaded): a job's
time counts from when it is ready."""


@dataclass(frozen=True, slots=True)
class JobLimits:
    seconds: float = 600.0
    """How long a job may take."""

    memory_mb: int = 4096
    """The memory a job's process may take; 0 sets no limit. A real plant's whole drawing,
    every layer drawn as it is (850,000 primitives), took 2.95 GB (2026-10-20)."""

    workers: int = 1
    """Jobs at once, each in a process of its own; the others wait their turn. 0 runs them
    in this process, in a thread, unbounded: for tests."""


class JobError(RuntimeError):
    """A job did not finish: it ran out of time or memory, or its process ended."""


# --- what jobs give back ------------------------------------------------------------------


@dataclass(slots=True)
class BuiltFloor:
    """A floor as a job built it: its scene as JSON, what the build tells, and what the
    backend reads of it without the scene. Read back from the store (`SceneCache.report`),
    it comes without its scene's bytes, which stay there."""

    scene_json: bytes | None
    zones: list[Zone]
    kinds: dict[str, int]
    """Primitives by kind."""

    warnings: list[str] = field(default_factory=list)
    warning_phrases: list[Phrase | None] = field(default_factory=list)
    """Each of `warnings` as a phrase, when its generator gave one (ADR-0074); a report
    stored before has none."""

    layers: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    sources: dict[str, tuple[str, ...]] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    """What `scene_issues` finds with the manifest's checks and vehicles."""

    codes: list[Issue] = field(default_factory=list)
    """What `code_issues` finds on this floor alone."""

    glb: bytes | None = None
    scene_gz: bytes | None = None
    """The scene's JSON gzipped, as clients take it: compressed once, served many times."""


@dataclass(slots=True)
class BuiltSite:
    site: str
    source_hash: str
    floors: dict[str, BuiltFloor]
    codes: list[Issue] = field(default_factory=list)
    """What `code_issues`, `opening_issues`, `floor_issues` and `vehicle_issues` find
    across the floors."""

    @property
    def zones(self) -> list[Zone]:
        return [zone for floor in self.floors.values() for zone in floor.zones]

    @property
    def warnings(self) -> list[str]:
        return [f"{floor_id}: {w}" for floor_id, b in self.floors.items() for w in b.warnings]


def built(floor: FloorBuild, manifest: SiteManifest, *, stored: bool = False) -> BuiltFloor:
    """What a job gives back of a floor; `stored`, as the store keeps it: with its glTF and
    its JSON gzipped too."""
    scene = floor.scene
    scene_json = FloorScene.__pydantic_serializer__.to_json(scene)  # bytes, no str first
    return BuiltFloor(
        scene_json=scene_json,
        zones=floor.zones,
        kinds=dict(sorted(Counter(p.kind for p in scene.primitives).items())),
        warnings=[str(w) for w in floor.warnings],
        warning_phrases=[phrase_of(w) for w in floor.warnings],
        layers=floor.layers,
        skipped=floor.skipped,
        sources=floor.sources,
        issues=scene_issues(scene, manifest.checks, vehicles(manifest)),
        codes=code_issues({scene.floor.id: scene}),
        glb=scene_to_glb(scene) if stored else None,
        scene_gz=gzip.compress(scene_json, compresslevel=6, mtime=0) if stored else None,
    )


# --- the jobs -----------------------------------------------------------------------------

_pipeline: SitePipeline | None = None
"""A job's process's own, plugins discovered once."""


def prepared() -> None:
    """A job's process, ready: its plugins discovered before its job comes."""
    _pipeline_for(None, None)


def _pipeline_for(pipeline: SitePipeline | None, widgets: Collection[str] | None) -> SitePipeline:
    global _pipeline
    if pipeline is not None:
        return pipeline
    if _pipeline is None:
        _pipeline = SitePipeline()
    _pipeline.widgets = (lambda: widgets) if widgets is not None else None
    return _pipeline


def analyse_drawing(data: bytes, path: str) -> DrawingAnalysis:
    """What a DXF or DWG file holds (ADR-0057)."""
    if path.lower().endswith(".dwg"):
        data, _ = convert_to_dxf(data, path)
    return analyse(data, path)


def estimate_source(
    pipeline: SitePipeline | None, source: SourceSpec, data: bytes
) -> DrawingEstimate:
    return estimate(source, data, _pipeline_for(pipeline, None))


def build_site(
    pipeline: SitePipeline | None,
    widgets: Collection[str] | None,
    manifest: SiteManifest,
    files: Mapping[str, bytes],
) -> BuiltSite:
    build = _pipeline_for(pipeline, widgets).build(manifest, files)
    scenes = {floor_id: floor.scene for floor_id, floor in build.floors.items()}
    return BuiltSite(
        site=build.site,
        source_hash=build.source_hash,
        floors={
            floor_id: built(floor, manifest, stored=True)
            for floor_id, floor in build.floors.items()
        },
        codes=[
            *code_issues(scenes),
            *opening_issues(scenes),
            *floor_issues(scenes),
            *vehicle_issues(scenes, manifest),
        ],
    )


def build_floor(
    pipeline: SitePipeline | None,
    widgets: Collection[str] | None,
    manifest: SiteManifest,
    floor: str,
    files: Mapping[str, bytes],
) -> BuiltFloor:
    return built(_pipeline_for(pipeline, widgets).build_floor(manifest, floor, files), manifest)


# --- running them -------------------------------------------------------------------------


class Jobs:
    """Runs jobs within `limits`, each in a process of its own (`workers` past 0)."""

    def __init__(self, limits: JobLimits | None = None) -> None:
        self.limits = limits or JobLimits()
        self._context = multiprocessing.get_context("spawn")
        self._turns = asyncio.Semaphore(max(1, self.limits.workers))
        self._ready: list[_Process] = []
        self._closed = False
        self.running = 0
        self.waiting = 0
        """Jobs running and waiting their turn, for those who wait to be told."""

    @property
    def in_processes(self) -> bool:
        return self.limits.workers > 0

    def prepare(self) -> None:
        """Have a process ready for the first job (at start)."""
        if self.in_processes and not self._ready and not self._closed:
            self._ready.append(_Process(self._context, self.limits.memory_mb))

    async def run[T](self, job: Callable[..., T], *args: Any) -> T:
        """`job(*args)`, its phases told to the current `timing`. Raises what the job
        raised, or `JobError`."""
        if not self.in_processes:
            return await asyncio.to_thread(job, *args)
        self.waiting += 1
        try:
            await self._turns.acquire()
        finally:
            self.waiting -= 1
        self.running += 1
        try:
            process = (
                self._ready.pop() if self._ready else _Process(self._context, self.limits.memory_mb)
            )
            if not self._closed and len(self._ready) < self.limits.workers:
                self._ready.append(_Process(self._context, self.limits.memory_mb))
            try:
                outcome, value, phases = await asyncio.to_thread(
                    process.run, job, args, self.limits
                )
            finally:
                process.close()
        finally:
            self.running -= 1
            self._turns.release()
        record(phases)
        if outcome != "done":
            raise value
        return value  # type: ignore[no-any-return]

    async def close(self) -> None:
        self._closed = True
        for process in self._ready:
            process.close()
        self._ready.clear()


class _Process:
    """A process ready for one job."""

    def __init__(self, context: SpawnContext, memory_mb: int) -> None:
        self._connection, child = context.Pipe()
        self._process: SpawnProcess = context.Process(
            target=serve, args=(child, memory_mb), daemon=True, name="floormesh-map-job"
        )
        self._process.start()
        child.close()

    def run(
        self, job: Callable[..., Any], args: tuple[Any, ...], limits: JobLimits
    ) -> tuple[str, Any, dict[str, float]]:
        """Blocking: hand the job over and wait for its answer, killing it past its time."""
        try:
            if not self._connection.poll(STARTING_WITHIN):
                self._kill()
                return "failed", JobError("the job's process did not start"), {}
            self._connection.recv()  # ready
            self._connection.send((job, args))
            if not self._connection.poll(limits.seconds):
                self._kill()
                return "failed", JobError(f"the job took longer than {limits.seconds:g} s"), {}
            answer: tuple[str, Any, dict[str, float]] = self._connection.recv()
        except (EOFError, BrokenPipeError, ConnectionResetError):
            self._process.join(KILLED_WITHIN)
            code = self._process.exitcode
            return "failed", JobError(f"the job's process ended ({_ended(code)})"), {}
        return answer

    def _kill(self) -> None:
        self._process.kill()
        self._process.join(KILLED_WITHIN)

    def close(self) -> None:
        self._connection.close()
        if self._process.is_alive():
            self._kill()
        else:
            self._process.join(KILLED_WITHIN)
        self._process.close()


def _ended(code: int | None) -> str:
    if code is None:
        return "still running"
    if code == -9:
        return "killed, maybe for want of memory"
    return f"signal {-code}" if code < 0 else f"exit code {code}"

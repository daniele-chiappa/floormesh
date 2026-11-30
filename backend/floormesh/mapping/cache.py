"""Generated scenes stored in the asset storage, keyed by the build's source hash and the
pipeline that built them; with each build, its report: what the backend reads of its
floors without their scenes (zones, issues, primitives by kind), so that a build done once
is not done again (iteration 17)."""

import asyncio
import dataclasses
import hashlib
from typing import Final

from pydantic import TypeAdapter

from floormesh.mapping.builder import SiteBuild, pipeline_fingerprint
from floormesh.mapping.gltf import scene_to_glb
from floormesh.mapping.jobs import BuiltSite
from floormesh.mapping.scene import FloorScene
from floormesh.storage.assets import AssetNotFoundError, AssetStorage

_REPORTS: Final = TypeAdapter(BuiltSite)


class SceneCache:
    def __init__(
        self, assets: AssetStorage, *, pipeline: str | None = None, key: str | None = None
    ) -> None:
        self._assets = assets
        fingerprint = pipeline if pipeline is not None else pipeline_fingerprint()
        self._pipeline = key or hashlib.sha256(fingerprint.encode()).hexdigest()[:16]
        """A version's stored source hash outlives an upgrade: what built its scenes is in
        the key too, so that a new FloorMesh or plugin misses them and builds them again."""

    async def earlier(self, source_hash: str) -> "SceneCache | None":
        """The store of an earlier pipeline (FloorMesh before an upgrade) that built
        `source_hash`, or `None`: what to serve while this one builds it again."""
        prefix = f"scenes/{source_hash}/"
        pipelines = {key[len(prefix) :].split("/", 1)[0] for key in await self._assets.keys(prefix)}
        pipelines.discard(self._pipeline)
        return SceneCache(self._assets, key=max(pipelines)) if pipelines else None

    def key(self, source_hash: str, floor: str, extension: str) -> str:
        return f"scenes/{source_hash}/{self._pipeline}/{floor}.{extension}"

    def _report_key(self, source_hash: str) -> str:
        return f"scenes/{source_hash}/{self._pipeline}/report.json"

    async def store(self, build: SiteBuild, *, glb: bool = True) -> None:
        for floor_id, floor in build.floors.items():
            await self._assets.put(
                self.key(build.source_hash, floor_id, "json"),
                floor.scene.model_dump_json().encode(),
                "application/json",
            )
            if glb:
                await self._assets.put(
                    self.key(build.source_hash, floor_id, "glb"),
                    scene_to_glb(floor.scene),
                    "model/gltf-binary",
                )

    async def store_built(self, build: BuiltSite) -> None:
        """A build from a job's process (ADR-0061): its scenes already JSON and glTF, and
        its report last, which says they are all there."""
        for floor_id, floor in build.floors.items():
            if floor.scene_json is not None:
                await self._assets.put(
                    self.key(build.source_hash, floor_id, "json"),
                    floor.scene_json,
                    "application/json",
                )
            if floor.scene_gz is not None:
                await self._assets.put(
                    self.key(build.source_hash, floor_id, "json.gz"),
                    floor.scene_gz,
                    "application/gzip",
                )
            if floor.glb is not None:
                await self._assets.put(
                    self.key(build.source_hash, floor_id, "glb"), floor.glb, "model/gltf-binary"
                )
        report = dataclasses.replace(
            build,
            floors={
                floor_id: dataclasses.replace(floor, scene_json=None, glb=None, scene_gz=None)
                for floor_id, floor in build.floors.items()
            },
        )
        await self._assets.put(
            self._report_key(build.source_hash), _REPORTS.dump_json(report), "application/json"
        )

    async def report(self, source_hash: str) -> BuiltSite | None:
        """The build of `source_hash`, done before by this pipeline: its floors without their
        scenes' bytes. `None` when it was not."""
        try:
            data = await self._assets.get(self._report_key(source_hash))
        except AssetNotFoundError:
            return None
        return await asyncio.to_thread(_REPORTS.validate_json, data)

    async def scene_json(self, source_hash: str, floor: str, *, gz: bool = False) -> bytes | None:
        """A floor's scene as stored; `gz`, gzipped (`None` for scenes stored before 0.8)."""
        try:
            return await self._assets.get(self.key(source_hash, floor, "json.gz" if gz else "json"))
        except AssetNotFoundError:
            return None

    async def scene(self, source_hash: str, floor: str) -> FloorScene | None:
        try:
            data = await self._assets.get(self.key(source_hash, floor, "json"))
        except AssetNotFoundError:
            return None
        # In a thread: a plant's scene is hundreds of megabytes.
        return await asyncio.to_thread(FloorScene.model_validate_json, data)

    async def glb(self, source_hash: str, floor: str) -> bytes | None:
        try:
            return await self._assets.get(self.key(source_hash, floor, "glb"))
        except AssetNotFoundError:
            return None

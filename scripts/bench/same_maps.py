"""Whether every published map of an instance builds as it did with the DXF importer of
0.7.0 (iteration 17): the same primitives, with the same ids, in the same order. It reads
the maps from the database and the asset storage the backend's settings name, builds each
twice in this process, and writes nothing. Maps are told by number, never by name:

    docker compose exec -T backend uv run python ../scripts/bench/same_maps.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.importers import ImporterRegistry
from floormesh.mapping.manifest import SiteManifest
from floormesh.settings import Settings
from floormesh.storage.assets import create_asset_storage
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.tables import Map, MapFile, MapVersion
from sqlalchemy import select
from tests.mapping.dxf_reference import ReferenceDxfImporter
from tests.mapping.oracle import scene_differences


async def main() -> int:
    settings = Settings()
    if settings.database_url is None:
        print("no database configured", file=sys.stderr)
        return 2
    engine = create_engine(settings.database_url.get_secret_value())
    assets = create_asset_storage(settings)
    await assets.open()
    reference = ImporterRegistry.discover()
    reference.register(ReferenceDxfImporter())
    old, now = SitePipeline(importers=reference), SitePipeline()
    same = True
    try:
        async with session_factory(engine)() as session:
            versions = (
                await session.scalars(
                    select(MapVersion)
                    .join(Map, Map.published_version_id == MapVersion.id)
                    .order_by(Map.slug)
                )
            ).all()
            for number, version in enumerate(versions, start=1):
                manifest = SiteManifest.model_validate(version.manifest)
                rows = (
                    await session.scalars(select(MapFile).where(MapFile.version_id == version.id))
                ).all()
                files = {row.path: await assets.get(row.asset_key) for row in rows}
                started = time.perf_counter()
                expected = await asyncio.to_thread(old.build, manifest, files)
                old_s = time.perf_counter() - started
                started = time.perf_counter()
                got = await asyncio.to_thread(now.build, manifest, files)
                now_s = time.perf_counter() - started
                found = [
                    problem
                    for floor, build in expected.floors.items()
                    for problem in scene_differences(build.scene, got.floors[floor].scene)
                ]
                same = same and not found
                print(
                    json.dumps(
                        {
                            "map": number,
                            "floors": len(expected.floors),
                            "primitives": sum(
                                len(b.scene.primitives) for b in expected.floors.values()
                            ),
                            "differences": len(found),
                            "reference_s": round(old_s, 1),
                            "now_s": round(now_s, 1),
                        }
                    ),
                    flush=True,
                )
    finally:
        await assets.close()
        await engine.dispose()
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""The large drawing bench (iteration 15, ADR-0057): what a backend does with a CAD plan of
200,000 entities, and the floor it hands the browser to draw (`drawing-browser.mjs`).

It writes a synthetic warehouse plan, the same at every run: a hall of walls and
partitions, double rows of racks (a block of a rack outline and two pallets, inserted for
each rack, as CAD plans do) and floor markings in short lines. Then, on the backend under
test, it makes a map whose floor A is that plan drawn as it is (`passthrough` on every
layer), and measures:

- the file: its size, and its entities by layer once the blocks are exploded;
- the analysis (what the file holds) and the estimate (what the rules make of it);
- the draft's build, and one floor built for the editor (the preview): how long, and the
  scene's size, raw and gzipped;
- the backend's memory before and after (`/metrics`).

The map is removed at the end; `--keep` leaves it for the browser part. With `--live`, a
WebSocket pings the backend ten times a second meanwhile: how long its answers take says
how long the backend's event loop, and every live view with it, waited on that work.

`--local` measures the same work in this process, with no backend: the phases of each job
(reading, walking the drawing, generating, the scene) and the memory it took; and the import
alone in a process of its own, its memory at most (what a job's process needs for it). `--file`
measures a DXF of your own instead of the synthetic plan; then only numbers are printed,
never a layer's name. Run it from the repository's root, against the development stack:

    docker compose run --rm -T tools bash -c \\
      'cd backend && uv run python ../scripts/bench/drawing.py --keep --out ../bench-drawing.json'

See docs/performance.md.
"""

import argparse
import asyncio
import contextlib
import gzip
import io
import json
import multiprocessing
import random
import resource
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import websockets
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new as new_drawing

CSRF = {"X-FloorMesh-Request": "1"}
SLUG, FLOOR, FILE = "bench-drawing", "A", "maps/plan.dxf"
BAY, DEPTH, AISLE, BAYS = 2.7, 1.1, 3.5, 148
"""A rack 2.7 m wide and 1.1 m deep, back to back with the next, a 3.5 m aisle between
double rows, 148 racks a row: a hall 400 m long."""

WALLS = 1000


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://backend:8000", help="the backend under test")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="segreta")
    parser.add_argument("--entities", type=int, default=200_000, help="in the plan, exploded")
    parser.add_argument("--file", help="measure this DXF instead of the synthetic plan")
    parser.add_argument("--units", help="the drawing's units (default: m, or the file's own)")
    parser.add_argument("--local", action="store_true", help="in this process, no backend")
    parser.add_argument("--live", action="store_true", help="ping a WebSocket meanwhile")
    parser.add_argument("--keep", action="store_true", help="leave the map for the browser")
    parser.add_argument("--dxf", help="also write the plan to this file")
    parser.add_argument("--out", help="write the measures to this JSON file")
    return parser.parse_args()


def plan(entities: int, seed: int = 15) -> tuple[Drawing, Counter[str]]:
    """The synthetic warehouse plan, and its entities by layer once its blocks are exploded:
    3 per rack (outline and two pallets), `WALLS` walls, markings for the rest."""
    rng = random.Random(seed)  # noqa: S311 - a made-up plan, the same at every run
    doc = new_drawing("R2018", setup=False)
    doc.units = units.M
    for layer in ("WALLS", "RACKS", "PALLETS", "MARKINGS"):
        doc.layers.add(layer)
    rack = doc.blocks.new("RACK")
    rack.add_lwpolyline([(0, 0), (BAY, 0), (BAY, DEPTH), (0, DEPTH)], close=True)  # layer 0
    for x in (0.1, 1.4):
        rack.add_lwpolyline(
            [(x, 0.15), (x + 1.2, 0.15), (x + 1.2, 0.95), (x, 0.95)],
            close=True,
            dxfattribs={"layer": "PALLETS"},
        )
    msp = doc.modelspace()
    racks = max(0, (entities - WALLS) * 6 // 10 // 3)
    rows = -(-racks // BAYS)
    length, depth = BAYS * BAY + 20, (rows // 2 + 1) * (2 * DEPTH + AISLE) + 20
    counts: Counter[str] = Counter()

    # The hall, and short partitions on a grid across it: WALLS lines in all.
    msp.add_lwpolyline(
        [(0, 0), (length, 0), (length, depth), (0, depth)],
        close=True,
        dxfattribs={"layer": "WALLS"},
    )
    counts["WALLS"] += 1
    for n in range(WALLS - 1):
        column, line = divmod(n, 50)
        x, y = 5 + column * (length - 10) / 20, 5 + line * (depth - 10) / 50
        msp.add_line((round(x, 2), round(y, 2)), (round(x + 4, 2), round(y, 2)),
                     dxfattribs={"layer": "WALLS"})  # fmt: skip
        counts["WALLS"] += 1

    # Double rows of racks, back to back, an aisle between.
    for n in range(racks):
        row, bay = divmod(n, BAYS)
        y = 10 + (row // 2) * (2 * DEPTH + AISLE) + (row % 2) * DEPTH
        msp.add_blockref("RACK", (10 + bay * BAY, y), dxfattribs={"layer": "RACKS"})
        counts["RACKS"] += 1
        counts["PALLETS"] += 2

    # Floor markings: short dashes along the aisles, and the rest scattered.
    for _ in range(max(0, entities - sum(counts.values()))):
        x = rng.uniform(5, length - 5)
        y = rng.uniform(5, depth - 5)
        msp.add_line((round(x, 2), round(y, 2)), (round(x + 0.5, 2), round(y, 2)),
                     dxfattribs={"layer": "MARKINGS"})  # fmt: skip
        counts["MARKINGS"] += 1
    return doc, counts


async def rss_mib(api: httpx.AsyncClient) -> float | None:
    answer = await api.get("/metrics")
    if answer.status_code != 200:
        return None
    for line in answer.text.splitlines():
        if line.startswith("process_resident_memory_bytes "):
            return round(float(line.split()[1]) / 2**20)
    return None


def source(units: str | None) -> dict[str, Any]:
    return {"file": FILE, **({"units": units} if units else {})}


def manifest(units: str | None) -> str:
    return "\n".join(
        [
            f"site: {SLUG}",
            "floors:",
            f"  - id: {FLOOR}",
            "    sources:",
            f"      - {json.dumps(source(units))}",
            "layer_rules:",
            '  - {match: ".*", generator: passthrough}',
        ]
    )


class Pings:
    """Round trips of WebSocket pings, ten a second, by what the bench was doing."""

    def __init__(self) -> None:
        self.doing = "idle"
        self.samples: dict[str, list[float]] = {}

    async def run(self, url: str, cookies: httpx.Cookies, view: str) -> None:
        """Subscribed to `view`, as a live window is (the backend closes a socket that
        subscribes to nothing), its messages read and dropped."""
        uri = url.replace("http", "ws", 1) + "/ws"
        cookie = "; ".join(f"{name}={value}" for name, value in cookies.items())
        async with websockets.connect(
            uri,
            additional_headers={"Cookie": cookie, "Origin": url},
            ping_interval=None,
            max_size=None,
        ) as ws:
            await ws.send(json.dumps({"type": "subscribe", "view": view}))

            async def drain() -> None:
                async for _ in ws:
                    pass

            reading = asyncio.create_task(drain())
            try:
                while True:
                    doing, started = self.doing, time.perf_counter()
                    await (await ws.ping())
                    self.samples.setdefault(doing, []).append(time.perf_counter() - started)
                    await asyncio.sleep(0.1)
            finally:
                reading.cancel()

    def report(self) -> dict[str, dict[str, float]]:
        return {
            doing: {
                "p50_ms": round(quantile(times, 0.5) * 1000, 1),
                "p95_ms": round(quantile(times, 0.95) * 1000, 1),
                "max_ms": round(max(times) * 1000, 1),
            }
            for doing, times in self.samples.items()
        }


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


@contextlib.asynccontextmanager
async def pinging(pings: Pings | None, api: httpx.AsyncClient, url: str) -> AsyncIterator[None]:
    if pings is None:
        yield
        return
    views = (await api.get("/api/views")).raise_for_status().json()
    if not views:
        raise SystemExit("--live needs a view the user can see, to subscribe to")
    task = asyncio.create_task(pings.run(url, api.cookies, views[0]["slug"]))
    await asyncio.sleep(0.5)  # connected, and a few samples of the backend at rest
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def measure(
    args: argparse.Namespace, data: bytes, counts: Counter[str], written_s: float
) -> dict[str, Any]:
    pings = Pings() if args.live else None

    async def timed(doing: str, call: Any) -> tuple[httpx.Response, float]:
        if pings is not None:
            pings.doing = doing
        start = time.monotonic()
        try:
            answer = await call
        finally:
            if pings is not None:
                pings.doing = "idle"
        return answer, time.monotonic() - start

    async with httpx.AsyncClient(base_url=args.url, headers=CSRF, timeout=900) as api:
        credentials = {"identifier": args.user, "password": args.password}
        (await api.post("/api/auth/login", json=credentials)).raise_for_status()
        async with pinging(pings, api, args.url):
            return await steps(args, api, data, counts, written_s, timed, pings)


async def steps(
    args: argparse.Namespace,
    api: httpx.AsyncClient,
    data: bytes,
    counts: Counter[str],
    written_s: float,
    timed: Any,
    pings: Pings | None,
) -> dict[str, Any]:
    await api.delete(f"/api/maps/{SLUG}")
    memory_before = await rss_mib(api)
    (await api.post("/api/maps", json={"slug": SLUG, "title": "Bench drawing"})).raise_for_status()
    upload, upload_s = await timed(
        "upload",
        api.put(
            f"/api/maps/{SLUG}/draft/files/{FILE}",
            content=data,
            headers={"content-type": "application/dxf"},
        ),
    )
    upload.raise_for_status()
    (
        await api.put(
            f"/api/maps/{SLUG}/draft/manifest",
            content=manifest(units_of(args)),
            headers={"content-type": "application/yaml"},
        )
    ).raise_for_status()
    analysis, analysis_s = await timed(
        "analysis", api.get(f"/api/maps/{SLUG}/draft/files/{FILE}/analysis")
    )
    analysis.raise_for_status()
    told, estimate_s = await timed(
        "estimate", api.post(f"/api/maps/{SLUG}/draft/estimate", json=source(units_of(args)))
    )
    told.raise_for_status()
    built, build_s = await timed("build", api.post(f"/api/maps/{SLUG}/draft/build"))
    built.raise_for_status()
    preview, preview_s = await timed(
        "preview", api.post(f"/api/maps/{SLUG}/draft/floors/{FLOOR}/build")
    )
    preview.raise_for_status()
    again, again_s = await timed(
        "preview_again", api.post(f"/api/maps/{SLUG}/draft/floors/{FLOOR}/build")
    )
    again.raise_for_status()
    scene_answer, scene_s = await timed(
        "scene", api.get(f"/api/maps/{SLUG}/floors/{FLOOR}/scene.json?version=draft")
    )
    scene_answer.raise_for_status()
    memory_after = await rss_mib(api)
    if not args.keep:
        await api.delete(f"/api/maps/{SLUG}")
    scene = preview.json()["scene"]
    estimate = told.json()
    return {
        "file": {
            "entities": sum(counts.values()),
            **({"by_layer": dict(sorted(counts.items()))} if not args.file else {}),
            "megabytes": round(len(data) / 1e6, 1),
            "written_s": round(written_s, 1),
            "upload_s": round(upload_s, 1),
        },
        "analysis_s": round(analysis_s, 1),
        "estimate": {
            "s": round(estimate_s, 1),
            "primitives": estimate["primitives"],
            "scene_megabytes": round(estimate["scene_bytes"] / 1e6, 1),
        },
        "build_s": round(build_s, 1),
        "preview": {
            "s": round(preview_s, 1),
            "again_s": round(again_s, 2),
            "primitives": len(scene["primitives"]),
            "megabytes": round(len(preview.content) / 1e6, 1),
            "gzip_megabytes": round(len(gzip.compress(preview.content, 6)) / 1e6, 1),
        },
        "scene": {
            "s": round(scene_s, 2),
            "megabytes": round(len(scene_answer.content) / 1e6, 1),
            "encoding": scene_answer.headers.get("content-encoding"),
        },
        "rss_mib": {"before": memory_before, "after": memory_after},
        **({"live": pings.report()} if pings is not None else {}),
        "kept": args.keep,
    }


def units_of(args: argparse.Namespace) -> str | None:
    return args.units or (None if args.file else "m")


def _import_here(data: bytes, units: str | None) -> dict[str, Any]:
    from floormesh.mapping.importers.dxf import DxfImporter
    from floormesh.mapping.manifest import SourceSpec

    spec = SourceSpec.model_validate({"file": FILE, **({"units": units} if units else {})})
    started = time.perf_counter()
    shapes = DxfImporter().load(data, spec).shapes
    return {
        "s": round(time.perf_counter() - started, 2),
        "shapes": len(shapes),
        "max_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
    }


def import_alone(data: bytes, units: str | None) -> dict[str, Any]:
    """The import alone, in a process of its own: its memory at most, nothing else's."""
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        return pool.apply(_import_here, (data, units))


def local(args: argparse.Namespace, data: bytes, counts: Counter[str]) -> dict[str, Any]:
    """The same work in this process: each job's phases, and the memory it took."""
    from floormesh.mapping.analysis import analyse, estimate
    from floormesh.mapping.builder import SitePipeline
    from floormesh.mapping.manifest import SiteManifest, SourceSpec
    from floormesh.mapping.phases import timing
    from floormesh.mapping.scene import FloorScene
    from floormesh.yamlio import load_yaml

    pipeline = SitePipeline()
    site = SiteManifest.model_validate(load_yaml(manifest(units_of(args))))
    spec = SourceSpec.model_validate(source(units_of(args)))
    results: dict[str, Any] = {
        "file": {
            "entities": sum(counts.values()),
            **({"by_layer": dict(sorted(counts.items()))} if not args.file else {}),
            "megabytes": round(len(data) / 1e6, 1),
        }
    }

    def job(name: str, work: Any) -> Any:
        started = time.perf_counter()
        with timing() as phases:
            done = work()
        results[name] = {
            "s": round(time.perf_counter() - started, 2),
            "phases": phases.rounded(),
            "max_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
        }
        return done

    results["import"] = import_alone(data, units_of(args))
    job("analysis", lambda: analyse(data, FILE))
    told = job("estimate", lambda: estimate(spec, data, pipeline))
    results["estimate"]["primitives"] = told.primitives
    floor = job("floor", lambda: pipeline.build_floor(site, FLOOR, {FILE: data}))
    started = time.perf_counter()
    dumped = floor.scene.model_dump_json()
    written = time.perf_counter() - started
    started = time.perf_counter()
    FloorScene.model_validate_json(dumped)
    results["scene"] = {
        "primitives": len(floor.scene.primitives),
        "megabytes": round(len(dumped) / 1e6, 1),
        "written_s": round(written, 2),
        "read_s": round(time.perf_counter() - started, 2),
    }
    return results


def main() -> int:
    args = arguments()
    started = time.monotonic()
    if args.file:
        data, counts = Path(args.file).read_bytes(), Counter[str]()
    else:
        doc, counts = plan(args.entities)
        stream = io.StringIO()
        doc.write(stream)
        data = stream.getvalue().encode()
        if args.dxf:
            Path(args.dxf).write_bytes(data)
    written_s = time.monotonic() - started
    measured = local(args, data, counts) if args.local else None
    if measured is None:
        measured = asyncio.run(measure(args, data, counts, written_s))
    text = json.dumps(measured, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The storage locations bench (ADR-0040): what a backend does with a warehouse of 2,400 and
of 10,000 locations.

For each size it sets up, on the backend under test, a map of double-sided pallet racks
(ten bays of six levels and two slots a side, so 240 locations a row), a view showing its
locations, and an API token that may write their state (`locations:write`); then it
measures:

- **the scene**: building the draft, publishing it, the published scene (its size, raw and
  gzipped, and how long it takes to serve), the locations' index;
- **a live view**: how long its first snapshot takes, and its size, before the locations
  have a state and once they all have one;
- **the state in batches**: writing every location's state, 5,000 at most a request, how
  long each request takes and until the live view has them all; the same again (nothing
  changes);
- **one location at a time**: from a write to the live view's message, over a hundred
  writes;
- the backend's memory before and after (`/metrics`).

Everything it made is removed at the end. Run it from the repository's root, against the
development stack:

    docker compose run --rm -T tools bash -c \\
      'cd backend && uv run python ../scripts/bench/locations.py --out ../bench-locations.json'

See docs/performance.md.
"""

import argparse
import asyncio
import contextlib
import gzip
import json
import random
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import websockets

CSRF = {"X-FloorMesh-Request": "1"}
PER_ROW = 240
"""Ten bays of six levels and two slots a side, on both sides."""

BATCH = 5000
ROW_PITCH, FIRST_ROW_X, RACK_SOUTH, BAYS, BAY_WIDTH = 5.6, 6.0, 12.0, 10, 2.7
ARTICLES = [f"SKU-{n:04d}" for n in range(1, 401)]


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://backend:8000", help="the backend under test")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="segreta")
    parser.add_argument("--sizes", default="2400,10000", help="locations, comma-separated")
    parser.add_argument("--singles", type=int, default=100, help="single writes measured")
    parser.add_argument(
        "--keep", action="store_true", help="keep the maps, views and states (for a browser)"
    )
    parser.add_argument("--out", default=None, help="write the results as JSON here")
    return parser.parse_args()


# --- the warehouse ---------------------------------------------------------------------------


def sketch(rows: int) -> dict[str, Any]:
    """`rows` double-sided rows of pallet racks, as the demo's warehouse has them."""
    width = FIRST_ROW_X * 2 + (rows - 1) * ROW_PITCH
    depth = RACK_SOUTH * 2 + BAYS * BAY_WIDTH
    features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [width, 0], [width, depth], [0, depth], [0, 0]]],
            },
            "properties": {"layer": "floor", "generator": "floor", "id": "floor"},
        }
    ]
    for row in range(1, rows + 1):
        x = FIRST_ROW_X + (row - 1) * ROW_PITCH
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[x, RACK_SOUTH], [x, RACK_SOUTH + BAYS * BAY_WIDTH]],
                },
                "properties": {
                    "layer": "racks",
                    "generator": "rack",
                    "id": f"row-{row:03}",
                    "type": "pallet",
                    "bay_width": BAY_WIDTH,
                    "slots_per_bay": 2,
                    "double_sided": True,
                    "depth": 2.2,
                    "level_heights": "1.6 1.5 1.5 1.5 1.5 1.5",
                    "code_pattern": "{aisle:03}{side:A}-{column:02}-{level:A}{slot}",
                    "aisle": str(row + 1),
                    "aisle_b": str(row),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def manifest(slug: str, floor: str) -> str:
    return (
        f"site: {slug}\ntitle: Bench, {slug}\nfloors:\n  - id: {floor}\n    name: Bench\n"
        "    elevation: 0.0\n    sources:\n      - file: maps/sketch.geojson\n"
    )


def state(code: str, rng: random.Random) -> dict[str, Any]:
    occupancy = rng.choice(["empty", "partial", "full", "full"])
    if occupancy == "empty":
        return {"code": code, "occupancy": "empty"}
    qty = rng.randint(1, 120)
    item = {"article": rng.choice(ARTICLES), "qty": qty, "unit": "pc", "lot": f"L{qty:04d}"}
    return {"code": code, "occupancy": occupancy, "items": [item]}


# --- the live view ---------------------------------------------------------------------------


class Watcher:
    """A live session on the view: when each location's state came, and the messages'
    sizes."""

    def __init__(self) -> None:
        self.seen: dict[str, float] = {}
        self.messages: list[tuple[float, int, int]] = []
        """(when, bytes, states) of each `locations` message."""

        self.snapshot: tuple[float, int, int] | None = None
        self.arrived = asyncio.Event()
        self.errors: list[str] = []

    async def run(self, url: str, token: str, view: str, opened: float) -> None:
        uri = url.replace("http", "ws", 1) + "/ws"
        try:
            async with websockets.connect(
                uri, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None
            ) as ws:
                await ws.send(json.dumps({"type": "subscribe", "view": view}))
                async for raw in ws:
                    now = time.monotonic()
                    message = json.loads(raw)
                    kind = message.get("type")
                    if kind == "snapshot":
                        states = len(message.get("locations") or ())
                        self.snapshot = (now - opened, len(raw), states)
                    elif kind == "locations":
                        states = message.get("states") or ()
                        self.messages.append((now, len(raw), len(states)))
                        for each in states:
                            self.seen[each["code"]] = now
                    elif kind == "error":
                        self.errors.append(str(message.get("code")))
                        return
                    self.arrived.set()
        except Exception as error:  # reported with the results
            self.errors.append(f"{type(error).__name__}: {error}")

    async def until(self, codes: set[str], since: float, seconds: float = 60) -> float | None:
        """When the last of `codes` came (after `since`), from `since`; `None`: not in time."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if all(self.seen.get(code, 0) >= since for code in codes):
                return max(self.seen[code] for code in codes) - since
            self.arrived.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.arrived.wait(), 0.5)
        return None


# --- the measures ----------------------------------------------------------------------------


async def rss_mib(api: httpx.AsyncClient) -> float | None:
    answer = await api.get("/metrics")
    if answer.status_code != 200:
        return None
    for line in answer.text.splitlines():
        if line.startswith("process_resident_memory_bytes "):
            return round(float(line.split()[1]) / 2**20)
    return None


async def timed(call: Any) -> tuple[httpx.Response, float]:
    start = time.monotonic()
    answer = await call
    return answer, time.monotonic() - start


async def one_size(api: httpx.AsyncClient, args: argparse.Namespace, size: int) -> dict[str, Any]:
    rows = -(-size // PER_ROW)
    slug, floor = f"bench-locations-{size}", f"BL{size}"
    await tear_down(api, slug)
    memory_before = await rss_mib(api)

    (await api.post("/api/maps", json={"slug": slug, "title": f"Bench {size}"})).raise_for_status()
    body = json.dumps(sketch(rows)).encode()
    upload = await api.put(
        f"/api/maps/{slug}/draft/files/maps/sketch.geojson",
        content=body,
        headers={"content-type": "application/json"},
    )
    upload.raise_for_status()
    (
        await api.put(
            f"/api/maps/{slug}/draft/manifest",
            content=manifest(slug, floor),
            headers={"content-type": "application/yaml"},
        )
    ).raise_for_status()
    built, build_s = await timed(api.post(f"/api/maps/{slug}/draft/build"))
    built.raise_for_status()
    published, publish_s = await timed(api.post(f"/api/maps/{slug}/publish"))
    published.raise_for_status()
    scene, scene_s = await timed(api.get(f"/api/maps/{slug}/floors/{floor}/scene.json"))
    scene.raise_for_status()
    listed = (await api.get(f"/api/maps/{slug}/locations", params={"limit": 5000})).json()
    total = listed["total"]

    view = {"id": slug, "title": f"Bench {size}", "maps": [slug], "locations": True,
            "privacy": {"persons": "hidden"}, "visibility": "workspace"}  # fmt: skip
    (await api.post("/api/views", json=view)).raise_for_status()
    made = await api.post(
        "/api/tokens",
        json={"name": slug, "includes_all": True, "permissions": ["locations:write"]},
    )
    made.raise_for_status()
    token = made.json()["secret"]

    watcher = Watcher()
    opened = time.monotonic()
    watching = asyncio.create_task(watcher.run(args.url, token, slug, opened))
    for _ in range(600):
        if watcher.snapshot is not None or watcher.errors:
            break
        await asyncio.sleep(0.05)

    rng = random.Random(size)  # noqa: S311 - made-up stock, the same at every run
    codes = [location["code"] for location in await all_locations(api, slug, total)]
    states = [state(code, rng) for code in codes]
    writer = {"Authorization": f"Bearer {token}"}
    batches = []
    since = time.monotonic()
    for start in range(0, len(states), BATCH):
        chunk = states[start : start + BATCH]
        answer, seconds = await timed(
            api.post(f"/api/maps/{slug}/location-states", json={"states": chunk}, headers=writer)
        )
        answer.raise_for_status()
        batches.append(
            {"states": len(chunk), "ms": _ms(seconds), "changed": answer.json()["changed"]}
        )
    live_all = await watcher.until(set(codes), since)
    sizes = [size_ for at, size_, _ in watcher.messages if at >= since]
    again, again_s = await timed(
        api.post(
            f"/api/maps/{slug}/location-states", json={"states": states[:BATCH]}, headers=writer
        )
    )
    again.raise_for_status()

    latencies = []
    for n in range(args.singles):
        code = rng.choice(codes)
        said = {"occupancy": "blocked" if n % 2 == 0 else "empty"}
        start = time.monotonic()
        answer = await api.put(
            f"/api/maps/{slug}/location-states/{quote(code, safe='')}", json=said, headers=writer
        )
        answer.raise_for_status()
        if (
            answer.json()["changed"]
            and (took := await watcher.until({code}, start, 10)) is not None
        ):
            latencies.append(took)
        await asyncio.sleep(0.1)

    # A live view opened now: its snapshot holds every location's state.
    late = Watcher()
    reopened = time.monotonic()
    joining = asyncio.create_task(late.run(args.url, token, slug, reopened))
    for _ in range(1200):
        if late.snapshot is not None or late.errors:
            break
        await asyncio.sleep(0.05)
    memory_after = await rss_mib(api)
    for task in (watching, joining):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    if not args.keep:
        await tear_down(api, slug)
    snapshot, full = watcher.snapshot, late.snapshot
    return {
        "locations": total,
        "rows": rows,
        "scene": {
            "build_ms": _ms(build_s),
            "publish_ms": _ms(publish_s),
            "serve_ms": _ms(scene_s),
            "bytes": len(scene.content),
            "gzip_bytes": len(gzip.compress(scene.content)),
        },
        "live_view": {
            "snapshot_ms": _ms(snapshot[0]) if snapshot else None,
            "snapshot_bytes": snapshot[1] if snapshot else None,
            "snapshot_states": snapshot[2] if snapshot else None,
            "full_snapshot_ms": _ms(full[0]) if full else None,
            "full_snapshot_bytes": full[1] if full else None,
            "full_snapshot_states": full[2] if full else None,
        },
        "batches": batches,
        "batches_total_ms": round(sum(b["ms"] or 0 for b in batches), 1),
        "until_live_ms": _ms(live_all),
        "live_messages": len(sizes),
        "live_bytes": sum(sizes),
        "same_again_ms": _ms(again_s),
        "same_again_changed": again.json()["changed"],
        "single": {
            "writes": args.singles,
            "measured": len(latencies),
            "p50_ms": _ms(quantile(latencies, 0.5)),
            "p95_ms": _ms(quantile(latencies, 0.95)),
            "max_ms": _ms(max(latencies) if latencies else None),
        },
        "rss_mib": {"before": memory_before, "after": memory_after},
        "errors": (watcher.errors + late.errors)[:5],
    }


async def all_locations(api: httpx.AsyncClient, slug: str, total: int) -> list[dict[str, Any]]:
    """Every location of the published map, by prefix (5,000 at most a request)."""
    found: dict[str, dict[str, Any]] = {}
    for prefix in sorted({f"{n:03}" for n in range(1, 1000)}):
        if len(found) >= total:
            break
        answer = await api.get(
            f"/api/maps/{slug}/locations", params={"prefix": prefix, "limit": 5000}
        )
        for location in answer.json()["locations"]:
            found[location["code"]] = location
    return list(found.values())


async def tear_down(api: httpx.AsyncClient, slug: str) -> None:
    await api.delete(f"/api/views/{slug}")
    await api.delete(f"/api/maps/{slug}")
    for token in (await api.get("/api/tokens")).json():
        if token["name"] == slug and token["revoked_at"] is None:
            await api.delete(f"/api/tokens/{token['id']}")


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def _ms(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds * 1000, 1)


async def measure(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.url, headers=CSRF, timeout=120) as api:
        credentials = {"identifier": args.user, "password": args.password}
        (await api.post("/api/auth/login", json=credentials)).raise_for_status()
        sizes = [int(size) for size in args.sizes.split(",") if size.strip()]
        return {str(size): await one_size(api, args, size) for size in sizes}


def main() -> int:
    args = arguments()
    text = json.dumps(asyncio.run(measure(args)), indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

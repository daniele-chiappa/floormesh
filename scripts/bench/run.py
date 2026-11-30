"""A load bench for FloorMesh (DL1): what a backend does under a given load.

It sets up, on the backend under test, an MQTT connector (`bench`) and views
(`bench-1`...), and API tokens for its live sessions; then it publishes entities at
the rates asked, keeps live sessions open on the views, and measures:

- the live tick's 95th percentile, from `/metrics` (`floormesh_tick_seconds`);
- how long an update takes from its MQTT message to a live session (each message
  carries the time it was sent);
- the backend's CPU and memory (`process_*`), and what it refused or lost;
- the capacity it measured at start, its load, its event loop's lag, the messages
  it coalesced or discarded past its capacity, and whether it takes one more live
  view at the end (ADR-0033).

Everything it made is removed at the end. Run it from the repository's root:

    docker compose run --rm -T tools \\
      bash -c 'cd backend && uv run python ../scripts/bench/run.py --out ../bench.json'

The backend under test must let as many live sessions start in a minute as asked
(`FLOORMESH_WS_SUBSCRIBE_RATE`), and serve `/metrics` (`--metrics-token`, or
`FLOORMESH_METRICS_PUBLIC`). See docs/performance.md.
"""

import argparse
import asyncio
import contextlib
import json
import math
import random
import resource
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiomqtt
import httpx
import websockets
from prometheus_client.parser import text_string_to_metric_families

CSRF = {"X-FloorMesh-Request": "1"}
TOPIC = "floormesh-bench"
SLICE = 0.01
"""Seconds between two batches of messages: each rate is spread over its period."""


@dataclass
class Samples:
    latencies: list[float] = field(default_factory=list)
    updates: int = 0
    recording: bool = False
    errors: list[str] = field(default_factory=list)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://backend:8000", help="the backend under test")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="segreta")
    parser.add_argument("--mqtt", default="mosquitto", help="the broker, for this bench")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument(
        "--backend-mqtt", default=None, help="the broker as the backend reaches it (--mqtt)"
    )
    parser.add_argument("--slow", type=int, default=2000, help="entities at --slow-hz")
    parser.add_argument("--slow-hz", type=float, default=2.0)
    parser.add_argument("--fast", type=int, default=200, help="entities at --fast-hz")
    parser.add_argument("--fast-hz", type=float, default=10.0)
    parser.add_argument("--sessions", type=int, default=100)
    parser.add_argument("--views", type=int, default=5)
    parser.add_argument("--per-token", type=int, default=20, help="sessions per API token")
    parser.add_argument("--warmup", type=float, default=15.0)
    parser.add_argument("--duration", type=float, default=60.0)
    parser.add_argument("--metrics-token", default=None)
    parser.add_argument("--out", default=None, help="write the results as JSON here")
    return parser.parse_args()


# --- the backend under test --------------------------------------------------------------


def connector(broker: str, port: int) -> dict[str, Any]:
    return {
        "id": "bench",
        "type": "mqtt-generic",
        "config": {
            "broker": {"host": broker, "port": port},
            "max_payload": 4096,
            "subscriptions": [
                {
                    "topic": f"{TOPIC}/{{kind}}/{{id}}",
                    "mapping": {
                        "id": "{id}",
                        "kind": "{kind}",
                        "position": {"x": "$.x", "y": "$.y", "floor": "A1"},
                        "attributes": {"sent": "$.sent", "seq": "$.seq"},
                    },
                }
            ],
        },
    }


def view(number: int) -> dict[str, Any]:
    return {
        "id": f"bench-{number}",
        "title": f"Bench {number}",
        "maps": ["demo-plant"],
        "floors": ["A1"],
        "filters": {"kinds": ["bench-slow", "bench-fast"]},
        "privacy": {"persons": "hidden"},
        "visibility": "workspace",
    }


async def set_up(api: httpx.AsyncClient, args: argparse.Namespace) -> list[str]:
    """The connector, the views and the tokens; the tokens' secrets."""
    await tear_down(api, [])
    made = await api.post(
        "/api/connectors/instances",
        json=connector(args.backend_mqtt or args.mqtt, args.mqtt_port),
    )
    made.raise_for_status()
    for number in range(1, args.views + 1):
        (await api.post("/api/views", json=view(number))).raise_for_status()
    secrets = []
    # One token more than the sessions need: the session opened at the end (`one_more`).
    for number in range(math.ceil(args.sessions / args.per_token) + 1):
        token = await api.post(
            "/api/tokens", json={"name": f"bench-{number + 1}", "includes_all": True}
        )
        token.raise_for_status()
        secrets.append(token.json()["secret"])
    return secrets


async def tear_down(api: httpx.AsyncClient, secrets: list[str]) -> None:
    with contextlib.suppress(httpx.HTTPError):
        await api.delete("/api/connectors/instances/bench")
    for number in range(1, 100):
        if (await api.delete(f"/api/views/bench-{number}")).status_code == 404:
            break
    for token in (await api.get("/api/tokens")).json():
        if token["name"].startswith("bench-") and token["revoked_at"] is None:
            await api.delete(f"/api/tokens/{token['id']}")


type Scraped = dict[tuple[str, str], float]
"""A scrape of `/metrics`: each sample's value by its name and labels."""


async def scrape(api: httpx.AsyncClient, token: str | None) -> Scraped:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    answer = await api.get("/metrics", headers=headers)
    answer.raise_for_status()
    found: Scraped = {}
    for family in text_string_to_metric_families(answer.text):
        for sample in family.samples:
            labels = ",".join(f"{k}={v}" for k, v in sorted(sample.labels.items()))
            found[(sample.name, labels)] = sample.value
    return found


# --- the load --------------------------------------------------------------------------


async def publish(args: argparse.Namespace, stop: asyncio.Event, sent: list[int]) -> None:
    groups = [("bench-slow", args.slow, args.slow_hz), ("bench-fast", args.fast, args.fast_hz)]
    plans = []
    for kind, count, hz in groups:
        if count <= 0 or hz <= 0:
            continue
        slices = max(1, round(1 / hz / SLICE))
        ids = [f"{kind}-{i:05d}" for i in range(count)]
        plans.append((kind, [ids[i::slices] for i in range(slices)]))
    places: dict[str, tuple[float, float]] = {}
    # Where entities are, not secrets, and the same at every run.
    rng = random.Random(7)  # noqa: S311
    # Not `floormesh-bench`: that is the client id of the connector `bench` itself.
    identifier = f"bench-publisher-{time.monotonic_ns() % 16**6:06x}"
    async with aiomqtt.Client(args.mqtt, args.mqtt_port, identifier=identifier) as mqtt:
        tick = 0
        start = time.monotonic()
        while not stop.is_set():
            for kind, batches in plans:
                for entity in batches[tick % len(batches)]:
                    x, y = places.setdefault(entity, (rng.uniform(2, 58), rng.uniform(2, 28)))
                    x = min(58.0, max(2.0, x + rng.uniform(-0.2, 0.2)))
                    y = min(28.0, max(2.0, y + rng.uniform(-0.2, 0.2)))
                    places[entity] = (x, y)
                    payload = json.dumps({"x": round(x, 2), "y": round(y, 2),
                                          "sent": time.time(), "seq": tick})  # fmt: skip
                    await mqtt.publish(f"{TOPIC}/{kind}/{entity}", payload, qos=0)
                    sent[0] += 1
            tick += 1
            delay = start + tick * SLICE - time.monotonic()
            await asyncio.sleep(max(0.0, delay))


async def watch(url: str, token: str, view_id: str, samples: Samples, stop: asyncio.Event) -> None:
    uri = url.replace("http", "ws", 1) + "/ws"
    try:
        async with websockets.connect(
            uri, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None
        ) as ws:
            await ws.send(json.dumps({"type": "subscribe", "view": view_id}))
            while not stop.is_set():
                with contextlib.suppress(TimeoutError):
                    raw = await asyncio.wait_for(ws.recv(), 1.0)
                    message = json.loads(raw)
                    if message.get("type") == "error":
                        samples.errors.append(f"{view_id}: {message.get('code')}")
                        return
                    if message.get("type") != "delta" or not samples.recording:
                        continue
                    now = time.time()
                    for entity in message.get("entities", ()):
                        sent = entity.get("attributes", {}).get("sent")
                        if isinstance(sent, int | float):
                            samples.latencies.append(now - sent)
                            samples.updates += 1
    except Exception as error:  # reported with the results
        samples.errors.append(f"{view_id}: {type(error).__name__}: {error}")


# --- the numbers ------------------------------------------------------------------------


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def tick_quantile(before: Scraped, after: Scraped, loop: str, q: float) -> float | None:
    """A quantile of `floormesh_tick_seconds{loop}` over the measure, from its buckets."""
    return histogram_quantile(before, after, "floormesh_tick_seconds", q, f"loop={loop}")


def histogram_quantile(
    before: Scraped, after: Scraped, metric: str, q: float, label: str = ""
) -> float | None:
    """A quantile of a histogram over the measure, from its buckets."""
    buckets = []
    for (name, labels), count in after.items():
        if name != f"{metric}_bucket" or label not in labels:
            continue
        bound = float(labels.split("le=")[1].split(",")[0])
        buckets.append((bound, count - before.get((name, labels), 0.0)))
    buckets.sort()
    total = buckets[-1][1] if buckets else 0
    if total <= 0:
        return None
    wanted, previous_bound, previous_count = q * total, 0.0, 0.0
    for bound, count in buckets:
        if count >= wanted:
            if math.isinf(bound):
                return previous_bound
            share = (wanted - previous_count) / max(count - previous_count, 1e-9)
            return previous_bound + (bound - previous_bound) * share
        previous_bound, previous_count = bound, count
    return None


def delta(before: Scraped, after: Scraped, name: str, labels: str = "") -> float:
    return after.get((name, labels), 0.0) - before.get((name, labels), 0.0)


async def one_more(url: str, token: str, view_id: str) -> str:
    """Whether the server takes one more live view now: its first message's type, or the
    error's code (`server_busy` past its capacity)."""
    uri = url.replace("http", "ws", 1) + "/ws"
    try:
        async with websockets.connect(
            uri, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None
        ) as ws:
            await ws.send(json.dumps({"type": "subscribe", "view": view_id}))
            message = json.loads(await asyncio.wait_for(ws.recv(), 30))
            return str(message.get("code") or message.get("type"))
    except Exception as error:  # reported with the results
        return f"{type(error).__name__}: {error}"


async def measure(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.url, headers=CSRF, timeout=30) as api:
        credentials = {"identifier": args.user, "password": args.password}
        (await api.post("/api/auth/login", json=credentials)).raise_for_status()
        secrets = await set_up(api, args)
        stop = asyncio.Event()
        samples = Samples()
        sent = [0]
        try:
            publisher = asyncio.create_task(publish(args, stop, sent))
            watchers = [
                asyncio.create_task(
                    watch(
                        args.url,
                        secrets[i // args.per_token],
                        f"bench-{i % args.views + 1}",
                        samples,
                        stop,
                    )
                )
                for i in range(args.sessions)
            ]
            await asyncio.sleep(args.warmup)
            before = await scrape(api, args.metrics_token)
            sent_before, cpu_before = sent[0], resource.getrusage(resource.RUSAGE_SELF)
            samples.recording = True
            await asyncio.sleep(args.duration)
            samples.recording = False
            after = await scrape(api, args.metrics_token)
            another = await one_more(args.url, secrets[-1], "bench-1")
            sent_after, cpu_after = sent[0], resource.getrusage(resource.RUSAGE_SELF)
            stop.set()
            outcomes = await asyncio.gather(publisher, *watchers, return_exceptions=True)
            for outcome in outcomes:
                if isinstance(outcome, BaseException):
                    samples.errors.append(f"{type(outcome).__name__}: {outcome}")
        finally:
            stop.set()
            await tear_down(api, secrets)

    seconds = args.duration
    bench_cpu = cpu_after.ru_utime + cpu_after.ru_stime - cpu_before.ru_utime - cpu_before.ru_stime
    results = {
        "load": {
            "slow": f"{args.slow} entities at {args.slow_hz:g} Hz",
            "fast": f"{args.fast} entities at {args.fast_hz:g} Hz",
            "asked_messages_per_second": args.slow * args.slow_hz + args.fast * args.fast_hz,
            "published_messages_per_second": round((sent_after - sent_before) / seconds, 1),
            "sessions": args.sessions,
            "views": args.views,
            "seconds": seconds,
        },
        "backend": {
            "ingested_per_second": round(
                delta(before, after, "floormesh_connector_messages_total", "connector=bench")
                / seconds,
                1,
            ),
            "refused": delta(
                before, after, "floormesh_connector_rejected_total", "connector=bench"
            ),
            "live_tick_p50_ms": _ms(tick_quantile(before, after, "live", 0.5)),
            "live_tick_p95_ms": _ms(tick_quantile(before, after, "live", 0.95)),
            "live_ticks": delta(before, after, "floormesh_tick_seconds_count", "loop=live"),
            "cpu_cores": round(delta(before, after, "process_cpu_seconds_total") / seconds, 2),
            "rss_mib": round(after.get(("process_resident_memory_bytes", ""), 0) / 2**20),
            "bus_lost_live": delta(before, after, "floormesh_bus_dropped_total", "subscriber=live"),
            "coalesced": delta(
                before, after, "floormesh_connector_coalesced_total", "connector=bench"
            ),
            "discarded": delta(
                before, after, "floormesh_connector_dropped_total", "connector=bench"
            ),
            "loop_lag_p95_ms": _ms(
                histogram_quantile(before, after, "floormesh_event_loop_lag_seconds", 0.95)
            ),
            "load_ratio": after.get(("floormesh_load_ratio", "")),
            "capacity_messages_per_second": after.get(
                ("floormesh_capacity_messages_per_second", "")
            ),
            "capacity_session_updates_per_second": after.get(
                ("floormesh_capacity_session_updates_per_second", "")
            ),
            "capacity_cpu_available": after.get(("floormesh_capacity_cpu_available", "")),
            "one_more_session": another,
        },
        "sessions": {
            "updates_received": samples.updates,
            "latency_p50_ms": _ms(quantile(samples.latencies, 0.5)),
            "latency_p95_ms": _ms(quantile(samples.latencies, 0.95)),
            "latency_p99_ms": _ms(quantile(samples.latencies, 0.99)),
            "errors": sorted(set(samples.errors))[:10],
        },
        "bench_cpu_cores": round(bench_cpu / seconds, 2),
    }
    return results


def _ms(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds * 1000, 1)


def main() -> int:
    args = arguments()
    text = json.dumps(asyncio.run(measure(args)), indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

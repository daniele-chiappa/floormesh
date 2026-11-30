"""The OPC UA bench (ADR-0054): how an `opcua` instance keeps up with a server whose
values all change every second.

A server of its own process (asyncua's) serves `--machines` machines of `--values`
variables each, in a namespace of its own, and writes every variable every second: the
time it wrote it, as a number. In this process an `opcua` instance subscribes to them
all, as the connector does (one subscription, sampled every second, sent every second),
and patches its entities into an entity store, without security or, with `--secure`,
signed and encrypted (`Basic256Sha256`). For `--seconds` seconds, after a warm-up, it
measures:

- the time to connect, find every node and subscribe;
- the changes received against those written, and the patches made;
- from a value's write on the server to its patch here (the clocks are the same
  machine's): median, 95th percentile and worst;
- this process's CPU time: what following the server costs.

Run it from the repository's root:

    docker compose run --rm -T tools bash -c \\
      'cd backend && uv run python ../scripts/bench/opcua.py --out ../bench-opcua.json'

See docs/performance.md.
"""

import argparse
import asyncio
import json
import multiprocessing
import socket
import statistics
import sys
import time
from pathlib import Path
from typing import Any

NAMESPACE = "urn:floormesh:bench"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def server_key() -> tuple[bytes, bytes]:
    """A certificate (DER) and its key (PEM) for the server, with `--secure`."""
    from asyncua.crypto import cert_gen
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.x509.oid import ExtendedKeyUsageOID

    key = cert_gen.generate_private_key()
    certificate = cert_gen.generate_self_signed_app_certificate(
        key,
        "FloorMesh bench server",
        {},
        [x509.UniformResourceIdentifier("urn:floormesh:bench"), x509.DNSName("localhost")],
        [ExtendedKeyUsageOID.SERVER_AUTH],
        days=2,
    )
    der = certificate.public_bytes(serialization.Encoding.DER)
    return der, cert_gen.dump_private_key_as_pem(key)


def serve(
    port: int, machines: int, values: int, ready: Any, key: tuple[bytes, bytes] | None
) -> None:
    """The server's process: its variables written every second, until it is killed."""
    from asyncua import ua
    from asyncua.server.server import Server

    async def main() -> None:
        server = Server()
        await server.init()
        server.set_endpoint(f"opc.tcp://127.0.0.1:{port}/bench/")
        if key is None:
            server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        else:
            await server.set_application_uri("urn:floormesh:bench")
            await server.load_certificate(key[0], format="der")
            await server.load_private_key(key[1], format="pem")
            server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
        index = await server.register_namespace(NAMESPACE)
        objects = server.get_objects_node()
        nodes = []
        for m in range(machines):
            machine = await objects.add_object(f"ns={index};s=M{m}", f"{index}:M{m}")
            for v in range(values):
                nodes.append(
                    (
                        await machine.add_variable(f"ns={index};s=M{m}.V{v}", f"{index}:V{v}", 0.0)
                    ).nodeid
                )
        async with server:
            ready.set()
            while True:
                began = time.time()
                for node in nodes:
                    await server.write_attribute_value(
                        node, ua.DataValue(ua.Variant(time.time(), ua.VariantType.Double))
                    )
                await asyncio.sleep(max(0.0, 1.0 - (time.time() - began)))

    asyncio.run(main())


async def follow(
    port: int, machines: int, values: int, warmup: float, seconds: float, trusted: str | None
) -> dict[str, Any]:
    from floormesh.connectors.base import ConnectorContext
    from floormesh.connectors.opcua.config import OpcUaConfig
    from floormesh.connectors.opcua.connector import OpcUaConnector
    from floormesh.core.bus import EventBus
    from floormesh.core.events import EntityUpdated
    from floormesh.core.ingest import Ingestor
    from floormesh.core.state import EntityStore
    from floormesh.core.types import utc_now

    config = OpcUaConfig.model_validate(
        {
            "endpoint": f"opc.tcp://127.0.0.1:{port}/bench/",
            "security": "none" if trusted is None else "sign_and_encrypt",
            "trusted": [] if trusted is None else [trusted],
            "devices": [
                {
                    "id": f"M{m}",
                    "nodes": [
                        {"attribute": f"v{v}", "node": f"nsu={NAMESPACE};s=M{m}.V{v}"}
                        for v in range(values)
                    ],
                }
                for m in range(machines)
            ],
        }
    )
    bus = EventBus()
    context = ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now), bus=bus, clock=utc_now
    )
    connector = OpcUaConnector("bench", config, context, type_name="opcua")
    updates = bus.subscribe(EntityUpdated, maxsize=1_000_000)
    began = time.perf_counter()
    await connector.start()
    total = machines * values
    store = context.ingestor.store
    while sum(len(e.attributes) for e in store.snapshot()) < total:
        if connector.health.last_error:
            raise RuntimeError(connector.health.last_error)
        await asyncio.sleep(0.05)
    ready = time.perf_counter() - began
    await asyncio.sleep(warmup)
    updates.drain()
    messages = connector.health.messages_total
    delays: list[float] = []
    changes = 0
    cpu, wall = time.process_time(), time.perf_counter()
    end = wall + seconds
    while time.perf_counter() < end:
        await asyncio.sleep(0.2)
        for event in updates.drain():
            if not isinstance(event, EntityUpdated) or event.previous is None:
                continue
            for name, value in event.entity.attributes.items():
                if isinstance(value, float) and value != event.previous.attributes.get(name):
                    changes += 1
                    delays.append(event.ts.timestamp() - value)  # patched then
    cpu, wall = time.process_time() - cpu, time.perf_counter() - wall
    patches = connector.health.messages_total - messages
    await connector.stop()
    delays.sort()
    return {
        "security": "none" if trusted is None else "sign_and_encrypt Basic256Sha256",
        "machines": machines,
        "values": total,
        "ready_s": round(ready, 2),
        "seconds": round(wall, 1),
        "changes_written": round(total * wall),
        "changes_received": changes,
        "patches": patches,
        "delay_ms": {
            "median": round(statistics.median(delays) * 1000),
            "p95": round(delays[int(len(delays) * 0.95)] * 1000),
            "max": round(delays[-1] * 1000),
        },
        "cpu_percent": round(cpu / wall * 100, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--machines", type=int, default=100)
    parser.add_argument("--values", type=int, default=20, help="variables a machine")
    parser.add_argument("--warmup", type=float, default=10)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--secure", action="store_true", help="signed and encrypted")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    port = free_port()
    key = server_key() if args.secure else None
    spawn = multiprocessing.get_context("spawn")
    ready = spawn.Event()
    server = spawn.Process(
        target=serve, args=(port, args.machines, args.values, ready, key), daemon=True
    )
    server.start()
    try:
        if not ready.wait(120):
            print("the server did not start", file=sys.stderr)
            return 1
        from floormesh.connectors.opcua.certificates import thumbprint

        trusted = thumbprint(key[0]) if key is not None else None
        result = asyncio.run(
            follow(port, args.machines, args.values, args.warmup, args.seconds, trusted)
        )
    finally:
        server.kill()
    text = json.dumps(result, indent=1)
    print(text)
    if args.out is not None:
        args.out.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

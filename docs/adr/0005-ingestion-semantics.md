# 0005. Ingestion semantics: ownership, ordering and event delivery

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Connectors deliver partial updates (`EntityPatch`) at 1–10 Hz per entity,
over transports that duplicate and reorder messages (MQTT QoS 1, reconnects).
Several connectors may report the same id. Downstream consumers (widget
resolution, WebSocket views, outbound connectors, history) must see one
consistent sequence of changes, and a slow consumer must never slow down
ingestion.

## Decision

- **Ownership.** An entity belongs to the source that created it. Patches and
  removals from any other source are rejected with a reason and change nothing.
  Connectors that may collide namespace their ids (`fleet-a:agv-07`).
- **Positions are ordered by source time.** A position whose `ts_source` is
  older than the current one is ignored, and so is an exact duplicate. The rest
  of the patch still applies. `ts_received` is always stamped by the pipeline.
- **One synchronous pipeline.** A patch is fully processed before the next:
  ownership check, merge, store, then events in a fixed order:
  `entity.updated`, then `zone.exited` for the zones left, then `zone.entered`
  for the zones entered. Removal publishes `zone.exited` and then
  `entity.removed`. Patches that change nothing publish nothing.
- **Zones** are evaluated on every position change. A boundary point is
  inside; a hole is outside. Zone events carry the source time of the position
  that crossed the boundary.
- **Bus delivery.** Every subscriber has its own bounded queue. Publishing never
  blocks. When a queue is full the oldest event is dropped and counted, because
  consumers need the latest state more than a complete backlog. Closing a
  subscription stops new deliveries, but already-queued events are still
  delivered.
- **Live state is in memory** in the backend process. A Redis mirror, when
  enabled, is a bus subscriber and never sits on the ingestion path.

## Alternatives considered

- **Last writer wins across sources.** Simple, but two connectors reporting
  the same id would make the entity flicker between them, and nothing would
  surface the conflict.
- **Ordering by arrival time.** Reordered MQTT deliveries would make entities
  jump backwards, and interpolation in clients would show it.
- **Backpressure (blocking publish) or unbounded queues.** Blocking lets one
  slow WebSocket client stall every connector; unbounded queues turn a slow
  client into a memory leak.
- **A `StateStore` interface with a Redis implementation on the hot path.**
  Every ingest would await the network. The mirror gives the same durability
  for other processes without that cost.

## Consequences

- `IngestResult` tells connectors what happened (`created`, `updated`,
  `unchanged`, `removed`, `rejected`) and why. Step 5 surfaces it in connector
  health.
- Consumers that must not miss events (outbound connectors) size their queue
  accordingly and monitor `dropped`.
- A single backend process owns the live state. Scaling out needs the Redis
  pub/sub path first.
- Positions that jitter across a zone boundary produce repeated enter/exit
  events. Hysteresis is a possible refinement.

# FloorMesh architecture

This document is the living map of the system. It is updated with every change
that affects structure, contracts or module boundaries. Decisions and their
rationale are recorded as [ADRs](adr/).

## Goals

FloorMesh is a hardware-agnostic "single pane of glass" for a site: it ingests
data from heterogeneous sources through connectors, normalizes it into a single
entity model, shows it on a live map (2D first, 3D-ready) and can republish it
towards other systems and standards.

## Non-negotiable principles

1. **Replaceable renderer.** The backend produces a neutral scene description
   (geometric primitives plus semantics) and already-resolved widget state.
   Clients only draw; they hold no domain logic ([ADR-0001](adr/0001-renderer-agnostic-scene.md)).
2. **Real-world units.** Meters, right-handed, z-up, `x, y, z` always present,
   `floor` mandatory, `theta` in radians with room for a quaternion
   ([ADR-0002](adr/0002-coordinate-system-and-units.md)).
3. **One entity model.** Inbound connectors translate into it, clients only
   know it, outbound connectors start from it.
4. **Declarative configuration.** Mapping rules, layer rules, widgets and views
   are YAML/JSON validated by schemas; configuration never executes code.
5. **Plugins via entry points.** Connectors, importers and generators register
   through Python entry points and can ship as separate pip packages.
6. **Shared contract.** Pydantic models are the source of truth; JSON Schemas
   and TypeScript types are generated from them.
7. **Privacy by design.** Person tracking can be pseudonymized or aggregated
   per zone and is protected by permissions.
8. **Security on the server.** Filters, permissions and privacy are enforced by
   the backend; the web client is never a security boundary.

## System overview

```mermaid
flowchart LR
  subgraph Sources
    MQTT[MQTT devices]
    VDA[VDA 5050 fleets]
    SIM[Simulator]
  end
  subgraph Backend
    IN[Inbound connectors] --> CORE[Core: entity model, state store, event bus]
    CORE --> RULES[Zones and widget resolution]
    RULES --> VIEWS[View filters, permissions, privacy]
    CORE --> HIST[(History)]
    CORE --> OUT[Outbound connectors]
    CAD[SVG / DXF / DWG] --> MAP[Mapping: importers, layer rules, generators]
    MAP --> SCENE[(scene.json / scene.glb)]
    VIEWS --> API[REST / GraphQL / WebSocket]
    SCENE --> API
  end
  MQTT --> IN
  VDA --> IN
  SIM --> IN
  OUT --> EXT[External systems]
  API --> WEB[Web client: Vue UI + scene engine]
  API --> OTHER[Other clients]
```

## Repository layout

| Path         | Content                                                                  |
| ------------ | ------------------------------------------------------------------------ |
| `backend/`   | Python package `floormesh` (FastAPI), tests, `pyproject.toml`, `uv.lock` |
| `frontend/`  | Vue 3 + TypeScript application and the Three.js scene engine             |
| `contracts/` | Generated JSON Schemas and the WebSocket protocol specification          |
| `examples/`  | Demo site manifest with sample SVG/DXF maps, sample widgets              |
| `docs/`      | This document, ADRs, protocol and plugin guides                          |
| `deploy/`    | Docker Compose development environment and dev image                     |
| `scripts/`   | Repository-wide helper scripts (`check.sh` runs every CI gate)           |

## Backend modules

| Module       | Responsibility                                                                         |
| ------------ | -------------------------------------------------------------------------------------- |
| `core`       | Entity model, event bus, state store, ingestion, zones, rules                          |
| `connectors` | Connector base classes, entry-point registry, built-in connectors, health              |
| `integrations` | HTTP calls to other systems: endpoints with secrets as references, allowed hosts, limits (ADR-0036) |
| `mapping`    | Importers (SVG, DXF, DWG), layer rules, procedural generators, primitives              |
| `widgets`    | Widget packages: loading, validation, SVG-to-geometry, state/event resolution          |
| `views`      | Maps and their versions, views, share links                                            |
| `live`       | View subscriptions: filters and privacy per subscriber, ticks, closing                 |
| `links`      | Cables: their intent stored, their routes on each floor, following their ends          |
| `openings`   | Doors, gates and windows of the published maps as live entities (ADR-0022); elevator cars placed in their shafts, opening their landing doors (ADR-0064), and who rides them (ADR-0068) |
| `stations`   | Shop-floor devices drawn on the maps as live entities, fed by their devices (ADR-0025) |
| `alarms`     | Alarm rules, occurrences and their lifecycle, escalation, notifications (ADR-0027)     |
| `people`     | The registry of people, imported from the personnel system (ADR-0041)                  |
| `energy`     | Meters and their branches, what places use, indicators and baselines (ADR-0048; days without production: ADR-0050; a reference from the first day, the demo's intervention live: ADR-0051) |
| `aas`        | Asset Administration Shells: AASX packages read safely, shells beside entities, views' entities as shells, the AAS API's read logic (ADR-0049; every part a package names read: ADR-0052) |
| `oee`        | Overall equipment effectiveness: the time entities spend in each state, by the hour, their stops one by one with their reasons, and their OEE (ADR-0055) |
| `emulators`  | Devices a site's systems would answer as, for demos and tests: Modbus meters, an AAS repository, OPC UA machines, AMRs in VDA 5050 (`floormesh emulate`) |
| `auth`       | Users, roles, resource permissions, auth providers (local, OIDC), audit                |
| `storage`    | Persistence of state, history and configuration; asset storage                         |
| `editing`    | The editor's operations on a sketch, for agents: ids, presets, conversions, copies     |
| `api`        | REST, GraphQL, WebSocket and MCP wiring; no domain logic                               |

### Dependency rules

Boundaries are enforced by [import-linter](https://import-linter.readthedocs.io)
contracts in `backend/pyproject.toml` and checked in CI:

- `core` is the foundation: it imports no other `floormesh` module and no web
  or persistence framework (FastAPI, Starlette, SQLAlchemy).
- Only `api` may import the web framework. Domain modules expose plain Python
  services that `api` wires to HTTP and WebSocket.

More contracts are added as the modules gain code.

## Core runtime

```
connector ──EntityPatch──► Ingestor.ingest ──► EntityStore (live state, in memory)
                                │
                                ├─► EventBus: entity.updated, zone.exited, zone.entered
                                ├─► ZoneEngine (shapely STRtree per floor)
                                └─► HistoryRecorder ──batches──► HistorySink
```

| Module                     | Responsibility                                                           |
| -------------------------- | ------------------------------------------------------------------------ |
| `floormesh.core.ingest`    | The pipeline: ownership, position reconciliation, merge, events          |
| `floormesh.core.state`     | `EntityStore`: current entities, in memory                               |
| `floormesh.core.bus`       | `EventBus`: per-subscriber bounded queues, never blocks publishers       |
| `floormesh.core.events`    | Event models (`entity.updated`, `zone.entered`, `connector.lost`, …)     |
| `floormesh.core.zones`     | `ZoneEngine`: zone membership and enter/exit transitions                 |
| `floormesh.core.history`   | `HistoryPolicy` sampling, `HistoryRecorder` batching, `HistorySink`      |
| `floormesh.core.recorders` | States (keyframes and changes) and events kept in the history (ADR-0023) |
| `floormesh.core.timeline`  | The history read back: the rows around an instant, entities as they were |
| `floormesh.core.locations` | `LocationIndex`: published storage locations by map and code (ADR-0040) |

The rules (who owns an entity, how out-of-order positions are handled, the
order of events, what happens when a subscriber lags) are in
[ADR-0005](adr/0005-ingestion-semantics.md). The live state is authoritative in
the backend process. An optional Redis mirror is a bus subscriber, not a
storage layer on the ingestion path.

## Connectors and the runtime

`floormesh.runtime.Runtime` wires one process together: the core services
above, a `HistoryRecorder` (in memory until persistence lands) and a
`ConnectorManager`. FastAPI's lifespan starts and stops it. Settings come from
`FLOORMESH_*` environment variables (`floormesh.settings`).

| Module                              | Responsibility                                                                                            |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `floormesh.connectors.base`         | `InboundConnector` (supervised `run()` loop, `emit`) and `OutboundConnector` (bus subscription, `handle`) |
| `floormesh.connectors.registry`     | Connector types from the `floormesh.connectors` entry points                                              |
| `floormesh.connectors.manager`      | Instances as written, the connectors file, building, lifecycle one instance at a time, `lost_after` watchdog |
| `floormesh.connectors.definitions`  | The config a connector gets: `${NAME}` read, secrets' references (`env:`, `file:`) resolved, no literals  |
| `floormesh.connectors.store`        | Instances in the database with revisions, `file` or `database` managed, the file's sync, audit           |
| `floormesh.connectors.service`      | Who writes instances (`connectors:manage`) and what (checked as building would, each problem where it is: `ConfigProblem`); tests and logs |
| `floormesh.connectors.probe`        | Trying a connection before saving: the type's `probe`, or its MQTT `broker` as a client of its own       |
| `floormesh.api.connectors`          | `/api/connectors`: health, types, instances (`If-Match`, JSON or YAML), check, test, restart, log, deliveries |
| `floormesh.connectors.outbox`       | The outbox of outbound connectors (ADR-0042): messages taken in order for a lease, retried with backoff, given up, pruned |
| `floormesh.connectors.outgoing`     | What outbound connectors share: the event's view for conditions and templates, payloads rendered          |
| `floormesh.connectors.webhook_out`  | `webhook-out`: events as HTTP requests, signed (HMAC-SHA256), at least once by default                    |
| `floormesh.connectors.webhook_in`   | `webhook-in`: pushes of other systems, mapped by route as MQTT messages are; entities, locations, assignments |
| `floormesh.integrations.models`     | Integrations as written (ADR-0036): templates, secrets' references, allowed hosts, limits, results        |
| `floormesh.integrations.caller`     | Calls: checked before they leave (encoded values, allowed hosts, rate), limited while they run, logged    |
| `floormesh.integrations.store`      | Integrations in the database with revisions, audit                                                        |
| `floormesh.integrations.service`    | Who reads, writes and tries them (`integrations:manage`); calls for FloorMesh's own features              |
| `floormesh.api.integrations`        | `/api/integrations`: definitions (`If-Match`, JSON or YAML), check, try, log                              |
| `floormesh.people.models`           | The registry of people (ADR-0041): what it keeps of each, and an import's report                         |
| `floormesh.people.imports`          | A CSV file read line by line, its columns checked, and planned against the registry (badges held once)    |
| `floormesh.people.store`            | People in the database with revisions; an import's plan in one transaction; audit without the values     |
| `floormesh.people.service`          | Who reads and writes it (`people:manage`); kept in memory; tracked people by badge; names for the roll call |
| `floormesh.api.people`              | `/api/people`: people (`If-Match`), upsert by external id, CSV import (dry run) and export               |
| `floormesh.people.assignments`      | Assignments as written and read: who, to what (an entity or a place), a shift on a date or times, source |
| `floormesh.people.assignment_store` | Assignments with revisions; each change kept as a revision row, also once the assignment ends            |
| `floormesh.people.assignment_service` | Planned in a view (`assignments:edit`): targets the view shows, shifts from the target's calendar; history with `persons:full` |
| `floormesh.api.assignments`         | `/api/views/{view}/assignments`: by range, `If-Match`, upsert by source and external id, revisions       |
| `floormesh.people.assigned`         | Who is assigned now: the entities' `assigned` and the places', worked out at each change, start and end  |
| `floormesh.telemetry`               | `/metrics`: durations of the periodic loops, and what the backend holds, read at each scrape             |
| `floormesh.capacity`                | What the server carries on this machine, measured at start on private copies of the pipeline, and the load now: the event loop's lag, rates against the capacity (ADR-0033) |
| `floormesh.api.metrics`             | `GET /metrics` behind `FLOORMESH_METRICS_TOKEN`, or open with `FLOORMESH_METRICS_PUBLIC`                  |
| `floormesh.logs`                    | The log: JSON or console, the request's id in every line, the last warnings and errors kept              |
| `floormesh.api.requests`            | Each request's id (`X-Request-ID`), and one line per request                                            |
| `floormesh.api.bodies`              | A request's body read to its end before an answer that comes first (a 413, a 401 on an upload): a proxy still sending it would see the connection reset |
| `floormesh.api.system`              | `GET /api/system` for the System page (administrators)                                                  |
| `floormesh.connectors.health`       | State machine, counters, message rate; `connector.lost/restored`                                          |
| `floormesh.connectors.simulator`    | Deterministic AGVs, people, sensors, crews, cars and vehicles on missions between floors, for demos       |
| `floormesh.connectors.stock`        | A simulated warehouse system: the state of a map's storage locations, tasks for the AGVs (ADR-0040)        |
| `floormesh.connectors.log`          | Outbound: bus events to the log                                                                           |
| `floormesh.connectors.mqtt`         | Broker settings, named topic patterns, MQTT clients (aiomqtt)                                             |
| `floormesh.connectors.mapping`      | Declarative message → `EntityPatch` (or location state) mapping: JSONPath, templates, units               |
| `floormesh.connectors.templates`    | `{placeholder}` templates, no logic                                                                       |
| `floormesh.connectors.mqtt_generic` | `mqtt-generic` (in) and `mqtt-generic-out` (out); `map_message`, also for trying a mapping               |
| `floormesh.connectors.vda5050`      | VDA 5050 2.x and 3.0: `state`, `visualization`, `factsheet`, `connection` → AGVs, their size and route; instant actions and orders out, to each vehicle in its version; a fleet's profile ([ADR-0047](adr/0047-vda5050-in-and-out.md), [ADR-0067](adr/0067-vda-5050-3-0.md)) |
| `floormesh.connectors.omlox`        | omlox hubs: locations over the hub's WebSocket, trackables, WGS 84 by a georeference, fences ([ADR-0046](adr/0046-omlox-hubs.md)) |
| `floormesh.connectors.modbus`       | Modbus TCP, read-only: declared register maps and SunSpec meters (models 201–204), polled ([ADR-0048](adr/0048-energy.md)) |
| `floormesh.connectors.aas`          | AAS repositories (API v3), read: shells, submodels and their files, synced beside entities ([ADR-0049](adr/0049-asset-administration-shell.md)) |
| `floormesh.connectors.opcua`        | OPC UA servers, as a client: security, servers trusted by their certificate, FloorMesh's certificate kept encrypted in the database; devices' nodes by NodeId (namespace URI) or browse path, one subscription, one patch a device; Machinery's machines found, identified, their states followed; a server browsed for its nodes; the methods and writes an instance declares, as commands ([ADR-0054](adr/0054-opc-ua-in.md)) |
| `floormesh.emulators.opcua`         | Machines served over OPC UA as OPC 40001-1 Machinery has them, living by the shifts, for demos and tests ([ADR-0054](adr/0054-opc-ua-in.md)) |
| `floormesh.emulators.vda5050`       | AMRs in VDA 5050 2.0 and 3.0 over MQTT, on missions of their master control by their profile's journeys, a map a floor, booking elevators' cars through FloorMesh; orders and instant actions taken ([ADR-0067](adr/0067-vda-5050-3-0.md)) |
| `floormesh.connectors.envsubst`     | `${NAME:-default}` in connector configuration                                                             |

Instances live in the database
([ADR-0032](adr/0032-connector-instances-in-the-database.md)): at start the
runtime writes the connectors file's instances into it (checked as a whole: a
problem refuses the start), then builds every enabled instance it holds; one
that cannot be built is left out with an `error` health. Instances are stored as
written: secret fields (`SecretStr` in the type's config model) hold references,
`env:NAME`, `file:/path` or `${NAME}`, resolved only when the connector is built,
so no secret reaches the database, the API or the logs; validation errors are
described without their values. Without a database, the file is read directly.
A change saved through `ConnectorService` is applied at once to that instance
only (`ConnectorManager.apply`, `restart`, `remove`, one change at a time):
disabling stops it on purpose, so no `connector.lost` is published or recorded;
removing it removes its source's entities; a replaced instance that was lost
announces `connector.restored` when it connects.

See [connectors.md](connectors.md) for configuration and for writing a
connector plugin. The MQTT connectors are declarative: JSONPath and
`{placeholder}` mappings, no code per site
([ADR-0012](adr/0012-declarative-mqtt-connectors.md)).

## Map pipeline

```
site.yaml + DXF/SVG/DWG ──importers──► shapes (site metres, by layer)
                        ──layer rules──► generators ──► FloorScene (scene.json)
                                                    └─► zones → ZoneEngine
FloorScene ──trimesh──► scene.glb (y-up)      SceneCache: assets keyed by source hash
```

| Module                             | Responsibility                                                                                                   |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `floormesh.mapping.manifest`       | Site manifest: floors, sources (units, offset, calibration, what to leave out: ADR-0057), layer rules            |
| `floormesh.mapping.patterns`       | The manifest's regular expressions, run by RE2 in linear time ([ADR-0044](adr/0044-layer-rule-patterns-re2.md)) |
| `floormesh.mapping.sketch`         | Sketch documents: what the editor draws, GeoJSON in site metres ([ADR-0016](adr/0016-non-destructive-editor.md)) |
| `floormesh.mapping.importers`      | Registry (`floormesh.importers`); SVG, DXF, DWG (external converter), GeoJSON sketches                           |
| `floormesh.mapping.analysis`       | What a drawing holds before any build, and what a source's fields make of it ([ADR-0057](adr/0057-real-drawings.md)) |
| `floormesh.mapping.fill`           | The area a click lands in, closed by what stands around it (the editor's **Fill area**)                          |
| `floormesh.mapping.calibration`    | Least-squares similarity fit from anchor points                                                                  |
| `floormesh.mapping.generators`     | Registry (`floormesh.generators`); floor, wall, rack, zone, passthrough, ignore                                  |
| `floormesh.mapping.racks`          | Structured racks: runs, bays, levels and slots ([ADR-0040](adr/0040-storage-locations.md))                      |
| `floormesh.mapping.locations`      | A floor's storage locations: racks' slots with codes, those drawn by hand ([ADR-0040](adr/0040-storage-locations.md)) |
| `floormesh.mapping.builder`        | `SitePipeline`: sources → scenes and zones (rules, or the generator a shape names); source hash and pipeline fingerprint |
| `floormesh.mapping.verticals`      | Stairs, ramps and elevators: gathered from every floor's sketch before any floor is built, the floors they go through cut, their ceilings too, an elevator's walls and landing doors on every floor it joins ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)) |
| `floormesh.mapping.profiles`       | How people and vehicles get about a map: the built-in profiles and a map's own, what each may take between floors, how many a car carries ([ADR-0066](adr/0066-movement-profiles.md)) |
| `floormesh.mapping.stairs`         | Stairs' flights, steps and landings, and ramps' slopes, from their walking line, as the editor's engine works them out (`contracts/editing/stairs.json`, `ramps.json`) |
| `floormesh.mapping.journeys`       | Journeys between floors: the floors' walking grids joined at their stairs', ramps' and elevators' landings, walks guessed by one search per point then worked out where the journey goes ([ADR-0065](adr/0065-journeys-between-floors.md)) |
| `floormesh.mapping.gltf`, `.cache` | `scene.glb` baking; scenes cached in the asset storage, keyed by source hash and pipeline                        |
| `floormesh.mapping.jobs`, `.worker` | Analyses, estimates and builds in processes of their own, used once, bounded in time and memory; what a build gives back (scenes as JSON, zones, issues) ([ADR-0061](adr/0061-map-jobs-in-processes.md)) |
| `floormesh.mapping.phases`         | Where a job's time goes, for its log line and the benches                                                        |

Scenes go out as the store keeps them (`floormesh.api.scenes`): their JSON gzipped once,
when built, an ETag from their build, `304` to a client that has them. The backend reads a
scene only for its own use (routes around walls, bounds, an agent's queries), once, in a
thread, keeping the last four read; zones and what checks find come from each build's
report, stored with its scenes.

See [maps.md](maps.md) for the manifest reference and
[ADR-0008](adr/0008-map-pipeline.md) for the design. `floormesh map build
SITE_DIR` builds a site from the command line.

## Maps, views and share links

`floormesh.views` holds the services behind `/api/maps`, `/api/views` and
`/api/share` ([views.md](views.md), [ADR-0009](adr/0009-maps-views-and-shares.md)):

| Module                    | Responsibility                                                                                                                                                                                                    |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `floormesh.views.maps`    | Maps and versions (one draft, published, archived), content-addressed source files, builds and scene cache, publish/rollback with floor and zone uniqueness                                                       |
| `floormesh.views.views`   | View definitions (spec §10.2): validation against readable maps and their floors, revisions, public-view privacy rule                                                                                             |
| `floormesh.views.shares`  | Share links: hashed tokens, expiry, password, embed, revocation listeners, visit counts                                                                                                                           |
| `floormesh.views.manual`  | Entities people place and move (source `manual`), and positions they give connector assets: database first, then the ingestor ([ADR-0017](adr/0017-manual-entities-and-dragging.md))                              |
| `floormesh.views.widgets` | Widgets defined in the web client: versions (one draft, published, archived), files by content, clones of system widgets, publish/rollback, where they are used ([ADR-0018](adr/0018-widgets-in-the-database.md)) |
| `floormesh.views.location_states` | Storage locations' state from warehouse systems: by map and code, from the API and, queued, from connectors (ADR-0040) |
| `floormesh.views.models`  | Contract models (`MapInfo`, `ViewSpec`, `ShareCreated`, ...)                                                                                                                                                      |
| `floormesh.views.errors`  | Domain errors mapped to HTTP by `floormesh.api.errors`                                                                                                                                                            |

The runtime loads the zones of every published map into the zone engine at
start, and again after every publish, rollback or deletion. With
`FLOORMESH_DEMO_SEED` and `FLOORMESH_DEMO_SITE_DIR`, it publishes the demo site
and its views on the first start. With `FLOORMESH_HISTORY_BACKFILL` (`1h` in
the development stack) and no history yet, it also makes up that much of the
past (`floormesh.connectors.backfill`, ADR-0023): the site's simulators run in
simulated time through a pipeline of their own, recording positions, states,
zone and widget events as the live one does, while the live site starts.

## Widgets

`floormesh.widgets` loads widget packages and resolves how each entity looks
([widgets.md](widgets.md), [ADR-0010](adr/0010-widgets.md)):

| Module                         | Responsibility                                                                                                                                                                    |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `floormesh.widgets.models`     | `widget.yaml` (base, states, events, parts) and `ResolvedWidget`                                                                                                                  |
| `floormesh.widgets.meshes`     | SVG icon → flat mesh with vertex colours and `_PART`; model checks                                                                                                                |
| `floormesh.widgets.procedural` | Procedural models: mesh generators as plugins (`floormesh.mesh_generators`), parts, variants with an entity's parameters ([ADR-0022](adr/0022-procedural-models-and-openings.md)) |
| `floormesh.widgets.package`    | Building and validating a package, from a directory or from files in memory; meshes built once                                                                                    |
| `floormesh.widgets.files`      | Which files a package may use, their limits, SVG safety                                                                                                                           |
| `floormesh.widgets.registry`   | All packages (built-in `generic` + `FLOORMESH_WIDGETS_DIR`); most specific match                                                                                                  |
| `floormesh.widgets.engine`     | Event occurrences from the bus (durations, clearing events), and resolution                                                                                                       |
| `floormesh.widgets.actions`    | The actions a widget offers now, their fields checked and their effects filled ([ADR-0025](adr/0025-places-and-shop-floor-devices.md)): `set`, `command`, `call` (ADR-0036)       |
| `floormesh.widgets.metrics`    | Derived metrics over windows, from running totals of what they read; set every 2 s, warmed from the history ([ADR-0026](adr/0026-derived-metrics.md))                             |
| `floormesh.widgets.totals`     | Hourly totals: counters' growth spread over the hours between readings, coverage, increments written every minute and added up ([ADR-0048](adr/0048-energy.md)); their days in the site's time kept with them in PostgreSQL ([ADR-0056](adr/0056-daily-totals.md)) |
| `floormesh.widgets.presence`   | Entities silent past their widget's `offline_after` go `offline`, back as they were with their next patch; `presence.expected` ([ADR-0037](adr/0037-presence.md))                 |
| `floormesh.widgets.probes`     | Widgets' probes: an integration called as a condition becomes true on an entity (never offline, a cooldown), its answer into the journal and attributes                           |
| `floormesh.widgets.cards`      | Cards (ADR-0038): their content checked, their `values` worked out from other entities and integrations                                                                           |

Configuration YAML is read through `floormesh.yamlio` (YAML 1.2 booleans).

## Live subscriptions

`floormesh.live` streams views over `/ws`
([protocol](../contracts/ws-protocol.md), [ADR-0011](adr/0011-live-subscriptions.md)):

| Module                    | Responsibility                                                                                                                                                                    |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `floormesh.live.protocol` | Protocol v1 messages (`WsSubscribe`, `WsSnapshot`, `WsDelta`, ...) and close codes                                                                                                |
| `floormesh.live.embed`    | The embedding protocol's messages (ADR-0035): what a host page and a framed view say over `postMessage`, for the contracts only                                                   |
| `floormesh.live.privacy`  | Pseudonyms, anonymization, head counts, effective privacy                                                                                                                         |
| `floormesh.live.view`     | A view compiled for one subscriber: subjects, filters, payloads                                                                                                                   |
| `floormesh.live.access`   | `ViewAccess`: grants a view to a user or a share link, for the WebSocket and GraphQL                                                                                              |
| `floormesh.live.hub`      | Subscribe and authorize, one tick for all sessions, one feed per view and privacy, coalescing, limits, closing on revoke, change, access changes and revalidation                 |
| `floormesh.live.history`  | Replay through a view: trails of what it shows now, on its floors (and zones)                                                                                                     |
| `floormesh.live.replay`   | Replays as it was (ADR-0023): the view at an instant and what changed after it, filters on the data of then, today's privacy                                                      |
| `floormesh.live.analysis` | Analyses of a view's past (ADR-0023): stays in zones, roaming and ping-pongs between access points, doors and gates                                                               |
| `floormesh.live.heatmap`  | Heatmaps of a view's past (ADR-0023): time spent, WiFi signal, dead zones and roaming per cell of a floor, counted as a replay would; cached once the range is over               |
| `floormesh.live.moves`    | Placing and moving entities by hand through a view: permission, what the view shows, the widget's constraints, rate limits ([ADR-0017](adr/0017-manual-entities-and-dragging.md)) |
| `floormesh.live.messages` | Entities' messages through a view: posted with `entities:operate`, read from the history as each entity's journal                                                                 |
| `floormesh.live.links`    | Links a session shows: relations of the entities it sees, only between two it presents, with a reverse index to follow their ends ([ADR-0021](adr/0021-links.md))                 |
| `floormesh.live.cables`   | Cables through a view: what it shows, `links:edit`, previews, "follow walls", freezing, reports and bills of materials                                                            |
| `floormesh.live.search`   | Search in a view (ADR-0040): its locations' codes, the articles they hold (their state, or an integration), the entities it shows as it shows them                                 |

`floormesh.links` holds the cables of the workspace ([links.md](links.md)):
`links.service` keeps their intent in the `links` table (revisions, audit),
computes their routes from where their ends are, again for the legs next to an
end that moved, and publishes `link.updated`; `links.routing` finds automatic
routes on a graph per floor (trays first, then along walls, racks and columns
widened by a clearance, A*), rounded to the millimetre, with risers between
floors.

Sessions that see the same thing (the same view and revision, privacy and
abilities) share one `LiveFeed`: it works out what changed at each tick for
them all, serializes each message once and hands the text to each session's
outbox; a session only sends. One that falls more than 64 messages behind (a
slow network) gets the feed's current state as a snapshot instead, so it holds
back no one ([performance.md](performance.md)).

A `subscribe` with `entities` (a component that shows a few, ADR-0035) gets a
feed of its own for that list, shared by the sessions that name the same ones.
It evaluates only the entities named (and, in a view that anonymizes people,
those whose pseudonym was named), keeps those the view shows under the ids
named, and sends no head counts, which a few people could give away.

`floormesh.api.ws` only adapts Starlette's WebSocket and checks the handshake's
`Origin`.

## GraphQL

`floormesh.api.graphql` serves read-only GraphQL at `/graphql` with Strawberry
([graphql.md](graphql.md), [ADR-0013](adr/0013-read-only-graphql.md)). Its
resolvers call the same services as REST. Live entities and history come from
`floormesh.live`, so GraphQL and the WebSocket apply one set of filters and
privacy rules. The schema is published as `contracts/floormesh.graphql`.

```mermaid
flowchart LR
  BUS[Event bus] --> HUB[LiveHub: tick]
  WE[Widget engine: drain_changed] --> HUB
  HUB -->|changed ids| S1[Session: view A, user]
  HUB -->|changed ids| S2[Session: view B, share link]
  S1 --> V1[subject → filters → payload]
  S2 --> V2[subject → filters → payload]
  V1 --> WS1[/ws/]
  V2 --> WS2[/ws/]
  SH[Share revoked] -.close.-> S2
  VW[View changed] -.close.-> S1
```

## MCP

`floormesh.api.mcp` serves the Model Context Protocol at `/mcp`, for agents
([ADR-0060](adr/0060-an-mcp-server-for-maps.md)). It uses the official SDK's
Streamable HTTP without sessions, which answers 2026-07-28 and earlier revisions.
`McpEndpoint` checks the request before the SDK reads it:

- an `Origin`, when there is one, must be a trusted origin;
- the caller is a bearer, an API token or an external issuer's JWT, never the session
  cookie.

The caller is then in a context variable for the tools. Like GraphQL's resolvers, the
tools call the same services as REST, with the caller's permissions. What a floor holds
is asked of `floormesh.mapping.query`: a `FloorIndex` of the scene's boxes, made once
for each published version or draft revision of a floor, answers kinds, layers, names,
boxes, nearness and what holds a point. `floormesh.mapping.render` draws a floor, or
part of it, as a PNG with Pillow, for an agent to see what it made. The tools' reference,
[mcp-tools.md](mcp-tools.md), is written from the server's own lists
(`floormesh.api.mcp.reference`, with the contracts), and a test keeps it current.

What the editor does to a sketch, agents do through `floormesh.editing`: ids of new
features, what shapes are drawn as (its presets, written to `contracts/presets.json` for
the editor), conversions of the drawings, copies and rows of racks. The editor's engine
and `floormesh.editing` pass the same test vectors (`contracts/editing/`).

What the draft's checks find and what the build warns of come in English and as phrases,
a key and its values (`floormesh.core.phrases`, ADR-0074): `Issue.phrase`, and
`FloorBuildInfo.warning_phrases` beside `warnings`. The English of each key is in a
phrasebook (`mapping/check_phrases.py`, `mapping/generators/phrases.py`) whose `say` gives
the English and the phrase at once; `contracts/phrases.json` holds them all for clients. A
warning keeps its phrase through the build as a `str` that carries it (`Warned`), and the
report stored with the scenes keeps it beside the English.

## The agent

The agent of map editors ([ADR-0071](adr/0071-an-agent-in-the-map-editor.md)) and of live
views ([ADR-0072](adr/0072-the-agent-in-a-live-view.md), [agent.md](agent.md)) runs in a
service of its own, `agent/` in the repository: Claude Code through the Claude Agent SDK,
FloorMesh's MCP server its only tool, or a script for tests. The backend's side is
`floormesh.agent`:

| Module                       | What it does                                                                     |
| ---------------------------- | -------------------------------------------------------------------------------- |
| `floormesh.agent.protocol`   | The editor's, the view's and the service's messages ([agent-protocol.md](../contracts/agent-protocol.md)) |
| `floormesh.agent.tokens`     | Delegated tokens: the person's access on one map, or `read` on one view and its maps; on `/mcp` only, revoked with the session |
| `floormesh.agent.gateway`    | Pages' connections (editors, views), conversations' turns and sessions, limits, the idle timeout, what the agent shows in a view |
| `floormesh.agent.store`      | Conversations on a map or a view, and their turns as the chat shows them again, forgotten after a while |
| `floormesh.agent.proposals`  | What the agent proposes in a view: checked with the person's permissions, waiting for their answer, carried out on yes as the person; the registry's people as references ([ADR-0073](adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)) |
| `floormesh.agent.prompt`     | FloorMesh's system prompts with the map's or the view's facts, and each message's context |
| `floormesh.agent.service`    | The agent service's WebSocket, one a conversation, signed with the shared secret |
| `floormesh.api.agent`        | `/api/maps/{slug}/agent` and `/api/views/{slug}/agent`: the pages' WebSockets, and the person's conversations |

A turn belongs to the gateway, not to the editor that asked: it goes on when the editor
closes, and the editors showing the conversation are told what the agent does. A
conversation's session in the service is opened for its first message and let go when
no editor has shown it for a while, or to make room for another's, its token revoked
first; its next message resumes it. One process holds the conversations under way (the
backend is one process): a restart ends their turns in error. When a turn begins, the
map service keeps the draft as it is (`DraftSnapshot`: its manifest and its files' hashes,
in the turn's row), and Undo puts it back with `restore_draft`, which the draft's ETag
when the turn ended guards.

In the web client, `AgentChat` (`src/lib/agent-chat.ts`) holds a conversation over the
WebSocket, opening it again when the connection drops; `AgentPanel` shows it in the editor,
and on the page of a map whose draft has no floor yet, the agent's Markdown through `marked`
and DOMPurify, without links, images or HTML. The editor follows the draft with
`EditorSession.followed`: a revision's elements are loaded first, one load at a time, and
what it touched is outlined at once; the floor is built again after.

In a live view the same panel is the side panel's **Agent** tab (`on: 'view'`): `LiveMap`
gives each message the view's context (`ViewContext`), and shows what the agent shows
(`show`) through the engine's `markShown` (violet rings that follow entities, bands around
zones) and its location rings, framed with `shownBounds`. A view's turn locks no draft and
has no snapshot: the gateway tells its `show` events to the pages showing the
conversation, and the turn's row keeps the last one (`shown`). A `proposal` lands in its
turn (`ChatTurn.proposals`, in place of what it was); one that comes to wait is
`ChatState.proposed`, which the panel shows on the map with its text as the note, brings
its card into view, and for which `LiveMap` brings the Agent tab up. The card's **Do it**
and **No** send `decide`. When its tab comes up, the panel's list starts from the latest
turn (a `ResizeObserver`: a hidden list cannot scroll).

What the agent proposes in a view (`propose_action`) goes through `Proposals`: the alarms',
widget actions', stops' and assignments' services each check it first as the person, with
the same code that guards their own moves (`AlarmService.check`, `ActionService.check`,
`OeeService.check_reason`, `AssignmentService.check_create` and `check_end`), so that what
the person could not do never reaches them. It then waits, one at a time in a conversation;
on yes `Proposals` reads the person's permissions again and calls the service as them,
under `audit.through(proposal=…)`. Waiting proposals live in the process: the turn's row
keeps each as it is (`proposals`), and one left waiting by a restart reads as stopped.
The MCP tools `propose_action`, `view_actions` and `find_people` reach `Proposals` through
the gateway (`AgentGateway.propose`, `abilities`, `find_people`), which knows the
conversation's person, its view and the turn under way, checks the switches
(`FLOORMESH_AGENT_ACTIONS`, the view's `agent_actions`) at each call, and tells the
conversation's pages of each proposal (`proposal`). A page's `decide` goes to
`Proposals.decide`; an answer too late is sent back to that page from the turn under way
or the turn's row (`ConversationStore.proposal`). Stop and the turn's end stop what waits;
a proposal keeps waiting when the person's pages close, as a turn goes on. The view's prompt says how to propose
only where they are on; otherwise the agent reads only, as before. The agent service lets
a tool take 3 minutes (`MCP_TOOL_TIMEOUT` for Claude Code, the scripted agent's client).

## Authentication and access

`floormesh.auth` implements sign-in and the access policy
([ADR-0007](adr/0007-access-control.md)), modelled on Gitea: instance
administrators; teams with `read`/`write`/`admin` on all or selected maps and
views, and extra permissions (`persons:full`, `entities:move`,
`widgets:manage`, `links:edit`, `entities:operate`, `alarms:ack`,
`alarms:shelve`, `alarms:manage`, `evacuation:call`, `connectors:manage`,
`integrations:manage`, `locations:write`, `people:manage`, `assignments:edit`, `connectors:push`, `maps:create`, `views:create`: the last two
apart, so that some may make views of maps that others make); per-resource
collaborators; and `private`/`workspace`/`public` visibility. Effective access
is the highest that applies.

| Module                                      | Responsibility                                                                        |
| ------------------------------------------- | ------------------------------------------------------------------------------------- |
| `floormesh.auth.access`                     | Pure policy: `access_to`, `can`, `can_create_maps`, `can_create_views`, `has_permission`, `can_manage_widgets`, `can_manage_alarms`, `can_manage_people` |
| `floormesh.auth.directory`                  | Users and teams in the database, audited; builds `Principal`s                         |
| `floormesh.auth.providers`                  | Password providers (local now, LDAP later)                                            |
| `floormesh.auth.oidc`                       | OpenID Connect: sign-ins in progress, discovery, keys, code exchange, ID token checks |
| `floormesh.auth.tokens`                     | API tokens: their service accounts, grants, hashes, expiry and revocation            |
| `floormesh.auth.issuers`                    | External issuers' JWTs: routing by `iss`, keys (JWKS or file), signature and claim checks |
| `floormesh.auth.delegated`                  | Signing in on the password form with an issuer's accounts: the issuer's login endpoint, its answers |
| `floormesh.auth.sessions`                   | Server-side sessions: hashed tokens, idle timeout and max age                         |
| `floormesh.auth.throttle`                   | Failed sign-ins per account and per client address                                    |
| `floormesh.auth.service`                    | Sign-in (password or identity provider), sign-out, password changes                   |
| `floormesh.api.auth`, `floormesh.api.users` | `/api/auth/*` (with `/api/auth/oidc/{provider}/start` and `/callback`, `/api/auth/token-exchange`); `/api/users`, `/api/teams`, `/api/identity-sources` (administrators) |
| `floormesh.api.tokens`                      | `/api/tokens` (administrators)                                                        |
| `floormesh.api.aas`                         | `/api/aas/shells` (administrators); an entity's shell and its files under `/api/views/{view}/entities/{id}/shell`; each view's AAS repository at `/api/views/{view}/aas/v3` |
| `floormesh.api.aas_repository`              | The AAS API v3's read routes over an AAS source (`floormesh.aas.repository`): FloorMesh's own, the emulator's |
| `floormesh.api.cors`                        | CORS on the API for the trusted origins only (ADR-0035)                               |

Users sign in with their username (default) or their e-mail address
(`FLOORMESH_AUTH_LOGIN_FIELD=email`). The session is an `HttpOnly`,
`SameSite=Lax` cookie. Every state-changing request carries the
`X-FloorMesh-Request` header (CSRF protection). On the first start, the
administrator `admin` / `segreta` is created.

A password someone else chose is good for choosing a new one only
(`password_change_required`): the first administrator's in production, an
administrator's reset of another user's password, and
`floormesh users password --must-change`. Until the user changes it,
`AuthService.principal` counts the session as signed out. Only the account's
own endpoints take it (`/api/auth/me`, `/session`, `/me/locale`, `/password`, `/refresh`), the other
REST endpoints answer 403, and the WebSocket and GraphQL see nobody signed in. The
client's router sends the user to the account page first.

The language a person chose for the interface goes with them (`users.locale`,
[ADR-0074](adr/0074-the-interface-in-more-languages.md)): `PUT /api/auth/me/locale` with a
language tag, or `null` for the browser's; `/api/auth/me` says it, and the client speaks
it on every device the person signs in on, over the browser's. Not for an agent acting
for the person, nor a service account.

`/api/auth/me` (and the answers of `/login` and `/refresh`) also says whether the instance
runs the agent (`agent`, [ADR-0071](adr/0071-an-agent-in-the-map-editor.md)), so that the
client offers it before any map exists: a new map started with the agent.

The web client asks who is signed in with `GET /api/auth/session`, which answers `{user}`,
`null` when no one is, without an error: a browser opening a page signed out logs no 401
(`/api/auth/me` answers 401 then, as API clients expect).

People can also sign in through OpenID Connect identity providers
(`FLOORMESH_OIDC_PROVIDERS`, [ADR-0030](adr/0030-openid-connect-sign-in.md)):
the Authorization Code flow with PKCE, ending in the same session cookie as a
password sign-in, so REST, GraphQL and the WebSocket see no difference.
`SignIns` keeps the state, nonce and PKCE verifier of each sign-in in progress
in memory for 10 minutes; the state is used once and must match a cookie of the
browser that started it. `OidcProvider` reads the discovery document and the
keys once (the keys again, at most once a minute, for a token naming a key it
does not have), exchanges the code, and checks the ID token with joserfc. An
identity is `user_identities (provider, subject)`; its first sign-in creates a
user without a password, or links an existing one when the provider is set to
(`link_existing`, never an administrator). `/api/auth/config` lists the
providers for the sign-in page's buttons. At every sign-in the provider's
groups decide the teams its `group_teams` names (the others are left alone) and,
with `admin_groups`, whether the user is an administrator (never the last one
demoted). `FLOORMESH_AUTH_LOCAL_SIGN_IN=administrators` keeps passwords for
administrators, the way in when the provider is down.

Machines use API tokens ([ADR-0031](adr/0031-api-tokens.md),
[the guide](api-tokens.md)): `Authorization: Bearer fmt_…` on REST, GraphQL and
the WebSocket's handshake. `AuthService.principal` tells them from session
tokens by their prefix, so every path that takes a session takes a token. Each
token has its own service account (`users.is_service`: no password, never
signs in, no workspace member) for everything that records who did something,
and its own grant, shaped like a team's: `read` or `write` on every map and view
or on selected ones, and permissions. Only the SHA-256 is stored; revoking a
token deactivates its account. Requests with a bearer token skip the CSRF
header check.

People's own access tokens are bearers too, when an intranet's identity service
issues them ([ADR-0034](adr/0034-external-json-web-tokens.md)): a JSON Web Token
signed by an issuer of `FLOORMESH_JWT_ISSUERS`. `AuthService.principal` tells a
JWT by its shape (three base64url parts), and `JwtIssuers` routes it by its
unchecked `iss` to the issuer that checks it with its own keys (a JWKS read once,
again at most once a minute for an unknown `kid`, or a key file), an asymmetric
algorithm of its list (`EdDSA` and `Ed25519` alike), its `iss`, one of its
`audiences`, and `exp`, `nbf` and `iat` within its leeway. The first time a
token is seen, its user is found, linked or made and its groups synced into
teams exactly as at an OpenID Connect sign-in (`user_identities` with the
issuer's name). The token's user is then kept in memory until `exp`, so later
requests with it check nothing but that user. A lock makes one user of
simultaneous first requests. A session cookie that looks like a JWT is ignored:
JWTs count only as `Authorization: Bearer`.

`POST /api/auth/token-exchange` turns such a token into a session for pages that
cannot send a bearer (a view in a frame, a component on the WebSocket). The
session is **bound to the token**: its `expires_at` is the token's `exp` plus the
issuer's `session_grace` (5 minutes), within `session_max_age`. A newer token of
the same person renews the browser's session (`SessionStore.extend`: the same
cookie, which is set again to last as long). A token of someone else ends the
browser's session and makes a new one. Each token (issuer and `jti`) is exchanged
once. When no newer token comes, which is what happens once the identity service
stops issuing them, the session ends minutes after the last token, and the live
hub's periodic check closes its WebSockets.

An issuer with a `login` signs its accounts in on the password form
(`floormesh.auth.delegated`). After the local providers, `AuthService.login`
posts the username and the password to the issuer's endpoint, as JSON or as the
OAuth 2.0 password grant, checks the access token it gets back with the issuer's
keys, and makes a session lasting the issuer's `max_age`, keeping no refresh
token. The issuer's 429 becomes FloorMesh's, without a failure counted. An issuer
that cannot be reached, or that gives a token FloorMesh does not take, is a 503.
`AuthConfig.password_delegates` gives the sign-in page the issuers' labels.

Administrators manage users and teams on the **Users and teams** page
(`/admin/users`): people (service accounts are the Tokens page's) with how they
sign in, their teams and their last sign-in, made administrators, deactivated or
given a password to change; teams with their access, resources, permissions and
members; and, read-only, what the identity providers' and issuers' groups make
(`GET /api/identity-sources`: the configuration's `group_teams` and
`admin_groups`, with the teams named that do not exist). A team that groups fill
says so, since its members change at the next sign-in.

FloorMesh embeds in the pages of the origins it trusts
([ADR-0035](adr/0035-embedding-in-other-sites.md)): `FLOORMESH_ALLOWED_ORIGINS`
and the public URL (`Settings.trusted_origins`). Those origins may frame every
page of the web client (`frame-ancestors`; share pages keep
`FLOORMESH_EMBED_ORIGINS`). They may call `/api` and `/graphql` with the person's
session: `floormesh.api.cors.TrustedOrigins` answers CORS for them only, echoing
the origin with credentials, and never `*`. They may also use the session on the
WebSocket. The WebSocket checks the origin of a session cookie only: a bearer
token works from anywhere, like a share token.

`/v/<slug>?embed=1` is a view framed in a host page: the map alone, without the
app's header, as the person may see it. The router lets it open without a
session, and `src/lib/embed.ts` finds the host: the page's `referrer` (or
`location.ancestorOrigins`) when it is one of `AuthConfig.trusted_origins`. It
then signs in with the host's token over `postMessage`
([contracts/embed-protocol.md](../contracts/embed-protocol.md)):
`floormesh:auth-required`, `floormesh:token`, the exchange, and
`floormesh:token-expiring` two minutes before the session from it ends. A host
that signed in itself, as `<floormesh-map>` does through the components'
connection, answers `floormesh:session` instead: the frame reads that session
from its cookie, the page's on the same site, and the page renews it; none
there is `not_signed_in` ([ADR-0070](adr/0070-one-exchange-a-page.md)). It
talks with its parent only, at that origin only.

Once the map's first snapshot is in, the view says `floormesh:ready` and takes
the host's commands: `ViewPage` hands them to `LiveMap.command()` (select,
follow, highlight, fit, open a window), which answers why when it cannot, and
passes the map's `pick`, `selection` and `alarms` events back to the host. The
messages are pydantic models in `floormesh.live.embed` (`EmbedFromHost`,
`EmbedFromView`), only for the contracts: the server never sees them.

The web components ([embedding.md](embedding.md)) are `src/embed/`, built by
`vite.embed.config.ts` into `dist/embed/v1/floormesh.js`, one ES module without
Vue or Three.js; the backend serves it with `Access-Control-Allow-Origin: *`.
`<floormesh-map>` frames a view and speaks the protocol above for the page;
`<floormesh-entity>` and `<floormesh-alarms>` subscribe through `LiveClient` to
one entity or none (`entities`), after exchanging the page's token for a
session (`src/embed/connection.ts`). They speak the language of the nearest `lang`
(`src/embed/texts.ts`, texts in `src/locales/embed/`), and the map's frame the same
(`?embed=1&lang=…`). In development the Vite server answers
`/embed/v1/floormesh.js` from the sources, and lets the trusted origins read
them (`server.cors`).

Live subscriptions follow access changes at once (`floormesh.auth.changes`):
the directory (users, passwords, teams, their members, resources and
permissions, groups synchronized at sign-in), the session store (sign-outs,
sessions ended for a user) and the token store (revocations) publish an
`AccessChange` once it is committed, naming the users concerned or the
credential that ended. The live hub closes the subscriptions of an ended
credential without a query, and checks those of the users named again as its
periodic revalidation does: no access left is `access_ended`, other
permissions or another privacy of people is `view_changed`. The periodic
check remains for expiries, timeouts and changes made by other processes.

## Persistence

PostgreSQL 18 is the only database ([ADR-0006](adr/0006-persistence-and-object-storage.md)).
`floormesh.storage` holds the tables (`tables.py`), the engine and naming
convention (`database.py`), Alembic migrations (`migrations/`, applied with
`floormesh db upgrade`), the PostgreSQL history sink, the history's daily
partitions (`partitions.py`) and the asset storage.

| Table                                        | Content                                                                                                                         |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `workspaces`                                 | Tenants; a `default` workspace for now                                                                                          |
| `users`, `memberships`                       | Accounts (username, optional e-mail, `is_admin`) and workspace membership                                                       |
| `teams`, `team_members`, `team_resources`    | Teams: access level on all or selected resources, permissions (`maps:create` and `views:create` among them)                     |
| `collaborators`                              | Per-map or per-view access of one user                                                                                          |
| `sessions`                                   | Browser sessions (hashed tokens)                                                                                                |
| `maps`, `map_versions`, `map_files`          | Sites, their draft/published versions (at most one draft) and source files                                                      |
| `views`, `share_links`                       | Saved views and their hashed, revocable share tokens                                                                            |
| `widgets`, `widget_versions`, `widget_files` | Widgets defined in the web client, their draft/published versions and files ([ADR-0018](adr/0018-widgets-in-the-database.md))   |
| `manual_entities`                            | Entities placed by hand, and positions given by hand to connector assets ([ADR-0017](adr/0017-manual-entities-and-dragging.md)) |
| `people`                                     | The registry of people: name, external id and badge (each unique when given), department, active ([ADR-0041](adr/0041-people-and-assignments.md)) |
| `connector_outbox`                           | What outbound connectors deliver at least once: the message, attempts, delivered or given up ([ADR-0042](adr/0042-exchanges-with-other-systems.md)) |
| `assignments`, `assignment_revisions`        | A person assigned to an entity or a place, by shift or times, unique by source and external id; every change kept (removed with the person) |
| `audit_log`                                  | Who changed what, when                                                                                                          |
| `position_history`                           | Sampled positions, keyed by `(entity_id, ts)`, BRIN on `ts`, one partition a day ([ADR-0023](adr/0023-history-and-replay.md))   |
| `entity_history`                             | States over time: keyframes (`full`) and changes, keyed by `(entity_id, ts)`, one partition a day                               |
| `event_history`                              | Events of the bus (zones, links, doors, widget events), one partition a day                                                     |
| `hourly_totals`                              | Counters' growth by the hour (energy, pieces), keyed by `(entity_id, total, ts)`, one partition a month ([ADR-0048](adr/0048-energy.md)) |
| `daily_totals`, `daily_totals_zones`         | The hourly totals added up by day in the site's time zone, made again from their hours as these are written; the zone whose days are made ([ADR-0056](adr/0056-daily-totals.md)) |
| `asset_shells`                               | Asset Administration Shells with their submodels (AAS JSON), their source and their files' keys ([ADR-0049](adr/0049-asset-administration-shell.md)) |

History tables are partitioned by UTC day (`<table>_pYYYYMMDD`), hourly totals
by month (`hourly_totals_pYYYYMM`): the server makes the coming partitions, and
an hourly maintenance drops those older than each table's retention (positions
30 days, states and events 90, hourly totals 3 years, people 7;
`FLOORMESH_HISTORY_*`). `floormesh history measure` estimates how much room a
site's history takes.

Live entity state is not persisted: it lives in memory and is rebuilt by the
connectors. Assets go through `AssetStorage`, either the filesystem or an
S3-compatible store (RustFS in development).

## Contracts

The Pydantic models are the source of truth
([ADR-0003](adr/0003-contract-generation.md)):

```
backend models ──python -m floormesh.contracts──► contracts/floormesh.schema.json
                                                        │      contracts/documents.schema.json
                                                        │      contracts/presets.json, phrases.json
                                                        │      contracts/connector-fields.json
                        frontend/scripts/generate-contracts.ts            │
                                                        ▼                 ▼
                    frontend/packages/contracts/src/contracts.ts, frontend/src/generated/validators.js
```

`validators.js` holds the documents' validators compiled by Ajv (standalone
code), so that the client needs no `eval` under its Content-Security-Policy.

| Contract            | Module                          | Content                                        |
| ------------------- | ------------------------------- | ---------------------------------------------- |
| `Entity`            | `floormesh.core.entity`         | The single entity model, with its `Position`   |
| `FloorScene`        | `floormesh.mapping.scene`       | Per-floor `scene.json`: bounds and primitives  |
| `Primitive`         | `floormesh.mapping.primitives`  | Polygon, extrusion, polyline, instances, model |
| `HealthResponse`    | `floormesh.api.health`          | `GET /health`                                  |
| `ReadyResponse`     | `floormesh.api.health`          | `GET /ready`                                   |
| `ConnectorHealth`   | `floormesh.connectors.health`   | `GET /api/connectors`                          |
| `ConnectorTypeInfo` | `floormesh.connectors.registry` | `GET /api/connectors/types`                    |

Contract models derive from `floormesh.core.model.ContractModel`: they are
frozen, reject unknown fields and non-finite numbers, and always serialize
every field. Shared constrained types (identifiers, kinds, tags, colors, UTC
timestamps) live in `floormesh.core.types`; vectors and orientation live in
`floormesh.core.geometry`.

`EntityPatch` is the partial update that inbound connectors emit.
`apply_patch` merges it into the current entity: only explicitly set fields
change, `null` clears a field, and `attributes` merge key by key like a JSON
Merge Patch. It is a Python plugin interface, not a published contract yet.

Both generated files are committed. A pytest test and a Vitest test fail when
they are stale; `scripts/generate-contracts.sh` regenerates them.

The REST API also describes itself, with FastAPI's defaults kept: its OpenAPI
schema at `/openapi.json`, browsed at `/docs` (Swagger UI) and `/redoc`. All
three answer without signing in; the endpoints they list keep their own access
rules. The schema is not committed with the contracts. In development they are on
the backend's port, `8000`: Vite does not proxy them.

## Expressions

Widget conditions and view filters share one small expression language,
specified in [expressions.md](expressions.md) and implemented in
`floormesh.core.expressions`: a hand-written tokenizer and recursive-descent
parser produce an immutable syntax tree once, at configuration load time.
Evaluation only reads keys and indices from JSON-like data and is total (it
never raises). Models declare expression fields as
`Annotated[Expression, allowed_roots(...)]`, so references to unknown names
fail validation. `ENTITY_ROOTS` and `entity_context()` define what an entity
looks like to an expression.

An entity's JSON view is made once per update and shared: widgets, views, alarm
rules, metrics and connectors read the same one (`JsonViews`, keyed by the
immutable object, for the last 4096 objects), and so does an event's view with
its entities (`event_context()`). A shared view is never changed by its
readers: a rule that must not see some attributes reads a copy without them.

## Frontend

| Path                  | Content                                                                 |
| --------------------- | ----------------------------------------------------------------------- |
| `packages/engine/`    | `@floormesh/engine`, the scene engine (Three.js): `src/core` and FloorMesh's plugin `src/floormesh` ([ADR-0058](adr/0058-an-engine-of-our-own.md)). **No Vue**, enforced by ESLint |
| `packages/contracts/` | `@floormesh/contracts`, the contracts' generated TypeScript types       |
| `src/components/` | Vue UI building blocks (panels, popups, toolbar)                        |
| `src/pages/`      | Route components                                                        |
| `src/stores/`     | Pinia stores                                                            |
| `src/api/`        | Typed HTTP/WebSocket clients                                            |
| `src/generated/`  | TypeScript types generated from the backend contracts                   |
| `src/embed/`      | Web components for other sites' pages (no Vue, no Three.js), built apart |
| `src/locales/`    | The interface's texts by language: `en.ts` the source, `it.ts` ([ADR-0074](adr/0074-the-interface-in-more-languages.md)) |

Route components live in `src/pages/` rather than the usual `src/views/`,
because _view_ is a domain concept in FloorMesh: a saved, server-enforced
configuration over one or more maps.

| Route                                       | Page                                                                                                                            |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `/`                                         | Whoever builds finds what to make (a map, a view, a device connected) and the maps whose draft viewers do not see yet; then the views the user can read, and whether the server answers |
| `/login`                                    | Sign-in (username or e-mail, as the server is configured); back to `?next=`                                                     |
| `/v/:viewId`                                | A view for signed-in users (redirects to `/login` otherwise)                                                                    |
| `/s/:token`                                 | A share link, without signing in; asks for the password when the link has one; `?embed=1` (or an embed link) shows the map only |
| `/maps`                                     | The maps the user can read: found, sorted, where each stands in words                                                          |
| `/maps/new`                                 | A new map in three steps: its title and address, who sees it; drawn, from a CAD drawing (read in the import at once) or by the agent |
| `/maps/:slug`                               | A map: where it stands and the views that show it; its floors (opened, given a drawing, added, taken away), drawings, preview, settings, versions; the manifest, layer rules and builds under Advanced |
| `/views`, `/views/new`, `/views/:slug/edit` | Views: what a view needs first, the rest in sections; kinds, zones and layers picked from the widget library and the maps' scenes; its YAML kept in sync; a preview to choose the initial camera; share links, deletion |
| `/integrations`                             | HTTP integrations (`integrations:manage`): their YAML, trying them with sample values, their calls                              |
| `/people`                                   | The registry of people (`people:manage`): found by name or badge, written, imported from CSV after a check, exported            |

`LiveMap.vue` hosts every live view. It creates the scene engine, subscribes
through `LiveClient`, and loads floors as the snapshot lists them. It opens
widget templates as popups (click) and tooltips (hover), and the side panel
lists entities (filterable), zone events, head counts and connector health
(signed-in users only). Templates are rendered by Mustache over the entity and
sanitized by DOMPurify. The current popup follows its entity on every frame
through `engine.project`, within the map, under its toolbar and over its alarm
bar: above the entity, below it when there is no room above, to its right or left
when there is none below, clear of the windows kept on the map when there is room
(`anchoredAt`); taller than that space, its body scrolls. Or it floats; detached, it
becomes a window kept open where it is put, or docks at a side of the map
([ADR-0024](adr/0024-windows-and-dock-areas.md), `lib/windows.ts`,
`EntityWindow.vue` around an `EntityPanel.vue`). An event's `auto_open` opens
its popup once per occurrence: as the current popup, unless someone opened that
one, then in a kept window of its own (`WindowSet.openAside`, one at a time,
never part of a layout); either closes when the occurrence ends. A browser may
turn them off (`floormesh.auto-open`); the acceptance suite does, but in the
tests of them ([ADR-0043](adr/0043-popups-events-open.md)). A click on a cable or a relation
opens its window the same way (`LinkPanel.vue`, `lib/link-window.ts`): its ends
with their ports and the ports' state, or its link widget's `popup` template.
Cards ([ADR-0038](adr/0038-cards.md), `lib/cards.ts`) are boxes over the map:
`MapCard.vue` follows its card through `engine.project` like an anchored popup,
and `CardBody.vue` draws its sanitized template over its values and its buttons,
actions of other entities (`WidgetActions.vue` with `only`); the card's window
shows the same body, and `CardEditor.vue` for the view's writers, with a preview.
`<floormesh-card>` (`src/embed/card.ts`) shows a card in other sites' pages.
The Assignments panel (`AssignmentsPanel.vue`, ADR-0041) lists who is assigned to
what the view shows for a shift or a day; a person dragged from it (HTML drag and
drop, the assignment but its target as `application/x-floormesh-assignment`) is
assigned to the entity under the pointer where it is dropped on the map, or to a
row's target.
Editors validate what people write twice ([ADR-0015](adr/0015-document-validation.md)).
The browser checks view definitions and site manifests against
`contracts/documents.schema.json` (Ajv, YAML 1.2 core with js-yaml) as they
are typed. The server then checks what a schema cannot: readable maps,
existing floors, and the privacy of public views (`POST /api/views/check`
without saving, and every save).

When the subscription ends for good (a link revoked, a view gone), the page
drops the live data and says why. The map pages are loaded on demand, since
they bring Three.js (about 300 kB gzipped). The UI hides what the user cannot
do, but every decision is the server's.

The interface speaks English and Italian
([ADR-0074](adr/0074-the-interface-in-more-languages.md), `src/i18n.ts`): vue-i18n turns keys
into the texts of `src/locales`, English the source and the fallback, each other language
a module of English's type, so that the type check finds a key missing. The language is the
browser's the first time, then the one chosen, kept; `<html lang>` follows it, and
`lib/format.ts` writes dates, times and numbers in it. The components translated so far
are listed in `eslint.config.ts`, where no text may be written in their templates; the
others still show their English text. Modules that put texts together outside components
read the same texts through `i18n.global`: the editor's fields by generator, option and
default (`lib/sketch-layers.ts`, whose English labels the tests hold equal to the
locale's), a journey's legs (`lib/routes.ts`), who changed a draft (`lib/changed-by.ts`).
The draft's checks and the build's warnings are written from the server's phrases
(`lib/phrases.ts`), the English shown when a phrase is missing or unknown.

The header (`AppHeader.vue`) has Views, then two menus by what people do: Build (maps,
widgets, alarm rules, connectors, integrations) and Manage (people, users and teams,
assets, API tokens, the system), each entry with a line on what the page is for, and only
what the person may use; their name opens their own menu (their account, signing out). The
menus are disclosure buttons over lists of links: Tab and the arrows go through them,
Escape closes them and gives the focus back. Each route names the browser tab after what
it shows, and a map's or a view's page after its subject too (`lib/page-title.ts`): «Warehouse
B · Map · FloorMesh».

In development, Vite proxies `/api`, `/health`, `/graphql`, `/mcp` and `/ws` to the backend so that
the application is same-origin, as it is in production.

### Scene engine

`@floormesh/engine` (`frontend/packages/engine`, a package of the npm workspace)
draws a floor scene and a view's live entities with Three.js `WebGPURenderer`,
which falls back to WebGL2 by itself
([README](../frontend/packages/engine/README.md), [ADR-0014](adr/0014-scene-engine.md)).
Its `src/core` is what any drawing needs (cameras and the turned view, picking,
strips, trails, routes, frame-rate quality, the editor's geometry and selection)
and knows neither FloorMesh's contracts nor its plugin; `src/floormesh` is
FloorMesh's part, the first plugin ([ADR-0058](adr/0058-an-engine-of-our-own.md)).
ESLint keeps the line. The parts that follow are FloorMesh's:

- **Primitives** go through a `PrimitiveRenderer`. The 2D renderer draws
  polygons, extrusion footprints, polylines and instance footprints flat, in
  `draw_order`, and fixtures with their widget's icon. The 3D renderer
  implements the same interface with lit volumes ([engine-3d.md](engine-3d.md)).
- **Walls in 3D** (`walls3d.ts`, [ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md))
  are a floor's walls, columns, lintels and sills merged into one mesh a layer, kind and
  material, each vertex knowing its run. A run's level is a texel of a float texture that
  the vertex shader keeps every vertex under: high, cut down where the camera looks into a
  building (the runs it looks past, worked out on the CPU at most ten times a second), or
  low, each run going down or up in 300 ms. Picking, the labels hidden behind walls and the
  rooms' labels read the same levels from a table of the runs.
- **Areas in 3D** (`areas3d.ts`, [ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md))
  are a floor's slabs, zones, rooms, voids, pits, ceilings and curtains merged into a group
  a layer and kind, a mesh or a set of line segments a material, each knowing the area each
  run of its vertices is; translucent ones in a fixed order, by draw order. Stairs and
  ramps are merged likewise (`verticals3d.ts`). Doors, gates and windows are instances of
  a box (`openings3d.ts`), a group a layer and kind: each opening's rig (`openingObject`,
  never drawn) moves with its entity's `openness`, and its boxes' matrices go to their
  instances; picking goes by instance.
- **Entities** sharing a mesh (widget and icon) are one `InstancedMesh`. A
  `16 × instances` palette texture holds each part's override colour and effect,
  and a single TSL material applies them, with `blink` and `pulse` animated by
  the time uniform. Changing a part's colour writes four bytes.
- **Movement** is interpolated from each entity's recent positions, drawn 250 ms
  in the past. Each entity estimates its source's clock offset, so devices
  whose clocks disagree stay smooth.
- **Labels** are DOM elements through `CSS2DRenderer`. **Picking** is computed on
  the CPU from the drawn footprints.
- `src/api/live.ts` is the WebSocket client: it subscribes, checks the protocol
  version and reconnects according to the close codes.
- **Replays** (`replay.ts`, [ADR-0023](adr/0023-history-and-replay.md)) feed the
  same engine from the history: a `ReplaySource` fetches the view as it was a
  chunk at a time (`src/api/replay.ts`), prefetches the next one, and plays it
  at 1× to 60×. Everything reaches the engine stamped with the browser time it
  plays at, so interpolation and trails work at any speed; at high speed an
  entity's positions are thinned to one every 100 ms of the browser's. A
  chunk lasts a minute of the browser's time (1 to 15 minutes of the past), and
  at most twice the one before it: after a seek or a jump in speed they grow
  (1, 2, 4… minutes), so that the next one, made and read sooner, comes before
  the one playing ends. The next chunk is asked for as one starts playing, and
  at once when going faster; a pause while it loads holds when it comes. The
  server goes through a chunk's positions in order, and those of entities the
  view neither shows nor counts, on floors it does not show, only move them.
- **Heatmaps** (`heatmap.ts`) lie on their floor as one plane with a texture of
  a texel per cell, coloured by the metric's colour map, over the floor plan
  and under the entities (depth-tested in 3D, stacked by draw order in 2D).
- **The editor core** (`src/floormesh/editor/`, with its geometry in `src/core/editor/`) holds the map editor's logic
  without rendering: a document of immutable items (a floor's sketch), exact
  undo/redo, hit-testing, snapping and measures in metres
  ([ADR-0016](adr/0016-non-destructive-editor.md)). In 3D the same tools get
  what the pointer's ray hits, vertical handles and surfaces to mount fixtures
  on ([ADR-0020](adr/0020-3d-editor.md)).
- **Links** (`links.ts`) are drawn between where their ends are drawn now, each
  frame: thin translucent lines, or ribbons of triangles for wide ones; parts in
  trays only while the cable is selected or traced; risers between the floors
  shown in 3D. Containers carry a badge with what they hold
  ([ADR-0021](adr/0021-links.md)).

## Development environment

The host needs only Docker. `deploy/dev/Dockerfile` builds a workspace image
with Python, uv, Node.js, git and pre-commit; `deploy/docker-compose.yml`
(included by the root `compose.yaml`) runs:

| Service     | Purpose                                                              | Host port (default)      |
| ----------- | -------------------------------------------------------------------- | ------------------------ |
| `backend`   | Migrations, then uvicorn with reload                                 | `8000`                   |
| `frontend`  | Vite dev server, proxying `/api`, `/health`, `/graphql`, `/mcp`, `/ws` | `5173`                 |
| `postgres`  | PostgreSQL 18                                                        | `127.0.0.1:5432`         |
| `rustfs`    | S3-compatible object storage (API, console)                          | `127.0.0.1:9000`, `9001` |
| `redis`     | Reserved for the live-state mirror                                   | `127.0.0.1:6379`         |
| `mosquitto` | MQTT broker for the MQTT connectors                                  | `127.0.0.1:1883`         |
| `modbus-emulator` | The demo's utility meters over Modbus TCP (`floormesh emulate modbus`) | none                |
| `aas-emulator` | The demo's machining centres' and presses' shells over the AAS API v3 (`floormesh emulate aas`) | none           |
| `opcua-emulator` | The demo's presses over OPC UA, as Machinery has them (`floormesh emulate opcua`) | none            |
| `vda5050-emulator` | The offices' two AMRs in VDA 5050 3.0 and 2.0 (`floormesh emulate vda5050`) | none            |
| `tools`     | One-off commands: checks, acceptance suite, shells (profile `tools`) | none                     |
| `keycloak`  | An identity provider to sign in through (profile `sso`)              | `8180`                   |

Dependencies live in named volumes. The container entrypoint syncs them with
the lockfiles before running a command. Infrastructure ports are bound to
localhost unless `FLOORMESH_INFRA_BIND` says otherwise, and the containers
running the code take at most `FLOORMESH_DEV_CPUS` CPUs each when it is set.
With `FLOORMESH_DEV_RESTART=unless-stopped` the services come back by themselves
when Docker or the machine restarts (the emulators always do), and
`FLOORMESH_DEV_TZ` is the time zone of those writing local times in their logs:
the web client's dev server, Keycloak and Redis. The rest keep UTC: the backend
and the emulators write it with a `Z`, PostgreSQL keeps the zone of its
`initdb`, and the tools run the tests on UTC, as CI and the acceptance suite's
browser do.
Every service has a healthcheck, so `docker compose up -d --wait` returns once
the backend and the web client answer (the first start installs the
dependencies and seeds the demo site). Host ports, credentials and the acceptance suite's settings are in
`deploy/.env` (see `deploy/.env.example`).

### Help

The guides of `docs/` are served by the instance, those of the version installed
([ADR-0075](adr/0075-the-instance-serves-its-guides.md)): `GET /api/help` lists them and the
decisions of `docs/adr/`, `GET /api/help/{name}` gives one's Markdown, to whoever signed
in. The client's `/help/<guide>#<section>` renders it (`src/lib/help.ts`: `marked`, then
DOMPurify), with GitHub's anchors on the headings, the links between guides kept in the
help, and nothing loaded from elsewhere. `HelpLink` is the «?» beside a section or a
panel, opening its guide's section in a new tab; `src/__tests__/help-links.spec.ts` reads
`docs/` and fails when a «?», or a link between guides, leads nowhere. The guides are in
English, marked `lang="en"`.

## Production image

`deploy/production/Dockerfile` builds FloorMesh as it runs in production, from
the repository root: the web client built with Node, the server's environment
built with uv (no development dependencies, the package installed rather than
linked), and a slim image with neither toolchain. It runs as an unprivileged
user, starts with `floormesh serve --migrate` and applies the migrations before
it serves. It serves the web client from `FLOORMESH_WEB_DIR` on the same origin
as the API (`floormesh.api.web`): the hashed files under `assets/` are cached
for good, `index.html` is checked again each time, and any other page of the
client gets `index.html`. A path of the API (`/api`, `/graphql`, `/mcp`, `/ws`,
`/health`, `/ready`, `/metrics`) is never answered with the client. The widgets
that come with FloorMesh (`examples/widgets`) are in the image, and so are the guides
and the decisions of `docs/` (`/opt/floormesh/docs`, `FLOORMESH_DOCS_DIR`), which the
help pages show and agents read through `/mcp`.

With `FLOORMESH_ENV=production` (the image's) the runtime refuses to start
while `Settings.production_problems` names a problem: no public URL, plain HTTP
with secure cookies, a short or development secret, the demo, or a first
administrator with the default password. `floormesh.api.security` adds
`nosniff`, `Referrer-Policy` and, in production behind HTTPS, HSTS to every
response. The client's pages carry a Content-Security-Policy without inline
scripts or `eval`: the frontend's document validators are compiled from the
schema when the contracts are generated (`src/generated/validators.js`). Only
share links may be framed by other origins (`FLOORMESH_EMBED_ORIGINS`). A
runtime whose start fails is stopped, so that what did start (the database's
connections) is let go.

`floormesh backup create` and `restore` (`floormesh.storage.backup`) move a
whole instance in one archive:

- a manifest with the schema's revision, each table's columns and the
  history's partitions;
- every table read with `COPY` in one `REPEATABLE READ` transaction, sessions
  left out;
- every file of the asset storage.

A restore brings an empty database to the backup's revision, makes the
partitions, and drops the foreign keys: tables refer to each other both ways
(a map and its published version), so no order loads them. It then loads the
tables and makes the keys again, which checks every row. Finally it sets the
sequences and migrates to the latest revision.

`floormesh serve` runs a single process (ADR-0005), and believes the
`X-Forwarded-*` headers of `FLOORMESH_TRUSTED_PROXIES` only. `GET /health` says
the process answers (the image's health check). `GET /ready` checks that it has
started, that its database answers at the schema it expects, and that its asset
storage answers: 503 until then, with each check's detail. PostgreSQL, the S3
storage and the MQTT broker are services of their own: `deploy/production/`
runs them with Compose, secrets as files (`FLOORMESH_<NAME>_FILE` for any
setting) and Caddy for HTTPS ([deploy.md](deploy.md)).

## Acceptance

`frontend/e2e/` (Playwright) checks the first iteration's criteria 0-8, and
the map editor's (`i2-editor.spec.ts`: a map drawn from scratch and published,
the demo map corrected and rolled back, two editors on one draft, viewers kept
out), and entities moved by hand (`i3-draggable.spec.ts`: an access point dragged
and the AGVs roaming to it, permissions and share links, the widgets' constraints,
what views and sources allow), and the widget studio (`i4-widget-studio.spec.ts`: a
widget made from scratch, tried in the simulator, published, changed and rolled
back while a viewer watches; system widgets cloned; unsafe files refused; only
designers change widgets), and 3D (`i5-3d.spec.ts`: a view opening in 3D with volumes and
models, switching without reloading, popups and auto-open in 3D, the view's 3D
camera, two floors pulled apart), and the 3D editor (`i6-3d-editor.spec.ts`: a wall
raised and a rack level added with handles, undone in 2D and published, a
camera on a wall, a cart moved in 3D with the 2D rules, other floors as ghosts,
a copy to another floor, the clash checks), and links (`i7-links.spec.ts`: each
AGV's association and candidates, a cable routed again within a second when an
access point moves, a cable laid and edited by `netadmin` in the map, ports and
ends colouring it, the cabinet's badge, reports adding up, what views and
permissions keep out, a riser in 3D), and procedural models and openings
(`i8a-models-openings.spec.ts`: a 3D model for every widget of the demo, a
generator's form and preview in the studio, cabinets as high as their units
with switches at their slots, walls cut by doors and windows, doors opened,
stuck and forced by devices on MQTT, openings drawn in the editor in 2D and
3D, views showing doors without their devices), and the history
(`i8b-history.spec.ts`: replays as they were at 10× and 60×, the filter on the
data of then, the timeline's markers and `?at=`, associations, cables and doors
of then, WiFi heatmaps and their dead zones, stays in zones, people in the
past), and iteration 9's (`i9-places-alarms.spec.ts`: windows and dock areas,
places, widget actions and commands, the workbench and the time clock, alarms
taken in charge, shelved and in the history, twelve live windows; and
`i9-shop-floor.spec.ts` on the demo's production hall: sirens, notifications,
people on the walkways, crews, privacy, an evacuation), and iteration 10's
(`i10-operations.spec.ts`: a password an administrator chose changed first,
signing in through Keycloak with teams from its groups and live views closed
on sign-out, an API token for one view on GraphQL and the WebSocket until it is
revoked, a connector made on the Connectors page with its mapping tried,
changed and stopped, the page read-only without the permission, secrets as
references), and iteration 11's on the intranet (`i11-identity.spec.ts`: its
tokens as bearers and sessions, forged ones refused, its people signing in with
FloorMesh's form, view makers, the Users page; `i11-embed.spec.ts`: the framed
view signed in with the intranet's token, its events and commands, the light
components, a page of the site FloorMesh does not trust getting nothing, a card
in an intranet page; `i11-integrations.spec.ts`: hosts, secrets, limits and
cache, a vehicle's action asking the fleet manager; `i11-network.spec.ts`: a
cable's window, a cabinet's front, devices falling silent, messages in the
journal, an alarm and the replay, probes once per cooldown and never from
offline; `i11-cards.spec.ts`: cards placed by movers, written by writers with a
preview, with an integration, a bench's metrics and a vehicle's commands), and
iteration 12's (`i12-warehouse.spec.ts`: a row of racks coded by its pattern in
the editor, a code by hand surviving a new numbering, a code given twice stopping
the publication, A1's racks unchanged; the demo's locations coloured by their
state, a change reaching a location's window, an article's locations, search on
the map and from an intranet page, a vehicle's target; `i12-people.spec.ts`: a
person dragged onto a bench for the shift, the planning system hearing it once,
signed and tried again, what it writes coming back to no one, an old revision
refused, pseudonyms and hidden people on the benches, assignments' history with
`persons:full`, and `webhook-in` writing entities, messages, a location's state
and assignments), and iteration 13's (`i13-energy.spec.ts`: a SunSpec meter read
over Modbus on the map within 15 s, in error and offline once its device is gone,
the Energy panel with its indicators, places, meters, CSV, a baseline and its
report, places coloured by their power; `i13-aas.spec.ts`: a demo machine's AASX
package imported and shown in its Asset tab, the production view as an AAS
repository for a token of its own, without people or other views),
against a running stack: it signs in as the sample users, drives entities over
MQTT, opens popups, edits a map and views, and opens and revokes share links
(see [CONTRIBUTING.md](../CONTRIBUTING.md#acceptance-suite)). Tests that would
otherwise wait for the simulator's cycles (a low battery, a fault, a danger
zone) publish an AGV of their own over MQTT, which goes through the same
widgets and rules. CI runs the whole suite on each push to `main`, each night and
on demand, and a release needs it green on its commit
([ADR-0039](adr/0039-acceptance-suite-nightly.md),
[ADR-0053](adr/0053-the-whole-suite-on-each-push-to-main.md)). Each release then
goes to GitHub as one commit, its tag's tree checked for secrets and private names,
where `.github/workflows` runs the gates (not the acceptance suite nor the timed
tests), CodeQL, and the release that publishes the image on GHCR
([ADR-0076](adr/0076-published-as-a-snapshot-per-release.md)).

## Iteration 1 roadmap

| #   | Step                                                 | Status |
| --- | ---------------------------------------------------- | ------ |
| 1   | Skeleton, governance, tooling, dev environment       | done   |
| 2   | Shared contract: core models and code generation     | done   |
| 3   | Safe expression language                             | done   |
| 4   | Core runtime: event bus, state store, zones, history | done   |
| 5   | Connector framework and simulator                    | done   |
| 6   | Persistence and asset storage                        | done   |
| 7   | Authentication and access control                    | done   |
| 8   | Map pipeline: importers, layer rules, generators     | done   |
| 9   | Maps, views and share links (REST)                   | done   |
| 10  | Widget system                                        | done   |
| 11  | WebSocket protocol and server-side view enforcement  | done   |
| 12  | MQTT, VDA 5050 and omlox connectors                  | done   |
| 13  | GraphQL (read-only)                                  | done   |
| 14  | Frontend scene engine                                | done   |
| 15  | Frontend: viewing                                    | done   |
| 16  | Frontend: management                                 | done   |
| 17  | Full dev environment and acceptance tests            | done   |

## Iteration 2: the 2D map editor

See [editor.md](editor.md) and [ADR-0016](adr/0016-non-destructive-editor.md).

| #   | Step                                                         | Status |
| --- | ------------------------------------------------------------ | ------ |
| 1   | Sketch documents (GeoJSON per floor) and ADR                 | done   |
| 2   | GeoJSON importer; generators named by the shape              | done   |
| 3   | Fixtures from the widget library                             | done   |
| 4   | Editable drafts: ETags, sketches, `suppress`, floor previews | done   |
| 5   | Editor core: commands, undo/redo, hit-testing, snapping      | done   |
| 6   | Editor tools, overlay, input handlers                        | done   |
| 7   | Editor page                                                  | done   |
| 8   | Widget library: catalog, thumbnails, palette                 | done   |
| 9   | Hiding and converting elements of the drawings               | done   |
| 10  | Layer rules editor                                           | done   |
| 11  | Maps drawn from scratch                                      | done   |
| 12  | Checks before publishing                                     | done   |
| 13  | Acceptance suite and documentation                           | done   |

## Iteration 3: entities placed and moved by hand

See [manual-entities.md](manual-entities.md) and
[ADR-0017](adr/0017-manual-entities-and-dragging.md).

| #   | Step                                                             | Status |
| --- | ---------------------------------------------------------------- | ------ |
| 1   | Widget `interaction`, tags `draggable`/`locked`, `entities:move` | done   |
| 2   | Source `manual`, `manual_entities`, `manual_positions`           | done   |
| 3   | REST API under the view, with its checks                         | done   |
| 4   | `can_move`, `moved_by` and `manual` for clients                  | done   |
| 5   | Dragging in the engine: constraints, optimism, rollback          | done   |
| 6   | Dragging, adding and editing in live views                       | done   |
| 7   | Moves on MQTT; the demo's network (WiFi roaming)                 | done   |
| 8   | Permissions, concurrency, restarts and audit                     | done   |
| 9   | Acceptance suite and documentation                               | done   |

## Iteration 4: the widget studio

See [widgets.md](widgets.md#widgets-defined-in-the-web-client) and
[ADR-0018](adr/0018-widgets-in-the-database.md).

| #   | Step                                                            | Status |
| --- | --------------------------------------------------------------- | ------ |
| 1   | Widgets in the database, versions, `widgets:manage`             | done   |
| 2   | Studio service and API: drafts, files, publish, rollback, usage | done   |
| 3   | Publishing without a restart; `widgets` message; clients redraw | done   |
| 4   | Previews of a draft on a sample entity                          | done   |
| 5   | Catalog: origins, drafts, usage, versions                       | done   |
| 6   | Definition editor: form and YAML                                | done   |
| 7   | Icon and parts: tagging shapes, colours, models, stand-ins      | done   |
| 8   | States, events and a live simulator                             | done   |
| 9   | Templates with a sanitized preview; files                       | done   |
| 10  | Acceptance suite and documentation                              | done   |

## Iteration 5: 3D

See [engine-3d.md](engine-3d.md) and [ADR-0019](adr/0019-3d-rendering.md).

| #   | Step                                                         | Status |
| --- | ------------------------------------------------------------ | ------ |
| 1   | Spikes and ADR (labels, controls, bindings, picking, lights) | done   |
| 2   | Floor scenes as lit volumes                                  | done   |
| 3   | Perspective camera, 2D/3D switching, 3D cameras of views     | done   |
| 4   | Entities with their models, parts and bindings               | done   |
| 5   | Several floors: stacked, or pulled apart                     | done   |
| 6   | Picking, popups and labels in 3D                             | done   |
| 7   | Danger zones and trails in 3D                                | done   |
| 8   | Frame rate: adaptive pixel ratio, icons from afar, shadows   | done   |
| 9   | Acceptance suite and documentation                           | done   |

## Iteration 6: the 3D editor

See [editor.md](editor.md#in-3d) and [ADR-0020](adr/0020-3d-editor.md).

| #   | Step                                                  | Status |
| --- | ----------------------------------------------------- | ------ |
| 1   | ADR: one document, the same commands, our own handles | done   |
| 2   | Selecting in 3D, vertical handles                     | done   |
| 3   | Wall heights and bases, rack levels, mezzanines       | done   |
| 4   | Fixtures on walls and ceilings                        | done   |
| 5   | Entities moved by hand in 3D                          | done   |
| 6   | Other floors as ghosts, copying to another floor      | done   |
| 7   | Checks: clashes and headroom, as warnings             | done   |
| 8   | Acceptance suite and documentation                    | done   |

## Iteration 7: links

See [links.md](links.md) and [ADR-0021](adr/0021-links.md).

| #   | Step                                                             | Status |
| --- | ---------------------------------------------------------------- | ------ |
| 1   | ADR; contracts, `link.*` events, WebSocket fields, `links:edit`  | done   |
| 2   | Link widgets, relations of entity widgets, state severity        | done   |
| 3   | Relations per session, only between entities presented           | done   |
| 4   | The link layer: lines, dashes in pixels, picking, labels         | done   |
| 5   | Cables stored and followed; containers (`parent`)                | done   |
| 6   | REST API under the view, cables to sessions, GraphQL             | done   |
| 7   | Automatic routes on walls and obstacles                          | done   |
| 8   | Cable trays, "follow walls", frozen routes                       | done   |
| 9   | Cables in trays, traces, containers' badges, fans, flow, arrows  | done   |
| 10  | Laying and editing cables in a view                              | done   |
| 11  | Cable reports and bills of materials; link widgets in the studio | done   |
| 12  | The demo's network: switches in cabinets, trays, cables          | done   |
| 13  | Heights in 3D, risers between floors                             | done   |
| 14  | Acceptance suite and documentation                               | done   |

## Iteration 8: procedural models and openings, history and analysis

See [widgets.md](widgets.md#procedural-models), [openings.md](openings.md) and
[ADR-0022](adr/0022-procedural-models-and-openings.md). Part A gives every
widget a 3D model and puts doors, gates and windows in the walls; part B
records states and events for faithful replays and analyses.

| #   | Step                                                                | Status |
| --- | ------------------------------------------------------------------- | ------ |
| 1   | ADR; mesh generators as plugins, parameters from the entity         | done   |
| 2   | Built-in generators, a 3D model for every example widget            | done   |
| 3   | 19-inch cabinets, devices drawn at their slots                      | done   |
| 4   | Openings in the maps: walls cut, lintels and sills, DXF door blocks | done   |
| 5   | Openings drawn: symbols in 2D, frames and leaves in 3D              | done   |
| 6   | Openings as live entities, their state from their devices           | done   |
| 7   | Widgets for doors and their devices; simulated doors                | done   |
| 8   | Openings in the map editor, and their checks                        | done   |
| 9   | The demo's doors, gates and windows                                 | done   |
| 10  | Acceptance suite and documentation (part A)                         | done   |
| 11  | ADR; history tables and partitions                                  | done   |
| 12  | Recorders of states and events                                      | done   |
| 13  | Zone hysteresis and dwell times                                     | done   |
| 14  | Faithful replay through the view                                    | done   |
| 15  | Replay and history APIs                                             | done   |
| 16  | Replays in the engine                                               | done   |
| 17  | The timeline: live and replay without reloading                     | done   |
| 18  | Heatmaps                                                            | done   |
| 19  | The Analysis panel                                                  | done   |
| 20  | Privacy in the history                                              | done   |
| 21  | The demo's history views                                            | done   |
| 22  | Acceptance suite and documentation (part B)                         | done   |

## Iteration 9: windows, places, shop-floor devices, alarms and sirens, walking routes

See [ADR-0024](adr/0024-windows-and-dock-areas.md),
[ADR-0025](adr/0025-places-and-shop-floor-devices.md) and
[ADR-0026](adr/0026-derived-metrics.md) and [ADR-0027](adr/0027-alarms.md) (see
[alarms.md](alarms.md)). Part W keeps popups open
in windows and dock areas; part A nests zones into places; part B brings
widget actions, device commands, derived metrics, shifts, the workbench and
the time clock; part C alarms and sirens; part D walking routes, simulated
operators and evacuations.

| #   | Step                                                          | Status  |
| --- | ------------------------------------------------------------- | ------- |
| 1   | Detachable popups: the current one and windows kept open      | done    |
| 2   | Dock areas: in a column or as tabs; layouts in the browser    | done    |
| 3   | A view's default layout                                       | done    |
| 4   | ADR; places: zones with a parent and a level                  | done    |
| 5   | A view's tree of places; filters with the descendants         | done    |
| 6   | Places in the editor, and the Places panel                    | done    |
| 7   | Widget actions, `entities:operate`                            | done    |
| 8   | Commands to devices, through their connector, with an outcome | done    |
| 9   | People in attributes and events                               | done    |
| 10  | ADR; derived metrics                                          | done    |
| 11  | Metrics summed up by place (attendance: with the time clock)  | done    |
| 12  | Shifts and planned stops                                      | done    |
| 13  | The workbench                                                 | done    |
| 14  | The time clock                                                | done    |
| 15  | ADR; alarm rules, occurrences and journal                     | done    |
| 16  | The alarm engine and `alarm.*` events                         | done    |
| 17  | Acknowledging, shelving: the alarm lifecycle and its API      | done    |
| 18  | Escalation and notifications through an outbox                | done    |
| 19  | The siren                                                     | done    |
| 20  | Alarm actions on sirens                                       | done    |
| 21  | Alarms in the WebSocket protocol, per view                    | done    |
| 22  | The alarm bar and panel, `/alarms`                            | done    |
| 23  | Alarms in the history                                         | done    |
| 24  | ADR; walkways and amenities, the navigation graph             | done    |
| 25  | The navigation service                                        | done    |
| 26  | Privacy zones                                                 | done    |
| 27  | Simulated operators                                           | done    |
| 28  | Evacuations and the Roll call panel                           | done    |
| 29  | Walking routes in the editor and on the map                   | done    |
| 30  | The demo's production floor                                   | done    |
| 31  | Acceptance suite and documentation                            | done    |

Iteration 9's performance criterion is checked by the unit suite:

- **The alarm tick** is checked on a hall of 200 workbenches reporting every
  second, with their metrics, 50 rules and 30 sirens
  (`tests/alarms/test_performance.py`). At the 95th percentile, in CPU time,
  the alarm tick takes about 22 ms and the metrics' tick (every 2 s) about
  36 ms. On the clock, with the database's writes, the alarm tick takes 50 to
  90 ms on the two shared cores of the development machine. Four changes make
  it so:
  - expressions are compiled into closures once;
  - schedules remember their answers;
  - metrics are worked out from running totals of what they read, so a tick
    costs the same however full the window (a shift of readings used to be
    gone over every tick);
  - the alarm engine looks at a rule again only when an update changes what
    the rule reads (`attributes.phase`, `metrics.vs_shift`).
- **A route across 200 m by 100 m** takes about 15 ms on meshes of the grid's
  rectangles ([ADR-0029](adr/0029-routes-on-a-mesh-of-rectangles.md)), where
  the grid search took 1.8 s.
- **Twelve live windows** add 5 to 8 ms a second of main-thread time against
  one (`i9-places-alarms.spec.ts`, criterion 20).

## Iteration 10: ready for a real plant

Installing FloorMesh for production, signing in with the company's identity
provider, connectors managed from the web client and applied without a restart,
metrics for whoever runs it, measured scale, and CI on a real runner. Part P
installs, part S signs in, part C manages connectors, part O observes, part L
measures and scales, part R builds and releases.

| #   | Step                                                            | Status  |
| --- | --------------------------------------------------------------- | ------- |
| 1   | The production image; the web client served by the backend     | done    |
| 2   | The production compose, secrets from files, `docs/deploy.md`    | done    |
| 3   | The security profile: checks at start, cookies, headers         | done    |
| 4   | A password change required for default credentials              | done    |
| 5   | `floormesh backup create` and `restore`                         | done    |
| 6   | Versions, CHANGELOG, migrations tested from a previous dump     | done    |
| 7   | ADR; signing in with OIDC                                       | done    |
| 8   | OIDC groups as teams; the local administrator for emergencies   | done    |
| 9   | API tokens for machines                                         | done    |
| 10  | Live sessions closed at once on sign-out and permission changes | done    |
| 11  | ADR; connector instances in the database, with revisions        | done    |
| 12  | One connector reconfigured without a restart                    | done    |
| 13  | The connectors' API: edits, checks, a connection test, logs     | done    |
| 14  | The Connectors page                                             | done    |
| 15  | MQTT mappings tried on a sample payload                         | done    |
| 16  | `/metrics` for Prometheus                                       | done    |
| 17  | JSON logs with request ids; the System page                     | done    |
| 18  | Example Grafana dashboard and alert rules; `docs/operations.md` | done    |
| 19  | A load bench and `docs/performance.md`                          | done    |
| 20  | One tick for the sessions of a view and privacy                 | done    |
| 21  | One expression context per update                               | done    |
| 22  | CI on a real runner                                             | done    |
| 23  | The acceptance suite on the runner                              | done    |
| 24  | Releases from tags: image, SBOM, licences                       | done    |
| 25  | Keycloak for development; demo connectors in the database       | done    |
| 26  | Acceptance suite and documentation                              | done    |
| 27  | ADR; the capacity measured at start                             | done    |
| 28  | The load watched: the event loop's lag, the load against the capacity | done    |
| 29  | Limits past it: MQTT messages coalesce, new sessions wait       | done    |
| 30  | The bench again, criterion 11 as ADR-0033 puts it                | done    |

## Iteration 11: the intranet

FloorMesh inside a company's intranet: signing in with the tokens its own
identity service already issues, views and components embedded in the
intranet's pages, server-side calls to its systems, the network's cabinets and
cables, devices that fall silent or report errors, and cards placed on the map.
Part R keeps CI within its time, part I signs in, part E embeds, part H calls
out, part N looks after the network and the devices, part C adds the cards.

| #   | Step                                                                  | Status  |
| --- | --------------------------------------------------------------------- | ------- |
| 1   | CI: the quick part of the suite on each push, the whole of it nightly | done    |
| 2   | ADR; external JWT issuers (JWKS), bearer tokens on REST and GraphQL   | done    |
| 3   | A token exchanged for a session, bound to the token's life            | done    |
| 4   | A development token service, for tests and trials                     | done    |
| 5   | Delegated password sign-in                                            | done    |
| 6   | `maps:create` and `views:create` instead of `can_create`              | done    |
| 7   | The Users and teams page                                              | done    |
| 8   | ADR; trusted origins: CORS, frame ancestors, the WebSocket's origin   | done    |
| 9   | A signed-in view embedded in a frame, its token handed by the host    | done    |
| 10  | The embedding protocol over `postMessage`                             | done    |
| 11  | Subscribing to a few entities only                                    | done    |
| 12  | Web components served by the backend; `docs/embedding.md`             | done    |
| 13  | ADR; server-side HTTP integrations                                    | done    |
| 14  | Widget actions that call an integration                               | done    |
| 15  | A link's window: its two ends, their ports and states                 | done    |
| 16  | A cabinet's front view: devices moved between units and cabinets      | done    |
| 17  | ADR; presence: devices that fall silent, devices expected on          | done    |
| 18  | Devices' messages and their journal                                   | done    |
| 19  | Probes: an integration called when a device's state changes           | done    |
| 20  | ADR; cards: their content, data and buttons                           | done    |
| 21  | Cards anchored on the map and floating in the layout                  | done    |
| 22  | The card editor; `<floormesh-card>`                                   | done    |
| 23  | Acceptance suite and documentation                                    | done    |
| 24  | Release 0.2.0                                                         | planned |

## Iteration 12: the warehouse and its people

Storage locations on the map and their state from the warehouse system, search,
the people assigned to workbenches by shift, and exchanges with other systems.
Part W is the warehouse, part P the people, part X the connectors in and out.

| #   | Step                                                                  | Status  |
| --- | --------------------------------------------------------------------- | ------- |
| 1   | ADR; racks with bays, levels and slots                                | done    |
| 2   | Location codes: a pattern, numbering, codes set by hand               | done    |
| 3   | The locations' index from the published map; locations drawn by hand | done    |
| 4   | The locations' state: API, history, live deltas                       | done    |
| 5   | Slots coloured by occupancy; the location's window                    | done    |
| 6   | The `location` target of MQTT mappings; the `location` attribute type | done    |
| 7   | Search: locations, entities, articles                                 | done    |
| 8   | The `search` command and `<floormesh-search>`                         | done    |
| 9   | The demo's warehouse                                                  | done    |
| 10  | ADR; the people's registry, CSV import                                | done    |
| 11  | Assignments by shift or interval, with revisions                      | done    |
| 12  | Who is assigned, on the target, with the view's privacy               | done    |
| 13  | The Assignments panel; dragging a person onto a workbench             | done    |
| 14  | ADR; an outbox for outbound connectors; `webhook-out`, signed         | done    |
| 15  | Assignment and location events; no echo to their source              | done    |
| 16  | The `webhook-in` connector                                            | done    |
| 17  | The scale bench: 2,400 and 10,000 locations                           | done    |
| 18  | Acceptance suite and documentation                                    | done    |
| 19  | Release 0.3.0                                                         | done    |

## Iteration 13: energy and the Asset Administration Shell

Meters and what they measure, counters kept by the hour for years, energy
indicators by place and baselines to show a saving
([ADR-0048](adr/0048-energy.md)); the Asset Administration Shell read for an
entity's nameplate, data and documents, and served for other systems. Part E is
energy, part A the Asset Administration Shell, part X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR; hourly totals: monthly partitions, `totals:` in widgets, kept 3 years  | done    |
| 2   | Meters: widgets, carrier and unit, what they measure, the unmetered share   | done    |
| 3   | Places' ratios of sums; energy indicators by place, live                    | done    |
| 4   | The `modbus` connector: register maps, SunSpec meters                       | done    |
| 5   | Simulated meters; the Modbus emulator; a year of totals for the demo        | done    |
| 6   | The consumption API: by meter, place and indicator, over periods; CSV       | done    |
| 7   | The Energy panel                                                            | done    |
| 8   | Energy on the map                                                           | done    |
| 9   | Baselines and savings                                                       | done    |
| 10  | Energy alarms                                                               | done    |
| 11  | Conversion factors by carrier                                               | done    |
| 12  | Acceptance suite and documentation (part E)                                 | done    |
| 13  | ADR; the Asset Administration Shell in and out                              | done    |
| 14  | Shells linked to entities; AASX packages imported safely                    | done    |
| 15  | The `aas` connector: AAS repositories read                                  | done    |
| 16  | The Asset tab of an entity's window; the Assets page                        | done    |
| 17  | The AAS emulator and the demo's machines' shells                            | done    |
| 18  | FloorMesh as a read-only AAS server, per view                               | done    |
| 19  | Conformance: IDTA's test engines and BaSyx, in the suite                  | done    |
| 20  | Acceptance suite and documentation (part A)                                 | done    |
| 21  | Performance: 500 meters every 10 s; a year of a place by day             | done    |
| 22  | Release 0.4.0                                                               | done    |

## Iteration 14: machines over OPC UA, and OEE

Machines read over OPC UA, with security by default and their Machinery model
understood ([ADR-0054](adr/0054-opc-ua-in.md)); the overall equipment effectiveness of
machines and places, as ISO 22400-2 defines it, kept for years. Part U is OPC UA,
part K OEE, part X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR; the `opcua` connector: security, certificates, trust, sessions         | done    |
| 2   | Nodes mapped to attributes; subscriptions, and reading every `every`        | done    |
| 3   | The OPC UA emulator                                                         | done    |
| 4   | Machinery (OPC 40001-1): machines found, identified, their states           | done    |
| 5   | Browsing a server from the connector's editor; accepting its certificate    | done    |
| 6   | Commands: methods and writes an instance declares                           | done    |
| 7   | Acceptance suite and documentation (part U)                                 | done    |
| 8   | ADR; `oee:` in widgets; time in each state and stop reason, by the hour     | done    |
| 9   | Availability, performance, quality and OEE, live by shift and hour          | done    |
| 10  | Stop reasons: by widget, given afterwards, from machines                    | done    |
| 11  | The OEE API: by entity and place, over periods; losses and Pareto; CSV      | done    |
| 12  | The OEE panel                                                               | done    |
| 13  | OEE on the map                                                              | done    |
| 14  | The printable OEE report                                                    | done    |
| 15  | OEE alarms; energy per good piece; OEE in the AAS served                    | done    |
| 16  | Acceptance suite and documentation (part K)                                 | done    |
| 17  | The demo: machines over OPC UA, stop reasons, a year of OEE                 | done    |
| 18  | The whole suite, the wiki, the changelog                                    | done    |
| 19  | Release 0.5.0                                                               | done    |

## Iteration 15: from a CAD plan to the map

A site's real plan, a DXF of tens of megabytes with every layer its architects used,
imported with rules kept in the map and told before any build
([ADR-0057](adr/0057-real-drawings.md)), turned north up
([ADR-0059](adr/0059-a-site-s-north.md)), traced in an editor that draws hundreds of
thousands of its lines fluidly, on an engine of FloorMesh's own
([ADR-0058](adr/0058-an-engine-of-our-own.md)). Part I is the import, R tracing, P
large plans, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR; what CAD hides left out, and why, in the build's report                | done    |
| 2   | Layers kept by pattern, the crop, what is too small                         | done    |
| 3   | Blocks by name: their footprint, a point or nothing                         | done    |
| 4   | Lines joined and simplified                                                 | done    |
| 5   | The drawing told before any build, and the estimate of a source's rules     | done    |
| 6   | The import assistant, without YAML                                          | done    |
| 7   | A site's north, a compass, views turned north up                            | done    |
| 8   | The engine as `@floormesh/engine`, FloorMesh's part a plugin                | done    |
| 9   | Elements of the drawing picked in numbers and converted                     | done    |
| 10  | Fill area                                                                   | done    |
| 11  | Snaps where lines cross and at right angles; measure; the drawing faded     | done    |
| 12  | Duplicates, series, rows of racks                                           | done    |
| 13  | The 2D plan in merged buffers; the drawing indexed once for snapping        | done    |
| 14  | The bench of 200,000 entities                                               | done    |
| 15  | The demo's halls from a CAD plan                                            | done    |
| 16  | Acceptance suite, the guide, the wiki, the changelog                        | done    |
| 17  | The company's plan through the assistant (development stack only); 0.6.0  | done    |

## Iteration 16: maps through MCP

Agents read a site's maps and make them through an MCP server in the backend, with the
API's tokens and permissions ([ADR-0060](adr/0060-an-mcp-server-for-maps.md)). Part S
is the server, L reading, G the editor's geometry in Python too, E changing the draft,
X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR; `/mcp` without sessions, bearers only, `Origin` checked; `list_maps`   | done    |
| 2   | Tool errors, a rate per token, the audit's `via`, settings, instructions    | done    |
| 3   | Reading maps: describe, find, an element, what is at a point                | done    |
| 4   | An image of a floor; guides, generators, a draft's manifest and sketches    | done    |
| 5   | Live, read only: views, what they show now, alarms, routes                  | done    |
| 6   | Test vectors shared by TypeScript and Python; presets; ids                  | done    |
| 7   | Conversions in Python                                                       | done    |
| 8   | Duplicates, series and rows of racks in Python                              | done    |
| 9   | A floor's edits in one transaction; the draft discarded                     | done    |
| 10  | Editing tools                                                               | done    |
| 11  | Import, build, check, discard and publish tools                             | done    |
| 12  | The editor follows a draft an agent changes                                 | done    |
| 13  | Acceptance: a scripted agent, its test, the e2e                             | done    |
| 14  | Guides, the tools' reference, the wiki, the changelog                       | done    |
| 15  | A real agent traces the demo's plan                                         | done    |
| 16  | 0.7.0                                                                       | done    |

## Iteration 17: large drawings, quick and bounded

A plant's whole CAD drawing imported four times faster with the same shapes, built in
processes of their own bounded in time and memory, once for all who ask, and served as
stored without stopping the live views ([ADR-0061](adr/0061-map-jobs-in-processes.md)).
Part M is the measures, I the import, G the generation, P the processes, C one build, S
the scenes served, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | Phases of a job, its log line and metric; the bench by phase, live pings    | done    |
| 2   | The importer of 0.7.0 kept as the reference; a corpus, Hypothesis, scripts  | done    |
| 3   | Blocks' straight entities read once, placed by each reference's matrix      | done    |
| 4   | Shapes made and moved into the site's metres in bulk                        | done    |
| 5   | Sound files read by ezdxf's loader, its recovery for the rest               | done    |
| 6   | A layer's polygons and lines read at once; bounds from the vertices         | done    |
| 7   | Jobs in processes of their own, bounded in time and memory                  | done    |
| 8   | One build for all who ask; no transaction open while it runs                | done    |
| 9   | Each build's report kept with its scenes: a build done once                 | done    |
| 10  | Scenes served as stored, gzipped, with an ETag; read once inside            | done    |
| 11  | After an upgrade, published maps served as they were while built again      | done    |
| 12  | A drawing's texts for agents                                                | done    |
| 13  | The editor's new ids avoid other maps' zones                                | done    |
| 14  | The upload limit at 100 MB; documentation                                   | done    |
| 15  | Acceptance and the measures after                                           | done    |
| 16  | 0.8.0                                                                       | done    |

## Iteration 18: buildings drawn by their walls, in 2D

A Wall tool that draws buildings: walls that meet cleanly, kept on their side of the line,
a closed wall a building with its floor, inner walls its rooms, which are zones; the
building moved as one, floors united into zones of use, openings placed on walls and
kept there ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)). 3D comes in iteration 19.
Part A is the model, W the network of walls, T the tool, L rooms and groups, O openings,
P storeys, K checks, CAD and MCP, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | The model: buildings, walls' side and up to the floor above, rooms as zones | done    |
| 2   | A building's walls as a network, their faces meeting at the nodes (Python)  | done    |
| 3   | The wall generator builds a building's walls from the network               | done    |
| 4   | The same network in the editor (TypeScript), on shared cases                | done    |
| 5   | The Wall tool: type, thickness, side, height; closing it makes a building   | done    |
| 6   | Lengths and angles typed while drawing; dimensions                          | done    |
| 7   | Arcs                                                                        | done    |
| 8   | Editing the network: nodes, walls at a T, splitting; adopting walls         | done    |
| 9   | Wall types                                                                  | done    |
| 10  | Rooms from the walls, on the server, with stable ids                        | done    |
| 11  | Rooms and buildings in the editor                                           | done    |
| 12  | A building moved as one, with what stands in it                             | done    |
| 13  | Floors united into a zone of use                                            | done    |
| 14  | Openings placed on a wall and kept on it                                    | done    |
| 15  | Folding and pocket doors, panels and window panes                           | done    |
| 16  | A storey's height in the map's page                                         | done    |
| 17  | Checks: rooms without a door, open buildings, overlapping walls…            | done    |
| 18  | A wall from a drawing's double line                                         | done    |
| 19  | Acceptance and documentation                                                | done    |
| 20  | 0.9.0                                                                       | done    |

## Iteration 19: buildings in 3D

The 3D of iteration 18's buildings: a floor's walls drawn in a buffer a material and cut
down in the vertex shader, high, cut where the camera looks in, or low, as a view or who
looks chooses (and walls or their types force); slabs and ceilings as volumes, the floors
above hidden, rooms' labels in 3D, glass and exposed bricks; in the 3D editor, faces pulled
to make walls higher or move them, a height a segment, doors and windows placed on faces
([ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md)). Part R is the walls'
drawing, S slabs and ceilings, V what is seen, F faces and heights, K checks and agents,
X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | The contract and the build: storey heights, what lintels say, glass, flags  | done    |
| 2   | A floor's walls in a buffer a material, a table of their runs               | done    |
| 3   | Glass and exposed bricks                                                    | done    |
| 4   | Slabs and ceilings                                                          | done    |
| 5   | Walls cut down in the vertex shader: high, cut, low                         | done    |
| 6   | The cut following the camera                                                | done    |
| 7   | The floors and ceilings seen                                                | done    |
| 8   | Rooms' labels in 3D                                                         | done    |
| 9   | What a view, a wall or its type forces, and who looks chooses               | done    |
| 10  | The same in the 3D editor                                                   | done    |
| 11  | A height a segment                                                          | done    |
| 12  | Walls' faces in the 3D editor                                               | done    |
| 13  | A top face pulled: a wall higher or lower                                   | done    |
| 14  | A side face pulled: a wall moved, or thicker                                | done    |
| 15  | Doors and windows placed in 3D                                              | done    |
| 16  | A view losing a zone at publishing, and agents                              | done    |
| 17  | A 3D bench                                                                  | done    |
| 18  | Acceptance                                                                  | done    |
| 19  | Documentation                                                               | done    |
| 20  | 0.10.0                                                                      | done    |

## Iteration 20: between floors

Floors stop being islands: stairs (straight, L and U), ramps and elevator shafts drawn once,
on the floor they start from, with the floors above cut where they go through; their symbol
in 2D and their steps in 3D, a Stairs tool in the editor; walking routes between floors,
evacuations and simulated people going up and down, an elevator's car as a live entity with
its landing doors ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md),
[ADR-0065](adr/0065-journeys-between-floors.md)). Part M
is the model and the build, D the drawing, E the editor, N routes between floors, L the live
map, K checks, agents and drawings, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | Stairs, ramps and elevators drawn once; the floors above cut                | done    |
| 2   | Stairs: flights, steps and landings                                         | done    |
| 3   | Ramps and elevators' shafts and doors                                       | done    |
| 4   | Their symbol in 2D                                                          | done    |
| 5   | Stairs and ramps in 3D                                                      | done    |
| 6   | Elevators' shafts in 3D                                                     | done    |
| 7   | The Stairs tool                                                             | done    |
| 8   | Ramps and shafts in the editor; the floors above see them                   | done    |
| 9   | Routes between floors                                                       | done    |
| 10  | Evacuations between floors                                                  | done    |
| 11  | Simulated people on several floors                                          | done    |
| 12  | Routes between floors in the editor                                         | done    |
| 13  | An elevator's car, live                                                     | done    |
| 14  | Entities changing floor on the map                                          | done    |
| 15  | Checks and agents                                                           | done    |
| 16  | Stairs and shafts from a drawing                                            | done    |
| 17  | The demo: offices on two floors                                             | done    |
| 18  | Acceptance                                                                  | done    |
| 19  | Documentation                                                               | done    |
| 20  | 0.11.0                                                                      | done    |

## Iteration 21: vehicles between floors

Vehicles go up and down as people do: movement profiles (a vehicle's width, the slopes it
climbs, the elevators it fits), journeys by profile, VDA 5050 3.0 besides 2, a vehicle
that changes map at an elevator riding its car, cars called by who rides them, simulated
missions between floors and a VDA 5050 emulator; and buildings in 3D with far fewer
objects, their rooms' outlines and openings merged
([ADR-0066](adr/0066-movement-profiles.md), [ADR-0067](adr/0067-vda-5050-3-0.md), [ADR-0068](adr/0068-who-rides-a-car.md), [ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)). Part M is the model, N journeys, V VDA 5050,
L who rides a car, S simulation, E the editor, K checks and agents, P 3D, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | Movement profiles; elevators for goods                                      | done    |
| 2   | Journeys by profile                                                         | done    |
| 3   | VDA 5050 3.0 in                                                             | done    |
| 4   | VDA 5050 3.0 out; a fleet's profile, its factsheets checked against it      | done    |
| 5   | A vehicle's route over several maps                                         | done    |
| 6   | Who rides a car                                                             | done    |
| 7   | Riders followed on the map                                                  | done    |
| 8   | Cars called by who rides them                                               | done    |
| 9   | Simulated vehicles' missions between floors                                 | done    |
| 10  | A VDA 5050 emulator                                                         | done    |
| 11  | Profiles in the editor                                                      | done    |
| 12  | Checks and agents                                                           | done    |
| 13  | Outlines and fills in a buffer in 3D                                        | done    |
| 14  | Openings merged, their leaves instanced                                     | done    |
| 15  | A 3D bench of three floors                                                  | done    |
| 16  | The demo: a delivery robot by the elevator                                  | done    |
| 17  | Acceptance suite                                                            | done    |
| 18  | Acceptance: the oracle and the bench                                        | done    |
| 19  | Documentation                                                               | done    |
| 20  | 0.12.0                                                                      | done    |

## Iteration 22: reliability

The acceptance suite without flaky tests, and what 0.12.0 left: an intranet's token
exchanged once a page, its session handed to the map's frame; windows kept clear of the
toolbar; who rides a car a view leaves out; fixed ids for the development Keycloak's
users; a large building's rooms within 300 ms. Part A is the suite, B the defects, C the
two improvements, X the rest.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | How clean a run was (`scripts/ci-flaky.py`), and a release only after one   | done    |
| 2   | Tests that wait out the demo calendar's breaks                              | done    |
| 3   | A large drawing's build timed against a live view under way                 | done    |
| 4   | A car that holds its doors for the vehicle it waits for                     | done    |
| 5   | The robot and the elevator, from what the runs kept                         | done    |
| 6   | One exchange of the token a page, the map on the page's session (ADR-0070)  | done    |
| 7   | (with step 6: the frame takes the page's session, no code to hand)          | done    |
| 8   | Windows kept under the toolbar                                              | done    |
| 9   | Who rides a car the view leaves out                                         | done    |
| 10  | Fixed ids for the development Keycloak's users                              | done    |
| 11  | (deferred: a large building's rooms within 300 ms)                          | later   |
| 12  | Acceptance and documentation                                                | done    |
| 13  | 0.13.0                                                                      | done    |

## Iteration 23: an agent in the map editor

A chat in the map editor, "Agent", with an agent that runs Claude Code through the Claude
Agent SDK in a service of its own, FloorMesh's MCP server its only tool, acting as the
person who asks on that map alone ([ADR-0071](adr/0071-an-agent-in-the-map-editor.md),
[contracts/agent-protocol.md](../contracts/agent-protocol.md)). The editor shows each
change as the agent makes it; Stop ends a turn and Undo takes it back.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR-0071 and the agent protocol                                             | done    |
| 2   | A delegated token: the person's access, on one map, on `/mcp` only          | done    |
| 3   | The `agent` service: Claude Code through the Agent SDK, and scripted        | done    |
| 4   | The backend's side: the editor's WebSocket, conversations, limits           | done    |
| 5   | A turn's snapshot, and Undo                                                 | done    |
| 6   | The elements a revision touched, highlighted; read-only during a turn       | done    |
| 7   | The Agent panel in the editor                                               | done    |
| 8   | The editor's context, and drawings attached to a message                    | done    |
| 9   | Floors through MCP (`edit_floors`), from an empty map                       | done    |
| 10  | End-to-end with the scripted agent                                          | done    |
| 11  | The real agent, tried by hand on the demo's plan                            | done    |
| 12  | Acceptance and documentation                                                | done    |
| 13  | 0.14.0                                                                      | done    |

## Iteration 24: the agent in a live view

The same agent in live views, read only: a tab of the view's side panel, "Agent", with a
delegated token that reads the view as anyone who opens it sees it, tools that read its
events and places, and `show_on_view`, which highlights on the asker's map what the agent
speaks of ([ADR-0072](adr/0072-the-agent-in-a-live-view.md)). And four threads left open:
`render_floor`'s font, two of the shop floor's tests, and the wiki.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR-0072 and the view's agent protocol                                      | done    |
| 2   | A delegated token and conversations on a view                               | done    |
| 3   | The backend's side: `/api/views/{slug}/agent`, the view's prompt            | done    |
| 4   | `view_events` and `view_places` through MCP                                 | done    |
| 5   | `show_on_view`: the agent shows things on the asker's map                   | done    |
| 6   | The Agent tab of a view's side panel                                        | done    |
| 7   | End-to-end with the scripted agent                                          | done    |
| 8   | `render_floor`'s texts in a font with wide coverage                         | done    |
| 9   | The workbench's rates right after a break                                   | done    |
| 10  | The shop floor's operators at their benches                                 | done    |
| 11  | The real agent, tried by hand on the demo                                   | done    |
| 12  | Documentation and the wiki                                                  | done    |
| 13  | 0.15.0                                                                      | done    |

## Iteration 25: the agent acts in a live view

The agent of a live view proposes an action (an alarm taken in charge, silenced or shelved;
an action an entity's widget declares; a stop's reason; an assignment), and the backend
carries it out once the person says yes, as the person: the agent's token still only reads
([ADR-0073](adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)). And three
threads: a large building's rooms under 300 ms, the memory a large drawing's import takes,
and two gaps in the documentation.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | ADR-0073 and the protocol's proposals                                       | done    |
| 2   | Proposals in the backend: checked, waiting, carried out as the person       | done    |
| 3   | `propose_action` and `view_actions` through MCP, the view's prompt          | done    |
| 4   | Stops' reasons and assignments audited                                      | done    |
| 5   | The gateway: `decide`, Stop, a page that opens while a proposal waits       | done    |
| 6   | The proposal's card in the Agent tab                                        | done    |
| 7   | End-to-end with the scripted agent                                          | done    |
| 8   | A large building's rooms under 300 ms                                       | done    |
| 9   | A large drawing's import under 1 GB                                         | done    |
| 10  | The gaps in the documentation                                               | done    |
| 11  | The real agent, tried by hand on the demo                                   | done    |
| 12  | Documentation and the wiki                                                  | done    |
| 13  | 0.16.0                                                                      | done    |

## Iteration 26: making a map without a manual

Making a map, in plain words: menus grouped by what people do, a home page for those who
build, a new map guided to the editor or the import, the map's page with its state first and
its technicalities under Advanced, an editor that says what each thing does; and the
interface in English and Italian, from the menus and the map's path
([ADR-0074](adr/0074-the-interface-in-more-languages.md)). A usability and accessibility
audit before and after measures it.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | A usability and accessibility audit of making a map                         | done    |
| 2   | ADR-0074: the interface in more languages, dates and numbers in it          | done    |
| 3   | The person's language, kept with them                                       | done    |
| 4   | Menus grouped by what people do, a title for each page                      | done    |
| 5   | A home page for those who build                                             | done    |
| 6   | A new map, guided                                                           | done    |
| 7   | The map's page: its state first, a floor added, the technicalities apart    | done    |
| 8   | A drawing's import that ends in the editor or published                     | done    |
| 9   | The editor's toolbar                                                        | done    |
| 10  | The editor's panels and dialogs                                             | done    |
| 11  | End-to-end, in Italian too                                                  | done    |
| 12  | The audit again                                                             | done    |
| 13  | Documentation and the wiki                                                  | done    |
| 14  | 0.17.0                                                                      | done    |

## Iteration 27: the whole interface in more languages, and views without a manual

The rest of the web client in English and Italian: live views and their panels, the view
editor, widgets, connectors, people, alarms, administration, reports, and the labels the
engine draws; the draft's check written in the person's language from its codes; the web
components in the language of the page that frames them; help that opens the installed
version's guides. The view editor puts first what a view needs, and connecting a device
gets a guided path. An audit before and after measures it.

| #   | Step                                                                        | Status  |
| --- | --------------------------------------------------------------------------- | ------- |
| 1   | A usability and accessibility audit of views and the rest of the client     | done    |
| 2   | The lint and a test check everything but what is still to translate         | done    |
| 3   | Live views                                                                  | done    |
| 4   | The live views' panels                                                      | done    |
| 5   | The view editor                                                             | done    |
| 6   | Widgets                                                                     | done    |
| 7   | The rest of the map editor, and the engine's labels                         | done    |
| 8   | The draft's check in the person's language                                  | done    |
| 9   | Connectors and integrations, and connecting a device                        | done    |
| 10  | People, alarm rules, assets, administration                                 | done    |
| 11  | Web components in the language of their page                                | done    |
| 12  | Help: the installed version's guides                                        | done    |
| 13  | End-to-end and accessibility                                                | done    |
| 14  | The audit again                                                             | done    |
| 15  | Documentation and the wiki                                                  | done    |
| 16  | 0.18.0                                                                      | done    |

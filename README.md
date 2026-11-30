# FloorMesh

**A hardware-agnostic, real-time map of your site.** FloorMesh shows plants,
warehouses and campuses as a live 2D map (3D-ready) with IoT devices, AGV/AMR
fleets, forklifts, people and zones — one "single pane of glass" fed by
heterogeneous sources through pluggable connectors.

> **Status: pre-alpha.** What FloorMesh does today:
>
> - a live site map in 2D and 3D, with connectors, widgets, views and share
>   links;
> - maps from a site's CAD plan, a DXF of tens of megabytes imported with layer
>   rules, or drawn in a 2D and 3D editor: buildings by their walls, with their
>   rooms, floors, stairs, ramps and elevators; entities moved by hand, and a
>   widget studio;
> - sources: a simulator, MQTT and webhooks, VDA 5050 2 and 3 fleets (vehicles
>   that ride elevators between floors), omlox, Modbus, machines over OPC UA,
>   Asset Administration Shells;
> - links: cables routed along trays and walls, and relations from live data;
> - the history, with replays, heatmaps and analyses; energy meters, and the OEE
>   of machines and places, kept for years;
> - the shop floor and the warehouse: places, workbenches and time clocks,
>   storage locations, alarms that escalate and sound sirens, walking routes,
>   simulated crews, and evacuations with their roll call;
> - for production: an install with its own image, signing in with a company's
>   identity provider or its intranet's tokens, views embedded in the intranet,
>   metrics and backups;
> - agents: an MCP server to read and make maps, and an agent in the map editor
>   and in live views;
> - a web client in English and Italian.
>
> Nothing is stable yet, and APIs may change. See
> [docs/architecture.md](docs/architecture.md) for the design and the roadmap,
> and [CHANGELOG.md](CHANGELOG.md) for each release.

## Why FloorMesh

- **Hardware-agnostic.** Inbound connectors (simulator, generic MQTT, VDA 5050,
  omlox, Modbus, AAS repositories, …) translate every source into one entity
  model; outbound connectors republish it towards other systems and standards.
- **Your CAD, not a hand-drawn map.** Floors are built from SVG/DXF (and DWG
  through an external converter): layer naming rules turn walls, racks, zones
  and floors into renderer-neutral primitives, in real-world meters.
- **Renderer-agnostic.** The backend describes the scene; the web client is just
  one consumer. Another client (a game engine, a native app) can consume the
  same contracts without reimplementing any logic.
- **Declarative widgets.** Each entity kind gets a self-contained widget package
  (icon, 3D model, popup templates) with state and event variants — e.g. a
  blinking beacon when an AGV is in error — resolved server-side.
- **Views you can share safely.** Saved views filter maps by kind, tag, zone or
  expression; people tracking can be anonymized or aggregated. Filters, privacy
  and permissions are always enforced by the server, including on public share
  links.
- **Maps agents can work on.** An MCP server lets Claude and other agents read maps
  and what views show, and trace a CAD plan into a map's draft, with an API token's
  permissions; people check and publish. FloorMesh's own agent answers in a map's
  editor and in live views, where it proposes what people ask it to do (an alarm taken
  in charge, a widget's action, a stop's reason, an assignment) and FloorMesh carries it
  out as them once they say yes.

## Architecture at a glance

```
 sources ──► inbound connectors ──► entity model ──► state + rules ──► views (server-side filters)
 (MQTT, VDA 5050, simulator, …)         │                  │                   │
                                        ▼                  ▼                   ▼
                                 outbound connectors   history        WebSocket / REST / GraphQL
                                                                               │
 CAD files ──► importers ──► layer rules ──► generators ──► scene.json/.glb ───┤
                                                                               ▼
                                                              web client (Vue + Three.js) or any other
```

| Path         | What lives there                                                                   |
| ------------ | ---------------------------------------------------------------------------------- |
| `backend/`   | Python 3.12+ / FastAPI: core model, connectors, mapping, widgets, views, auth, API |
| `frontend/`  | Vue 3 + TypeScript UI and a framework-free Three.js scene engine                   |
| `contracts/` | JSON Schemas generated from the backend models + WebSocket protocol                |
| `examples/`  | Demo site (SVG/DXF) and sample widgets                                             |
| `docs/`      | Architecture, ADRs, protocol and plugin guides                                     |
| `deploy/`    | Docker Compose development environment                                             |

## Quick start (development)

The only requirement is Docker with Compose v2.20+. Toolchains and
dependencies live in containers.

```sh
cp deploy/.env.example deploy/.env   # set FLOORMESH_UID/GID to `id -u` / `id -g`
docker compose up -d --wait          # backend on :8000, frontend on :5173
```

The first start installs the dependencies into volumes (a minute or two). It
also starts PostgreSQL, an S3-compatible store (RustFS), Redis and an MQTT broker
(Mosquitto) on localhost-only ports, publishes the demo plant (built from a DXF
and an SVG) with its views, places its network (two cabinets, six WiFi access
points) and two carts, and runs a simulator that drives five AGVs, ten people
and ten sensors around it.

Open <http://localhost:5173> and sign in as `admin` / `segreta` (also available:
`editor`, `viewer`, `operator`, `designer`, `netadmin` and `planner`, same password; change them outside
development, see [SECURITY.md](SECURITY.md)). Then:

- open **Logistics – AGV fleet**, click an AGV, watch one enter the press area;
- publish an entity by hand:
  `docker compose exec mosquitto mosquitto_pub -t floormesh/demo-plant/entities/forklift/fork-01 -m '{"x": 20, "y": 12, "status": "moving", "tags": ["line-3"]}'`;
- listen to the danger-zone alerts:
  `docker compose exec mosquitto mosquitto_sub -v -t 'floormesh/demo-plant/alerts/#'`;
- as `operator`, open **Network – WiFi and cabinets** and drag an access point
  onto the AGVs' loop, away from the others: the AGVs passing by roam to it (see
  their popups), and the move is announced
  on `floormesh/demo-plant/moves/#`. Carts can only go in picking and storage
  areas; **Add** places new ones;
- as `designer`, open **Widgets** → **New widget**: draw its icon's parts,
  states and events, try it in the simulator and publish it; open views redraw
  at once ([the studio](docs/widgets.md#widgets-defined-in-the-web-client));
- switch any view to **3D** from its toolbar: walls, racks with their shelves,
  AGVs as boxes with their parts; a building's walls go down where the camera looks in,
  and **Walls** keeps them whole or low ([3D](docs/engine-3d.md));
- open **CAD halls – C1**: two halls imported from a CAD plan, its racks the footprints
  of their blocks, what CAD hides left out, and **North up** turning them north up
  ([from a CAD plan](docs/cad-plans.md));
- draw on the map: open **Maps** → _Demo plant_ → _Open in the editor_ beside floor A1
  ([the editor's guide](docs/editor.md)), and switch it to **3D** to raise walls
  and racks with handles, pull a wall's faces to make it higher or move it, place doors
  and windows on walls and put cameras on them ([in 3D](docs/editor.md#in-3d));
- open **Network - WiFi and cabinets**: each AGV has a dashed line to its access
  point and dotted ones to those it hears; cables run in the trays from the
  switches in the cabinets. Select an AGV to trace its access point, cable and
  uplink; as `netadmin`, **Cables** lays and routes cables ([links](docs/links.md));
- open **Building – doors and gates**: the loading bay and the yard gate open
  and close with their pistons, and now and then one is stuck or forced open,
  announced on `floormesh/demo-plant/doors/#` ([doors](docs/openings.md));
- in any view, **Replay** at the bottom goes back in time: play the fleet at up
  to 60×, click a red marker to jump to an AGV entering the press area, then
  **Live** again ([replays](docs/views.md#replays));
- open **WiFi survey** and choose **Heatmap** → _Dead zones_: a survey robot
  drives the hall every 5 minutes, and the middle rack aisles come out red
  ([heatmaps](docs/views.md#heatmaps)). A fresh stack starts with an hour of
  made-up past, so there is something to see at once;
- open **Occupancy – people and vehicles**: **Heatmap** → _Time spent_, and the
  side panel's **Analysis** for the stays in each zone (with a CSV), the access
  points the AGVs ping-pong between and how the doors were used
  ([analyses](docs/views.md#analyses));
- open **Offices – O0 and O1**: an office building on two floors in 3D, U-shaped stairs
  and an elevator between them. The crews take the stairs up to the canteen on their
  breaks, the elevator goes up and down with its landing doors, and a person's window
  **Follows** them from floor to floor
  ([stairs, ramps and elevators](docs/maps.md#stairs-ramps-and-elevators)). Two AMRs
  speaking VDA 5050 call the elevator and ride it alone; the delivery robot, in 3.0, comes
  from its dock on the street up the entrance ramp
  ([VDA 5050](docs/connectors.md#vda5050-inbound));
- open **Warehouse – W1**: 2,400 pallet locations coloured by what a simulated
  warehouse system says (empty, partial, full, blocked); click one for its pallets,
  **Search** for a code (`05A-07-B1`) or an article (`SKU-0007`, **Show all**), click
  an AGV and **Show on the map** its task's location
  ([the warehouse](docs/warehouse.md));
- as `planner`, open **People**: the registry of the demo's crews, with the person on
  the map each one is tracked as by badge; **Import CSV…** checks a file before
  importing it. In **Production – P1**, **Assignments** lists who works where this
  shift: drag someone onto a bench, whose window then says who is assigned
  ([people](docs/people.md));
- in **Production – P1**, **Energy** tells what the departments' meters used, energy
  per piece, and what was saved since the plant switches machines off between
  shifts (**Report** to print it); **Heatmap** → _Power now_ colours the hall
  ([energy](docs/energy.md)). Click a machining centre (`wb-m1`) and its **Asset**
  tab for its maker's nameplate and documents; as `admin`, **Assets** lists the
  machines' shells ([the Asset Administration Shell](docs/aas.md));
- as `admin`, open **Plant wallboard** → _Edit and share_ and create a share link.
  It opens without signing in, and `?embed=1` shows the map alone.

Checks and the acceptance suite (each iteration's criteria, in a browser):

```sh
docker compose run --rm tools scripts/check.sh        # every CI gate
docker compose run --rm tools scripts/acceptance.sh   # criteria 0-8, see CONTRIBUTING.md
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow, including a
native (non-Docker) setup.

## Running it for real

`deploy/production/` holds the production image and a Compose file: FloorMesh
with its web client, PostgreSQL, S3 storage and HTTPS, with no demo data and
with its secrets in files. See [docs/deploy.md](docs/deploy.md). Each release's
image is on GHCR (`ghcr.io/daniele-chiappa/floormesh:<version>`), with its SBOM
and the licences of what it ships on the
[release](https://github.com/daniele-chiappa/floormesh/releases).

## Documentation

| Topic                                             |                                                                                    |
| ------------------------------------------------- | ---------------------------------------------------------------------------------- |
| [Architecture](docs/architecture.md)              | Modules, data flow, decisions ([ADRs](docs/adr/)), roadmap                         |
| [Deploying](docs/deploy.md)                       | The production image and compose, secrets, proxies, updates, backups               |
| [Operations](docs/operations.md)                  | Metrics for Prometheus, logs, alerts                                               |
| [Performance](docs/performance.md)                | The load and storage locations benches, and what one backend carries               |
| [Connectors](docs/connectors.md)                  | Simulator, MQTT and webhooks in and out, VDA 5050, omlox, Modbus, AAS, writing one |
| [Maps](docs/maps.md)                              | Site manifests, importers, layer rules, generators                                 |
| [Map editor](docs/editor.md)                      | Drawing floors, fixtures, correcting drawings, checks and publishing               |
| [From a CAD plan](docs/cad-plans.md)              | A CAD plan to a published map: the import assistant, tracing, north, large plans   |
| [Widgets](docs/widgets.md)                        | Widget packages and the widget studio: icons, models, parts, states, events        |
| [3D](docs/engine-3d.md)                           | Views in 3D: what is drawn, the camera, floors, performance                        |
| [Links](docs/links.md)                            | Cables between devices, routed along trays and walls, and relations from live data |
| [Entities moved by hand](docs/manual-entities.md) | Placing and dragging entities, permissions, the API                                |
| [Views and share links](docs/views.md)            | Views, privacy, share links, REST endpoints                                        |
| [History and replays](docs/history.md)            | What is kept, replays, heatmaps, analyses, people in the past                      |
| [Shop floor](docs/shop-floor.md)                  | Places, shifts, workbenches, time clocks, crews and evacuations                    |
| [People](docs/people.md)                          | The registry of people, linked by badge, and who is assigned to which bench        |
| [Warehouse](docs/warehouse.md)                    | Racks and their location codes, the warehouse system's stock on the map, search    |
| [Alarms](docs/alarms.md)                          | Rules, the alarm lifecycle, escalation and notifications, sirens                   |
| [Energy](docs/energy.md)                          | Meters, energy by place and per piece, baselines and savings, the Energy panel     |
| [Asset Administration Shell](docs/aas.md)         | Machines' nameplates and documents, read from AASX; each view an AAS repository    |
| [WebSocket protocol](contracts/ws-protocol.md)    | Live subscriptions (`/ws`)                                                         |
| [GraphQL](docs/graphql.md)                        | Read-only queries and replay                                                       |
| [API tokens](docs/api-tokens.md)                  | Credentials for machines on REST, GraphQL, the WebSocket and MCP                   |
| [Agents through MCP](docs/mcp.md)                 | Claude and other agents on maps: connecting, tokens, safety ([tools](docs/mcp-tools.md)) |
| [The agent](docs/agent.md)                        | Asking for a map in its editor, or about a live view and to act there: the `agent` service, its credentials, what it may do |
| [Embedding](docs/embedding.md)                    | FloorMesh in an intranet's pages: web components, the framed view and its protocol |
| [HTTP integrations](docs/integrations.md)         | Other systems' endpoints FloorMesh calls: secrets, allowed hosts, limits, trying   |
| [Messages](docs/messages.md)                      | Entities' journals: devices' errors, notes, integrations' answers, alarms on them  |
| [Cards](docs/cards.md)                            | Boxes of information on the map, their values worked out by the server             |
| [Expressions](docs/expressions.md)                | The condition language of views, widgets and connectors                            |
| [Languages](docs/i18n.md)                         | English and Italian: the person's language, translating, adding one ([glossary](docs/glossary.md)) |
| [Plugins](docs/plugins.md)                        | Connector, importer and generator packages                                         |
| [Contracts](contracts/README.md)                  | Generated JSON Schemas and the GraphQL schema                                      |

## License

[Apache License 2.0](LICENSE). Copyright 2026 Daniele Chiappa.

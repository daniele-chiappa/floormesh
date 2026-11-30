# Architecture Decision Records

Non-trivial decisions, one file each, numbered in order. ADRs are append-only:
to change a decision, write a new ADR that supersedes the old one and update
the old one's status line.

| ADR                                            | Title                                                                                   | Status   |
| ---------------------------------------------- | --------------------------------------------------------------------------------------- | -------- |
| [0001](0001-renderer-agnostic-scene.md)        | Renderer-agnostic scene description                                                     | accepted |
| [0002](0002-coordinate-system-and-units.md)    | Coordinate system, units and orientation                                                | accepted |
| [0003](0003-contract-generation.md)            | Contract generation from the backend models                                             | accepted |
| [0004](0004-expression-language.md)            | A dedicated, minimal expression language                                                | accepted |
| [0005](0005-ingestion-semantics.md)            | Ingestion semantics: ownership, ordering and event delivery                             | accepted |
| [0006](0006-persistence-and-object-storage.md) | Persistence: PostgreSQL only, S3-compatible object storage                              | accepted |
| [0007](0007-access-control.md)                 | Access control modelled on Gitea; server-side sessions                                  | accepted |
| [0008](0008-map-pipeline.md)                   | Map pipeline: shapes, layer rules and generators                                        | accepted; worker threads for builds superseded by [0061](0061-map-jobs-in-processes.md) |
| [0009](0009-maps-views-and-shares.md)          | Maps, views and share links                                                             | accepted |
| [0010](0010-widgets.md)                        | Widgets: packages, part-based meshes, server-side resolution                            | accepted |
| [0011](0011-live-subscriptions.md)             | Live subscriptions: server-side views over one WebSocket protocol                       | accepted |
| [0012](0012-declarative-mqtt-connectors.md)    | Declarative MQTT connectors: JSONPath, placeholders, no code                            | accepted |
| [0013](0013-read-only-graphql.md)              | Read-only GraphQL over the live pipeline; replay of what a view shows now               | accepted |
| [0014](0014-scene-engine.md)                   | Scene engine: WebGPU with WebGL2 fallback, one part material, CPU picking, DOM labels   | accepted |
| [0015](0015-document-validation.md)            | Documents people write: a published validation schema, then the server                  | accepted |
| [0016](0016-non-destructive-editor.md)         | A non-destructive map editor: one GeoJSON sketch per floor, over the CAD sources        | accepted |
| [0017](0017-manual-entities-and-dragging.md)   | Entities placed and moved by hand: a widget capability, a team permission, REST moves   | accepted |
| [0018](0018-widgets-in-the-database.md)        | Widgets in the database, with versions; packages on disk are system widgets             | accepted |
| [0019](0019-3d-rendering.md)                   | 3D rendering: the same engine and parts, lit volumes, a perspective camera              | accepted |
| [0020](0020-3d-editor.md)                      | A 3D editor on the same document, with the same commands                                | accepted |
| [0021](0021-links.md)                          | Links: physical cables in the database, relations derived from live attributes          | accepted |
| [0022](0022-procedural-models-and-openings.md) | Procedural models as plugins; openings in walls with a live state                       | accepted |
| [0023](0023-history-and-replay.md)             | History of states and events, in daily partitions; replays as it was                    | accepted |
| [0024](0024-windows-and-dock-areas.md)         | Entity windows and dock areas of our own, laid out per viewer and per view              | accepted |
| [0025](0025-places-and-shop-floor-devices.md)  | Places are zones in a tree; shop-floor devices act through their widgets and connectors | accepted |
| [0026](0026-derived-metrics.md)                | Derived metrics, worked out by the server over windows, set on the entity               | accepted |
| [0027](0027-alarms.md)                         | Alarms: rules in the database, occurrences with an ISA-18.2 lifecycle, a journal        | accepted |
| [0028](0028-walking-routes.md)                 | Walking routes: walkways and amenities as zones, a grid, A*                             | accepted |
| [0029](0029-routes-on-a-mesh-of-rectangles.md) | Walking routes on a mesh of the grid's rectangles, pulled taut                          | accepted |
| [0030](0030-openid-connect-sign-in.md)         | Signing in through an identity provider with OpenID Connect (code flow, PKCE)           | accepted |
| [0031](0031-api-tokens.md)                     | API tokens: a service account each, with the access a team would give                   | accepted |
| [0032](0032-connector-instances-in-the-database.md) | Connector instances in the database; secrets only as references                    | accepted |
| [0033](0033-capacity-measured-at-start.md)     | Capacity measured at start, load watched, limits past it                                 | accepted |
| [0034](0034-external-json-web-tokens.md)     | External JSON Web Tokens: bearers, sessions bound to them, delegated sign-in             | accepted |
| [0035](0035-embedding-in-other-sites.md)     | Embedding in other sites: trusted origins, framed views, a message protocol, web components | accepted |
| [0036](0036-http-integrations.md)     | HTTP integrations: named endpoints with secrets as references, allowed hosts and limits | accepted |
| [0037](0037-presence.md)     | Presence: entities silent past their widget's `offline_after` go offline                  | accepted |
| [0038](0038-cards.md)        | Cards: manual entities whose values the server works out                                  | accepted |
| [0039](0039-acceptance-suite-nightly.md) | The acceptance suite nightly and on demand; nothing on a push                  | accepted; nothing on a push superseded by [0053](0053-the-whole-suite-on-each-push-to-main.md) |
| [0040](0040-storage-locations.md) | Storage locations: racks with bays, codes, an index, and a sparse state             | accepted |
| [0041](0041-people-and-assignments.md) | People: a registry, and who is assigned to what                                  | accepted |
| [0042](0042-exchanges-with-other-systems.md) | Exchanges with other systems: an outbox for outbound connectors, signed webhooks, an inbound webhook | accepted |
| [0043](0043-popups-events-open.md) | Popups that events open by themselves: never in place of one opened by hand, and a viewer may turn them off | accepted |
| [0044](0044-layer-rule-patterns-re2.md) | Layer rule patterns run by RE2: linear time, no lookaround or backreferences | accepted |
| [0045](0045-presence-expires.md) | Presence at the time clocks expires; a roll call tells since when, and checks out by hand | accepted |
| [0046](0046-omlox-hubs.md) | omlox hubs: locations over the hub's WebSocket, WGS 84 by a georeference, fences as an attribute | accepted |
| [0047](0047-vda5050-in-and-out.md) | VDA 5050: a vehicle's size and route in; instant actions and orders out, off unless an instance allows them | accepted |
| [0048](0048-energy.md) | Energy: meters as entities, hourly totals kept for years, indicators by place, baselines | accepted; days without production in baselines superseded by [0050](0050-baselines-without-days-of-no-production.md) |
| [0049](0049-asset-administration-shell.md) | The Asset Administration Shell in and out: shells beside entities, a read-only AAS server per view | accepted; JSON parts preferred superseded by [0052](0052-an-aasx-read-from-every-part-it-names.md) |
| [0050](0050-baselines-without-days-of-no-production.md) | Baselines leave out the days nothing was made, and tell their energy apart | accepted |
| [0051](0051-the-demo-s-intervention-live.md) | The demo's intervention drawn live; baselines from the first day of their meters' totals | accepted |
| [0052](0052-an-aasx-read-from-every-part-it-names.md) | An AASX's environment read from every part it names, XML or JSON | accepted |
| [0053](0053-the-whole-suite-on-each-push-to-main.md) | The gates and the whole acceptance suite on each push to main | accepted |
| [0054](0054-opc-ua-in.md) | OPC UA in: a client connector, FloorMesh's certificate kept by the server, servers trusted by their certificate | accepted |
| [0055](0055-oee.md) | OEE: time in each state kept by the hour, availability, performance and quality as ISO 22400-2 has them | accepted |
| [0056](0056-daily-totals.md) | Daily totals kept as hours are written | accepted |
| [0057](0057-real-drawings.md) | Real drawings: what CAD hides, source filters, block rules and simplification | accepted |
| [0058](0058-an-engine-of-our-own.md) | A web 2D/3D engine of our own: FloorMesh's engine as a core with plugins | accepted |
| [0059](0059-a-site-s-north.md) | A site's north: a compass and a view turned to it, coordinates unchanged | accepted |
| [0060](0060-an-mcp-server-for-maps.md) | An MCP server for maps: in the backend, at `/mcp`, with the API's tokens | accepted |
| [0061](0061-map-jobs-in-processes.md) | Heavy map jobs in processes of their own, bounded in time and memory | accepted |
| [0062](0062-buildings-walls-and-rooms.md) | Buildings drawn by their walls: a floor's building, walls kept on their side, rooms as zones | accepted |
| [0063](0063-walls-cut-down-in-the-vertex-shader.md) | Buildings in 3D: walls cut down in the vertex shader, a height for each segment | accepted |
| [0064](0064-stairs-ramps-and-elevators-join-floors.md) | Stairs, ramps and elevators: drawn once, on the floor they start from | accepted |
| [0065](0065-journeys-between-floors.md) | Journeys between floors: the floors' grids joined at the landings, walks guessed then worked out | accepted |
| [0066](0066-movement-profiles.md) | Movement profiles: how people and vehicles get about a map | accepted |
| [0067](0067-vda-5050-3-0.md) | VDA 5050 3.0 besides 2.x: one connector, each vehicle in its version | accepted |
| [0068](0068-who-rides-a-car.md) | Who rides a car: the server puts riders on its floor and at its height | accepted |
| [0069](0069-areas-and-openings-merged-in-3d.md) | Areas and openings merged in 3D | accepted |
| [0070](0070-one-exchange-a-page.md) | One exchange of the token a page | accepted |
| [0071](0071-an-agent-in-the-map-editor.md) | An agent in the map editor | accepted |
| [0072](0072-the-agent-in-a-live-view.md) | The agent in a live view | accepted |
| [0073](0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md) | The agent acts in a live view, once the person says yes | accepted |
| [0074](0074-the-interface-in-more-languages.md) | The interface in more languages | accepted |
| [0075](0075-the-instance-serves-its-guides.md) | The instance serves its guides | accepted |
| [0076](0076-published-as-a-snapshot-per-release.md) | Published on GitHub as a snapshot per release | accepted |

Start from [0000-template.md](0000-template.md).

# 0058. A web 2D/3D engine of our own: FloorMesh's engine as a core with plugins

- **Status:** accepted
- **Date:** 2026-10-19

## Context

Plants are drawn and kept in CAD, and FloorMesh needs drafting tools of its own to trace
them ([ADR-0057](0057-real-drawings.md), iteration 15): snaps to intersections and
perpendiculars, offsets, series, filling an enclosed area, measures, drawings of
200,000 primitives kept fluid. The same 2D/3D drawing would serve beyond the map:
previewing widgets and models on their own, other applications showing their own data
in a plant or a building.

Three ways were looked at:

- **Forking an existing web CAD** (a Rust CAD drawing with egui in WebAssembly was
  evaluated): a CAD keeps geometry, while a FloorMesh map keeps meaning (walls with a
  height, typed zones, racks with bays and locations, live entities over them). Its
  canvas and controls would be an island inside the web client, beside a second
  renderer for the live map; a fork of a large codebase changing every day drifts away
  at once; its 3D is barely begun. Dropped.
- **Building a generic engine first**, FloorMesh coming later as one of its plugins: a
  plugin API designed before a second user tends to be the wrong one, and the work
  stops FloorMesh meanwhile.
- **Growing the engine FloorMesh already has.** `frontend/src/engine` is TypeScript
  with no Vue inside (ADR-0014), driven by a small API and events: renderer (WebGPU,
  WebGL2 fallback), 2D and 3D cameras, picking, instancing, layers, an editor with
  commands, undo, snaps, measures and 3D handles (ADR-0019, ADR-0020), replay, widget
  previews. Half of its modules use FloorMesh's contracts (`FloorScene`, primitives,
  live messages) directly: the line between a core and FloorMesh is there, not yet
  drawn.

## Decision

**The engine becomes a core with plugins, grown from FloorMesh's own**:

- A package of the workspace (`frontend/packages/engine`), with types of its own for
  what any drawing needs: primitives, layers, instances, cameras, picking, the
  editor's document, commands and tools.
- FloorMesh's part (scenes and their primitives' meaning, live entities, links,
  routes, heatmaps, replay, widgets) becomes its first plugin, the only one for now.
- The drafting tools of iteration 15 and the drawing of large drawings are written in
  the core, not in the application.
- The plugin API is published, versioned and documented when a second user needs it,
  shaped by both.
- The package is `@floormesh/engine`, Apache-2.0 like FloorMesh, in this repository.
- Its drafting tools are those a plant's map needs: snaps, measures, offsets, series,
  filling an area. A general CAD (dimensions, text, DXF export) and solid modelling are
  out of its scope; IFC may come later.

**Where computing happens**:

| In the browser | On the server |
| --- | --- |
| drawing and interaction: cameras, picking, snaps, previews of a tool while it is used | what is shared or kept: builds of scenes and the zones the zone engine raises events on (ADR-0008), checks, publishing |
| measures, selections, what an editor tries before saving | analyses of drawings, DWG conversion, history, OEE and energy |
| a drawing seen before it is uploaded, if ever needed | what clients without a browser use: the API, embedding, an MCP server |

The server stays the source of truth: what the browser computes is a preview, and the
server builds again what it keeps.

**The server stays in Python.** Its ground is an API, a database and connectors, where
Python's libraries (OPC UA, Modbus, AAS, MQTT, ezdxf, shapely) carry most of the work,
and its geometry already runs in GEOS. What is heavy was measured on a real plant's
drawing (55.6 MB of DXF, 65,000 entities in the model space, 742 blocks): ezdxf reads it
in 17 s with 0.5 GB, then walking its blocks and flattening its curves takes about 90 s
more for 870,000 shapes, with 1.1 GB. The hot spot is Python's work per entity, not the
reading nor the language of the API. So, in this order:

- shapes are made and placed in bulk (arrays of coordinates, one vectorised transform)
  instead of one at a time;
- heavy imports move to worker processes, which can be bounded in time and memory as
  threads cannot;
- native code comes only where a measure still asks for it, through Rust extensions
  (PyO3), the one language that could also be compiled for the browser if a piece of
  computing had to run on both sides.

## Alternatives considered

- **Forking an existing web CAD**: above.
- **A BIM engine as the base** (Three.js components for IFC models): built around
  buildings' elements rather than plants' live data; kept as a reference for the plugin
  architecture and as a way to read IFC later.
- **Rewriting the server in Go or Rust**: what is heavy today is a few hot spots (reading
  a large DXF), not the language of the API.
- **Computing everything in the browser**: plants' tablets and kiosks are not
  workstations, scenes and zones have to be the same for everyone, and API and MCP
  clients have no browser.

## Consequences

- Moving the engine into a package is a step of its own, before the drafting tools:
  imports change across the web client, behaviour does not.
- The core's types duplicate part of the contracts at first; the FloorMesh plugin maps
  one to the other.
- A worker process for imports changes how builds run (ADR-0008: worker threads) and
  needs its own limits and tests.
- Until a second user exists, the plugin API is internal and may change freely.

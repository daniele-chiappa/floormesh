# 0001. Renderer-agnostic scene description

- **Status:** accepted
- **Date:** 2026-09-26

## Context

FloorMesh starts with a 2D web map but must grow into 3D without rewrites, and
other clients (a game engine such as Godot, native apps, wall displays) must be
able to show the same site. Site geometry comes from heterogeneous CAD sources
(SVG, DXF, DWG) whose layers carry meaning (walls, racks, zones, floor). Entity
appearance depends on state and events (an AGV in error, a person entering a
danger zone).

If clients parsed CAD files or evaluated widget rules themselves, every client
would reimplement the same domain logic, and the security-relevant parts
(filters, privacy) would leak into places we cannot trust.

## Decision

The backend owns all domain logic and publishes **neutral, versioned
descriptions** that clients only draw:

- **Scene per floor:** `scene.json`, a list of primitives
  (`Polygon`, `Extrusion`, `Polyline`, `Instances`, `Model`) in meters, each
  with `id`, `floor`, `layer`, a semantic `kind` and `tags`. It is the primary
  contract and is sufficient for 2D. Optionally, `scene.glb` bakes the same
  scene into meshes for 3D and for clients that prefer glTF.
- **Live entities:** WebSocket snapshots and deltas carry the entity model plus
  the **already-resolved widget state** (active states and events, per-part
  color/effect overrides, templates to use). Clients never evaluate widget
  conditions or priorities.
- **Contracts are generated** from the backend Pydantic models (JSON Schema,
  TypeScript types) and carry a schema/protocol version.

The web client is one consumer among others: its scene engine
(`frontend/src/engine`) maps primitives to draw calls behind a
`PrimitiveRenderer` interface with a 2D branch now and a 3D branch later.

## Alternatives considered

- **Ship only glTF to clients.** Loses layer semantics and styling hooks that
  2D needs (zones as translucent polygons, walls as outlines), and makes
  per-layer visibility and picking harder.
- **Parse CAD in the browser.** Heavy clients, duplicated importer logic per
  client, and inconsistent results between clients.
- **Render server-side images or tiles.** No smooth interaction, no per-entity
  picking, poor fit for 1–10 Hz live updates.

## Consequences

- The scene schema and the WebSocket protocol become public APIs: they are
  versioned, documented in `contracts/`, and breaking changes need a new
  version.
- Backend work grows (generators, baking, widget resolution); client work
  shrinks to rendering, interpolation and interaction.
- Alternative clients need no FloorMesh-specific logic beyond the contracts.
- Security-relevant decisions stay on the server by construction.

# 0019. 3D rendering: the same engine, the same parts, lit volumes and a perspective camera

- **Status:** accepted
- **Date:** 2026-09-27

## Context

Views can ask for `mode: 3d`, widgets have `view3d` (a model or a procedural
stand-in, a rotation offset, bindings such as forks that rise), and floor
scenes have extrusions with a base and a height. The scene engine
([ADR-0014](0014-scene-engine.md)) only draws in 2D: an orthographic camera
looking down, unlit materials, `draw_order` instead of depth. 3D must keep the
2D semantics (part colours and effects, popups, privacy and filters decided by
the server) and stay fast with hundreds of entities.

Five questions were answered with spikes on the development page
`/lab/engine3d.html` (the demo floor as volumes and 500 AGVs with the
`agv_box` stand-in):

| Question | Outcome |
| --- | --- |
| (a) Labels | CSS2D labels hidden when a static volume is between them and the camera, by raycasting the scene's volumes: 63 labels, 35 hidden behind racks, 0.7 ms per check |
| (b) Controls | `OrbitControls` and `TransformControls` work on `WebGPURenderer`: they only need the canvas and the camera; the transform gizmo renders on both backends |
| (c) Bindings | A per-part translation, read from a float texture by the vertex shader (`positionNode`): the forks of each instance rise on their own, and every AGV stays in one draw call |
| (d) Picking | Rays against oriented boxes (each entity's model bounds): the same hit as raycasting the instanced triangles, in 0.5 ms instead of 6 ms for 500 entities |
| (e) Lights and shadows | Hemisphere and directional lights; a 2048² shadow map doubles the draw calls (42 → 63) and the triangles (25k → 49k) for the demo floor and 500 AGVs |

The shared development browser has no WebGPU and renders WebGL2 with
SwiftShader, on the CPU: its frame times (about 450 ms) say nothing about a
real GPU. The budget of the plan (60 fps with 500 entities on a recent
integrated GPU) must be measured on a real browser, with the same page.

## Decision

- **One engine, two modes.** `Engine` switches between 2D and 3D without being
  rebuilt: 2D keeps its orthographic camera, unlit materials and draw order;
  3D has a perspective camera, depth-tested and lit materials. Entities,
  motion, trails, selection, popups and the WebSocket model are shared.
- **Scene geometry is built by the client from `scene.json`**, like in 2D:
  extrusions as volumes (racks with shelves at `properties.levels`), floors as
  thin slabs, zones as low translucent volumes, polylines as ribbons on the
  floor, fixtures with their widget's model. Layers still toggle per
  primitive. `scene.glb` stays for other tools.
- **The same part palette, lit.** Entity models are instanced per (widget,
  model) with the palette texture of 2D; the 3D material is a
  `MeshStandardNodeMaterial` whose colour follows the same part rules and
  effects (blink, pulse).
- **Bindings move parts.** A binding `nodes.<part>.position.<axis>` translates
  that part of each instance (a float texture of offsets per instance and
  part, read by the vertex shader). Node names are part names; rotation and
  scale bindings are not drawn.
- **Picking with oriented boxes** from each entity's model bounds, on the CPU,
  like the 2D footprints.
- **DOM labels, occluded.** CSS2D labels as in 2D, hidden when the static
  scene hides them (a throttled raycast) or when they are too far.
- **Lights and shadows.** A hemisphere and a directional light; shadows off by
  default and switchable, since they double the work.
- **`OrbitControls`** for orbiting, panning and zooming in 3D, and
  **`TransformControls`** for the 3D editor of iteration 6.

## Alternatives considered

- **Loading `scene.glb`.** Server-made geometry, but it bakes materials and
  layers, and it has no rack shelves nor per-primitive visibility.
- **SDF text in TSL for labels.** Crisp in 3D, but it needs a font atlas
  pipeline and gives up the DOM labels, their badges and their styling.
- **Separate, non-instanced meshes for bound nodes.** Exact, but a draw call
  per entity per node; the per-part offset keeps one per widget model.
- **Raycasting instanced triangles.** Exact, but ten times slower than boxes,
  on the CPU, for hundreds of entities at every pointer move.

## Consequences

- Widget models must name their moving nodes as parts (vertex `_PART`), as the
  procedural stand-ins already do.
- The budget is checked on a real GPU with `/lab/engine3d.html` before the
  iteration is closed.
- The 3D renderer draws the same `LiveEntity` stream: privacy and filters stay
  on the server.

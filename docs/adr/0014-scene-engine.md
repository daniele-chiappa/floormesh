# 0014. Scene engine: WebGPU with WebGL2 fallback, one part material, CPU picking, DOM labels

- **Status:** accepted
- **Date:** 2026-09-26

## Context

The web client draws a floor plan and hundreds of live entities, each with
parts whose colour and effect change with its state (spec §9.3, §12). It must
run where WebGPU is missing, keep one draw call per widget whatever the states
are, move entities smoothly between 1-10 Hz updates, and stay independent of
Vue. The spec named `troika-three-text` for labels, but troika derives GLSL
materials and does not run under `WebGPURenderer`.

## Decision

- **`WebGPURenderer`, one code path.** Materials are written in TSL, which
  compiles to WGSL or GLSL, so the renderer's automatic WebGL2 fallback runs
  the same scene. `forceWebGL` exists for testing and odd drivers.
- **Parts as palette texels.** Each (widget, icon) is one `InstancedMesh`. A
  `16 × instances` RGBA byte texture holds, for every instance and part, an
  override colour and an effect code. The material reads the vertex colour and
  the `_PART` attribute, looks up the texel with `instanceIndex`, and animates
  `blink` and `pulse` with the time uniform. A state change writes a few bytes;
  the mesh stays one draw call. Slots are packed (removal moves the last
  instance), and a full group is rebuilt at twice the size.
- **Linear vertex colours.** glTF defines `COLOR_0` as linear, so the backend
  now writes linearized colours in widget meshes and `scene.glb`. Palette
  overrides are the server's sRGB colours, converted in the shader.
- **2D without depth.** Everything lies on the floor plane and is ordered by
  `renderOrder` (primitives by `draw_order`, then trails, entities and the
  selection ring). There is no z-fighting and no precision tuning.
  `PrimitiveRenderer` keeps the 3D branch explicit (it throws for now).
- **Interpolation in source time.** Entities are drawn `interpolationDelay`
  (250 ms) in the past, between the two samples around that moment, stamped
  with `ts_source`. Each entity estimates its own clock offset from its
  fastest recent samples, so a device with a wrong clock is late but smooth,
  and never moves backwards.
- **Picking on the CPU.** The engine keeps each drawn entity's footprint
  (position, heading, `view2d.size`) and tests the pointer against them. It
  needs no GPU read-back or raycast against instanced meshes, and behaves the
  same on both backends.
- **Labels as DOM (`CSS2DRenderer`).** It is renderer-agnostic, sharp at any
  zoom, and easy to style and translate. It is hidden below a zoom threshold to
  limit clutter. This confirms the choice made at the start of the iteration.
- **A lab page, not a mock.** `/lab/engine.html` mounts the engine on a real
  view or share link. Visual checks run against it in headless Chromium
  (which exercises the WebGL2 path).

## Alternatives considered

- **`WebGLRenderer` with GLSL `onBeforeCompile` patches.** Mature, but a
  second rewrite for WebGPU. TSL is the path three.js is taking.
- **One mesh per entity, or per-instance colour attributes.** Per-entity
  meshes cost a draw call each. A colour attribute per instance holds one
  colour, not one per part.
- **GPU picking** (an id buffer). It is exact for arbitrary shapes, but it
  needs a render target and a read-back per pointer move, and it differs
  between backends. Footprints are what users click in 2D.
- **troika-three-text or SDF text in TSL.** troika does not run on WebGPU. SDF
  text in TSL is worth a look for 3D, where DOM labels do not scale with depth.

## Consequences

- In 3D, labels will need a depth-aware solution, picking will need the
  models' footprints or a raycast, and the 3D `PrimitiveRenderer` needs writing.
- Headless visual checks only exercise the WebGL2 backend. WebGPU relies on the
  same TSL, and should be checked in a real browser.
- A palette texture is limited by the maximum texture height (at least 8192
  instances per widget and icon on common GPUs).

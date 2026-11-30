# @floormesh/engine

The scene engine, a package of the web client's npm workspace
([ADR-0058](../../../docs/adr/0058-an-engine-of-our-own.md)): `src/core` is what any
drawing needs and knows neither FloorMesh's contracts nor its plugin; `src/floormesh`
is FloorMesh's part, the first plugin. Pure TypeScript, **no Vue inside** (enforced by
ESLint). It draws a floor
`scene.json` and the live entities of a view with Three.js, interpolates their
movement, and reports clicks. The Vue application mounts it and talks to it
through a small API and events only, so the engine can be embedded elsewhere
or replaced by another client consuming the same contracts
([ADR-0014](../../../docs/adr/0014-scene-engine.md)).

```ts
import { Engine, WidgetLibrary } from '@floormesh/engine'
import { LiveClient } from '@/api/live'

const widgets = await WidgetLibrary.load() // every widget mesh and file, preloaded
const engine = await Engine.create(element, { widgets })
engine.loadScene(await (await fetch(sceneUrl)).json()) // a FloorScene
engine.setLayers(view.spec.layers)
new LiveClient({ view: 'logistics-agv' }, { message: (m) => engine.apply(m) }).start()

engine.on('pick', ({ entityId, screen }) => openPopup(entityId, screen))
engine.on('frame', () => movePopup(engine.project(selectedId)))
```

A **replay** ([ADR-0023](../../../docs/adr/0023-history-and-replay.md)) feeds
the same engine from the history instead of the WebSocket: a `ReplaySource`
fetches the view as it was, a chunk at a time, and plays it at 1× to 60×,
stamping everything with the browser time it plays at, so interpolation and
trails work at any speed.

```ts
import { fetchReplay } from '@/api/replay'
import { ReplaySource } from '@floormesh/engine'

const replay = new ReplaySource(engine, (since, until) =>
  fetchReplay({ view: 'logistics-agv' }, since, until),
)
await replay.seek(Date.now() - 30 * 60_000)
replay.setSpeed(10)
replay.play()
engine.on('frame', () => replay.tick())
```

## API

| Member                                                                                 |                                                                                                                                                    |
| -------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Engine.create(container, options)`                                                    | Renderer (WebGPU, or WebGL2 when WebGPU is missing or `forceWebGL`), labels, input                                                                 |
| `loadScene(scene)`                                                                     | Draw a floor; entities on other floors are hidden. The first floor is fitted to the screen                                                         |
| `setLayers(selection)`                                                                 | A view's `layers` (`show`/`hide` patterns on layer names and kinds)                                                                                |
| `apply(message)` / `applySnapshot` / `applyDelta` / `applyRemoved`                     | WebSocket messages                                                                                                                                 |
| `movePositions(moves)`, `setTimeScale(scale)`                                          | Positions without whole entities, and the data's speed (a replay's)                                                                                |
| `select(id)`, `entity(id)`, `entityAt(x, y)`, `project(id)`                            | Selection ring, lookups, screen position (container pixels)                                                                                        |
| `links`, `link(id)`, `linkAt(x, y)`                                                    | Links between entities (`LiveLink`s of the WebSocket), the one under a pixel                                                                       |
| `view`                                                                                 | The camera state (`center`, `scale` in px/m, `fit()`, `zoomAt()`, `panBy()`)                                                                       |
| `setMode('2d' \| '3d', animate?)`, `renderMode`                                        | Switch between the flat view and lit volumes; the camera moves from one to the other                                                               |
| `turn(rotation)`, `north`, `northOnScreen()`                                           | Turn the site on the screen (`-north`: north up), the scene's north, where a compass points ([ADR-0059](../../../docs/adr/0059-a-site-s-north.md)) |
| `setSceneOpacity(opacity)`                                                             | The floor's scene faded (0 to 1), as the editor fades the drawings to trace over them                                                              |
| `camera3D()`, `setCamera3D(camera)`, `setShadows(on)`                                  | The 3D camera (site `position`, `target`, `fov`), shadows of the 3D scene                                                                          |
| `addFloorScene(scene)`, `setFloorDisplay('current' \| 'below' \| 'all' \| 'exploded')` | Other floors of the view, stacked by elevation in 3D (pulled apart when exploded; with `below`, only those under the current one)                  |
| `setWalls({ mode, plinth })`, `wallsShown`                                             | Walls in 3D: whole (`high`), cut down where the camera looks into a building (`cut`), or all down (`low`) to the `plinth` (0.3 m)                  |
| `on('pick' \| 'hover' \| 'frame' \| 'entities', listener)`                             | Events                                                                                                                                             |
| `dispose()`                                                                            | Free the GPU and DOM resources                                                                                                                     |

Options: `interpolationDelay` (ms drawn in the past, default 250), `labels`
(`false`, or a function giving each entity's label), `labelMinScale`,
`forceWebGL`, `background`, `mode` (`'2d'` by default, or `'3d'`), `linkLabel`
(the text a link shows under the pointer). `pick` and `hover` carry a `linkId`
when a link, not an entity, is under the pointer.

## Modules

| Module                                                                        | Content                                                                                                                                                  |
| ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `engine.ts`                                                                   | The `Engine`: renderer, camera, input, entity groups, trails, labels, events                                                                             |
| `primitives.ts`                                                               | `PrimitiveRenderer`: scene primitives → objects; the flat 2D renderer                                                                                    |
| `primitives3d.ts`                                                             | The 3D renderer: floor slabs, volumes, racks with shelves, translucent zones (danger zones with a pulsing curtain), fixtures with their model (ADR-0019) |
| `widgets.ts`                                                                  | `WidgetLibrary`: definitions, meshes (glTF, `COLOR_0` + `_PART`) and files, preloaded                                                                    |
| `instances.ts`                                                                | One `InstancedMesh` per (widget, icon), packed slots, growth                                                                                             |
| `material.ts`                                                                 | The TSL part material: vertex colour, palette override, blink and pulse                                                                                  |
| `palette.ts`                                                                  | The per-instance part palette (a `16 × instances` RGBA image)                                                                                            |
| `motion.ts`                                                                   | Interpolation buffers with a per-entity clock offset                                                                                                     |
| `entities.ts`                                                                 | The entity model fed by snapshots, deltas and removals                                                                                                   |
| `fixtures.ts`                                                                 | Fixtures (models referencing `widget:<id>`) drawn with their widget's icon                                                                               |
| `links.ts`                                                                    | Links (ADR-0021): the model, routes re-anchored every frame to the ends drawn, thin translucent lines or ribbons, risers, dashes in pixels, picking      |
| `camera.ts`, `coords.ts`, `picking.ts`, `trails.ts`, `strips.ts`, `layers.ts` | Pure math and helpers                                                                                                                                    |
| `editor/`                                                                     | The map editor's core (below)                                                                                                                            |
| `drag.ts`, `dragging.ts`                                                      | Dragging entities by hand in a live map (below)                                                                                                          |

## Links (`links.ts`)

The server sends links with their route and resolved line (`LiveLink`,
[ADR-0021](../../../docs/adr/0021-links.md)). Every frame, `LinkLayer` moves
the first and last points of each route to where the two ends are drawn now
(interpolated), so a line follows an AGV between messages without new
messages; when only positions change, the geometries are updated in place.

- Lines up to 1.5 px wide are `THREE.Line`s (`LineBasicNodeMaterial`, or
  `LineDashedNodeMaterial` when dashed). Wider ones (in pixels or metres) and
  casings are ribbons of triangles (`ribbon`: a quad along each leg, squares
  at the joints, dashes cut out of it), built again when the zoom changes
  their width in metres: `Line2NodeMaterial` draws nothing on the WebGL2
  fallback. Both are translucent.
- Parts of a cable inside a tray (`LinkSegment.tray`) are hidden until the
  cable is selected (`selectLink`) or traced from the entity selected
  (`traceFrom`: its relations, the cables from it and from the access point
  of its first relation, onwards through switches and their cabinets); then
  its whole route is drawn, emphasized. Cables leaving one point fan out
  (`fanOut`, 0.2 m apart), `flow` makes dashes move, `arrows` draws chevrons.
- Entities inside a container the view shows are not drawn: the container
  has a badge (`containers.ts`) with how many it holds, coloured by their
  worst severity, and its popup lists them (`children(id)`). In 3D, those
  with a slot (`attributes.slot`) in a container whose model has slots
  (`view3d.slots`, a cabinet's units) are drawn inside it at their height
  (`slotPlacement`), and `slotProblems` finds devices sharing a unit.
- Dashes in pixels are converted to metres every frame from `pixelScale()`,
  so they keep their length on the screen at any zoom. `blink` and `pulse`
  modulate the opacity.
- In 2D links lie on the floor under trails and entities; in 3D they run at
  the routes' heights, hidden by what is in front, and a riser joins two
  floors shown (`drawnRoutes`), stretched with them when they are pulled
  apart.
- Doors, gates, sectional doors and windows (`openings.ts`, ADR-0022) are
  drawn by both primitive renderers from their `opening` primitives: in 2D a
  leaf over the arc of its swing, in 3D a frame, leaves and glass. Every
  frame, their leaves swing, slide, roll up or tilt to the `openness` of the
  live entity with the opening's id, coloured by its widget's part `leaf`.
- The link within 5 px of the pointer is hovered: drawn wider and opaque,
  with a label halfway along it.

## Conventions

- **Frames.** Site coordinates are z-up (ADR-0002). The world is Three.js's y-up:
  `(x, y, z)` → `(x, z, −y)`, and a site yaw is a rotation of the same angle
  about world `+y`. The top-down camera looks down `−y` with site north up.
- **2D ordering.** Nothing is depth-tested in 2D: primitives are drawn in
  `draw_order`, then trails, entities and the selection ring.
- **The 2D plan in merged buffers** (iteration 15): one mesh of triangles and one
  set of line segments for each layer, kind, draw order and material, however many
  primitives they hold, so that a drawing of 200,000 lines is a few hundred draw
  calls. Each buffer keeps the ids of its primitives and the first vertex of each
  (`userData.ids`, `starts`): `primitiveAt(object, vertex)` finds one back, and its
  group counts them (`userData.primitives`). Openings, which move, and fixtures,
  instanced by icon, are objects of their own.
- **Trails and routes** are strips 3 px wide at any zoom (`strips.ts`), mitred
  so that a translucent one has no darker joints, rebuilt every 100 ms without
  the trail points closer than 2 px on the screen. Trail points are kept in
  typed arrays: points made one at a time as objects end up all over the heap,
  and going through 500 trails took four times as long.
- **Geometries filled later** (trails, routes) get their attributes when they are
  made, with a draw range of zero: three.js builds an object's shader on the
  first frame that draws it, from the attributes its geometry has then, and an
  attribute added afterwards never reaches the shader. Swapping one for a bigger
  buffer is fine.
- **Colours.** Mesh vertex colours are linear (glTF). Palette overrides are the
  server's sRGB colours, converted in the shader.
- **Picking** runs on the CPU against the drawn footprints (position, heading,
  `view2d.size`), so it needs no GPU read-back and works the same on every backend.
  In 3D, the pointer's ray is tested against each entity's box (its mesh bounds,
  placed, turned and scaled as drawn); popups point at the top of the model.
- **Labels** in 3D stand above their model, and are hidden when a volume of
  the scene (walls, racks, slabs) stands between them and the camera, or when
  their entity is too far to read (checked every 200 ms).

## Frame rate

The engine keeps its frame rate by itself (ADR-0019): the pixel ratio drops by
steps while frames run over 1.25 budgets (60 fps) and comes back when they take
less than 0.6 of one (`adaptiveResolution: false` turns it off); in 3D, from
afar (under 3 px/m), uploaded models give way to their flat icons (procedural
stand-ins are cheaper than icons and stay); shadows are off unless asked for
(`setShadows`, the map's _Shadows_ box). Instanced meshes are not frustum-culled:
one draw call per (widget, mesh) is cheaper than culling instances one by one.

The demo floor with 505 entities in 3D takes about 52 draw calls and 50,000
triangles. To measure the budget on a real GPU, open
`/lab/engine.html?view=logistics-agv&mode=3d&synthetic=500` (signed in): the
header shows the backend (WebGPU or WebGL2) and the frame rate. The shared
headless browser of the development setup renders WebGL2 on the CPU
(SwiftShader), whose frame rates say nothing about a GPU.

## Lab

`/lab/engine.html` (development server only, not part of the build) mounts
the engine on a live view without the Vue application:
`?share=<token>` or `?view=<slug>` (it asks you to sign in), plus `floor`,
`webgl=1`, `labels=0`, `delay`, `scale`, `center=x,y`, `select` and `follow`.
It is also what the visual checks use.

`/lab/engine3d.html` holds the 3D spikes
([ADR-0019](../../../docs/adr/0019-3d-rendering.md)): the demo floor as lit
volumes and `count` AGVs (default 500) with the `agv_box` stand-in, instanced,
their forks raised by per-part offsets; orbit and transform controls; picking
by instanced raycast and by oriented boxes; occluded labels. `shadows=1` turns
the shadow map on, `webgl=1` forces WebGL2. Sign in first; the results (backend,
frame times, draw calls, picking and occlusion timings) are shown on the page
and in `window.spike`. Measure the 3D budget there on a real GPU.

## Editor core (`editor/`)

The map editor's logic, without rendering or UI, so that it is tested on its
own and reusable for other drawn things
([ADR-0016](../../../docs/adr/0016-non-destructive-editor.md)):

```ts
import { History, SketchModel, Snapper, commands, hitItem } from '@floormesh/engine/editor'

const sketch = SketchModel.from(await getSketch(map, floor)) // ids for features without one
const history = new History(sketch)
const snapper = new Snapper()
snapper.index(sketch, referenceItems(scene)) // the drawings: snap targets, read only

const tolerance = 8 / engine.view.scale // 8 px in metres
const { point } = snapper.snap(pointer, { tolerance, anchor: previousPoint })
const hit = hitItem(sketch, point, tolerance)
history.execute(commands.translate(sketch, selection.ids, dx, dy, 'drag')) // one undo per drag
history.seal() // on pointer up
history.undo()
await putSketch(map, floor, sketch.toDocument(), etag)
history.markSaved()
```

- **Documents.** Commands, hit-testing and snapping use the `EditorDocument`
  interface: ordered, immutable items with an id, a GeoJSON geometry and
  properties. `SketchModel` implements it for a floor's sketch.
- **Commands** record the items before and after, so undo and redo are exact.
  Build a command just before executing it. Commands with the same `mergeKey`
  in a row (the steps of a drag) are one history entry until `seal()`.
  `History.dirty` knows when undo brings the document back to what was saved.
- **Hit-testing** prefers points, then lines and outlines, then areas (the
  smallest first), so a zone is picked before the floor under it. Box
  selection either contains or touches.
- **Snapping**, in order: vertex, the crossing of two edges, midpoint, the foot
  of the perpendicular from the previous point to an edge, direction from the
  previous point (with `angleStep`, e.g. 45° while Shift is held), a point on an
  edge, alignment with a vertex, then the grid. Targets are indexed in 4 m cells,
  a segment in the cells it crosses; the drawings once, when they change, and the
  sketch after each edit. Alignment looks along the pointer's row and column of
  cells as far as 50 m, so a snap costs the same however large the drawing.
- **Measures** are metres, written with centimetre precision.
- **Copies** (`arrange`): duplicates, series on a grid along a direction, and a
  rectangle split into a row of racks, each one step to undo (`Batch` holds several
  edits); copies get ids of their own and leave `sources` behind.

### Tools, overlay and the engine

`EditorController` puts the tools, the history, the selection and snapping
behind one pointer and keyboard interface, in site metres, and computes the
overlay to draw (`OverlayModel`). `EditorOverlay` draws it with Three.js:
lines, handles with a constant size in pixels, the snap marker and measure
labels. `connectEditor(engine, controller)` routes the engine's pointer
gestures to the editor through `engine.setInputHandler()`. The middle
button, and any drag with Space held, still pan.

```ts
const editor = new EditorController({
  document: SketchModel.from(sketch),
  scale: () => engine.view.scale,
  create: (kind, geometry) => ({
    geometry,
    properties: { layer: 'zone:picking', generator: 'zone' },
  }),
})
const disconnect = connectEditor(engine, editor)
window.addEventListener('keydown', (e) => {
  if (editor.key({ key: e.key, shift: e.shiftKey, alt: e.altKey, mod: e.ctrlKey || e.metaKey }))
    e.preventDefault()
})
```

| Tool (key)      | Use                                                                                                                                                                                                                                                                                                |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| select (`V`)    | Click to select (Shift adds); drag to move; box from empty space or inside an unselected area (left to right: inside, right to left: touching); handles: drag a vertex, drag a midpoint to add one, Alt-click a vertex to remove it, the round handle rotates (Shift: 15° steps); `Delete` removes |
| rectangle (`R`) | Drag, or click two corners                                                                                                                                                                                                                                                                         |
| polygon (`P`)   | Click the vertices; click the first one, double-click or `Enter` to close; `Backspace` drops the last                                                                                                                                                                                              |
| polyline (`L`)  | The same, open (walls): double-click or `Enter` to finish                                                                                                                                                                                                                                          |
| point (`O`)     | Click to place (fixtures)                                                                                                                                                                                                                                                                          |

`Ctrl+Z` undoes, `Ctrl+Y` or `Ctrl+Shift+Z` redoes, `G` turns snapping on and
off, Shift keeps 45° directions while drawing, Alt ignores snapping while
held, and `Escape` cancels, then goes back to select.

## Dragging entities (`dragging.ts`)

`enableDragging(engine, { canMove, onMove, onRefused })` lets users with
`entities:move` drag the entities whose widget allows it
(`widget.interaction`, [ADR-0017](../../../docs/adr/0017-manual-entities-and-dragging.md)).
While dragging, the entity is drawn under the pointer (snapped to the widget's
grid), the zones it may go in are highlighted, and a ring under it turns red
where it may not be dropped. A rotatable entity, once selected, shows a handle
to turn it (in 15° steps with Shift). A click without a drag still opens its
popup.

On release, `onMove` asks the server (the host calls `POST
/api/views/{view}/entities/{id}/position`). The entity stays where it was
dropped until the server's update reaches it; if the promise rejects, the
entity slides back and `onRefused` says why. The checks in `drag.ts` only warn
before the drop: the server applies the same rules and decides.

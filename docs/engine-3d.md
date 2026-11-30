# 3D

Every live map can be drawn in 2D or in 3D, and switched from its toolbar
without reloading: the same entities, the same widgets, the same popups, from
the same WebSocket stream (so privacy and filters stay the server's business).
A view says how it opens (`mode: 2d | 3d`) and, for 3D, where its camera
starts ([views.md](views.md)). The decisions are in
[ADR-0019](adr/0019-3d-rendering.md), and for buildings' walls, cut down where the camera
looks in, in [ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md).

## What is drawn

| Scene                   | In 3D                                                                                                        |
| ----------------------- | ------------------------------------------------------------------------------------------------------------ |
| Floors                  | A thin slab below the floor's level; a building's on its slab (`floor.slab`), under its ceiling (`floor.ceiling`) and its rooms' false ceilings, seen from below only; holes where stairs and shafts go through, the ceilings cut as the build says (`ceiling_parts`, [ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)) |
| Walls, columns          | Extrusions from their `base_z`, `height` high, merged into a buffer a layer, kind and material: a building of 2,000 runs is a few draw calls. Glass lets what is behind it show (its type's `opacity`); exposed bricks (`finish: brick`) are drawn on the faces of its line its `finish_on` says, in courses, fading to the plain colour from afar |
| Stairs, ramps           | Stairs' steps on a sloping slab between two steel stringers, a handrail on posts along each side of every flight, 0.9 m over the nosings; a ramp a sloping slab 0.2 m thick, with handrails when it is for people (`max_slope` up to 8 %) or kerbs for vehicles; landings as slabs. Merged into a buffer a layer, kind and material, the slabs in the primitive's fill and the steel in its stroke; whole when the walls go down, and seen through the hole from the floor above with the floors below shown ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)). Stairs the build drew flat stay an area |
| Elevators' shafts       | Their walls are walls, on every floor the shaft joins, cut down as the others; a landing door on every floor it serves, two leaves sliding apart, a seam between them closed; the pit dark on the floor the shaft starts from, the floors above cut ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)) |
| Racks                   | A shelf at every level (`levels`, `level_height` of the rack generator) and the top, uprights at the corners; racks with bays: uprights at every bay, and beams (pallet racks) or shelves at every level |
| Storage locations       | When the view shows them (ADR-0040): a box per slot with a code, at its level, coloured by occupancy; locations drawn by hand as their outline, extruded when they have a height. One ringed on request (`highlightLocation`): its box's edges, over everything |
| Zones                   | Translucent areas on the floor with their outline; danger zones also have a pulsing curtain along their edge. A floor's areas (slabs, zones and rooms, voids, pits, ceilings, curtains) are merged into a buffer a layer, kind and material, translucent ones drawn in a fixed order: their draw order, then as the scene lists them ([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)) |
| Polylines               | Ribbons (or lines) on the floor; a polyline whose `properties.z` gives a height a point climbs with them (a route by the stairs, [ADR-0065](adr/0065-journeys-between-floors.md)) |
| Instances, other models | Boxes of their scale                                                                                         |
| Fixtures                | Their widget's 3D model, or its icon flat on the floor                                                       |
| Doors, gates, windows   | A frame and leaves (glass for windows), opened by the `openness` of their live entity, the leaves coloured by its widget's part `leaf`. A floor's openings are instances of a box, a group a layer and kind, one mesh opaque and one of glass ([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)) |
| Lintels, sills          | The wall above an opening and below a window ([openings.md](openings.md)); not drawn in 2D, cut below them   |

Entities are drawn with their widget's 3D model (`view3d.model`) or its
procedural model (`view3d.fallback`, from a mesh generator:
[widgets.md](widgets.md#procedural-models)), with the same part colours and
effects as in 2D (a beacon blinks, a battery turns orange), at their `z`,
turned with their heading plus the widget's `rotation_offset`. Devices in a
cabinet are drawn at their slot. Bindings `nodes.<part>.position.<axis>` move
that part of the model along its own axes, turned with it (the forks of an AGV, the
leaves of an elevator car's door). Widgets without a 3D mesh keep
their icon, flat; every example widget has one.

An entity between two positions on different floors (stairs, an elevator's car) moves on
the absolute height, the floors' elevations known (those of the floors loaded, and the view's
for the others, `setFloorElevations`): on the floor of the position nearer in time, `z` above
it, so that it never jumps where its floor changes, nor where a vehicle goes from one floor's
map to another's in a shaft ([ADR-0068](adr/0068-who-rides-a-car.md)). Its trail keeps each
point's floor and `z`: drawn on the floors shown, up the stairs, with a gap where a floor
is not shown (in 2D, the floor shown alone) ([ADR-0065](adr/0065-journeys-between-floors.md)).

## In the web client

- **2D / 3D** switches the map; the camera moves from the plan to an oblique
  view from the south, and back.
- Drag to orbit, right-drag to pan along the floor, scroll to zoom towards the
  pointer. The camera never goes below the floor.
- Click an entity to open its popup; popups that open by themselves do so in 3D
  too. Labels stand above their entity, and hide behind walls and racks, or
  when their entity is too far to read.
- With several floors, **Show** picks the current floor, this floor and those below (where
  it does not cover them: round a building or a mezzanine; never those above), every
  floor at its elevation, or the floors pulled apart; the floor selector moves the camera to
  the floor chosen. A map with buildings shows this floor and those below until who looks
  picks otherwise (iteration 19).
- **Walls** (3D only) stand whole (**high**), go down where the camera looks into a
  building (**cut**) or all go down to their plinth (**low**); the view says which first
  (`walls`, [views.md](views.md#view-definition)), and who looks may pick another, kept by
  the browser for each view or share link, unless the view keeps its own (`locked`): then
  the toolbar has no Walls buttons. The host of an embed may ask for one too
  (`floormesh:walls`). The view editor's 3D preview draws them as the view says, and
  the map editor has the same buttons ([editor.md](editor.md#in-3d)).
- **Ceilings** show with walls whole only, and from below only: from inside a building.
- **Rooms' labels** (their number and name) stand half a metre above the floor of the
  floor shown, while the room is wide enough on screen to hold them, and hide behind the
  walls between them and the camera as the walls stand: cut down, they let them show. A
  wall counts whole along its line, its doors shut; a grid of 4 m squares of the plan keeps
  the check of 1,024 rooms against 2,112 runs to about 6 ms, every 200 ms at most.
  Entities' labels are checked against the walls of every floor shown the same way, and
  against the other volumes (racks, slabs) with a ray. A ray against a floor's walls, one
  mesh as wide as the floor, tried each of its triangles: an elevator's 12 landing doors
  on three floors of the buildings bench took 9 ms each, and its view fell from 41 to 19
  frames a second (iteration 20).
- **Shadows** turns the sun's shadows on (they cost about as much again), over the
  whole floor shown.

In the view editor, a view in 3D previews in 3D, and **Use this camera** keeps
its position, target and field of view.

## Performance

The engine lowers its pixel ratio when frames run over budget and raises it
back when they are fast; from afar, uploaded models give way to their icons.
The demo floor with 505 entities takes about 52 draw calls and 50,000
triangles. A floor's walls, columns, lintels and sills are merged into one buffer a layer,
kind and material (iteration 19, [ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md)):
a building of 1,024 rooms, 2,112 wall runs, was 3,138 objects in a view (2,114 in the
editor) and drew 50 frames a second on a GPU; it is 1,028 objects, 1,024 of them its rooms,
and orbits at 60 with its walls cut down ([performance.md](performance.md)). Its areas are
merged the same way since iteration 21, a group a layer and kind
([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)): its 1,024 rooms are one set of
line segments. Its doors and windows are instances of one box, each part of each opening
(jambs, head, leaves, bars, grooves) an instance: when an opening's entity says it opens,
its rig, never drawn, moves as an opening always moved, and its boxes' matrices are written
into their instances. Each vertex
knows its run, so that walls can be cut down together, a lintel or a sill with its wall. They are cut down in the vertex shader: no
vertex rises above its run's level, which the engine writes into a float texture, a run a
texel, so that cutting down a thousand runs costs a texture upload, and shadows go down
with the walls. Walls are whole (`high`), cut down where the camera looks into a building
(`cut`), or all down (`low`) to the plinth, 0.3 m (`setWalls`); a wall or its type may keep
it whole (`keep_whole`) or down whenever walls are cut (`always_low`), and a wall lower
than the plinth stays as it is. A part wholly above its run's level, a lintel over a door,
is folded away. Picking and the labels hidden behind walls read the same levels: a ray
goes over what is cut, and meets the top of what is left. In the `cut` mode, the runs the
camera looks past into a building go down: those whose line has the camera on one side and
the target on the other, and that cross the band from the camera to the target, a quarter
of their distance in plan wide on each side there (at least 4 m), of any building or none.
They are worked out again as the camera moves, at most ten times a second (2,112 runs take
0.2 ms, at most 1.8 ms), and each goes down or back up in 300 ms; what is cut off stays as a thin grey
outline of the whole volume, never picked. Seen from right above, nothing is in the way and
nothing goes down. Bricks are worked out in the material from the position along each
face, so they need no texture: a vertex says whether its face shows them, and a lintel's
bricks go on from its wall's. To measure the frame rate
on your GPU, open (signed in) `/lab/engine.html?view=logistics-agv&mode=3d&synthetic=500`:
its header shows the backend (WebGPU, or the WebGL2 fallback) and the frames per second.
`/lab/engine3d.html` holds the spikes behind the decisions
([the engine's guide](../frontend/packages/engine/README.md#frame-rate)).

## Limits

- Rotation and scale bindings are not drawn.
- Entities are not frustum-culled one by one: each (widget, mesh) is a single
  instanced draw call.
- Maps are edited in 3D in the map editor ([editor.md](editor.md#in-3d)).

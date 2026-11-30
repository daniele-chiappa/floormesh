# 0069. Areas and openings merged in 3D

- **Status:** accepted
- **Date:** 2026-11-14

## Context

The plan in 2D has been drawn in merged buffers since iteration 15: a mesh of triangles
and a set of line segments for each layer, kind, draw order and material, each knowing
which primitive each run of its vertices is. In 3D, walls (ADR-0063) and stairs (ADR-0064)
are merged the same way, but every other area was an object of its own: a floor's slab, a
zone's translucent fill and an outline a ring, a room's outline, a void's, an elevator's
pit, a ceiling, a danger zone's curtain. A building of 1,024 rooms on three floors drew
3,072 objects for its rooms alone, and 41 frames a second where its walls, merged, cost
nothing.

Translucent areas also swapped colours as the camera went round: Three.js sorts
translucent objects by their distance from the camera, so of two zones that overlap one or
the other was drawn last, depending on where the camera stood.

## Decision

**A floor's areas are merged by layer and kind** (iteration 21, `areas3d.ts`): floors'
slabs, zones and rooms, voids, elevators' pits, stairs and ramps drawn flat, building
ceilings and rooms' false ceilings, danger zones' curtains. Each layer and kind is a group,
holding a mesh a material and what it draws (fills, ceilings, curtains; a building's slab,
which casts shadows, apart from a yard's, which does not) and a set of line segments a
material for the outlines.

- **Picking** goes by vertex, as in 2D and for walls: each mesh and set of lines lists the
  primitives it draws and the first vertex of each (`Merged`), and a hit's triangle or
  segment says whose it is.
- **Layers, ghosts, disposal** go by group: a group is a layer and a kind. The ghosts of
  the 3D editor change its meshes' and lines' materials, as they did each area's.
- **Ceilings** are a mesh a group, shown or hidden together as the walls' mode says; the
  engine still counts them by area (`inspect().rooms`).
- **Translucent areas are drawn in a fixed order**: by their draw order, then as the scene
  lists them, each mesh a step of `renderOrder` above the one before, all under the
  curtains. Two zones that overlap look the same from anywhere, as in 2D.

**A floor's openings are instances of a box** (iteration 21, `openings3d.ts`). Every part
of a door, gate or window is a box: its frame's jambs and head, its leaves, a window's bars,
a sectional door's grooves. Each layer and kind is a group of two `InstancedMesh`es of one
unit box, one opaque and one of glass (windows' panes), each instance with its matrix and
its colour.

- **Moving**: each opening keeps its rig, the group of pivots and boxes it was drawn as
  before, never drawn now. When its live entity's `openness` changes, the rig moves as an
  opening always moved (swinging, sliding, folding, rolling up, tilting), and its boxes'
  matrices are written into their instances; an opening that does not move costs nothing.
- **Colour**: a state of its widget colours its leaves' instances, a window's glass; its
  frame, bars and grooves keep theirs (a window's frame took its leaves' colour before, as
  its bars shared the frame's material).
- **Picking** goes by instance: each mesh lists the opening each instance is part of. A
  ghost floor's openings drop their colours for the ghosts' grey.
- The frames are instances too, rather than a buffer of their own: they are boxes as the
  leaves are, and one object fewer a group.
- In 2D each opening stays an object of its own, with the arc of its swing.

## Consequences

- Three floors of 1,024 rooms are a few objects a floor, not 3,072; a floor's doors,
  windows and elevators' landing doors are two objects a layer and kind. With 20 stairs and
  4 elevators the building is 41 objects instead of 3,197 and orbits at 60 frames a second
  instead of 37, its images within 0.01% of 0.11.0's pixels ([performance.md](../performance.md)).
- What draws an area changed, not what it looks like, but for overlapping translucent zones,
  whose colours no longer depend on the camera.
- A merged area cannot be moved, hidden or recoloured alone. Nothing did: zones do not
  change colour live, and the editor rebuilds the floor it edits.
- Racks, volumes, polylines, instances and models stay an object each.
- Openings are no longer occluders of labels (instanced meshes never were): walls are, in
  plan, and the doors stand in their walls.

## Alternatives considered

- **Translucent fills kept an object each**, sorted by distance as before: the order would
  still change with the camera, and maps with many coloured zones would keep their objects.
- **Racks and volumes merged too**: many objects fewer in a warehouse, but racks are picked
  and shadowed by their parts; left for later.
- **A per-vertex colour for live zone colours**: nothing colours zones live yet.
- **Openings' leaves animated in the vertex shader**, from their openness in a texture as
  walls' levels: it would rewrite every motion (swing, slide, fold, roll, tilt) in TSL,
  where a rig moved on the CPU writes a few matrices when a door moves.

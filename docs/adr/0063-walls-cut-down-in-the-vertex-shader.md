# 0063. Buildings in 3D: walls cut down in the vertex shader, a height for each segment

- **Status:** accepted
- **Date:** 2026-10-23

## Context

Buildings drawn by their walls ([ADR-0062](0062-buildings-walls-and-rooms.md)) were seen
in 3D as boxes: their walls stood whole, so that from any oblique camera a building was its
facades, and what happened inside it was hidden. The engine drew one object for each
primitive ([ADR-0019](0019-3d-rendering.md)): a building of 1,024 rooms has 2,112 wall
runs, which were 2,114 objects in the editor and drew at 50 frames a second on a GPU with
nothing cut. What people expect is what games about buildings do: the walls between the
camera and what it looks at go down to a plinth, the others stand, and the camera can go
round the building while this follows it. A wall's height was the same all along, while
real walls have parts of their own heights (a parapet, a higher gable), and floors had no
slab nor ceiling.

## Decision

**A floor's walls are one buffer a layer, kind and material.** Walls, columns, lintels and
sills, the volumes the build makes ([ADR-0062](0062-buildings-walls-and-rooms.md)) and the
lines the editor draws, are merged by `WallBatches`: one mesh for each layer, kind and
material (colour, opacity, finish), with its outline. Each vertex says which run it is of
(`_run`), a lintel or a sill taking its wall's, and each part the height of its bottom
(`_bottom`). Beside the meshes, a table of the runs on the CPU says each one's id, wall,
line, axis, base, top and flags. The ids the meshes held are kept in their `userData`, so
that picking, inspection and the layers' switches work as before.

**Walls are cut down in the vertex shader.** A run's level, how high it stands, is a texel
of a float texture, a run each (1,024 a row), and the material's position node keeps every
vertex at or below its run's level: cutting down a thousand runs is one texture upload,
shadows go down with the walls (their pass uses the same node), and a part wholly above its
level, a lintel over a door, is folded away. What is cut off stays as a thin grey outline
of the whole volume, never picked. Picking, the occlusion of labels and the room labels
read the same levels from the table: a ray goes over what is cut down and meets the top of
what is left.

**Three modes, and who chooses.** Walls stand whole (`high`), go down where the camera
looks into a building (`cut`), or all go down (`low`), to a plinth (0.3 m unless the view
says; a wall lower than the plinth stays as it is). In `cut`, a run goes down when the
camera and the point it looks at, in plan, are on either side of its line and one of its
segments crosses the band from the camera to that point, a quarter of their distance wide
on each side there and at least 4 m: the walls in the way, of any building or none. The
runs are worked out again as the camera moves, at most ten times a second, and each goes
down or back up in 300 ms.

- A wall or its type may keep it whole (`keep_whole`: glass, fences, walls chosen) or
  down whenever walls are cut (`always_low`); the wall's own word wins over its type's,
  and a wall saying both is never cut down, with a warning from the build.
- A view says how its walls are drawn (`walls: {mode, locked, plinth}`, `cut` by default),
  and who looks may choose another, kept by the browser for that view or share link; a
  view that keeps its walls (`locked`) offers no choice, and refuses the command an
  embedding page sends (`floormesh:walls`, `locked`).
- In the map editor the walls selected stand whole, with the Opening tool the wall
  pointed at too, so that what is edited is seen whole.

**A height for each segment** (`heights`, on the same wall): one value a segment of its
line, as `bulges` give one, `null` for the wall's height. Each run is as high as its
segment, a lintel or a sill reaches its run's top, and at a corner the taller run owns it,
then the thicker; Python and TypeScript share the cases (`contracts/editing/walls.json`).
A point added in a segment leaves both halves its height; a point taken away leaves the
merged segment the taller of the two. Metres only: a segment does not reach the floor
above on its own.

**Storeys.** A floor has a slab (`slab`, 0.25 m by default) and, where its storey height is
known, a ceiling under the slab of the floor above; a building's floor lies on its slab and
a room may have a false ceiling lower than the building's. Ceilings face down, are seen
from inside only, and are drawn with walls whole only. A view in 3D of a map with
buildings shows the floor chosen and those below it, never those above, until who looks
chooses otherwise.

## Alternatives considered

- **An object a run, hidden or scaled down**: what the engine did, thousands of draw calls,
  and an animated cut would have cost thousands of matrices a frame.
- **Clipping planes** between the camera and its target: simple, but they cut everything
  (racks, entities, floors) and leave no plinth to see where the walls are. They may make a
  section view later.
- **Walls in front made translucent** (x-ray): transparency sorted wrong, harder to read;
  perhaps a fourth mode later.
- **Geometry from the server** (glTF): ruled out by [ADR-0019](0019-3d-rendering.md),
  materials baked in and no live state.
- **The cut worked out on the GPU** (compute): 2,112 runs take 0.2 to 1.8 ms on the CPU,
  and a compute pass would have split WebGPU from the WebGL2 fallback.
- **A wall split into walls of their own heights**: each piece would have joined the
  others as a T, with a seam at every change of height and its doors and windows to
  rehost; one wall with a height for each segment keeps its corners and its openings.
- **A segment up to the floor above** (`storey` in `heights`): left out; a wall reaches the
  floor above as a whole (`to_storey`), and a segment pulled to it gets its metres.

## Consequences

- On a GPU, the building of 1,024 rooms draws 1,028 objects (one wall mesh and its
  outline; the rooms are an object each) at 60 frames a second, cut down, in a view and in
  the editor; a cut takes 0.2 ms (median) to 1.8 ms. Today's maps look as they did, walls
  whole, to 0.07% of their pixels ([performance.md](../performance.md)).
- The build gives every run its top and flags, lintels and sills their wall's: the
  pipeline's revision went to 10, and maps built before are built again once.
- Every client that draws walls in 3D (the live maps, the views' previews, the editor, a
  ghost floor) cuts them the same way, and `Engine.inspect()` tells which runs are down,
  how many ceilings and labels show and which floors are drawn, for the acceptance tests.
- The rooms in 3D are still an object each: merging them as the walls are is left for
  later. The editor's preview has no holes cut for doors and windows, as before: the build
  cuts them.

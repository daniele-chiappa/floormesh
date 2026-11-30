# From a CAD plan to a map

What a site hands over is usually a CAD plan: a DXF or DWG of tens of megabytes, in
millimetres, with every layer its architects ever used, blocks for each rack and
forklift, texts, dimensions and a title block. This guide takes one from the upload to a
published map that views turn north up. It follows the demo's example plan,
[`examples/sites/demo-plant/cad/maps/c1-plan.dxf`](../examples/sites/demo-plant/cad/maps/c1-plan.dxf):
two halls, 160 racks, forklifts, a layer turned off, one frozen, and a title block far off.
The demo's map **Demo CAD halls** is the result, and the view **CAD halls – C1** shows it.

The reference is in [maps.md](maps.md) (what a source may leave out, the assistant) and
[editor.md](editor.md) (tracing); the decisions are [ADR-0057](adr/0057-real-drawings.md)
and [ADR-0059](adr/0059-a-site-s-north.md).

## 1. Upload the drawing

For a new map, **New map** → **From a CAD drawing**: the DXF is uploaded and the import
assistant opens on it, already read (step 2). For a map that exists, **Maps** → the map →
**Source files**: add the DXF. A DWG is converted on the server by an
external converter ([maps.md](maps.md#source-formats)); without one, save the plan as DXF
from CAD. Files above `FLOORMESH_MAX_UPLOAD_MB` (100 MB by default) are refused: raise
it for a plan that large, or send the plan without its unused layers.

## 2. Tell the drawing what to keep: the import assistant

Next to the uploaded DXF, **Import assistant** (or, for a new map, the assistant opened
at once) goes in four steps. **1, the drawing**: the file and the floor it goes on;
**Read the drawing** reads it once (a large plan takes as long as a build takes to read it,
about 16 s for 55 MB) and shows what it holds, before any rule. Then **2, where it stands**
and **3, what to keep**, and other choices to lighten it and estimate its weight, open by
themselves when the drawing has more entities than the editor draws fluidly:

- **Where it stands**: the units (from the drawing's `$INSUNITS`), where the drawing's
  origin goes on the site and its rotation; and **north**, as an angle on the drawing or
  from two points of its north arrow. The example's arrow points 25° to the left of up.
- **Layers**, the heaviest first, with their state in CAD. **Leave out what CAD hides**
  drops layers turned off or frozen and invisible entities, inside blocks too: the
  example's furniture and old layout. Untick what else should not be drawn: the
  example's annotations (`A-ANNO`, `A-ANNO-TEXT`) and dimensions (`A-DIMS`). Texts and
  dimensions are never drawn anyway; leaving their layers out keeps their lines out too.
- **Blocks**, with how often each is placed and its size, and what it becomes: **its
  lines** (as drawn), **its footprint** (a rack, a pallet: one outline instead of dozens
  of lines), **a point** (a door, a device) or **nothing** (forklifts, furniture). The
  example's `RACK-2700` becomes its footprint, `FORKLIFT` nothing.
- **Crop**: drag across the overview to keep part of the drawing; far-away strays and the
  title block make its extent larger than the site. The crop is in the drawing's own
  coordinates and can be typed exactly.
- **Lighten**: join lines that meet into polylines, simplify within a few millimetres,
  leave out what is smaller than a few centimetres.
- **Estimate**: imports the file with these choices, as a build would, and says how many
  primitives and how heavy a scene it makes against what the editor draws fluidly
  (25,000 primitives and 8 MB today; see [Large plans](#large-plans)), and what was left
  out and why.

**4, Write to the draft and build** writes the source into the draft's manifest (no YAML
to write), adds a rule drawing the remaining layers as they are if no rule names them,
builds the floor and shows it. What each action did, or why it failed, is said under its
button; a build's error links the step that likely fixes it. From there, **Open in the
editor** to trace it (step 3 below), **Publish** (after the checks, their findings listed
there, step 4) or go back to the map. The rules are the source's own, versioned with the map: whoever
opens the draft later sees why an element is not there. The example's are in
[`cad/site.yaml`](../examples/sites/demo-plant/cad/site.yaml).

Layer rules then decide what each layer becomes ([maps.md](maps.md#layer-rules)): the
example's racks become racks of five levels, its columns columns, its hatched loading
area a zone. Whatever no rule names is drawn as it is, a background to trace over.

## 3. Trace it in the editor

**Trace it in the editor** opens the floor with the drawing under the sketch, read only
([editor.md](editor.md#correcting-the-drawings)):

- **Pick** elements of the drawing: a click, Shift to add one, a box over no shape of the
  sketch for many (left to right: those inside; right to left: those it touches), **only
  these** to keep one layer of a box.
- **Convert to** walls (their axis or a face on the line, a thickness, a height), a zone,
  the floor, racks, storage locations, a door, stairs or a ramp (a line, or a stairwell's
  rectangle) or an elevator's shaft (an outline), in one step that undo takes back
  ([editor.md](editor.md#stairs-ramps-and-elevators)). A converted element keeps its id, and
  the drawing's original is hidden.
- **Buildings** ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)): a plan's walls drawn
  as their two faces become walls in one go, **Convert to → walls from double lines** over a
  box of the walls' layer (faces 5 to 60 cm apart, the axis between them, corners and T
  junctions met); select the walls round a building and **Make a building**: its floor
  along their outer faces, its rooms worked out at once and kept as the walls change. Doors
  and windows go on its walls with **Door or window** (`D`). Or draw the walls over the
  plan with the **Wall** tool (`W`): a wall closed round is a building.
- **Fill area** (`F`): a click inside a room closed by the drawing's lines, gaps of a few
  centimetres closed, gives its outline as a zone or the floor.
- **Snapping** finds where lines cross and the foot of a perpendicular, as in CAD;
  **Measure** (`M`) gives lengths and areas without drawing.
- **Copies**: duplicate (`Ctrl+D`), a series of a rack along a row or on a grid (1 × 12 at
  2.8 m makes twelve), a rectangle split into a row of racks with their aisles.
- The drawing fades (**Opacity**) to trace over it, a file of it can be hidden whole, and
  **North up** turns the editor as views turn.

The example's sketch, [`c1-sketch.geojson`](../examples/sites/demo-plant/cad/maps/c1-sketch.geojson),
is such a tracing: the floors, the walls on the centre lines of the plan's double lines,
the dock doors, the link's gates and the zones.

## 4. Publish, and turn north up

**Check the draft**, then **Publish** ([editor.md](editor.md#checking-and-publishing)), from
the editor, the map's page or the import assistant.
Views of the map show a compass; **North up** turns them, and each browser remembers it
for each view.

## Large plans

The editor draws the plan in merged buffers, a few hundred draw calls whatever its size,
and snaps in a couple of milliseconds: a plan of 200,000 primitives pans and zooms at 60
frames a second on a GPU ([performance.md](performance.md#2026-10-19-a-cad-plan-of-200000-entities)).
What costs is on the server: a build of such a plan takes some seconds, a real plant's
whole drawing (55.6 MB) about 45 s, in a process of its own while the live views go on
([ADR-0061](adr/0061-map-jobs-in-processes.md)); it is done once for the check, the editor
and the publication, and its scene of 55 MB goes out as about 3 MB, gzipped when it was
built. Before uploading everything, leave out what the map does not need: annotation and furniture
layers, blocks repeated by the thousand as footprints or nothing, the title block by a
crop. A map rarely needs more than walls, racks, columns and the outlines of rooms.

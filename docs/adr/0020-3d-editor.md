# 0020. A 3D editor on the same document, with the same commands

- **Status:** accepted
- **Date:** 2026-09-27

## Context

The map editor ([ADR-0016](0016-non-destructive-editor.md)) edits one GeoJSON
sketch per floor with reversible commands, snapping and a properties panel.
Some of what it edits is vertical: wall heights, rack levels, a mezzanine's
base, a fixture's height and heading. In 2D these are numbers in a panel. The
3D view (iteration 5, [ADR-0019](0019-3d-rendering.md)) draws them. Editing
them where they show, and placing objects on walls and ceilings, must not
bring a second document format or a second history.

## Decision

- **One document, one history.** The 3D editor edits the sketch, through the
  commands of the 2D editor: undo and redo go across 2D and 3D, and the draft
  saves, checks and publishes as before. Heights and positions are sketch
  properties (`height`, `base_z`, `levels`, `level_height`, `z`, `rotation`,
  `mount`).
- **The same tools, on the floor plane.** In 3D, the pointer maps to the
  current floor's plane, so drawing, moving, rotating and editing vertices
  work unchanged. Clicks select what the ray hits first (a wall's face, a
  fixture on a ceiling), and a drag from empty space orbits the camera.
- **Our own handles, not `TransformControls`.** Handles above the selection
  set its vertical properties (a wall's height and base, a rack's levels, a
  fixture's height) by dragging along a vertical plane facing the camera,
  with the value shown in metres. `TransformControls` edits object
  transforms, while here every change is a command on the sketch.
- **Surfaces for fixtures.** Placing or moving a fixture in 3D sticks it to
  the surface under the pointer: on a wall it takes the height of the point
  and faces away from the wall (`mount: wall`), on a ceiling it hangs from it.
- **Several floors.** The floor edited is solid; the others show as
  translucent ghosts, and elements can be copied to another floor.
- **Checks, not rules.** Fixtures inside walls or racks, and headroom under
  mezzanines lower than a minimum, are warnings next to the draft's checks;
  they never block publishing.

## Alternatives considered

- **A separate 3D document** (glTF, BIM). Two sources of truth for one floor,
  and none of the layer rules, suppress lists and checks of the pipeline.
- **`TransformControls` for everything.** Familiar gizmos, but they move
  Three.js objects: every edit would have to be translated back into sketch
  properties, and they know nothing of snapping or of our constraints.

## Consequences

- The generators honour `base_z` for walls and racks and `level_height` for
  racks, as sketch properties.
- The client preview of the sketch builds the same vertical properties as the
  generators, so the 3D view follows the edits before the server's build.
- A fixture's handle stands half a metre above it: on the fixture itself it
  would cover a small object, which could then no longer be dragged.
- The checks run on the server with the others (`mapping/checks.py`), on the
  built floor. The site manifest's `checks` section turns them off or sets the
  minimum headroom.

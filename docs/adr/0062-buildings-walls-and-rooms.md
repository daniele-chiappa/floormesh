# 0062. Buildings drawn by their walls: a floor's building, walls kept on their side, rooms as zones

- **Status:** accepted
- **Date:** 2026-10-20

## Context

A map drawn in the editor is drawn element by element: walls are lines thickened about
their centre line, each on its own, and floors, zones and rooms are traced apart. A real
building's walls meet: two walls that touch overlap at a T and leave a notch at the outer
corner of an L, and a wall drawn on its outer face has to be converted with its line moved
once ([ADR-0057](0057-real-drawings.md)), which a later change of thickness does not
follow. What people want to draw is a building: a closed wall whose inside is its floor,
inner walls that make its rooms, its doors and windows on its walls, and the whole moved
about the site as one.

## Decision

**Everything stays in the floor's sketch** ([ADR-0016](0016-non-destructive-editor.md)),
as GeoJSON features with flat properties, so that drafts, previews, undo, agents' edits
through MCP ([ADR-0060](0060-an-mcp-server-for-maps.md)) and the pipeline handle buildings
as they handle the rest. A sketch without the properties below builds as before, with the
same primitives and ids.

- **A building is a floor's.** It is a closed outline of the `building` generator: the
  floor its walls close, drawn as a floor (`kind: floor`), with its `name` and `number`.
  Its walls, rooms, openings and separations name it in `building`. The same id on another
  floor is another building, with its own name and number.
- **A wall keeps its side.** `side` says where it stands on its line: `axis`, or a face on
  it with the wall to the `left` or the `right` of the line's direction; on a closed
  outline, `inside` (its outer face on the line) or `outside` (its inner face on it). The
  line stays as drawn: a new thickness keeps the face where it was.
- **Up to the floor above.** A floor may say how high its storey is (`FloorSpec.height`);
  without it, the gap to the next floor up counts. A wall `to_storey` reaches it from its
  base, wherever a floor's height changes; where the manifest does not tell, its own
  `height` is kept and the build says so.
- **A building's rooms are zones** of type `room`, with their `use`, `number` and
  `building`. They give `zone.entered` and `zone.exited` like any zone, filter views and
  bound privacy, and are drawn as an outline, under the zones of use, which lie across
  them without the check warning about it (`zones-overlap` compares rooms with rooms only).
- **Zones of use from floors united** (where vehicles, robots or people go: `agv`,
  `robot`, `walkway`, a type of one's own) are copies: they do not follow the floors they
  were made from.

What iteration 18 builds on this, step by step:

- **Walls drawn with the Wall tool as a network** (`floormesh.mapping.walls`): a floor's
  walls of a building, or marked `join` (a fence, a wall of no building), are noded where
  they touch, across buildings too: two buildings side by side share their wall. Their
  faces meet at each node, at L, T, X and Y junctions alike, with no gaps and no
  overlaps; each run between two nodes is a volume of its own, with an id from its
  wall's. **The taller wall owns a corner, then the thicker**: it turns the corner whole,
  and a partition stops at an outer wall's face. Walls drawn before stay as they were.
  The same rules run in Python, for the build, and in TypeScript, for the editor while
  drawing (`editor/walls.ts`), checked by shared cases (`contracts/editing/walls.json`):
  the joins, and the owners' share by clipping to half-planes and splicing rings along
  the edges they share, on a micrometre grid, so that both languages give the same
  floats. Cutting walls drawn on one another, which needs polygon booleans, is the
  build's alone: in the editor they overlap until the draft is built.
- **Arcs** as `bulges`, one a segment, as in DXF polylines.
- **Rooms from the walls**: the free faces between a building's walls, on the server, as
  Fill area is ([ADR-0057](0057-real-drawings.md)), keeping their ids across changes by
  how much they overlap (more than half of either). The walls are joined as the build
  joins them, so that the building's floor has their corners; separations part an open
  space; spaces under 0.5 m² are no rooms. The editor sends the features about a building
  after each change to them and folds the answer into that undo step
  (`History.amend`), or makes it a step of its own when other steps came between.
- **A room's label**, its number and name, at the point furthest inside it, worked out by
  the build (`label`, `label_at`) and by the preview with the same steps and arithmetic
  (`labels.json`), not by GEOS's inscribed circle, which the editor has not: a rectangle's
  label at its middle, an L's in its corner. The engine shows areas' labels in 2D while the
  area holds them on screen; in 3D with iteration 19's cutaway.
- **A building's areas outside its walls** are floors with a `use` and its `building`,
  coloured after the use. A lawn has grass drawn over its colour (`Style.pattern`), worked
  out in the material from the world position, so that the plan's merged buffers need no
  texture coordinates.
- **A building moved as one**: its group is what names it, the openings its walls host and
  what lies wholly inside its outline (a wall's arcs as drawn); what lies across it stays,
  and its neighbours' walls do not follow (`editor/buildings.ts`, `floormesh.editing.
  buildings`, `buildings.json`). It turns about the middle of its outline's box. Moves and
  turns keep coordinates to the nanometre, so that a drag's steps or a quarter turn leave
  no float noise; a typed distance goes to a tenth of a millimetre.
- **Zones of use from a union** of rooms, floors, buildings and zones, on the server (a
  mitred closing bridges the walls between them up to `gap`, 0.5 m by default): a copy, a
  zone a piece, which does not follow the areas afterwards.
- **Checks** of buildings, warnings only: rooms without a door (nor open to another room),
  rooms under 1 m², walls drawn on other walls (the build says on a wall's first volume how
  much of its line others took: `hidden`), openings within 10 cm of a corner along their
  wall, buildings their walls do not close (their doorways counted).
- **Walls from double lines**: a CAD plan's walls drawn as their two faces pair up in
  *Convert to* and through MCP: parallel segments within a degree, 5 to 60 cm apart, the
  nearest first, each along the stretch no nearer one took; the axis halfway, the ends
  reaching the walls they meet; stretches under 20 cm left out (on the company plan, they
  were a third of the pieces and 5% of the length: frames and jambs). The same in the
  editor's engine and on the server (`double-lines.json`), with a grid that only spares
  pairs too far apart to be one. *Make a building* is ported to the server for agents
  (`make_building`, `make-building.json`).
- **Openings hosted** by a wall, named in `wall`, kept on it when it changes: placed on its
  axis with a click at a standard width, they keep their distance from their segment's
  start, from the line and their front, within the segment (`editor/hosting.ts`,
  `floormesh.editing.openings`, `openings.json`), and go with their wall.
- **Folding and pocket doors, panels and panes**: two more motions (`fold`, an accordion of
  `panels` on a chain of joints; `pocket`, a slide into the wall) and a window's `columns`
  and `rows`, drawn by the engine from the opening primitive in 2D and 3D, moved by the live
  state's `openness` as the others.

## Alternatives considered

- **A building's walls united into one polygon**: simple and robust, but walls could not
  be selected one by one, would have no id of their own, nor a height of their own.
- **Name and number once for the site**, in the manifest: one building across its floors.
  Asked, people wanted each floor to name its building.
- **Rooms computed in the browser**: the editor has no geometry library, and noding and
  polygonizing are much code. The server answers in tens of milliseconds, as it does for
  Fill area.
- **A document of its own for buildings**, beside the sketch: it would need its own
  drafts, undo and MCP tools.
- **A room's use as its zone type** (an office room a zone `office`): rooms would take the
  colours, filters and alarm rules of the zones of use; a zone of use is a copy instead.

## Consequences

- Walls without `building` stay as they were; old sketches need nothing.
- Every operation on a building the editor offers has its Python counterpart with the
  same cases, as since 0.7.0: more code on both sides, the same results for agents.
- A room's id changes when it is split or merged with another, and a view filtering on it
  loses it: it shows nothing of that room until it is set again. Since iteration 19 the
  checks before publishing say so (`view-zone-gone`), with the room taking its place.
- New rooms are numbered within their building (`room-1-01`), and every map starts with
  *Building 1*: a room's id that a zone of another published map has takes a suffix
  (`room-1-01-2`), since zone ids are unique across maps.
- 3D (walls raised by their faces, ceilings, what a camera sees through walls) builds on
  the volumes' properties in iteration 19.

## Amendment (2026-11-26): a new building has a number, not a name

A building made by the editor or by an agent used to be named *Building 2* when it was
made: English written in the map, whoever drew it. It now gets only its `number`; the
interface calls a building with no name *Building 2*, or *Edificio 2*, in the language of
whoever reads it, and a name given by a person stays as given. Buildings named before keep
their names.

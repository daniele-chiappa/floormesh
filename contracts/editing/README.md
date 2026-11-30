# Editing vectors

Cases of the map editor's operations on a sketch, with what each must give. The editor's
TypeScript engine (vitest) and the server's `floormesh.editing` (pytest), which agents
edit maps with through MCP, both pass every one: a change an agent makes and one made in
the editor come out alike ([ADR-0060](../../docs/adr/0060-an-mcp-server-for-maps.md)).

| File           | What                                                                      |
| -------------- | ------------------------------------------------------------------------- |
| `ids.json`     | Ids of new features: a layer's prefix, the first number nothing has taken |
| `draw-as.json` | A shape drawn as a preset (`contracts/presets.json`)                      |
| `offset.json`  | Paths moved sideways, their corners mitred (`offsetPath`, `offset_path`)  |
| `convert.json` | Elements of the drawings (scene primitives) converted to walls, zones, floors, racks, locations, doors, stairs, ramps and elevators' shafts |
| `arrange.json` | Copies: a series on a grid, a duplicate, a rectangle split into a row of racks |
| `racks.json`   | Racks' runs from a centre line or a footprint, bays, levels, location codes |
| `arcs.json`    | Walls' arcs (DXF bulges) as the chords both sides draw them as |
| `walls.json`   | Walls that meet: runs noded where walls touch, their faces joined at the nodes, the taller then the thicker owning a corner, a run as high as its segment (`tops`) |
| `labels.json`  | Where an area's label goes: the point furthest inside it, to the millimetre |
| `buildings.json` | A building moved as one: what goes with it, and where it goes when moved and turned |
| `openings.json` | Doors and windows kept on their walls as the walls move, stretch and turn |
| `double-lines.json` | Walls from a drawing's double lines: pairs, axes, corners and T junctions met |
| `make-building.json` | Walls that close a ring made a building, its floor out to their outer faces |
| `stairs.json`  | Stairs from their walking line: risers, treads, flights and landings, steep or not |
| `ramps.json`   | Ramps from their line: their slope, sloped runs and level landings, steep or not |

Coordinates are site metres, as in the sketch, and compared within a micrometre. The cases
are chosen by hand; what `offset.json`, `convert.json`, `arrange.json`, `racks.json`, `arcs.json`, `walls.json`, `labels.json`, `buildings.json`, `openings.json`, `double-lines.json`,
`make-building.json`, `stairs.json` and `ramps.json` expect
was worked out by the server's code and is what the editor's engine gives too. When the editor's behaviour
changes on purpose, change the cases with it, and both sides follow.

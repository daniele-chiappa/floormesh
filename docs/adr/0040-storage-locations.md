# 0040. Storage locations: racks with bays, codes, an index, and a sparse state

- **Status:** accepted
- **Date:** 2026-10-03

## Context

A warehouse on the map is rows of racks, and each row is bays, levels and slots
that the warehouse system (a WMS or an ERP) names with codes like `A-03-07-2`. People
want to find where an article is, see which slots are full, and follow a vehicle
to the slot it is heading for. The warehouse system knows the stock; FloorMesh knows
where things are on the floor.

FloorMesh already draws racks: the `rack` generator extrudes a footprint, or a
centre line thickened to its depth, `levels × level_height` high, and the 3D
scene shows a shelf at each level (ADR-0019, ADR-0020). It has no bays, slots or
codes. A warehouse of 20 aisles × 10 columns × 6 levels on both sides has 2,400
slots; a large one, ten times that.

What should hold:

- the codes are the warehouse system's: any format, set by a pattern and fixed by
  hand where the warehouse does otherwise;
- thousands of slots cost nothing while nothing changes: they are not live
  entities, which every view would track on each tick;
- the stock stays in the warehouse system: FloorMesh shows what it is told, and
  forgets nothing it was not told.

## Decision

- **A warehouse is a place**: a zone of level `warehouse` (ADR-0025). Its
  aisles, rows and slots are what is inside it.
- **Racks get a structure.** The `rack` generator takes, by rule or by shape,
  `type` (`pallet` or `shelving`), `bay_width`, `slots_per_bay`, `level_heights`
  (one height per level, from the bottom) and `double_sided` (two sides back to
  back). Any of them makes the rack _structured_; without them a rack is drawn as
  before.
  - A structured rack is a straight run: a rectangle along an axis. A centre line
    gives one run per segment, `depth` deep; a footprint gives the rectangle around
    it along its longest edge (and a warning when it is not one).
  - Its run is cut into `round(length / bay_width)` equal bays (2.7 m for pallet
    racks, 1 m for shelving by default), each with `slots_per_bay` slots on each
    side and level.
  - Its scene primitive keeps its rectangle as footprint and carries its
    `structure`: origin, direction, length, depth, bays, slots, sides and the
    levels' heights. Clients draw it from that: uprights at every bay, beams for
    pallet racks and shelves for shelving in 3D; the bays' lines in 2D.
  - The front of a run (its first side) is on the right of its direction, as
    drawn.
- **Codes come from a pattern of named parts**, such as
  `{aisle:02}-{column:02}-{level}{slot?}`, with the aisle set on the rack, columns
  counted one way or in a serpentine, odd and even sides, levels from the bottom,
  a first number and a step. Codes set by hand for a position (bay, level, slot,
  side) are kept in the shape and survive when the rack is drawn again. Codes are
  unique within a map: a duplicate is an error of the draft check.
- **Locations can also be drawn by hand**: a shape with the `location` generator
  and a `code`, for slots on the floor or a loading bay.
- **The locations are an index, not entities.** The server builds it in memory
  from each map's published version, as it does for places, and the scene carries
  each structured rack's codes so that clients draw them without another request.
- **Their state is a sparse layer, by map and code**: an occupancy (`empty`,
  `partial`, `full`, `blocked`), the items held (article, description, quantity,
  unit, lot), free attributes, when and from where. The warehouse system writes it
  through the API (one location or a batch, with the permission
  `locations:write`), an MQTT mapping, or the inbound webhook. The last write wins,
  and a source's own time, when given, drops older ones. Each change is an event
  (`location.state`), kept in the history.
- **Views show locations when their spec says so**: a snapshot per floor, then
  deltas, on the view's live connection. Clients colour the slots by occupancy,
  instanced on each floor, behind a switch on the map, and open a location's
  window on a click.
- **Search** is the view's, with providers its writers choose: location codes,
  the entities the view shows, and articles (from the locations' state, or from an
  integration that answers with codes, ADR-0036). The intranet's pages search too
  (ADR-0035): a `search` command to a framed view, which answers and shows what it
  found, and `<floormesh-search>`, a box without the map that shows its hits on the
  `<floormesh-map>` beside it.
- **An attribute of type `location`** (a vehicle's `target`) names a location: its
  window links to it, which highlights it.

## Alternatives considered

- **Each slot an entity.** Thousands of live entities, each in every view's
  snapshot, filters and history, for slots whose geometry never moves.
- **A table of locations, written at publish.** It would copy what the map's
  version already holds, and could disagree with it. An index built from the
  published version cannot.
- **A new generator for structured racks.** Two ways of drawing racks, and the
  racks of every existing map to migrate. The existing one, extended, keeps them as
  they are.
- **Racks of any shape cut into bays.** Real racks are straight runs. An L-shaped
  line is two runs, one per segment.
- **Stock in FloorMesh** (movements, inventory). It is the warehouse system's
  job; FloorMesh shows its state.

## Consequences

- Existing racks, the demo's and those of every map, are drawn as before.
- The 3D scene of a structured rack is two meshes, like a plain one: uprights, and
  beams or shelves.
- The client's editor preview works the structure out as the server does, so the
  two must stay alike.
- The live protocol gets a message for the locations' state. Views that do not
  show locations never receive it.
- The draft check learns codes; the history learns a new event; the permissions,
  `locations:write`.
- Connectors read messages one at a time and the database is slow next to them:
  their states are queued and written together a moment later, in order. A
  connector writes the locations of the maps it names; configuring connectors is
  the permission it takes.
- Racks bent along a curve, cantilever and drive-in racks wait for a need.

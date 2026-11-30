# Maps: from CAD files to scenes

A **site** (a map) is a manifest plus the drawings it references. The backend
imports the drawings, sorts their layers with **layer rules**, turns each layer
into renderer-neutral primitives with a **generator**, and publishes one
`scene.json` per floor (plus a baked `scene.glb`). Clients never parse CAD
files ([ADR-0001](adr/0001-renderer-agnostic-scene.md),
[ADR-0008](adr/0008-map-pipeline.md)).

The demo site lives in [`examples/sites/demo-plant`](../examples/sites/demo-plant).
Build it from the command line to see the result without starting the server:

```sh
docker compose run --rm tools bash -c \
  'cd backend && uv run floormesh map build ../examples/sites/demo-plant --out /tmp/demo'
```

## Site manifest

```yaml
site: demo-plant # map id, used by views
title: Demo plant
north: 0 # optional: geographic north, degrees counter-clockwise from up on the plan
floors:
  - id: A1
    name: Ground floor
    elevation: 0.0 # metres; heights on the floor are relative to it
    height: 4.5 # optional: up to the floor above; without it, the gap to the next floor up
    slab: 0.25 # optional: metres of the slab under its buildings' floors (0.25)
    sources:
      - file: maps/a1-structure.dxf # relative to the site
        units: mm
      - file: maps/a1-layout.svg
        calibration: { anchors_layer: anchors }
layer_rules:
  - match: "(?i)^(walls|muri|a-wall)$"
    generator: wall
    params: { height: 4.5, thickness: 0.3 }
  - match: "(?i)^zone[:_-](?P<type>\\w+)$"
    generator: zone
  - match: ".*"
    generator: passthrough
checks: # optional: what the draft's check warns about in 3D
  clearance: true # fixtures inside walls or racks, racks going into walls or racks
  min_headroom: 2.1 # metres under what is raised above the floor; null turns it off
profiles: # optional: its vehicles, besides people (see Profiles)
  - { id: agv, name: Tugger AGV, width: 0.8, length: 1.2, max_slope: 0.04 }
```

Several sources can make up one floor, for example a structural DXF from the
architects and an SVG layout drawn by the operations team.

### Placing a drawing on the site

Every coordinate ends up in metres in the site frame
([ADR-0002](adr/0002-coordinate-system-and-units.md)). For each source, either:

- give its `units` (`m`, `cm`, `mm`, `in`, `ft`) and, if needed, the site
  position of its origin (`offset: [x, y]`) and a `rotation` in degrees; or
- **calibrate** it (SVG): put two or more anchor points on a layer, each with
  its site coordinates as `data-x` / `data-y`, and name that layer in
  `calibration.anchors_layer`. Scale, rotation and translation are fitted by
  least squares. A warning reports anchors that disagree by more than 5 cm.

DXF units default to the drawing's `$INSUNITS` header. SVG user units default
to metres, and the SVG y axis (which points down) is flipped so that the
bottom-left of the `viewBox` is the origin.

The site's `north` says where geographic north is on the plan, in degrees
counter-clockwise from the site's `+y` axis, up on the plan
([ADR-0059](adr/0059-a-site-s-north.md)): a plant drawn turned 113° from north has
`north: 113`. It moves no coordinate. Scenes carry it, in radians, and views show a
compass and can turn north up. Without it, north is unknown. The import assistant
sets it from an angle on the drawing, or from two points of the drawing's north
arrow, turned as the drawing is turned onto the site.

### What a drawing leaves out

A plant's drawing holds more than its map: layers turned off in CAD, construction
lines, furniture. A DXF source (or a DWG, through its DXF) says what to leave out,
so the uploaded file stays as it came and the manifest keeps why something is
missing ([ADR-0057](adr/0057-real-drawings.md)). Nothing is left out unless asked.

```yaml
sources:
  - file: maps/plant.dxf
    skip_hidden: true # what CAD does not show
    layers: # by pattern (RE2, as in layer rules)
      include: ["(?i)^a-", "(?i)^s-"]
      exclude: ["(?i)furn", "(?i)old$"]
    blocks: # by block name; the first rule matching wins
      - { match: "(?i)^(rack|scaff)", action: footprint }
      - { match: "(?i)(forklift|muletto)", action: drop }
    crop: [[12000, -3000], [148000, 61000]] # in the drawing's units, here mm
    merge: true # lines sharing an end joined
    simplify: 0.005 # metres
    min_size: 0.03 # metres
```

- `skip_hidden: true` leaves out entities on layers turned off or frozen, and those
  flagged invisible. Inside a block, entities on layer `0` take the reference's
  layer, so they follow its state. A block reference on a frozen layer goes whole;
  one on a layer turned off keeps what its block draws on other layers, as CAD
  shows it. A layer the drawing's table does not list counts as shown.
- `layers` keeps the layers matching an `include` pattern (all of them without
  one) and leaves out those matching an `exclude` one, which wins. Entities on
  layer `0` inside a block take the reference's layer; a block reference on a
  layer left out goes whole, without being exploded.
- `blocks` says what becomes of block references, by the name of their block
  (for a dynamic block, its own name, not the anonymous one CAD inserts for each
  variant): `explode` into their entities, as without a rule; `footprint`, the
  smallest rotated rectangle around what the block draws, as a polygon with the
  block's name (a rack, a pallet); `point`, as `blocks_as_points` makes one (a
  door); `drop`, nothing. `blocks_as_points` applies to the references no rule
  names.
- `crop` is two corners of a rectangle, or a polygon, in the drawing's own
  coordinates and units, so it stays on the same part of the drawing however
  `offset` and `rotation` place it. What lies outside goes, what crosses it is
  cut; a block reference lying wholly outside is not even exploded. An outline
  crossing itself, as CAD ones sometimes do, is made valid before it is cut.
- `merge: true` joins the lines of a layer that share an end, to the millimetre,
  into polylines: a wall drawn in a hundred segments becomes one. Lines are not
  joined through a T, where three or more meet. A chain that closes, without
  crossing itself, becomes a polygon, as a closed polyline is.
- `simplify` (metres) removes the vertices that lie within that distance of the
  rest (Douglas-Peucker): no point of a line or outline moves further, polygons
  stay valid, and points are not touched. An outline crossing itself stays as it
  is.
- `min_size` (metres) leaves out lines and polygons that fit in a square of that
  side: dust, hatch slivers, the stubs of a drawing cut up. Points stay.

They apply in this order: `skip_hidden`, `layers` and `blocks` while the drawing
and its blocks are read, `crop` once curves are flattened, then the drawing is
placed on the site and `merge`, `simplify` and `min_size` follow, in metres.

### Telling a drawing before building it

Two calls tell what a draft's DXF or DWG file holds and what a source's fields
would make of it, so that they can be chosen without a build (the import
assistant uses them):

- `GET /api/maps/{map}/draft/files/{path}/analysis` lists the drawing's layers
  (their state in CAD, colour, entities by type, block references, extents), the
  blocks placed in it (by the name `blocks` rules match, how often, their size),
  its units and its extents, in the drawing's own coordinates. No block is
  exploded and no curve flattened: each block is measured once and carried to
  where it is placed, so the answer takes about as long as reading the file (16 s
  for a real plant's drawing of 55.6 MB, whose import takes about 28 s).
- `POST /api/maps/{map}/draft/estimate`, with a source as the body, imports the
  file as a build does and tells the shapes, what was left out and why, and the
  primitives and `scene.json` size of the drawing on its own, drawn as it is.

Both need editing rights on the map, run one at a time, and keep their answers in
the asset storage (`analyses/`, `estimates/`): for the same file, and the same
fields, the second call is immediate.

The build report counts, per floor, what was left out and why (a block
reference left out whole counts once).

## Layer rules

Rules are tried in order and the **first match wins**. `match` is a regular
expression searched in the layer name (use `^…$` to match it whole, `(?i)` to
ignore case). Named groups become generator parameters: `zone[:_-](?P<type>\w+)`
gives `zone:danger` the parameter `type: danger`. Put a catch-all `.*` rule last
if you want every layer drawn. A layer that no rule matches is skipped, with a
warning.

Patterns (here and in a DXF source's `blocks_as_points`, `layers` and
`blocks`) run on [RE2](https://github.com/google/re2/wiki/Syntax), in time
linear in the layer name, so that no pattern can hold a build
([ADR-0044](adr/0044-layer-rule-patterns-re2.md)). Python's syntax works, named
groups and inline flags included, except lookaround (`(?=…)`, `(?!…)`,
`(?<=…)`) and backreferences (`\1`), which are refused with the reason; `\w`,
`\d` and `\s` match ASCII characters only.

**Layer names differ between formats.** CAD programs refuse some characters
in layer names, including `:`, so a DXF zone layer is typically `ZONE-DANGER`.
In SVG, a layer is an Inkscape layer (its label), a group with a `data-layer`
attribute, or a top-level group named by its label or `id`. A rule like
`zone[:_-](?P<type>\w+)` accepts both. Captured zone types are lower-cased.

## Generators

| Generator        | Input                                                                                            | Output                                                                                        | Parameters (defaults)                                                                                                                                                                                                  |
| ---------------- | ------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `floor`          | closed outlines                                                                                  | flat polygons, drawn below everything; a building's areas outside its walls ([below](#buildings-and-rooms)) | `color` (`#e8e6e1`); a shape's `use` (`lawn`, green with grass; `courtyard`, `yard`, `dock`, `parking`), its own `color` first, its `building` |
| `building`       | closed outlines                                                                                  | a building's floor, with its `name` and `number` ([below](#buildings-and-rooms))              | `color` (`#e8e6e1`)                                                                                                                                                                                                    |
| `wall`           | lines; closed outlines                                                                           | extrusions                                                                                    | `height` (3), `thickness` (0.2), `side` (`axis`; a face on the line: `left`, `right`, on an outline `inside`, `outside`; also per shape), `to_storey` (no: up to the floor above; also per shape), a shape's `building` or `join` ([walls that meet](#walls-that-meet)), `mode` (`outline`: closed shapes are wall lines; `solid`: they are the wall itself; also per shape), `kind` (`wall`; `column` for pillars, which openings do not cut; also per shape), `color` |
| `rack`           | footprints or centre lines                                                                       | extrusions `levels × level_height` high; [with bays](#racks-with-bays) when structured        | `levels` (1), `level_height` (1.5), `depth` (1.1, for centre lines), `color`; `type`, `bay_width`, `slots_per_bay`, `level_heights`, `double_sided` (none: a plain rack); `code_pattern` and the [codes' settings](#location-codes) |
| `location`       | points (a square `size` wide, turned by `rotation`) and areas with a `code`                       | storage locations drawn by hand ([below](#storage-locations))                                 | `size` (1), `height` (0: on the floor), `color`; a shape's `code`, `base_z`                                                                                                                                          |
| `tray`           | centre lines; closed outlines are loops                                                          | cable trays: boxes hung at `base_z`, which cables run in ([ADR-0021](adr/0021-links.md))      | `width` (0.3), `height` (0.1, its depth), `base_z` (3), `color`                                                                                                                                                        |
| `zone`           | closed outlines                                                                                  | translucent polygons + zones for `zone.entered` / `zone.exited`; a building's rooms as outlines, labelled | `type` (`zone`, usually from the rule), `opacity` (0.3), `color` (by type: `danger` red, `picking` green, `charging` blue, `agv` orange, `robot` cyan, …), `exit_margin` (0 m), `min_dwell` (0 s), `level` (none: a plain zone, [places](#places)); a room's `use`, `number`, `building` |
| `separation`     | lines                                                                                            | thin lines parting a building's rooms where no wall does ([below](#buildings-and-rooms))       | `width` (0.02), `color`                                                                                                                                                                                                |
| `fixture`        | points with a `widget`                                                                           | `model` primitives referencing `widget:<id>`, placed by `rotation` (degrees), `scale` and `z` | `widget` (for points that name none)                                                                                                                                                                                   |
| `door`           | lines from jamb to jamb (seen from the front, left to right); points with `width` and `rotation` | openings that cut their wall ([below](#doors-gates-and-windows))                              | `width` (0.9, points), `height` (2.1), `leaves` (1), `hinge` (left), `motion` (swing), `depth` (0.6), `leaf`, `color`, `frame`                                                                                         |
| `gate`           | as `door`                                                                                        | gates, in a fence or on their own                                                             | as `door`; `width` 4, `height` 1.8, `motion` slide                                                                                                                                                                     |
| `sectional-door` | as `door`                                                                                        | sectional or rolling doors                                                                    | as `door`; 4 by 4 m, `motion` roll                                                                                                                                                                                     |
| `window`         | as `door`                                                                                        | windows, on a sill                                                                            | as `door`; `width` 1.2, `height` 1.2, `sill` (1), `leaves` 2                                                                                                                                                           |
| `stairs`         | walking lines                                                                                    | the area the stairs take up, on the floor they start from, with their flights, steps and landings; the floors above cut ([below](#stairs-ramps-and-elevators)) | a shape's `to` (the next floor up), `width` (1.2), `side` (`axis`; `left`, `right`), `riser_max` (0.18), `max_risers` (15), `color`                                                    |
| `ramp`           | as `stairs`                                                                                      | the area the ramp takes up, with its slope, sloped runs and landings                          | as `stairs`; `width` 1.5, `max_slope` (0.08)                                                                                                                                                                           |
| `elevator`       | closed outlines (the shaft)                                                                      | the shaft, the floors it goes through cut, its walls and landing doors on every floor        | a shape's `to` (the next floor up), `serves` (every floor it joins), `for` (`both`), `capacity` (from its car), `wall` (0.2), `walls`, `door` (0), `doors`, `door_width` (0.9), `door_height` (2.1), `color`                                                    |
| `passthrough`    | anything                                                                                         | outlines and lines as drawn                                                                   | `color`, `width` (0 = hairline)                                                                                                                                                                                        |
| `ignore`         | anything                                                                                         | nothing (anchors, annotations, construction lines)                                            | none                                                                                                                                                                                                                   |

### Racks with bays

A rack becomes **structured** ([ADR-0040](adr/0040-storage-locations.md)) when its
rule or its shape sets any of these, and is cut into bays, levels and slots, where
storage locations go:

| Parameter       | Meaning                                                                     | Default                    |
| --------------- | --------------------------------------------------------------------------- | -------------------------- |
| `type`          | `pallet` (beams at each level) or `shelving` (shelves)                      | `pallet`                   |
| `bay_width`     | Width of a bay: the run is cut into equal bays as close to it as it allows  | 2.7 m pallet, 1 m shelving |
| `slots_per_bay` | Slots on each level of a bay, on each side (at most 20)                     | 1                          |
| `level_heights` | One height per level, from the bottom (`1.5, 1.2, 1.2` in an SVG attribute) | `levels` × `level_height`  |
| `double_sided`  | Two sides back to back, each half the `depth`                               | one side                   |

A structured rack is a straight run. A centre line gives one run per segment,
`depth` deep (the next segments' racks are `<id>-2`, `<id>-3`...); a footprint
gives the rectangle around it along its longest edge (of edges as long, the one
pointing most along +x), with a warning when it is not a rectangle. Bays are
counted from the start of the run, and its first side faces the right of its
direction. The scene keeps the run in the primitive's `properties.structure`
(`origin`, `theta`, `length`, `depth`, `bays`, `slots`, `sides`, and each level's
bottom in `levels`): the plan shows its bays, and 3D its uprights at every bay and
its beams or shelves at every level. Without these parameters a rack is drawn as
before.

### Location codes

A rack with bays names its slots when its rule or its shape has a `code_pattern`:
text and named parts, each slot getting the code they make.

| Part                    | Value                                                            |
| ----------------------- | ---------------------------------------------------------------- |
| `{aisle}`               | `aisle`, or `aisle_b` on the second side of a double-sided rack |
| `{rack}`                | The rack's id                                                    |
| `{column}` (or `{bay}`) | The bay's number, as `numbering` counts it                       |
| `{level}`               | The level, from the bottom, from `first_level` (1)               |
| `{slot}`                | The slot in its bay and level, from `first_slot` (1)             |
| `{side}`                | 1 or 2                                                           |

`{level:02}` pads a part with zeros, `{level:A}` turns it into letters (1 is `A`,
27 is `AA`; `:a` in lower case), and `{slot?}` leaves it out when there is only one
of it (one slot per bay, one side) or it is empty. So
`{aisle:02}-{column:02}-{level:A}{slot?}` gives `03-07-B` or `03-07-B2`.

Columns count from `first_column` (1) by `column_step` (1) along the rack;
`numbering` is `forward` (along the rack, the default), `reverse` (from its end)
or `serpentine` (along it on the first side, then back on the second, the numbers
going on). The racks on both sides of an aisle can take odd and even numbers with
a `column_step` of 2 and a `first_column` of 1 and 2. A centre line's segments are
one row: its columns go on from one segment to the next.

Codes set by hand go in `codes`, by position: `bay/level/slot/side=code` items
(`3/2/1/1=DOCK-7`; the side may be left out for the first one), counted from 1
from the rack's start, a list or one string with `;` between them. An empty code
leaves the slot without a location (a column in the way). They are kept by
position, so they survive any change of the pattern or the numbering. In the map
editor, a rack's **Codes** show its front, level by level and side by side, with
codes given twice in red: click a slot to set its code, to leave it without one,
or to give it back to the pattern.

The scene carries the codes in `structure.codes`, slot by slot. A code is at most
64 characters. Codes must be unique in a map: the draft check reports those
given twice, on any of its floors, and publishing refuses them.

### Storage locations

A map's storage locations ([ADR-0040](adr/0040-storage-locations.md)) are the
slots of its racks that have codes, and the locations drawn by hand with the
`location` generator: a point (a square `size` wide) or an area, with a `code`,
for slots on the floor, a loading bay or a shelf no rack draws, `height` metres
high from `base_z`. They are not entities: the server indexes them from each
map's published version, again whenever it is published or rolled back, each with
its outline on the floor, its base and its height (a rack's slot also says its
`bay`, `level`, `slot` and `side`). Readers of a map list them with
`GET /api/maps/{map}/locations` (by code; `?floor=`, `?prefix=` in any case,
`?limit=` up to 5,000, with the `total` that match) and read one with
`GET /api/maps/{map}/locations/{code}` (URL-encoded). A draft's locations are not
listed until it is published.

### Their state

What the warehouse system says of a location is its **state**, kept by map and
code ([ADR-0040](adr/0040-storage-locations.md)): its `occupancy` (`empty`,
`partial`, `full` or `blocked`; none when not said), the `items` it holds
(`article`, `description`, `qty`, `unit`, `lot`; 100 at most), free `attributes`
(4 KB of JSON at most), when it was so and who said it. Holders of the team
permission `locations:write` on the map (a warehouse system's connector, or an API
token given it) write it, and so do MQTT connectors whose subscriptions map messages
to locations ([connectors.md](connectors.md#storage-locations-over-mqtt)):

```sh
curl -X POST https://floormesh.example/api/maps/demo-warehouse/location-states \
  -H "Authorization: Bearer fmt_…" -H "Content-Type: application/json" \
  -d '{"states": [{"code": "A-03-07-2", "occupancy": "partial",
                   "items": [{"article": "SKU-7", "qty": 12, "unit": "pc"}],
                   "at": "2026-10-03T12:00:00Z"}]}'
```

A write replaces a location's state; a batch holds 5,000 at most, a later entry of
the same code winning. The answer says how many `changed`, which codes were
`unknown` to the published map and which were `stale`: a write whose `at` (the
source's own time; now without it) is older than the state kept is dropped, so
that late messages never undo newer ones. Saying the same again changes nothing,
and only changes are events: `location.state`, one per write (with who wrote it, its
`source`), in the history
(a row per location) and on views showing locations, live. `PUT
…/location-states/{code}` writes one, `DELETE` forgets one; readers of the map read
them with `GET …/location-states` (`?floor=`, `?prefix=`) and
`GET …/location-states/{code}`.

**On the map.** A view whose spec has `locations: true` shows its floors' locations
coloured by occupancy (empty green, partial amber, full red, blocked grey, no state
pale grey), behind a **Locations** switch in its toolbar. In 3D each slot is a box
at its level; in 2D, seen from above, a rack's levels stack, so a cell is a column
of slots: blocked only if all are, otherwise full or empty if all its usable slots
are, partial if not. A click on a cell opens its window: the code (a column's
codes, from the top), where it is, the occupancy, the items with their quantities
and lots, the other attributes, when it was so and who said it. Only the current
floor's locations are drawn.

An entity may name a location in an attribute of type `location`
([widgets.md](widgets.md)), such as the slot a vehicle is heading for. Its window
then lists it with **Show on the map**, which goes to the floor that has it (the
entity's map first, then the view's others), rings its cell in blue, brings it into
view and, in a view showing locations, opens its window. A click on a cell rings it
too, until its window closes.

**Search.** A view whose `search` offers locations or articles
([views.md](views.md#search)) has a **Search** panel: a location's code shows its cell,
an article every location holding it on its floor (the others are counted), from the
locations' state or from the warehouse system's own search through an integration.

### Zones and their edges

A position that jitters on a zone's edge would enter and leave it again and
again: danger popups blinking, MQTT alerts in bursts. Two parameters of a zone
(its rule's, or its shape's own: `data-exit-margin`, `data-min-dwell`, or the
editor's properties) steady it:

- `exit_margin` (metres): an entity inside leaves only once it is farther than
  this outside the zone. Entering is still at the edge.
- `min_dwell` (seconds): a visit shorter than this is no visit. The entity is
  in the zone, and `zone.entered` is published with the time it came in, once
  it has stayed that long.

`zone.exited` says when the stay began (`since`): it lasted `ts - since`. The
demo's zones leave 0.3 m out.

### Buildings and rooms

A building is drawn by its walls ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)). In a
floor's sketch it is a closed outline of the `building` generator, the floor its walls
close, with its `name` and `number`; what belongs to it says so in `building`:

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]]
      },
      "properties": {
        "layer": "buildings",
        "generator": "building",
        "id": "building-1",
        "name": "Offices",
        "number": "1"
      }
    },
    {
      "type": "Feature",
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]]
      },
      "properties": {
        "layer": "walls",
        "generator": "wall",
        "id": "wall-1",
        "building": "building-1",
        "thickness": 0.3,
        "side": "inside",
        "to_storey": true
      }
    }
  ]
}
```

- A building is its floor's: another floor's building of the same id is another one, with
  its own name and number.
- **A wall's side**: `side` puts a face of the wall on its line instead of its axis, the
  wall to the `left` or the `right` of the line's direction; on an outline, `inside` (its
  outer face on the line, as for a building's outer wall) or `outside`. The line stays as
  drawn, so a new thickness keeps the face where it was.
- **Arcs**: `bulges` gives a wall's segments as arcs, one number a segment (an outline's
  closing one too), as a DXF polyline's: the tangent of a quarter of the arc's angle,
  counter-clockwise when positive, 0 for a straight one. The build draws an arc as chords
  spanning no more than 5° and no further than 1 cm from it (`arc_points`); bulges not one
  a segment are ignored, with a build warning.
- **Heights by segment** (iteration 19, [ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md)): `heights` gives each segment its own height, one a
  segment as `bulges` (an outline's closing one too), `null` for the wall's height (its
  own, its type's, or up to the floor above), else metres above its base:
  `heights: [null, 4.5, null, null]`. Each run of the wall is as high as its segment, and
  where runs meet, the taller turns the corner whole; a lintel goes up to its run's top. A
  wall that meets no other is built as its runs too, its corners mitred. Heights not one a
  segment, or not metres, are ignored, with a build warning.
- **Types**: a wall's `type` names a kind of wall, built in (`masonry-30`, `drywall-10`,
  `fence-2`, `glass-12`, `sandwich-10`, `concrete-20`, `brick-25`) or the map's own, in the
  manifest's `wall_types` (one of a built-in id is the map's version of it):

  ```yaml
  wall_types:
    - { id: partition-8, name: Partition 8 cm, thickness: 0.08, height: 2.6, color: "#e0ddd5" }
  ```

  A type gives `thickness`, `height` or `to_storey`, a `color`, an `opacity` (glass lets
  what is behind it show: *Glass wall* is 0.35; 1, opaque, by default), `keep_whole` (never
  cut down when a view looks into a building) or `always_low` (always down to the plinth
  then, iteration 19; a type cannot say both) and a `finish` (`brick`); its `side` is where
  the Wall tool puts its walls. A wall's own values win over its type's, its type's over
  its layer rule's: a wall may say `keep_whole` or `always_low` itself, yes or no. When it
  ends up both, what the wall itself says wins over its type's; said both by the wall, it
  is never cut down, with a build warning. Its volumes, and the lintels and sills of its
  openings, say its `type`, `keep_whole`, `always_low`, `finish` and the faces the finish
  shows on (`finish_on`: `both`, or `left` or `right` of its line); its style the type's
  colour and opacity. In 3D the bricks are drawn on those faces of its line, on the
  lintels and sills over them too; with `both` on all its sides, its ends too. An unknown
  type is a build warning, and the rule's values are used.
- **Up to the floor above**: `to_storey: true` makes a wall reach the floor above from its
  `base_z`: the floor's `height` in the manifest, or the gap to the next floor up. A top
  floor that says neither keeps the wall's `height`, with a build warning. The map's page
  edits the floors' names, elevations, storey heights and slabs as a table (*Floors*), each
  height showing what it is when the floor does not say.
- **Slabs and ceilings** (iteration 19): a building's floor lies on a slab under the
  floor's level, `slab` metres thick (0.25 when the floor does not say; 0, none), a
  millimetre above the ground around it. Its ceiling is under the slab of the floor above,
  or as high as the storey on the top floor or when the storey says less; the scene says
  both in `floor.slab` and `floor.ceiling`. A room may have a false ceiling lower than the
  building's, `ceiling` metres above its floor. In 3D a ceiling is seen from below only.
- **Walls that meet**: see [below](#walls-that-meet).
- **Rooms** are zones of type `room`, with their `use` (`office`, `storage`, any word),
  `number` (`1.03`) and `building`. They give `zone.entered` and `zone.exited` like any
  zone and views filter on them, but are drawn as an outline (and, in 3D, under their
  false `ceiling`, if they have one). Zones of use lie across them
  (an `agv` zone through several rooms) without the check's `zones-overlap`, which
  compares rooms with rooms only.
- **Rooms from the walls**: a building's rooms are the spaces the floor's walls leave inside
  it, its walls joined as the build joins them, parted where a room separation runs (a
  line of the `separation` generator: an open space's areas, where no wall stands). A space
  under 0.5 m² is no room (a shaft, the gap of a double wall). A room worked out again
  keeps the id, name, number and use of the room it overlaps most, when that is more than
  half of either; new ones are numbered after the building's last (`1.04`, the building's
  number and the next) in reading order (by their centres: from the top of the plan down,
  then from left to right), its id `room-<number>-04` (with `-2` after it when a zone of
  another published map has that id: zone ids are unique across maps). The building's floor
  goes along its walls' outer faces. The editor works them out after each change to the
  walls, and agents with `building_rooms`; `POST /api/maps/{slug}/draft/floors/{floor}/rooms`
  answers for the features it is sent, storing nothing. The presets `buildings` and
  `room-separations` draw the building and its separations. When the building's number
  changes, its rooms are numbered after it again (`1.03` becomes `2.03`); a number written
  otherwise stays.
- **A room's label** is its number and name (`1.02 Offices`), or either alone. Its volume
  says it in `label`, and where it goes in `label_at`: the point furthest inside the room
  (its pole of inaccessibility, within 5 cm), which the editor's preview finds the same way
  (`floormesh.mapping.labels`, `contracts/editing/labels.json`). Views and the editor show
  it while the room is wide enough on screen to hold it; `render_floor` writes it too. In 3D
  it stands half a metre above the floor, hidden behind the walls between it and the camera
  as they stand, cut down or not (iteration 19).
- **Zones of use from a union**: rooms, floors, buildings and zones, of one building or
  several, united into a copy as zones of a use (`agv`, `walkway` for people, `robot`, any
  type): the walls between them are bridged up to `gap` thick (0.5 m), so that offices side
  by side make one zone; pieces that stay apart make a zone each (`AGV 1`, `AGV 2`), the
  largest first; holes stay. The zones are copies and do not follow the areas afterwards.
  `POST /api/maps/{slug}/draft/floors/{floor}/union` answers with the zones, without ids,
  storing nothing; agents use `zone_from_union`.
- **Areas outside the walls** (a courtyard, a yard, a dock, a lawn) are floors drawn
  freely, of the preset `outdoor` or `lawn`: their `use` colours them (a `lawn` green, with
  grass drawn over it: the style's `pattern: grass`), their own `color` first, and their
  `building` makes them the building's. They keep their `name`; a floor with neither a use
  nor a building keeps none, as before. They are no rooms and give no zone events.

### Walls that meet

A floor's walls of a building, and those marked `join: true` (a fence, a wall of no
building), meet one another wherever they touch, whatever their layers: two buildings
side by side share their wall (`floormesh.mapping.walls`). Only the walls of the floor's
sketch meet: those of a drawing's own sources (an SVG's, a DXF's) are built as before.
Their lines are noded where one ends on another (within 0.1 mm), where two cross and where
they share an end, and each run between two nodes is a volume of its own:

- at an L the faces meet in a mitre, bevelled past four thicknesses; at a T or an X the
  runs share the node; a wall changing thickness steps square;
- **the taller wall owns a corner, then the thicker**: it turns the corner whole, and a
  partition stops at an outer wall's face;
- walls drawn on one another, or ending inside another's thickness, leave no overlap: the
  taller, then the thicker, then the first drawn keeps the place, with a build warning for
  a wall left with nothing.

A wall's first run keeps its id, the next ones are `<id>:r2`, `<id>:r3`... (a door cuts
them as any wall: `<id>:r2:2`). Each says its `wall`, its `line` (the run on the wall's
line) and its `building`. Walls with neither `building` nor `join` are built as before,
each on its own.

### Places

A zone with a `level` is a **place** ([ADR-0025](adr/0025-places-and-shop-floor-devices.md)):
a department, a work centre, a work unit. The level is a free label, lower
case (`department`, `work_centre`, `work_unit` follow ISA-95), from the rule
(`params: {level: department}`) or the shape's own (`data-level`, the
editor's properties). Places nest:

- a place inside another is its child: the smallest place of the floor that
  holds it (99% of its area) is its parent, so drawing work centres inside a
  department is enough;
- a zone's own `parent` (`data-parent`) names its parent instead: for places
  that overlap, or a plain zone (a danger area) that belongs to a place.

The build writes each zone's parent into the scene (`properties.parent`) and
warns about a parent that is not a zone of the floor, a cycle, or a place more
than 6 deep, which then have no parent; a place reaching outside the parent it
names keeps it, with a warning. The zone engine is unchanged: an entity in a
work centre is in its department too.

### Walkways and amenities

Where people walk ([ADR-0028](adr/0028-walking-routes.md)) is drawn with
zones: `walkway` for aisles and walkways, `amenity` for the places they walk
to, with what each is for (`amenity: toilet`, `coffee`, `break_area`, `exit`,
`muster_point`, or another name; the editor suggests them). A floor with
walkways is walkable on them and its amenities; one without, wherever it has
floor. Walls, racks, benches and sills (what the scene extrudes from below
1.8 m) are kept 0.4 m away from; doors, gates and sectional doors are walked
through, windows are not. Walkways raise no `zone.entered` / `zone.exited`
events.

Simulated people walk these routes. The walkable area is laid on a 0.25 m
grid, and its cells are joined into rectangles. A route is searched through
the openings between them and pulled taut, so it runs straight and turns at
corners, never cutting one. It keeps a body's width (a cell) from walls,
racks and the walkways' edges, and squeezes through a narrower door only when
going round would be much longer ([ADR-0029](adr/0029-routes-on-a-mesh-of-rectangles.md)).
A route across a 200 m by 100 m warehouse takes about 15 ms. The draft check warns about walkable parts nothing connects
(`walkways-apart`) and amenities nobody can get into or reach
(`amenity-unreachable`).

The routes are served for each published floor, kept by map version:

| Endpoint                                                                  | Needs                     | What                                                         |
| ------------------------------------------------------------------------- | ------------------------- | ------------------------------------------------------------ |
| `GET /api/maps/{map}/floors/{floor}/navigation`                           | `read` (`?version=draft`: `write`) | Its walkways, amenities (`centre`: where people go) and islands; its stairs, ramps and elevators (`verticals`), and who of the map's profiles takes them (`refused`: why not) |
| `GET /api/maps/{map}/floors/{floor}/route?from=x,y&to=x,y&profile=…`      | `read` (`?version=draft`: `write`) | The route: a point at each turn, and its length; 404 when there is none |
| `GET /api/views/{view}/floors/{floor}/navigation`, `…/route?from=…&to=…&profile=…` | `read` on the view | The same, on the view's published floors                     |
| `GET /api/maps/{map}/route?from=F1:x,y&to=F0:x,y&avoid=…&profile=…`       | `read` (`?version=draft`: `write`) | The journey between two points of the map's floors; 404 when there is none |
| `GET /api/views/{view}/route?from=…&to=…&avoid=…&profile=…`               | `read` on the view        | The same, by the view's floors only                          |

`POST /api/mapping/route` (`{scene, start, goal}`, signed in) works a route
out on any floor scene, for the editor to try a draft before it is published.
Where people are walking to is not published: views show walkways and
amenities (they are zones), never someone's route.

Between floors, the way is a **journey**
([ADR-0065](adr/0065-journeys-between-floors.md)): the floors' grids joined by their
stairs, ramps and elevators ([below](#stairs-ramps-and-elevators)), which one gets on and
off at their landings: where one steps on a stairs or a ramp and off it, and 30 cm in front
of an elevator's landing doors. A journey is the quickest way, people walking 1.2 m/s,
going up stairs 0.5 m/s along their line and down 0.6 m/s, taking 20 % longer on a ramp
than on as much floor, and waiting 30 s for an elevator that then goes 1 m/s. It is a list
of legs, each a walk on a floor (`walk`: its `floor`, `points`, `length` in metres and
`seconds`) or a stairs, a ramp or an elevator taken (`stairs`, `ramp`, `elevator`: its
`vertical`, the `floor` one gets on at and the one one gets off at, `to`, its `points`
along its line the way it is taken, with where its flights or runs start and end, or
an elevator's: where one waits, its car, where one gets out; `z`, how high each point
is above the floor one gets on at, below it going down; `length` and `seconds`; an
elevator's `capacity`, how many people its car carries as the map says), with
the journey's `length` (metres walked, on floors, stairs and ramps) and `seconds`. `avoid=stairs` leaves out stairs and ramps steeper than 8 % (not for a
wheelchair), `avoid=elevators` elevators; both may be given. One walks to a landing only to
take its stairs or elevator. On one floor, a journey is the floor's route.

The search is Dijkstra's over the landings, with the walks between them first guessed by
one search over a floor from each point, then worked out as routes where the quickest
journey found goes, until every walk on it is one. On three floors of 200 m by 100 m of
racks, with 20 stairs and 4 elevators, a journey takes 7 to 13 ms. Guesses are close, not
exact: one journey in ten there was about 1 % slower than the quickest, 3 % at worst.

Connectors get the same routes as `context.navigation` (`path(floor, start,
goal, profile)`, `amenities(floor, kind)`, `journey(start, goal, avoid, floors, profile)` between
`FloorPoint`s, and `nearest(start, kind, avoid, floors)`, the amenity of a kind
people get to the quickest, with the journey there, in one search): the
simulator walks its people with them, to the nearest muster point by the way
there in an evacuation, never by elevator.

### Profiles

How people and vehicles get about a map is their **profile**
([ADR-0066](adr/0066-movement-profiles.md)). Two are built in: `person`, who walks, and
`wheelchair`, who takes no stairs and no ramp steeper than 8 % (what `avoid: [stairs]`
always meant). A map adds its vehicles in its manifest (`profiles`), and one of a built-in
id is its version of it:

| Field             | People                          | Vehicles                              |
| ----------------- | ------------------------------- | ------------------------------------- |
| `kind`            | `person`                        | `vehicle` (the default)               |
| `speed`           | metres a second (1.2)           | metres a second (1.0)                 |
| `max_slope`       | the steepest ramp (any)         | the steepest ramp, a fraction (0.05)  |
| `stairs`          | whether they take stairs (true) | never                                 |
| `width`, `length` | —                               | metres, required                      |
| `clearance`       | —                               | its margin on each side, metres (0.1) |
| `lanes`           | — (walkways and amenities)      | the types of zone it goes on (`agv`)  |

A person's profile that gives `width`, `length`, `clearance` or `lanes` is refused: people
walk where people walk, on walkways and to amenities. People keep 0.4 m from walls and
racks; a vehicle half its width and its margin. A vehicle goes on zones of its lanes where
a floor has some, and wherever there is floor where it has none. Between floors:

- **stairs** are for people whose profile takes them;
- **a ramp** for whoever climbs as steep (its `slope`), and for a vehicle as wide as it and
  its margins;
- **an elevator** `for: people` takes people, `goods` vehicles, `both` either; a vehicle gets
  in when its length and width with its margins fit the car, and its width with them its
  door.

Routes and journeys are someone's or something's: `profile` (`person` unless it says) on
the map's and the view's routes and journeys, and in `context.navigation`. A journey says
whose it is (`profile`). People share one grid a floor; each vehicle a map has has its own,
made when the map is published, on its lanes, `reach` from walls and racks, through the
doors, gates and sectional doors it fits through: its middle crosses them as far from
their sides as half its width and its margin. A vehicle goes its `speed` on floors and up
and down ramps (20 % longer, as people), and its journeys take the stairs never, the ramps
and elevators it takes. `profile=wheelchair` is `avoid=stairs`; a profile the map does not
have is a 404 that says which it has. On the bench's three floors of 200 m by 100 m of
racks, an AGV 0.8 m wide by elevators with doors 1.2 m wide: its grids take 0.4 s to make
when the map is published, and a journey 5 to 12 ms.

### Privacy zones

A zone with `people: hidden` (the editor's **People inside**) is a privacy
zone: a toilet, a changing room. A person in it is **nowhere**: no view shows
or counts them, the history keeps no position of them and their replays drop
them until they come out (heatmaps and analyses see nothing of it), and
entering or leaving it raises no event. They are still in the zones around it
(a department's head count), and leave them when they come out. Vehicles and
other entities in it are shown as anywhere else.

### Doors, gates and windows

Openings (`door`, `gate`, `sectional-door`, `window`,
[ADR-0022](adr/0022-procedural-models-and-openings.md)) are drawn where they
stand in a wall: a line from one jamb to the other, or a point with its
`width` and `rotation` (degrees). Its front is on the right of the line, and
swinging leaves open towards it. The builder then **cuts the walls** they
cross: the pieces beside the opening keep the wall's id (the others get `:2`,
`:3`...), and the wall above stays as a volume of kind `lintel`
(`<opening>:lintel`), under a window as one of kind `sill`. Cables are routed
through doorways, under their lintels. A door, sectional door or window in no
wall is a build warning; a gate may stand alone.

An opening on a building's wall names it in **`wall`** ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)):
it is placed on the wall's axis, within one of its straight segments, at its kind's standard
widths (doors 0.8, 0.9, 1, 1.2 and 1.6 m; gates and sectional doors 3, 4 and 5; windows 0.6
to 1.8 every 0.2), and its `depth` spans a wall thicker than 55 cm. When the wall moves,
stretches or turns, the opening keeps its distance from its segment's start, its distance
from the line and its front, within the segment (`floormesh.editing.openings`, with the
editor's engine on `contracts/editing/openings.json`); when the wall goes, its openings go
with it, through MCP (`edit_features`) as in the editor.

Once published, each opening is also a **live entity** of source `map`, with
its id and kind (`door`, `gate`, `sectional_door`, `window`). Its `sources`
link the devices its state comes from, by role (an opening contact, a piston
or motor, what commands it): as text,
`sources: "contact:GATE-CONTACT, actuator:GATE-PISTON, command:GATE-RX"`. Its
status (`open`, `closed`, `partial`, `opening`, `closing`, `forced`, `fault`,
`offline`), its attributes and its `door.*` events are described in
[openings.md](openings.md).

In the demo plant, the loading bay (`bay-1`, a sectional door in the east
wall) and the yard gate (`gate-west`, sliding, at the west entrance) are
motorised: the simulator's `doors` open and close them, sometimes they get
stuck (`fault`) or are opened by hand (`forced`). The office has a door and
two windows. The **Building** view shows them in 3D with their devices.

Door blocks of a DXF drawing become openings too: name their layers in the
source's `blocks_as_points`, and those block references are kept whole as
points, centred on their insertion line with their `rotation` and `width` (a
mirrored block puts the hinges on the right). A `blocks` rule with `action:
point` does the same by block name ([below](#what-a-drawing-leaves-out)).

```yaml
sources:
  - file: maps/a1-structure.dxf
    blocks_as_points: ["(?i)^a-door$"]
layer_rules:
  - match: "(?i)^a-door$"
    generator: door
```

Shapes can override some parameters themselves: an SVG element with
`data-height="6"` on a wall layer makes that wall 6 m high, and a zone's own
`type` wins over the one its rule captured. A shape can also name its
generator (`generator` in a sketch, `data-generator` in SVG): it then bypasses
the layer rules. The rule's parameters still apply if the layer's rule names
the same generator; otherwise the generator's defaults do. Primitive ids come
from the element's `data-id` (or `id`) when it is a valid identifier, and
otherwise from the layer name and a counter. Give zones a `data-id`, because
views filter by zone id (`zones: [picking-area]`).

Third-party generators and importers register through the
`floormesh.generators` and `floormesh.importers` entry points, like connectors
([connectors.md](connectors.md)).

### Stairs, ramps and elevators

Stairs, ramps and elevators join a floor to the floors above it
([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md); the demo's office building,
`demo-offices`, has U-shaped stairs and an elevator, and a ramp up from the street to its
grounds, [examples](../examples/README.md)).
Each is drawn once, in the sketch of the floor it starts from:

- **stairs** (`stairs`) and **ramps** (`ramp`) by their walking line, `width` wide (1.2 m,
  a ramp 1.5 m), on its axis or to its `left` or `right` (`side`, as a wall's);
- an **elevator** (`elevator`) by its shaft's outline.

`to` names the floor it reaches, the next floor up when it does not say. An elevator's
`serves` lists the floors one gets on or off at: all it joins unless it says, and one it
passes by is gone through. Each is drawn as the area it takes up, on its floor, with `to`,
`floors` (those it joins, from its own up) and an elevator's `serves`.

```json
{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[2, 2], [7.32, 2]]},
 "properties": {"layer": "stairs", "generator": "stairs", "id": "st1", "to": "F1"}}
```

Stairs climb from their floor's elevation to that of the floor they reach, along their
axis: the line drawn, or that line moved half the width when it is drawn along an edge.
Each corner of the axis is a landing, as deep along both its segments as the corner needs
(the square the width makes, at a right angle); a segment too short for a tread once its
landings are taken (24 cm) is a landing all along, as the middle of a U. The other segments
are flights. The fewest risers no higher than `riser_max` (0.18 m) climb the rise, and the
treads share the flights' length, all of one depth, as long as twice a riser and a tread
make 0.60 to 0.66 m (Blondel's rule): a longer line takes a riser more, a shorter one is
too steep. With 3.5 m to climb, a straight line of 5.32 m makes 20 risers of 0.175 m and
treads of 0.28 m. The stairs say so in their `risers`, `riser`, `going` and `rise`, their
`flights` (each from its first riser's foot to its last, on the axis, with its `risers`
and the height it starts at, `base`), their `landings` (outlines with their height, `z`),
their `ends` (where one steps on and off) and whether they are `steep`, with the `length`
of line that would fit. The editor's engine works them out the same way
(`contracts/editing/stairs.json`).

A ramp is worked out the same way along its axis: its corners, and its segments too short
to slope (24 cm once the corners' landings are taken), are level landings, the rest climbs at
one slope, its `slope`, with its `runs` (each from where it starts climbing to where it
stops, with the heights it climbs from and to, `base` and `top`), its `landings` and its
`ends`. A ramp steeper than `max_slope`, 8 % for people unless it says (a vehicles' ramp),
is `steep`, with the `length` of line that would do (`contracts/editing/ramps.json`).

An elevator has its walls on every floor it joins, inside its outline, `wall` thick (0.2 m)
and as high as the storey (3 m when the manifest does not say), unless it says `walls:
false` (a shaft the building's walls close already); they are walls as the others are, cut
down in 3D. On every floor it serves, its landing door, two leaves sliding apart,
`door_width` wide (0.9 m) and `door_height` high (2.1 m), stands in the middle of its side
`door` (its sides are numbered from the outline's first point: 0, 1, 2...), its front
outside the shaft, and cuts the wall as any door does. Its id says its floor
(`lift:door:F1`): a landing door is a live opening, an entity of its id. Its walls and doors,
as its voids, say the floor it is drawn on (`from`). `doors` says another side for some
floors, or none: `doors: "F1:2, F2:none"`.

An elevator is `for` people, goods or `both` (the default), and its car carries
`capacity` people a ride: one each 0.2 m² of its floor when it does not say, its floor
being the shaft's inside, 5 cm in from its walls. Both are on its primitive and its voids
on the floors above. A car takes
one vehicle a ride, one that gets in ([Profiles](#profiles)).

Its car is an entity a connector reports, kind `elevator`, with the shaft's id
(`attributes.elevator`), on any floor the shaft joins and `z` above it, and how open its
doors are (`doors`, 0 to 1). The server puts it on the floor it is at (the highest it serves
at or below the car), in the middle of the shaft, facing out of its landing door, and says
how big it is, from the shaft (`car`: `size`, `plan`, `door`, `leaf`, and `level`, the floor
it is level with). The landing door of that floor opens with the car's doors; the others
stay closed ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)).

Who rides a car ([ADR-0068](adr/0068-who-rides-a-car.md)): an entity other than a car (a
person, a vehicle, a tagged thing) whose source says where it is on a floor and not how
high (`z` 0: a VDA 5050 vehicle, a tag located in 2D) gets in a car inside its footprint,
on the floor the car is level with, and is in it while it stays inside, on whatever floor
its source says. Each time its source says where it is, the server puts it on the car's
floor and at its height, so that views, the history and replays see it go up or down, and
gives it the attribute `riding` (the car's id) and `riding_in` (`car`); out of the car, it
is where its source says again. In a shaft no car is reported for, it only rides the shaft
(`riding`: its id, `riding_in`: `shaft`): a vehicle that goes from one floor's map to
another's there is on the first floor and then on the other, and clients take it up the
shaft between the two. One whose source ever says
it is above its floor (a simulated person on the stairs, a 3D locating system) rides
nothing: the server never undoes its height. Likewise on stairs or a ramp (iteration 21):
one that says no height, inside its footprint on the floor it is drawn on, or on the floor
it reaches where that floor has no floor of its own (its hole, or past its edge), is put
on the floor it is drawn on, as high as its flights or runs are there along its axis. A
vehicle's map is often the floor it left until it is off a ramp: it goes up and down the
ramp rather than floating over it and jumping at an end.

The build reads every floor's sketch before it builds any floor:

- every floor above the one a stairs starts from, up to the one it reaches, has its floors
  cut where it goes through, the larger piece keeping its id, and a `void` there: its
  outline, nothing to stand on, which the checks count as floor;
- every floor it goes on above has its building's ceiling, and its rooms' false ceilings,
  cut there. What is left is their `ceiling_parts` (`[{shape, holes}]`), which clients draw
  instead of the outline.

Stairs that reach no floor above, or name a floor that is not above, stay on their floor
(`unreached` says why), as do stairs from a drawing: only sketches join floors. Where one
steps on stairs or a ramp, 30 cm before its foot, is their `step_on`; where one steps off,
30 cm past its top, is the `step_off` of the void on the floor it reaches.

Walking routes do not cross stairs, ramps or elevators' shafts: their areas, and the voids
they leave above, are off the walkable area, walkways or not, but nothing is kept 0.4 m
away from them as from walls, so that one reaches where one steps on and off them. Journeys
between floors take them ([above](#walkways-and-amenities)).

In 2D they are drawn as plans show them, cut 1.2 m above each floor. On the floor stairs
start from: their risers up to the cut, a break line there, and an arrow from a dot at their
foot up to it; on the floor they reach, over their void, the risers above the cut and the
arrow on to the top. Stairs lower than the cut all along are drawn whole where they start. A
ramp has an arrow along its axis from a dot at its foot, on the floor it starts from; an
elevator's shaft a cross from corner to corner, on every floor. Stairs and ramps say their
`width`, `side` and `axis` for that, and the void stairs leave on the floor they reach says
their `axis`, `width`, `flights`, `landings`, `risers`, `riser`, `going` and `rise`.

In 3D, stairs are drawn with their steps on a sloping slab between two stringers and a
handrail along each side, a ramp as a sloping slab with handrails (for people) or kerbs
(for vehicles: a `max_slope` above 8 %), their landings as slabs ([engine-3d.md](engine-3d.md)).

## Source formats

A walk through it all, from the upload to a map turned north up: [From a CAD plan to a
map](cad-plans.md).

- **SVG**: `path`, `rect`, `circle`, `ellipse`, `line`, `polyline`,
  `polygon`, with transforms, and curves approximated by polylines. `data-*`
  attributes become shape properties. Text and images are ignored. Files are
  parsed with protection against XML entity attacks.
- **DXF** (read with ezdxf, including damaged files where possible): lines,
  polylines, arcs, circles, ellipses, splines, hatches and points. Block
  references are expanded, arrays of them (MINSERT) copy by copy, and entities on
  layer `0` inside a block take the reference's layer. Curves are flattened
  within 1 cm. Text and dimensions are ignored. A source may ask to leave more
  out ([above](#what-a-drawing-leaves-out)).
- **DWG**: converted to DXF by an external program on the server, either
  LibreDWG's `dwg2dxf` or the ODA File Converter (`ODAFileConverter`), found on
  the `PATH` or at `FLOORMESH_DWG_CONVERTER`. Neither ships with FloorMesh. Without
  one, uploading a DWG fails with a message saying what to install.
- **GeoJSON** (`.geojson`): sketches ([below](#sketches)). Coordinates are
  site metres, so `units`, `offset`, `rotation` and `calibration` do not apply.
  Files from other tools are accepted if they only add `bbox`, a collection
  `name` or feature `id`s; a `crs` is refused, since sketches are never
  geographic.
- **IFC (BIM)**: not supported yet. An importer plugin can add it.

## Output

`FloorScene` (`contracts/floormesh.schema.json#/$defs/FloorScene`): the floor
(its id, name, elevation and storey `height`: the manifest's, else the gap to the floor
above, `null` for a top floor that does not say), its bounds, and primitives sorted by
stacking order, with coordinates at millimetre precision. `scene.glb` bakes filled polygons and extrusions with
vertex colours, in glTF's y-up convention. Outlines and lines are left to
clients. A build is identified by a hash of the manifest, the source files and
the pipeline (FloorMesh's version and pipeline revision, the importer and
generator plugins installed, with their versions). The scene cache is keyed by
that hash and the pipeline of the running server, so that after an upgrade a
published map's scenes are built again. The server does not wait for them to start: while
it builds them again in the background, one after another, it serves the scenes and zones
the earlier FloorMesh built, as long as they are of the same contract (`schema_version`);
each map is read again once built (zones, locations, routes). A draft is always served as
this FloorMesh builds it.

The server analyses, estimates and builds drawings in processes of their own, one at a
time by default, each within `FLOORMESH_BUILD_TIMEOUT` and `FLOORMESH_BUILD_MEMORY_MB`
([ADR-0061](adr/0061-map-jobs-in-processes.md), [deploy.md](deploy.md)): a drawing that
takes too long or too much is refused with an error saying which, and the live views go
on meanwhile. Each job's log line (`map job`) tells where its time went. Those who ask for
the same build while it runs (a check, a build and a publication of the same draft) wait
for the same job, and no database transaction stays open while a drawing builds: a draft
saved again meanwhile is not published, and publishing it again builds what it is now
(`409 Conflict`, "the draft changed while it was built"). Each build's report is stored
with its scenes (each floor's zones, primitives by kind, warnings and what checks find), so
that a build is done once: publishing a draft checked as it is, the editor's floor of a
draft built whole, a published map's scenes, all come from the build already done.

## In the web client

`/maps` lists the maps you can read, found by title or address and sorted by
title or by the last change: where each stands (published, and on which floors;
a draft in progress), who sees it and what you may do with it.

**New map** (`/maps/new`, also from the home page) asks three things on one page:

1. **What it is called**: the title, and the address in URLs made from it
   (`Warehouse North` → `/maps/warehouse-north`, a number added when another map has
   it), which **change** lets you write yourself; and who sees it: only those given
   access, or everyone signed in. Public visibility is set on the map's page, once
   there is something to show.
2. **How to start**:
   - **Draw it**: a ground floor of the width and depth given (50 × 30 m unless
     changed), its rectangle in its sketch, the default layer rules; the editor opens
     on it. More floors are added later.
   - **From a CAD drawing**: a DXF or DWG is uploaded to the draft and the import
     assistant opens on it, already read, for the ground floor; an SVG becomes one of
     the draft's files, for a manifest to start from on the map's page.
   - **Ask the agent**, where the instance runs it ([agent.md](agent.md)): the map's
     page opens with the agent's panel.
3. The button says what happens: **Create and draw**, **Create and import the
   drawing**, **Create and ask the agent**.

The ground floor's id is the map's address followed by `-g` (`warehouse-north-g`):
floor ids are unique across published maps, so that a view can show several.

**A map's page** says first where the map stands, in words (published, on how many
floors; a draft in progress), the views that show it (those you cannot read counted), and,
with `write` access, what to do now: **Publish** (after the checks), **Preview the draft**,
**Discard the draft**. Then:

- **Floors**, from the lowest, each **opened in the editor**, given a drawing through the
  import assistant (**Import a drawing**), or taken away (×). **Add a floor** asks a name
  and an elevation, both proposed (right above the top floor); its id is the map's
  followed by a number, and it starts with a floor as large as the lowest one's, to draw on.
  Taking a floor away says what goes with it (what is drawn on it), what stays (its
  drawings, among the files) and the views that show it; the published version does not
  change until you publish. A map keeps one floor at least. Names, elevations, storey
  heights and slabs are changed in the table under the list. On a published map without a
  draft, **Add a floor** opens the draft first, in the same gesture.
- **Drawings and files**: a drawing uploaded goes in the draft under `maps/`, by its
  name; one of the same name is replaced after asking.
- **Preview**, **Settings** (the title; who sees it: only those given access, everyone
  signed in, or public, which is as everyone signed in and, without signing in, only through
  a public view that shows the map) and **Versions**.
- **Advanced**, closed: the site manifest as YAML, the layer rules, building the draft and
  its report.

With `write` access the page previews the draft as well as the published version. Upload
the drawings, start a manifest from them (one floor, the drawing units, the
default layer rules), adjust it as YAML (checked against
`contracts/documents.schema.json` while you type), build to preview, then
publish. Archived versions can be published again. Others keep seeing the
published version until you publish.

**Layer rules** can also be edited as a table under the manifest: order,
pattern, generator, and a form of the generator's parameters (from its JSON
Schema, `GET /api/mapping/generators`). While you type, the server tries the
rules on the floors' layers (`POST /api/mapping/layer-rules/test`, with RE2,
as builds use): each layer shows the rule it
gets, with the parameters and named groups, and layers that no rule matches
are flagged. Build reports count the shapes of each layer.

**The import assistant** (`/maps/{map}/import`, from a DXF or DWG file of the
draft) writes a drawing's source without YAML ([ADR-0057](adr/0057-real-drawings.md)), in
four numbered steps (the drawing; where it stands; what to keep; write and build), then
opens the floor in the editor or publishes the map, after the checks. What each action did,
or why it failed, is said under its button. It reads the drawing
([above](#telling-a-drawing-before-building-it)) and shows:

- its layers, the heaviest first, with their colour and state in CAD: keep or
  leave out each one, and what CAD hides with one box;
- the blocks placed in it: each becomes its lines, its footprint (racks,
  pallets), a point (doors) or nothing (forklifts, furniture);
- an outline of every layer's extent, to drag a crop across. Strays far away make
  a plant a dot in its drawing: a first, rough crop closes the view in on it, to
  drag a finer one or type its corners;
- the units, the drawing's origin on the site and its rotation, and how far to
  lighten it (lines joined, simplification in millimetres, the smallest size kept
  in centimetres).

**Estimate** imports the drawing with these choices and weighs the result against
what the editor draws fluidly today (25,000 primitives, 8 MB of scene). **Write to
the draft and build** puts the source on the chosen floor of the manifest (a new
one if needed; what the assistant does not manage, such as `blocks_as_points`,
stays), adds a last `passthrough` rule if no rule draws the layers left unnamed,
builds the draft and shows the floor. Opened again on the same file and floor, the
assistant starts from what it wrote. Drawings larger than the upload limit
(`FLOORMESH_MAX_UPLOAD_MB`, 100 MB by default) need it raised first.

**The map editor** (`/maps/{map}/edit/{floor}`, from the draft's floors) draws
on a floor's sketch over its drawings, which stay read only. Choose what to
draw as (floor, walls, buildings, racks, a zone type, fixtures, markings), then draw
rectangles, polygons and lines, walls with the Wall tool (a wall closed round is a
building), doors and windows on the walls, or place objects. Shapes snap to the
grid, to vertices and edges (of the sketch and of the drawings) and, with
Shift, to 45° directions. Select to move, rotate and edit vertices, and edit
the typed properties on the right. Every change can be undone. The sketch is
saved a moment after each change with the draft's ETag: if another editor
saved in between, the editor stops and offers to reload the draft or to
overwrite it. The server's preview of the floor, with its build warnings, is
refreshed after each save.

Clicking an element of the drawings (where the sketch has nothing) picks it,
Shift or a box picks several: **Hide** adds them to the floor's `suppress`,
**Convert to sketch** copies them into the sketch with their id, layer and
meaning (a zone's type and name, a wall's footprint and height, a rack's levels,
base and bays) and hides the originals, so that they can be edited, and
**Convert to** makes them walls (their axis or a face on the line, or from double lines:
two parallel lines 5 to 60 cm apart, a wall's faces, [ADR-0062](adr/0062-buildings-walls-and-rooms.md)),
zones, floors, racks, locations, doors, stairs and ramps (on a line, or filling a
rectangular outline: one flight, or two side by side) or elevators' shafts
([editor.md](editor.md#correcting-the-drawings)).
Undoing a conversion shows the originals again. The Layers panel lists hidden
elements, each with a restore button.

**Checks.** "Check the draft" (and publishing, which checks first) lists what
to fix, anchored to the ids involved: clicking an issue selects and shows
them, or opens the floor it is on. Errors stop publishing: a floor or zone id
another published map already uses, a location code given to two slots, a draft
that does not build. Warnings are
for the editor to judge: build warnings (tied to their layer), zones that
partly overlap (a zone inside another is fine), fixtures, racks and zones off
the floor, and sketch shapes built under another id because the drawings use
theirs. In 3D, as the manifest's `checks` say: fixtures inside a wall or a
rack (one on a wall's face, or on top of a rack, is fine), racks going into a
wall or into another rack, and less headroom than `min_headroom` under what
stands above the floor (a mezzanine, a lintel: gaps under 0.5 m are not
passages). Of buildings drawn by their walls ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)):
rooms with no door, gate or sectional door, nor opening into another room where no wall
parts them (`room-no-door`), rooms under 1 m² (`room-tiny`), walls drawn on other walls over
more than 0.5 m (`wall-overlap`; one drawn wholly on others is a build warning), doors and
windows within 10 cm of a corner along their wall (`opening-at-corner`), and buildings
their walls, doorways counted, do not close (`building-open`). And views that would lose
zones (`view-zone-gone`, iteration 19): a view showing only what is in zones the published
version has and the draft no longer has (a room split or merged gets new ids) would show
nothing of them; the warning names the zone of the same type covering most of it now, a
tenth at least (clicking selects it), to set in the view instead. Views you cannot read are
counted, never named. Views that would lose floors (`view-floor-gone`): a view showing a
floor the published version has and the draft no longer has stops showing it once the
draft is published, and a view that lists the floor is refused when saved until the floor
is taken out of its list; publishing stays free, and a rollback brings the floor back. Of stairs ([below](#stairs-ramps-and-elevators)): stairs too steep for
Blondel's rule, with the length of line that would fit (`stairs-steep`), and flights of more
than 15 risers in a row, or the stairs' own `max_risers` (`stairs-long`); ramps steeper than
their `max_slope`, with the length that would do (`ramp-steep`); stairs, ramps and elevators
that reach no floor above, and those of a drawing, which join no floor until converted
(`vertical-floor-missing`); where one steps on or off stairs or a
ramp off the floor or in a wall, a rack or any volume starting lower than 1.8 m
(`landing-blocked`);
and floors an elevator serves without a landing door, or with one opening onto no floor or
into something (`elevator-no-door`). Openings of the same id on two floors
(`opening-id-taken`): openings are entities by their ids, and only the first is. In a map
whose floors stairs, ramps or elevators join: a floor none of them joins to the ground
floor (`floor-unreachable`), and one from which the ground floor is reached by elevator
only, with no way out on foot as in an evacuation (`floor-no-way-out`). The ground floor
is the one at the elevation nearest 0: a basement is checked like the floors above. On a
map with vehicles ([Profiles](#profiles)): an elevator for goods, or for both, none of them
gets into, with each one's reason, and for one meant for people a hint to say `for: people`
(`elevator-too-small`); for each vehicle with lanes on some floor, a floor with its lanes no
ramp or elevator it takes joins to the ground floor (`floor-unreachable-by`, unless nothing
joins it at all); and a lane narrower somewhere than the widest vehicle going on it with
its margin on each side, told where it is narrowest and how narrow (`lane-too-narrow`;
lanes side by side count as one, bits under 0.1 m² are left out). In 3D, clicking an issue also moves the camera to it. The same
check is `POST /api/maps/{map}/draft/check`.

## Sketches

Besides uploaded drawings, a floor can have a **sketch**: what people draw in
the editor, stored as GeoJSON in site metres (`sketch/<floor>.geojson`) and
built by the same pipeline ([ADR-0016](adr/0016-non-destructive-editor.md)).
Each feature's `properties` give its `layer`, optionally its `generator` (which
then bypasses the layer rules), an `id`, a `name` and generator parameters
(`height`, `thickness`, `levels`, `type`...). Points with a `widget` are
fixtures, objects of the widget library placed on the map: the `fixture`
generator turns them into models of their widget, which clients draw with the
widget's icon. A widget unknown to the server gives a build warning, and
clients draw the generic one.

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "geometry": {
        "type": "Polygon",
        "coordinates": [
          [
            [26, 3],
            [34, 3],
            [34, 9],
            [26, 9],
            [26, 3]
          ]
        ]
      },
      "properties": {
        "layer": "zone:danger",
        "generator": "zone",
        "type": "danger",
        "id": "press-area"
      }
    }
  ]
}
```

The schema is `SketchDocument` in `contracts/documents.schema.json`.

To hide elements of a floor's drawings, list their primitive ids in the
floor's `suppress`. A suppressed id that no longer exists (the drawing changed)
gives a build warning. A floor is built in order: its drawings first (so their
ids never depend on the sketch), then what `suppress` hides goes, then the
sketch, which may reuse a hidden element's id. That is how an element
converted to the sketch keeps its id, and the views that filter on it keep
working. `suppress` never hides sketch shapes: delete them in the editor.

```yaml
floors:
  - id: A1
    sources:
      - file: maps/a1-structure.dxf
      - file: sketch/A1.geojson
    suppress: [a-wall-12]
```

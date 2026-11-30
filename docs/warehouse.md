# The warehouse

FloorMesh shows a warehouse as its people see it: the racks and the floor slots
where pallets go, each with its code, coloured by what the warehouse system says
they hold; the vehicles heading for them; and a search box for a code, an article
or a vehicle ([ADR-0040](adr/0040-storage-locations.md)). It keeps no stock of
its own: the warehouse system (a WMS, an ERP) is where stock is decided, and
FloorMesh shows what it tells.

This page puts the pieces together, from drawing the racks to finding an article.
Each step links to where it is described in full.

```mermaid
flowchart LR
  editor["Map editor<br/>racks, codes"] --> map["Published map"]
  map --> index["Storage locations<br/>(code, rack, bay, level)"]
  wms["Warehouse system"] -- "API · MQTT · webhook-in" --> states["Their state<br/>(occupancy, items)"]
  index --> view["A view with locations:<br/>cells coloured, windows, search"]
  states --> view
  vehicles["AGVs<br/>(target: a location)"] --> view
  view --> intranet["Intranet pages:<br/>&lt;floormesh-search&gt;, search"]
```

## 1. Draw the racks and their codes

A rack becomes a run of **bays**, **levels** and **slots** when its rule or its
shape says how: `bay_width`, `slots_per_bay`, `level_heights`, `double_sided`
([maps.md](maps.md#racks-with-bays)). Its slots are named by a **code pattern**
such as `{aisle:02}-{column:02}-{level:A}{slot?}`, which gives `03-07-B` or
`03-07-B2`; columns can count forward, from the end, or serpentine, odd on one side
of an aisle and even on the other ([maps.md](maps.md#location-codes)).

```yaml
# a layer rule of the site manifest: every rack of the layer, double-sided
layer_rules:
  - match: "^racks$"
    generator: rack
    params:
      levels: 6
      bay_width: 2.7
      slots_per_bay: 2
      double_sided: true
      code_pattern: "{aisle:02}{side:A}-{column:02}-{level:A}{slot}"
```

Aisles of racks are drawn a row at a time. In the map editor, **Series** repeats the
selected racks on a grid (1 × 12 with a step of 2.8 m makes twelve, 2.8 m apart, along
the hall's direction), and **Rack row** splits one rectangle into a row of racks with
aisles between them, each as deep as the rest leaves; the first keeps the rectangle's id
([editor.md](editor.md#copies-and-series)). An agent does the same with `arrange`
(`series`, `rack_row`; [mcp-tools.md](mcp-tools.md#arrange)). The copies keep every
property of the racks but their devices: bays, levels and code pattern.

In the map editor a rack's **Codes** show its front, level by level and side by
side. A click on a slot sets its code by hand, leaves it without a location (a
column in the way) or gives it back to the pattern; codes set by hand are kept by
position, so they survive any change of the pattern or the numbering. Codes given
twice are red there, and the draft's check reports them: a map with a code given
twice is not published.

Slots no rack draws (a loading bay, a staging area on the floor, a shelf) are drawn
by hand with the `location` generator, a point or an area with its `code`
([maps.md](maps.md#storage-locations)).

When the map is published, FloorMesh indexes its **storage locations**: each code
with its outline, its height, and, for a rack's slot, its bay, level, slot and
side. `GET /api/maps/{map}/locations` lists them (by prefix, by floor), for the
warehouse system to check its codes against the map's.

## 2. Tell their state

What the warehouse system says of a location is its **state**: its `occupancy`
(`empty`, `partial`, `full`, `blocked`), the `items` it holds (article,
description, quantity, unit, lot) and free attributes
([maps.md](maps.md#their-state)). A write replaces a location's state; one older
than the state kept is dropped, so late messages never undo newer ones. The
system tells it whichever way suits it:

| How                                                                   | Who may                                                  |
| --------------------------------------------------------------------- | -------------------------------------------------------- |
| `POST /api/maps/{map}/location-states`, up to 5,000 in a batch        | An API token with `locations:write` on the map           |
| MQTT, a subscription with a `location` target                         | The connector ([connectors.md](connectors.md#storage-locations-over-mqtt)) |
| `POST /api/connectors/{instance}/push/{path}`, a `location` route     | The accounts a `webhook-in` instance names ([connectors.md](connectors.md#webhook-in-inbound)) |

Only changes are events (`location.state`): they go to the views showing
locations as they come, and to the history, a row per location.

## 3. Show them

A view shows its floors' locations when its spec says `locations: true`
([views.md](views.md#view-definition)): a **Locations** switch in its toolbar
colours each cell by occupancy (empty green, partial amber, full red, blocked
grey, no state pale grey). In 3D each slot is a box at its level; in 2D a cell is a
column of slots. A click on a cell opens its window: its codes, the items and their
quantities, when it was so and who said it.

```yaml
id: warehouse
title: Warehouse – W1
maps: [demo-warehouse]
locations: true
search:
  entities: true
  locations: true
  articles: {} # the items of the locations' state; or ask the warehouse system:
  # articles: { integration: wms-find, param: q, result: codes }
privacy:
  persons: hidden
```

## 4. Find a code, an article, a vehicle

A view whose `search` offers them has a **Search** panel
([views.md](views.md#search)):

- a **code**, by its start: the location is ringed, brought into view, and its window
  opens;
- an **article**: every location holding it on the floor shown (**Show all**), from
  the items of their state, or from the warehouse system's own search through an
  [integration](integrations.md) when its state does not list items;
- a **vehicle** or anything else the view shows, as the view shows it: what it hides
  is not found.

An intranet page searches a view without its map with `<floormesh-search>`, and
commands a framed map with `search(query)`; what is found shows on the
`<floormesh-map>` next to it ([embedding.md](embedding.md#floormesh-search)).

## 5. Vehicles heading for a location

An attribute of type `location` in an entity's widget ([widgets.md](widgets.md))
names a storage location, such as an AGV's `target`. Its window lists it with **Show
on the map**, which goes to the floor that has it, rings its cell and opens its
window. Connectors set it as any other attribute.

## The demo's warehouse

`examples/sites/demo-plant/warehouse/` is a floor of ten double-sided rows of pallet
racks: 2,400 storage locations coded like `05A-07-B1` (aisle 5, side A, column 7,
level B, slot 1), docks and staging areas drawn by hand, and a charging zone. The
connector `sim-wh` plays the warehouse system: it fills the locations at first,
then puts away and picks a pallet every few seconds, and sends four AGVs to the
locations of its tasks (their `target`). The view **Warehouse – W1** shows it
(`/v/warehouse`); the example intranet opens it with `?map=warehouse`.

## Scale

A floor of 2,400 locations and one of 10,000 are measured by
`scripts/bench/locations.py`: the scene, a whole floor's state in batches, a
location's change reaching a client, and the browser drawing them
([performance.md](performance.md#the-storage-locations-bench)). At 10,000 the
scene is 156 KB (24 KB compressed): a rack is one primitive with its structure and
codes. A live view's first snapshot carries every state (2.5 MB of JSON), the
messages after it only what changed; a location written reaches live views in about
a tenth of a second, and 5,000 states in a request take under 2 seconds.

## Limits

- FloorMesh shows stock and keeps its history; it does not decide it: no put-away
  rules, no reservations, no inventory counts.
- A code is unique in a map, not across maps: the warehouse system names the map
  it writes to.
- A location's state says at most 100 items.
- An article's locations are shown on one floor at a time; those on the view's other
  floors are counted.

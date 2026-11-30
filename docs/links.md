# Links

Links are lines between entities ([ADR-0021](adr/0021-links.md)): the
**cables** people lay in a view (a switch to an access point, a fibre between
two cabinets), stored with the workspace and routed by the server, and the
**relations** that widgets derive from live attributes (the access point an
AGV is associated with, and those it could roam to). Both reach clients over
the WebSocket as `LiveLink`s, drawn by link widgets
([widgets.md](widgets.md#link-widgets)), and only while the view shows both
ends ([ws-protocol.md](../contracts/ws-protocol.md#links)).

## Relations

An entity widget says which entities its entities are related to, from their
attributes (`relations`, [widgets.md](widgets.md#relations)): the demo's AGVs
have `ap` (the access point they are associated with, a dashed blue line) and
`ap_candidates` (up to three others they hear, dotted grey). The server
derives the links every time the attributes change, and sends them in the same
message as the entity: a roaming AGV's line moves to its new access point in
the tick that says so. Relations join two entities of one floor, and people
only in views that show them in `full`.

## Containers

An entity may be inside another (`parent`: a switch in its cabinet, at most
four levels). Without a position of its own, it is where its container is: its
cables start from the cabinet and move with it, and a view presents it there.
Clients do not draw it; the container has a badge with how many it holds,
coloured by their worst severity (a switch `offline` is critical), and its
popup lists them. Moving such an entity means moving its container (`409`);
its status and attributes (its ports) change through the view like any
entity placed by hand. In a cabinet with slots, a device with
`attributes.slot` is drawn in 3D at its unit, and its cables start at that
height ([widgets.md](widgets.md#procedural-models)).

## Routes

The server computes every cable's route, from where its ends are:

- `straight`: from one end, through the waypoints, to the other.
- `auto`: each leg between waypoints is found on a graph of the floor: in
  cable trays first (`prefer: trays`), then along the outlines of walls, racks
  and columns widened by `clearance` (0.1 m), crossing open space (a door, an
  aisle) where it must, which costs more. `prefer: walls` ignores the trays'
  discount, `prefer: any` takes the shortest; `orthogonal` keeps right angles.
- Routes are rounded to the millimetre: the same inputs always give the same
  route. When an end moves (or its container), only the legs next to it are
  computed again, within half a second, and a `link.updated` event follows if
  the route changed.

## A link's window

A click on a cable or a relation selects it (its whole route shows) and opens
its window, which floats and can be kept or docked like an entity's:

- what it is: its kind (and whether it is a relation), its status and its
  length;
- **A** and **B**: each end's name and status, the port and the port's state
  (the end's `attributes.ports.<port>`, such as `status: down`), and a button
  that opens that end's window;
- a cable's name and attributes;
- **Edit route** for people with `links:edit`: the cable in the cable editor.

A link widget's `popup` template (`base.templates: { popup: popup.html }`)
replaces the summary; the ends stay below it. The template reads `{{id}}`,
`{{name}}`, `{{kind}}`, `{{origin}}`, `{{status}}`, `{{length}}` (metres, to
the decimetre), `{{attributes.…}}`, and for each end `{{a.label}}`, `{{a.id}}`,
`{{a.kind}}`, `{{a.status}}`, `{{a.port}}` and `{{a.port_state.…}}` (and
`b.…`). Like entities' templates it is Mustache, sanitized. A link's window is
not kept in a remembered layout.

## Laying and editing cables

In a live view, people with the team permission `links:edit` (demo user
`netadmin`) get **Cables** in the map's toolbar:

- **New cable**: click the first end, then the other; choose the id, the kind
  (`ethernet`, `fiber`...), what inside a container the cable ends at (the
  switch in a cabinet), the ports (listed from the ends' `attributes.ports`
  when they have some) and how it is routed (along trays and walls, or
  straight).
- Click a cable to change it: its kind, status, name and route. Its waypoints
  are handles on the map: click the cable to add one, drag them, Alt-click one
  to remove it. `Ctrl+Z` and `Ctrl+Y` undo and redo; the route is previewed
  as you edit, and **Save** sends the cable with its revision (someone
  else's change in between is refused: reload it).
- **Follow walls**: click the walls (or racks) to follow, in order, then
  **Follow them**: the route runs along their faces, the shorter way round.
- **Freeze route**: the route as it runs now becomes waypoints ("as built").
- **Remove**: an entity with cables cannot be removed until they are.

Cables inside trays show only the short pieces to the tray, until the cable
is selected, or traced from an entity selected (an AGV: its access point, the
cable, the switch, the uplink).

Nobody else edits cables: `links:edit` comes only from teams covering the
view (the demo's team **Network**), never from write access or being an
administrator, and share links never edit. A cable is listed, sent and found
through a view only when the view shows both its ends; the kinds its `links`
hide (`hide: [ethernet]`) are never sent either.

## Heights and floors

Routes are in 3D: an automatic route climbs to a tray where it leaves an end,
runs in it at the tray's height and comes down above the other end, and the
3D view draws it so. A cable between two floors rises (or drops) straight
where it leaves a floor, to the height of the next point above the other
floor: put a waypoint on each floor, one above the other, where the shaft is
(without them, it rises at the end it leaves from). The editor adds points on
the floor shown and shows only its points as handles. The riser is drawn when
the view shows both floors in 3D, and its length counts in the cable's, with
the floors' elevations.

## Reports and bills of materials

The side panel of a view with cables has **Cables**: every cable the view
shows, with its route's length, and the totals by kind, also with a 10 %
slack for service loops and terminations. A copper cable (`ethernet`,
`copper`, `cat…`) longer than 90 m, the limit of a permanent link
(ISO/IEC 11801, TIA-568), is flagged, and the built-in `generic-link` draws it
orange (state `too-long`). The same data downloads, for whoever reads the
view:

| Endpoint                                     | Content                                                                           |
| -------------------------------------------- | --------------------------------------------------------------------------------- |
| `GET /api/views/{view}/links/report`         | JSON: the cables and the materials                                                |
| `GET /api/views/{view}/links/report.csv`     | One row per cable: ends, ports, `length_m`, `with_slack_m`, `too_long`, `problem` |
| `GET /api/views/{view}/links/materials.csv`  | One row per kind: cables, `length_m`, `with_slack_m`                              |
| `GET /api/views/{view}/links/report.geojson` | The routes as `MultiLineString`s, in site metres                                  |

## In the demo

The `network` view of the demo plant shows it all: the switches `SW-A1` and
`SW-B1` inside cabinets `CAB-A` and `CAB-B` (the cabinets' badges count them),
two cable trays 3 m up along the hall (`trays` layer of the SVG layout), a
fibre between the switches and a copper cable from a switch port to each
access point (`examples/sites/demo-plant/links.yaml`), drawn by the
`ethernet-cable` and `fiber-cable` link widgets: red when a port is down
(`attributes.ports.<port>.status`), dashed red when the access point is
offline. Relations come from the AGV widget: each AGV's access point and the
others it hears. The `mqtt-links` connector announces routes computed again:
`docker compose exec mosquitto mosquitto_sub -v -t 'floormesh/demo-plant/links/#'`.

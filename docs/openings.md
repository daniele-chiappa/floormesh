# Doors, gates and windows

Doors, gates, sectional doors and windows are part of a map
([ADR-0022](adr/0022-procedural-models-and-openings.md)): shapes of its
sketch, versioned and published with it, that cut the walls they stand in.
Once a map is published, each of them is also a **live entity**. Its state
comes from the devices linked to it: an opening contact, a piston or a motor,
a radio receiver that commands it. Widgets, views, events and outbound
connectors then treat it like any other entity, and clients draw its leaves
as open as it is.

## Drawing them

An opening is a line from one jamb to the other, drawn left to right as seen
from its **front**. The front is on the right of the line, and swinging leaves
open towards it. An opening can also be a point with a `width` and a `rotation`
(degrees), for example a door block of a CAD drawing.

- **In the editor**, pick **Doors**, **Gates**, **Sectional doors** or
  **Windows** and draw with the line tool: the line snaps onto the wall
  ([editor.md](editor.md#doors-gates-and-windows)). **Flip** turns an opening
  round. The properties panel sets its size and its devices.
- **In a site directory**, give a layer the generator `door`, `gate`,
  `sectional-door` or `window`. The demo uses one layer, `openings`, and each
  element's `data-generator` says which of them it is. DXF door blocks become
  points ([maps.md](maps.md#doors-gates-and-windows)).

| Parameter | Meaning                                               | `door` | `gate` | `sectional-door` | `window` |
| --------- | ----------------------------------------------------- | ------ | ------ | ---------------- | -------- |
| `width`   | for points; a line's own length otherwise             | 0.9    | 4      | 4                | 1.2      |
| `height`  | of the opening, from its sill                         | 2.1    | 1.8    | 4                | 1.2      |
| `sill`    | how high it starts                                    | 0      | 0      | 0                | 1        |
| `leaves`  | one or two                                            | 1      | 1      | 1                | 2        |
| `hinge`   | where one leaf turns or slides from: `left`, `right`  | left   | left   | left             | left     |
| `motion`  | `swing`, `slide`, `roll` (up, from its top), `tilt`, `fold`, `pocket` | swing  | slide  | roll             | swing    |
| `panels`  | a leaf's panels: those that fold, a sectional door's sections | 4 folding, else 1 | 1 | 5        | 1        |
| `columns`, `rows` | a window's panes                              | 1      | 1      | 1                | 1        |
| `timeout` | seconds a command has to be carried out               | 30     | 30     | 30               | 30       |
| `sources` | its devices by role (below)                           | none   | none   | none             | none     |
| `depth`   | how deep it cuts across its wall (more than the wall) | 0.6    | 0.6    | 0.6              | 0.6      |
| `leaf`    | thickness of the leaves                               | 0.05   | 0.06   | 0.04             | 0.04     |
| `color`   | of the leaves; `frame`, of the frame                  | wood   | grey   | light grey       | glass    |

A shape's own values win over its rule's: `data-height="4"` on an SVG element,
a property in the editor.

A **folding** door (`fold`, [ADR-0062](adr/0062-buildings-walls-and-rooms.md)) folds its
panels like an accordion towards its hinge, or from its middle towards both jambs with two
leaves. A **pocket** door (`pocket`) slides into its wall beside its jamb: seen from above,
its pocket is a dashed outline in the wall, and the leaf fades into it. Two sliding
leaves, closed, stand a centimetre apart, so that they read as two. A window's
`columns` and `rows` are its panes: bars on its leaves in 3D, ticks across its line in 2D;
a sectional door's `panels` are its sections, grooves that roll up with it.

## The walls they cut

When a draft is built, each wall an opening stands in is cut:

- the pieces beside it are walls: the largest keeps the wall's id, the others
  get `:2`, `:3`...;
- the wall above it stays as a volume of kind `lintel` (`<opening>:lintel`),
  up to the wall's top;
- the wall below a window stays as a volume of kind `sill` (`<opening>:sill`).

The opening notes the walls it cuts and how much of its width they span
(`properties.walls`, and `properties.covered` in metres). **Check the draft** warns about a
door, sectional door or window that is in no wall (`opening-no-wall`). It also
warns about an opening wider than its wall there (`opening-too-wide`) and
about openings that overlap (`openings-overlap`). A gate may stand on its own,
in a fence or in a gap.

Cables are routed through doorways, under the lintels
([links.md](links.md#routes)). In 3D, lintels and sills are drawn, and each
opening has its frame and its leaves (glass for windows): a floor's openings are drawn as
instances of a box, a few objects a floor however many doors and windows it has
([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)). A plan is cut below
the lintels, so in 2D a door shows its gap in the wall. Its leaf is drawn
there, with the arc it sweeps, and a rolling door fades as it rolls up.

## Their devices

`sources` links the devices an opening's state comes from, each by its role.
It is a list of `{entity, role}`, or text such as
`contact:GATE-CONTACT, actuator:GATE-MOTOR, command:GATE-RX`.

| Role       | A device such as               | What it says (its attributes)                                    |
| ---------- | ------------------------------ | ---------------------------------------------------------------- |
| `contact`  | an opening contact             | `contact`: `open` or `closed` (or `open`: a boolean)             |
| `actuator` | a piston, a motor              | `position`: 0 closed to 1 open; `moving`: `opening` or `closing` |
| `command`  | a radio receiver, a controller | `command`: the last one, `open`, `close` or `stop`               |

Each role is optional. A door with only a contact is open or closed, and
a gate with a motor opens partly too. An opening with no devices has no
status.

The opening's entity (source `map`, the shape's id, kind `door`, `gate`,
`sectional_door` or `window`, standing at its centre) carries what the devices
say, **never their ids**:

| Attribute   | Meaning                                                                |
| ----------- | ---------------------------------------------------------------------- |
| `openness`  | 0 closed to 1 open: the actuator's position, or else 0 or 1 by contact |
| `percent`   | the same, 0 to 100                                                     |
| `moving`    | `opening`, `closing`, or nothing                                       |
| `commanded` | the last command                                                       |
| `contact`   | the contact's reading                                                  |
| `position`  | the actuator's reading                                                 |
| `width`     | its width, metres                                                      |
| `head`      | how high its top is (sill and height), metres                          |

Its **status** is the first of these that holds:

1. `offline`: a device linked to it is missing or offline;
2. `forced`: the contact says open while the actuator is closed and still, or,
   when something commands it, without a command to open (none yet, or a
   `close` it had carried out);
3. `fault`: a command to open or close not carried out within its `timeout`,
   or an actuator open while the contact says closed;
4. `opening`, `closing`: it moves;
5. `open` (from 98 %), `closed` (up to 2 %), `partial`.

An elevator's landing door with no devices of its own follows the elevator's car: as open
as the car's doors (`doors`) when the car is level with the door's floor, closed otherwise,
and without status while there is no car
([maps.md](maps.md#stairs-ramps-and-elevators)).

It moves when its actuator says so. An actuator that never says so is read
from how its position changes. A contact only says open or closed, and it
never makes an opening move. The state is derived on the server, so it is the
same for every client, and a view can show it without showing the devices.

## Events

Its changes publish `door.opened`, `door.closed`, `door.forced` and
`door.fault`, with `entity_id`, `kind`, `status` and `previous`. Widget events
use them. The example widgets open their popup when a door is forced, and it
stays open until the door closes. Outbound connectors publish them too. The
demo's `mqtt-doors` announces forced and stuck doors:

```yaml
- id: mqtt-doors
  type: mqtt-generic-out
  config:
    broker: { host: localhost, port: 1883 }
    events: [door.forced, door.fault]
    publications:
      - topic: "floormesh/demo-plant/doors/{event.entity_id}/{event.type}"
        payload:
          event: "{event.type}"
          door: "{event.entity_id}"
          kind: "{event.kind}"
          status: "{event.status}"
          previous: "{event.previous}"
          at: "{event.ts}"
```

## Connecting real devices

Devices are entities like any other, from any connector. With the demo's
`mqtt-in`, publish their readings on `floormesh/demo-plant/entities/{kind}/{id}`:

```bash
docker compose exec mosquitto mosquitto_pub -t floormesh/demo-plant/entities/contact/DOOR-7-CONTACT \
  -m '{"x": 12.1, "y": 27.4, "contact": "open"}'
docker compose exec mosquitto mosquitto_pub -t floormesh/demo-plant/entities/actuator/DOOR-7-PISTON \
  -m '{"x": 12.1, "y": 27.6, "position": 0.4, "moving": "opening"}'
# stopped: an explicit null clears `moving`
docker compose exec mosquitto mosquitto_pub -t floormesh/demo-plant/entities/actuator/DOOR-7-PISTON \
  -m '{"position": 0.4, "moving": null}'
```

Then name them in the opening's `sources` and publish the map. Other sources
need only map their readings onto the attributes above
([connectors.md](connectors.md)).

## Widgets and views

The example widgets `door`, `gate`, `sectional-door` and `window` match the
openings' kinds ([widgets.md](widgets.md#procedural-models)). Their states
colour the part `leaf`, which the map's leaves take (a window's glass; its frame and bars
keep their colour): blue while moving, orange at fault, red when forced. A status lamp at the top of the opening shows the
same colours. Their devices have widgets of their own: `door-contact` (kind
`contact`), `actuator` and `radio-receiver` (kind `receiver`).

Views filter openings, override their widgets and apply their permissions and
share links as for any entity ([views.md](views.md)). A view of doors only
(`filters: {kinds: [door, sectional_door]}`) shows how they are, while
their devices, being of other kinds, never reach it. The published map still
names the devices in its openings' `sources`, for whoever may read the map.

## In the demo

The loading bay (`bay-1`, a sectional door in the east wall) and the yard gate
(`gate-west`, sliding, at the west entrance) are motorised. The simulator's
`doors` ([connectors.md](connectors.md)) opens and closes them through their
receivers, pistons and contacts. Sometimes a door gets stuck (`fault`) or is
opened by hand (`forced`). The office has a door and two windows without
devices. The **Building** view shows them all in 3D with their devices.

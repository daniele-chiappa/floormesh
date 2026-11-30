# Entities placed and moved by hand

Some things on a site have no localization system, but where they are
matters: carts, bins, mobile barriers, a truck at a dock, a WiFi access point.
FloorMesh lets authorized people place and move them in a view, and everyone
else sees them move live, with their widget, states, zone events, history and
outbound connectors, like any other entity
([ADR-0017](adr/0017-manual-entities-and-dragging.md)).

## Who may move what

Four things must hold, and the server checks them all:

1. **The widget allows it.** `interaction` in `widget.yaml`
   ([widgets.md](widgets.md#moving-entities-by-hand)) says whether its
   entities can be dragged or turned, in which zone types and on which floors,
   on which grid, and whether people may add new ones. An entity's tags
   override it: `draggable` allows, `locked` forbids.
2. **The user holds `entities:move` on the view.** It is a team permission,
   like `persons:full`: write access does not give it, and neither does being
   an administrator. The demo's team `Operators` (user `operator`) has it on
   every view.
3. **The view shows the entity.** An entity the view filters out, on
   another floor, or a person, is not found. People are never moved by hand.
4. **Its source accepts positions from people.** Entities people create
   belong to the system source `manual`. A connector may accept positions for
   its own entities with `manual_positions: true`
   ([connectors.md](connectors.md)). Entities that connectors locate never move
   by hand: the next message would move them back.

Share-link visitors never move anything (they have no session), and never see
who moved an entity.

## In the web client

In a view where you may move things:

- drag an entity: the zones it may go in light up, a red ring marks places its
  widget does not allow, and a refused move slides back with the reason;
- a selected entity that can turn shows a round handle (15° steps with Shift);
- **Add** lists the widgets that allow it; the next click on the map places a
  new entity there (Esc cancels);
- the popup of an entity placed by hand offers **Lock**/**Unlock**, **Edit**
  (the attributes its widget declares) and **Delete**.

A cabinet's window shows its **front**: its units numbered from the top, each
device at its height and size (its `slot` and `units` attributes), those that
share a unit or do not fit in red, and those without a slot listed below. Drag
a device placed by hand to another unit, or use its ⇄ button to send it to a
unit of another cabinet of the view. The server refuses a unit already taken or
beyond the cabinet's last one, a locked device, and one from a connector. Its
cables follow: their ends are the device and its port.

The same works in 3D: the pointer moves the entity on the current floor, with
the same constraints, and a drag from empty space orbits the camera. What is
grabbed stays under the pointer, at the height it was grabbed (a cabinet by its
top moves as its top follows the pointer).

Everyone else sees the change as an ordinary update, within a tick.

## The API

All under the view, with the session cookie and the CSRF header:

| Endpoint                                        | Does                                                                                                                                                    |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /api/views/{view}/entities`               | `{widget, x, y, floor, theta?, id?, status?, attributes?}`: adds an entity of a widget with `interaction.create`; its kind is the widget's `match.kind` |
| `POST /api/views/{view}/entities/{id}/position` | `{x, y, floor?, theta?}`: moves it (`theta` in radians, for rotatable widgets); on the same floor it keeps its height (`z`)                             |
| `POST /api/views/{view}/entities/{id}/slot`     | `{container, slot}`: puts a device placed by hand in a unit of a cabinet the view shows (the same or another); 422 beyond its units, 409 on a taken one |
| `PATCH /api/views/{view}/entities/{id}`         | `{status?, attributes?, locked?}`: changes an entity placed by hand (attributes its widget declares; `null` removes one)                                |
| `DELETE /api/views/{view}/entities/{id}`        | Removes an entity placed by hand                                                                                                                        |

Responses carry the entity as the view shows it and its `revision` (also the
`ETag`). Send it back as `If-Match` to refuse a change if someone else changed
the entity in between (412). Moves from the web client go without it: of two
people moving the same thing, the last one wins. The server snaps positions to
the widget's grid and refuses (422) a floor the view does not show or the
widget does not allow, a place outside the floor, or outside the zone types the
widget allows. Too many changes in a short time get 429.

Entities moved by hand carry `moved_by` (a display name) and `moved_at`. The
audit log records every creation, move, change and deletion with its author.

## Persistence

Entities people create live in the database (`manual_entities`) and are
emitted again when the backend starts, before connectors. Positions people
give to entities of connectors with `manual_positions` are kept too, and given
back when the connector brings the entity back.

## The demo's network

The demo places two network cabinets (locked), six WiFi access points and two
carts (`examples/sites/demo-plant/entities.yaml`). The access points are 2.8 m
up (`z`), under the ceiling: their cables come down from the trays to them,
and the AGVs' lines go up to them in 3D. The simulator's `wifi`
section makes AGVs hear the access points where they are now: in the
**Network** view, drag an access point onto the AGVs' loop as `operator`, away
from the other access points, and the AGVs passing by roam to it (their popups
show `ap` and `ap_rssi`): they change only to an access point at least 6 dB
stronger than theirs. Moves by hand are announced on MQTT:

```sh
docker compose exec mosquitto mosquitto_sub -v -t 'floormesh/demo-plant/moves/#'
```

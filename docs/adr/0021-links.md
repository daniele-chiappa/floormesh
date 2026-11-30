# 0021. Links: physical cables in the database, relations derived from live attributes

- **Status:** accepted
- **Date:** 2026-09-27

## Context

A network map shows more than devices: the cables between cabinets, from a
switch to an access point, and which access point each AGV is associated with
(and the ones it could roam to). Cables have a route: straight between points
people put, or along trays and walls, found automatically. When someone drags
an access point ([ADR-0017](0017-manual-entities-and-dragging.md)), its cable
must follow. Associations change every few seconds with the live data. Both are
lines between two things on the map, and both must respect what a view shows:
a line must never reveal an entity the subscriber cannot see.

## Decision

- **Two kinds of link, one shape for clients.**
  - **Cables** (`origin: link`) are objects of their own, stored in a `links`
    table outside map versions. What is stored is the intent: the two ends,
    waypoints and a route policy. The server computes the geometry, and
    computes again the legs next to an end when it moves.
  - **Relations** (`origin: relation`) are derived by the server from live
    attributes, as an entity's widget says in its `relations` (for example
    `to: attributes.ap`). They are not stored.
  - Clients get both as `LiveLink`: its ends with their anchors, 3D segments
    with their floor, the length and a resolved widget. WebSocket v1 gains
    additive fields (`WsSnapshot.links`, `WsDelta.links`, `WsRemoved.links`):
    clients that ignore them keep working.
- **Ends are entities.** `LinkEndpoint` names an entity (a fixture is
  reserved for later) and optionally a port, a free string whose state lives
  in the entity's attributes. An entity may have a `parent` (a switch in its
  cabinet): without a position of its own, it is where its parent is, so links
  start from the cabinet and move with it.
- **The server routes.** `RoutePolicy` is `straight` (through the waypoints)
  or `auto`, which searches a graph built per floor on trays, walls, racks and
  columns widened by a clearance. Routes are deterministic (rounded to the
  millimetre). "Follow these walls" is an editor tool that writes waypoints on
  the walls' faces, not a stored constraint, since the ids of CAD walls change
  with the drawings. A route can be pinned: it becomes waypoints.
- **Trays are part of the map.** A tray is drawn in the sketch (layer
  `trays`, generator `tray`) with its width, depth and height, often about a
  metre under the ceiling; automatic routes prefer it. A cable climbs to it,
  runs in it and comes down above its other end; the parts inside carry the
  tray's id, and clients hide them, keeping only the short pieces to the
  tray, until the cable or one of its ends is selected: the tray stands for
  the cables inside, as on site.
- **Links are widgets.** `WidgetSpec.type: link` describes lines (`base.line`:
  colour, width in pixels or metres, dash, casing, arrows, flow) with states
  in a link's context (`status`, `length`, ports, `relation.*`). The built-in
  `generic-link` draws what has no widget.
- **Privacy on the server.** A link is sent to a session only when both its
  anchors are presented to that session, under the ids that session knows.
  People take part in relations only with `full` privacy. `ViewSpec.links`
  (`show`, `hide`) is applied by the server.
- **A team permission.** `links:edit`, like `entities:move`, comes only from
  teams covering the view. Neither write access nor being an administrator
  implies it. Links are edited through REST under the view, with `If-Match`;
  share links never edit.

## Alternatives considered

- **Cables in the map's sketch.** Every change would need publishing, and
  their ends are live entities, which the map knows nothing of.
- **Cables as entities of kind `link`.** An entity has one position: clients
  of v1 would draw a generic icon at it.
- **Routing in the client.** Every client would have to agree on the same
  route, and the server could not measure lengths or warn about them.
- **Relations computed in the client from attributes.** The client would need
  the ids of every candidate, visible or not.

## Consequences

- The live session keeps an index from anchors to links, to send or withdraw
  a link when one of its ends appears or disappears.
- Deleting an entity with cables is refused (409) until they are removed.
- Link lengths make cable reports and bills of materials possible; a copper
  link over 90 m is flagged.
- A cable between floors rises where it leaves a floor (a waypoint on each
  floor, one above the other, is a shaft); its length counts the riser with the
  floors' elevations, and clients draw it in 3D when both floors are shown.
- An entity inside a container is presented where the container is, so it is
  changed through a view like any other (a switch's status, its ports), and
  moved only with its container.

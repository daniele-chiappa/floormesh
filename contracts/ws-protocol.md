# FloorMesh WebSocket protocol, version 1

Live updates for one **view**, over a WebSocket at `/ws`. The server decides
everything a subscriber receives: the view's floors and filters, how people
appear, and the resolved look of every entity. Clients only draw what they are
sent ([ADR-0011](../docs/adr/0011-live-subscriptions.md)).

Messages are JSON text frames. Their schemas are in
[`floormesh.schema.json`](floormesh.schema.json): `WsSubscribe` for the client's
message and `WsMessage` for the server's, one of `WsSnapshot`, `WsDelta`,
`WsRemoved`, `WsEvent` and `WsError`, told apart by `type`. Coordinates and
times follow [ADR-0002](../docs/adr/0002-coordinate-system-and-units.md).

## Connection

```
client                                  server
  │── WebSocket handshake ─────────────▶│  (session cookie, if signed in)
  │── subscribe ───────────────────────▶│  within 10 s
  │◀──────────────────────── snapshot ──│  everything visible now
  │◀──────────── delta / removed / event│  at every tick with changes (100 ms)
  │                 ...                 │
  │◀─────────────────────────── error ──│  why the connection ends
  │◀──────────────────────────── close ─│  with the matching close code
```

1. Open `ws(s)://<host>/ws`.
2. Send one `subscribe` message within 10 seconds.
3. Receive a `snapshot`, then `delta`, `removed` and `event` messages (and
   `widgets`, followed by a new `snapshot`, when the widgets change).
4. The client sends nothing else. A second message is a protocol error. To
   watch another view, open another connection.

Every server message except `error` carries a `seq`: 1 for the first snapshot,
then one more with each message.

## Subscribing

With the session of a signed-in user (the `floormesh_session` cookie is sent
with the handshake), or with an [API token](../docs/api-tokens.md) in the
handshake's `Authorization: Bearer fmt_…` header:

```json
{ "type": "subscribe", "protocol": 1, "view": "logistics-agv" }
```

Through a share link, without signing in:

```json
{ "type": "subscribe", "protocol": 1, "share": "<token>", "password": "<if protected>" }
```

- `protocol` is optional and defaults to `1`. Unknown versions are refused
  with `unsupported_protocol`.
- Give exactly one of `view`, `share` and `map` ([below](#following-a-maps-draft)).
  `password` goes with `share` only.
- **Sessions** are accepted only from the backend's own origin, or from an
  origin listed in `FLOORMESH_ALLOWED_ORIGINS`. Browsers send cookies with
  cross-site WebSocket handshakes, and no CORS check protects them. A share
  token is not an ambient credential, so share subscriptions work from any
  origin, for example in an iframe. Neither is a bearer token (`Authorization:
  Bearer`, an API token or an issuer's JWT): it works from any origin.
- A view you cannot read answers `not_found`, exactly like an unknown one.
- Messages longer than 16384 characters are refused.

### A few entities

A client that shows a few of the view's entities, such as a component on an
intranet page ([ADR-0035](../docs/adr/0035-embedding-in-other-sites.md)), names
them, at most 100:

```json
{ "type": "subscribe", "view": "logistics-agv", "entities": ["agv-02", "press-1"] }
```

- The snapshot and the changes then carry only those of them the view shows,
  with its filters, privacy and permissions as before. `[]` names none: the
  client gets what the view is and its alarms.
- The ids are those the view shows: anonymized people go by their pseudonym
  (`person-…`), which the client has seen in the view. Their real ids find
  nobody.
- Such a subscription gets no head counts (`persons` is `null`): with only a
  few people in them, they could tell where someone is.
- Links are those between the entities sent; alarms are the view's, as without
  `entities`.

## Server messages

### `snapshot`

Everything the subscriber may see now. It **replaces** whatever the client
knows. The server may send another one at any time, for example after falling
behind.

```json
{
  "type": "snapshot",
  "protocol": 1,
  "seq": 1,
  "view": {
    "view": "wallboard",
    "title": "Plant wallboard",
    "maps": ["demo-plant"],
    "floors": ["A1"],
    "elevations": { "A1": 0 },
    "persons": "aggregated",
    "can_move": false
  },
  "entities": [
    {
      "id": "agv-02",
      "kind": "agv",
      "position": { "x": 12.4, "y": 7.9, "z": 0, "theta": 1.57, "floor": "A1", "...": "..." },
      "status": "moving",
      "attributes": { "battery": 17, "load": false },
      "tags": ["line-3"],
      "widget": { "widget": "agv-generic", "states": ["low-battery"], "parts": { "battery": { "color": "#ef9f27" } }, "...": "..." }
    }
  ],
  "persons": [
    { "floor": "A1", "zone": null, "count": 10 },
    { "floor": "A1", "zone": "press-area", "count": 4 }
  ]
}
```

- `view.floors` are the floors whose entities are sent: the view's floors
  among those its maps publish. `view.elevations` gives each one's elevation
  (metres, as its map says): which is above which, for a route that goes from
  one to another.
- `view.persons` is how people are shown to **this** subscriber (see below).
- `view.can_move` says whether this subscriber may place and move entities by
  hand in the view (the team permission `entities:move`; never for share
  links). The moves themselves go through REST
  ([ADR-0017](../docs/adr/0017-manual-entities-and-dragging.md)); everyone
  sees them as ordinary deltas. `widget.interaction` says which entities can
  be moved, and how. Entities moved by hand carry `moved_by` and `moved_at`
  attributes; share-link visitors never get `moved_by`.
- `entities` are `LiveEntity` objects. They have the entity model's fields
  **except `source`**, the internal connector id, and a `widget` with the look
  resolved by the server (`ResolvedWidget`, [widgets.md](../docs/widgets.md)).
  Only entities with a position on one of `view.floors` are sent.
- `persons` holds head counts per floor (`zone: null`) and per zone. It is
  present only when the view aggregates people, and `null` otherwise. A zone
  with fewer people than the view's `privacy.min_count` (3 by default) is left
  out; the floor's count stays.
- `links` are the links whose two ends this snapshot shows (see
  [Links](#links)); `view.can_edit_links` says whether this subscriber may
  create, route and remove the view's cables (`links:edit`).
- `alarms` are the open alarms the view shows (see [Alarms](#alarms));
  `view.can_acknowledge_alarms` and `view.can_shelve_alarms` say what this
  subscriber may do with them (`alarms:ack`, `alarms:shelve`).
- `view.can_assign` says whether this subscriber may assign people to what the
  view shows (`assignments:edit`, [people.md](../docs/people.md#assignments)).
- `locations` are the states of the storage locations on the view's floors
  (see [Storage locations](#storage-locations)), when its spec shows locations;
  `[]` otherwise.
- An entity's `alarm` sums up its open alarms, for widgets and lists (below).
- An entity's `presence` (when its widget declares one,
  [ADR-0037](../docs/adr/0037-presence.md)) says since when it has not been heard
  from (`offline_since`, its status then `offline`) and whether it should be
  (`expected`); `null` otherwise.
- A card's `values` ([ADR-0038](../docs/adr/0038-cards.md)) are what the server
  worked out from its sources, ready to show; `{}` for other entities.

### `delta`

Entities that appeared or changed since the previous message, each one
**complete** (not a patch). The client replaces its copy. When the head counts
changed, `persons` carries all of them again; otherwise it is `null`.

```json
{ "type": "delta", "seq": 2, "entities": [ { "id": "agv-02", "...": "..." } ], "persons": null }
```

Changes are gathered for one **tick** (`FLOORMESH_WS_TICK`, 100 ms by default)
and sent together. The look of an entity also changes without the entity
changing, for example when a widget event expires. Such changes are sent too.
A slow client receives fewer and larger deltas, never a backlog: the server
keeps only the set of changed entities.

### `removed`

Entities that are no longer visible: removed from the site, moved to another
floor, out of the view's filters, or without a position.

```json
{ "type": "removed", "seq": 3, "ids": ["agv-03"], "links": [] }
```

`links` lists the links no longer shown: removed, or one of their ends is no
longer visible.

### `event`

A zone transition of an entity the subscriber sees, or saw until this change.
It arrives after the `delta` or `removed` of the same tick.

```json
{
  "type": "event",
  "seq": 4,
  "event": {
    "name": "zone.entered",
    "ts": "2026-09-26T12:00:03Z",
    "entity_id": "agv-05",
    "zone": { "id": "press-area", "type": "danger", "name": "Press area" }
  }
}
```

Widget reactions to events (a pulsing beacon, a popup to open) are already in
the entity's `widget`. `event` messages feed event logs and notifications. When
a subscriber falls far behind, the oldest events are dropped.

### `alarms`

Alarms that appeared or changed since the last message, complete, and those no
longer shown (`gone`): closed, or about an entity that left the view. It
arrives after the `delta` of the same tick.

```json
{
  "type": "alarms",
  "seq": 6,
  "alarms": [
    {
      "id": "01a0eb04-bd8f-7939-8569-cd8acc97bea2",
      "rule": "slow-bench",
      "title": "A workbench slower than its shift",
      "priority": "high",
      "subject": "wb-3",
      "subject_type": "entity",
      "active": true,
      "acknowledged": false,
      "raised_at": "2026-09-29T08:12:00Z",
      "message": "wb-3 runs at 0.62 of its shift",
      "...": "..."
    }
  ],
  "gone": []
}
```

### `locations`

Storage locations whose state changed since the last message, complete, and
those whose state was cleared (`cleared`), of the view's floors
([ADR-0040](../docs/adr/0040-storage-locations.md)). Only views whose spec shows
locations get it. A warehouse system's batch comes as one message.

```json
{
  "type": "locations",
  "seq": 7,
  "states": [
    {
      "map": "demo-warehouse",
      "code": "A-03-07-2",
      "occupancy": "partial",
      "items": [{ "article": "SKU-7", "description": null, "qty": 12, "unit": "pc", "lot": null }],
      "attributes": {},
      "updated_at": "2026-10-03T12:00:00Z",
      "source": "api:wms"
    }
  ],
  "cleared": [{ "map": "demo-warehouse", "code": "A-03-07-1" }]
}
```

### `widgets`

The widgets changed: one was published, rolled back or deleted in the widget
studio. Reload them (`GET /api/widgets`); a `snapshot` with every entity's new
look follows at once, on the same connection.

```json
{ "type": "widgets", "seq": 5, "checksum": "3f9a0c1b7d2e4a56" }
```

Until the new widgets are loaded, entities of a widget the client does not know
yet may be left undrawn; draw them when the widgets arrive.

### `error`

Why the server closes the connection. The close code says the same.

```json
{ "type": "error", "code": "access_ended", "message": "the share link was revoked" }
```

## Following a map's draft

An editor open on a map's draft follows it, so as to see at once what an agent (through
the MCP server) or another person changed. With write access to the map:

```json
{ "type": "subscribe", "protocol": 1, "map": "hall" }
```

The server answers with the draft as it is, then sends a message each time it changes,
until the client closes the connection. No `snapshot` and no views' messages come on such a
connection.

```json
{
  "type": "draft",
  "map": "hall",
  "change": "edited",
  "etag": "3.17",
  "by": "Tracer",
  "via": "mcp",
  "at": "2026-10-20T09:12:41Z",
  "elements": {
    "floor": "B1",
    "added": ["rack-12", "rack-13"],
    "changed": ["wall-4"],
    "removed": [],
    "shown": [],
    "hidden": ["e:1f3a"],
    "more": 0
  },
  "agent": null
}
```

- `change` is `current` (the first message), `edited`, `discarded` (thrown away: a new
  draft started from the published version), `published` (`etag` is then `null`) or
  `agent`: someone's agent began or ended a turn on the draft, which is unchanged.
- `etag` is the draft's ETag now. A client compares it with those of its own saves, to
  tell its own changes from others'.
- `by` names who changed it, a person or an API token; `via` is `mcp` for an agent through
  the MCP server, `agent` for the editor's agent, `by` being the person it works for.
- `elements`, for an edit of a floor: the sketch's features it `added`, `changed` and
  `removed`, and the drawings' elements it `shown` again or `hidden`, by their ids; 500
  ids at most, `more` counting the others. `null` for other changes (a file, the
  manifest).
- `agent` says whose agent is at work on the draft (`user`, `by`), `null` when none is:
  in every message while a turn lasts, the first one included
  ([agent-protocol.md](agent-protocol.md)).
- The web editor loads the draft again when it has nothing to save; with unsaved changes it
  stops saving and says who changed the draft, as at a conflict. It outlines what each
  change touched on its floor for a few seconds, and stays read-only while an agent is at
  work on the draft.
- A map you do not edit answers `not_found`.

## Alarms

A view shows the alarms of what it shows ([alarms.md](../docs/alarms.md)): an
entity's alarm while the view shows the entity as itself, a place's while the
place is on its floors and within its `zones` filter. The `snapshot` has them
all (`alarms`); `alarms` messages tell what changed. Share links never get
alarms. Acknowledging, shelving and silencing go through REST; everyone sees
the outcome as an `alarms` message.

An entity with open alarms (not shelved) has `alarm`:
`{ "priority": "high", "active": true, "acknowledged": false, "count": 1 }` —
the most pressing priority, whether one is active, whether all were taken in
charge. Widget conditions read it (`alarm.active and not alarm.acknowledged`);
without alarms it is `null`.

## Storage locations

A view whose spec has `locations: true` gets the state of the storage locations
on its floors: in its snapshots (`locations`), then in `locations` messages. A
state is what the warehouse system said of a location, by map and code (codes
are unique within a map only): its `occupancy` (`empty`, `partial`, `full`,
`blocked`, or `null`), the `items` it holds, free `attributes`, when it was so
(`updated_at`) and who said it (`source`). Where the locations are comes with
the floor's scene: racks' slots in their `structure`, locations drawn by hand as
polygons of kind `location`.

## Links

A `LiveLink` is a line between two entities
([ADR-0021](../docs/adr/0021-links.md)): a physical cable (`origin: link`), or
a relation derived from live attributes (`origin: relation`, such as an AGV
and the access point it is associated with). `snapshot` and `delta` carry them
complete in `links`; `removed` lists the ids of those withdrawn.

```json
{
  "id": "ap:agv-01:AP-05",
  "origin": "relation",
  "kind": "ap",
  "status": null,
  "a": { "id": "agv-01", "port": null, "anchor": [12.4, 8.1, 0], "floor": "A1" },
  "b": { "id": "AP-05", "port": null, "anchor": [20, 6, 3], "floor": "A1" },
  "segments": [{ "floor": "A1", "points": [[12.4, 8.1, 0], [20, 6, 3]] }],
  "length": 8.4,
  "name": null,
  "attributes": {}
}
```

- A link is sent only while **both** its ends are in the subscription, under
  the ids the subscriber knows (a person's pseudonym, for example). People take
  part in relations only when the view shows them in `full`.
- The view's `links` (`show`, `hide`: cable kinds and relation ids) are applied
  by the server: links it hides are never sent.
- `segments` are the route floor by floor, in site metres with `z` above the
  floor. Between messages, clients move the first and last points with the
  interpolated positions of the ends. The parts of a cable inside a tray carry
  its id (`tray`). A change of floor is a riser, from the last point of one
  segment to the first of the next; a floor the cable only leaves from has a
  segment of no length there. `length` counts the risers with the floors'
  elevations.
- A cable has the `name` and the `attributes` it was given (a relation has
  none), for the window clients open on it.

## People

`view.persons` tells how people (`kind: person`) are sent:

| Value | What the subscriber gets |
| --- | --- |
| `hidden` | Nothing about people. |
| `anonymized` | Each person under a pseudonym (`person-<hex>`), stable within the view and different in every other view, with no `attributes`, no `tags` and no trail (`widget.view2d.trail` is 0). The view's filters and the widget's states see the anonymized person too, so neither a filter nor a state can single anyone out by a removed attribute. |
| `aggregated` | No individual people: only `persons` head counts. No `event` about people. |
| `full` | People as they are. A public view uses `full` only after an administrator confirmed it, and then for every subscriber. On other views, only users holding `persons:full` on the view get `full`. Everyone else gets `anonymized`. |

Attributes of other entities that name people (declared `person` by their
widget: a bench's operator) follow the same table: as they are with `full`,
the person's pseudonym with `anonymized`, left out otherwise. So do
the fields of events naming people in replays and timelines (who clocked in at
a time clock).

Pseudonyms are keyed by `FLOORMESH_SECRET_KEY`. Without it they change when the
server restarts.

## Closing

| Close code | `error.code` | Meaning | Client should |
| --- | --- | --- | --- |
| 1001 | `shutdown` | The server is stopping | Reconnect with backoff |
| 4400 | `bad_request`, `unsupported_protocol` | Malformed or unexpected message | Fix the client |
| 4401 | `unauthenticated`, `password_required` | No session, or a missing or wrong share password | Sign in, or ask for the password |
| 4403 | `forbidden_origin` | The session was used from a foreign origin | — |
| 4404 | `not_found` | Unknown view (or not readable), dead share link | Stop |
| 4408 | `timeout` | No `subscribe` within 10 s | Reconnect |
| 4409 | `view_changed` | The view, or a map it shows, changed | Reload the view and its scenes, subscribe again |
| 4410 | `access_ended` | Link revoked or expired, view no longer public, signed out, access withdrawn | Stop; do not retry |
| 4429 | `too_many_connections`, `rate_limited` | Connection limits | Retry later |
| 4503 | `unavailable` | Live views need a database, or an internal error | Retry later |
| 4503 | `server_busy` | Past its capacity, the server lets new live views wait ([ADR-0033](../docs/adr/0033-capacity-measured-at-start.md)), or it shows as many as `FLOORMESH_WS_MAX_SESSIONS` allows | Retry later, backing off |

The server closes connections as soon as their access ends:

- **at once** when a share link is revoked (`access_ended`), when the view
  changes or is deleted (`view_changed`; `access_ended` for share links that
  died with the change, for example because the view is no longer public), and
  when a map of the view gets a new published version (`view_changed`);
- **at once** when the session or the API token ends: signing out, a password
  changed (the other sessions) or reset, the user deactivated, the token revoked
  (`access_ended`); and when what the user may do changes: the user joins or
  leaves a team, a team's access, resources or permissions change, the user
  becomes or stops being an administrator (`access_ended` if the view is no
  longer readable, else `view_changed`, to subscribe again with the new
  permissions);
- **within `FLOORMESH_WS_REVALIDATE_INTERVAL`** (30 s by default) when a share
  link or an API token expires, a session times out, or a change is made by
  another process (the `floormesh users` commands).

## Limits

| Setting | Default | |
| --- | --- | --- |
| `FLOORMESH_WS_MAX_CONNECTIONS_PER_SHARE` | 50 | Open connections per share link |
| `FLOORMESH_WS_MAX_CONNECTIONS_PER_USER` | 20 | Open connections per user |
| `FLOORMESH_WS_SUBSCRIBE_RATE` | 30 | Connections per client address and minute |

Wrong share passwords are throttled per link, as on the REST endpoints.

## Compatibility

Version 1 may gain optional fields and new message types. Clients ignore what
they do not know: `links` (and `view.can_edit_links`) came this way, and a
client that ignores them sees the entities as before; so did `alarms` (the
snapshot's field and the message), `view.can_acknowledge_alarms`,
`view.can_shelve_alarms`, `view.can_assign`, entities' `alarm`, `presence` and `values`,
`subscribe`'s `entities`, and links' `name` and `attributes`. Removing or changing a field needs a new protocol version.

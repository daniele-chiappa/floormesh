# Maps, views and share links

**Maps** hold geometry ([maps.md](maps.md)). **Views** are saved,
server-enforced ways of looking at one or more maps: which floors and layers,
which entities, and how people are shown. **Share links** open a public view
to anyone holding the link, without signing in. Access follows
[ADR-0007](adr/0007-access-control.md); the lifecycle rules are in
[ADR-0009](adr/0009-maps-views-and-shares.md).

## Map lifecycle

```
create ──► draft ──(manifest, source files, build to preview)──► publish ──► published
                ▲                                                    │
                └──────── next draft starts from the published one ◄─┘
published ──(publish a newer draft)──► archived ──(rollback)──► published again
```

- A map has at most one **draft**. Editors (`write` access) change its
  manifest and source files, build it and preview its scenes
  (`?version=draft`). Viewers never see drafts.
- **Publishing** builds the draft, checks that its floor ids and zone ids are
  not used by another published map, and makes it the version every view shows.
  The zone engine switches to the new zones at once. Views filtering zones the draft
  no longer has are warned of first (`view-zone-gone`, [maps.md](maps.md)), and so are
  views showing floors the draft no longer has (`view-floor-gone`).
- **Rollback** publishes an archived version again.

| Endpoint                                                                                                                                                                                              | Needs                                             |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| `GET /api/maps`, `GET /api/maps/{map}`                                                                                                                                                                | `read` (unreadable maps answer 404)               |
| `POST /api/maps`                                                                                                                                                                                      | a team with `maps:create` (or instance admin)      |
| `PATCH /api/maps/{map}`                                                                                                                                                                               | `write` for the title, `admin` for the visibility |
| `DELETE /api/maps/{map}`                                                                                                                                                                              | `admin`                                           |
| `GET /api/maps/{map}/draft`, `PUT …/draft/manifest` (JSON or YAML), `PUT` or `DELETE …/draft/files/{path}`, `POST …/draft/build`                                                                      | `write`                                           |
| `GET` or `PUT /api/maps/{map}/draft/floors/{floor}/sketch`, `POST …/draft/floors/{floor}/build` (one floor, for a preview), `POST …/draft/floors/{floor}/fill` (the area a click lands in)            | `write`                                           |
| `POST /api/maps/{map}/draft/floors/{floor}/edit`: the sketch (whole, or features to add, replace and remove) and the drawings' elements hidden or shown, at once (one revision, one audit entry) | `write` |
| `POST /api/maps/{map}/draft/floors`: floors added, changed or taken away in one revision (`add`, `change`, `remove`, `force` for floors with drawings or a sketch; `If-Match`), as the MCP tool `edit_floors` does | `write` |
| `GET /api/maps/{map}/views`: the views showing the map that you may read, and how many others | `read` |
| `DELETE /api/maps/{map}/draft`: the draft thrown away, a new one started from the published version (refused for a map never published) | `write` |
| `GET /api/maps/{map}/draft/taken`: the zone ids other published maps use, which the draft's new zones must not take | `write` |
| `POST /api/maps/{map}/draft/check` (issues before publishing)                                                                                                                                         | `write`                                           |
| `GET /api/maps/{map}/draft/files/{path}/analysis`, `POST …/draft/estimate` (what a drawing holds, what a source's fields make of it: [maps.md](maps.md#telling-a-drawing-before-building-it))         | `write`                                           |
| `GET /api/mapping/generators`, `POST /api/mapping/layer-rules/test`                                                                                                                                   | signed in                                         |
| `POST /api/views/{view}/entities`, `POST …/entities/{id}/position`, `PATCH` or `DELETE …/entities/{id}` (entities placed by hand, `If-Match` on their revision; `409` while an entity has cables)     | `entities:move` on the view                       |
| `POST /api/views/{view}/entities/{id}/actions/{action}` (the actions a widget offers, [widgets.md](widgets.md#actions))                                                                               | `entities:operate` on the view                    |
| `GET /api/views/{view}/alarms`, `GET …/alarms/{id}` (the alarms of what the view shows, [alarms.md](alarms.md#api))                                                                                   | `read`                                            |
| `POST /api/views/{view}/alarms/{id}/acknowledge`, `…/silence`, `…/assign`, `…/comments`                                                                                                                            | `alarms:ack` on the view                          |
| `POST /api/views/{view}/alarms/{id}/shelve`, `…/unshelve`                                                                                                                                             | `alarms:shelve` on the view                       |
| `GET /api/views/{view}/evacuation` (the roll call, [alarms.md](alarms.md#evacuation-and-roll-call))                                                                                                   | `read`                                            |
| `POST /api/views/{view}/evacuation`, `DELETE …/evacuation`                                                                                                                                            | `evacuation:call` on the view                     |
| `GET /api/views/{view}/assignments` (`?from=&to=&target=&person=`), `GET …/assignments/{id}` (who is assigned to what the view shows, [people.md](people.md#assignments))                             | `assignments:edit` on the view, or `people:manage`|
| `POST /api/views/{view}/assignments`, `PUT` or `DELETE …/assignments/{id}` (`If-Match`), `PUT …/assignments/external/{source}/{external_id}`                                                          | `assignments:edit` on the view                    |
| `GET /api/views/{view}/assignments/{id}/revisions` (an assignment's history)                                                                                                                          | `persons:full` on the view                        |
| `GET /api/views/{view}/links`, `GET …/links/{id}` (the cables whose ends the view shows, [ADR-0021](adr/0021-links.md)); `GET …/links/report` (JSON), `report.csv`, `materials.csv`, `report.geojson` | `read`                                            |
| `POST /api/views/{view}/links`, `PATCH` or `DELETE …/links/{id}` (`If-Match` on their revision), `POST …/links/{id}/pin`, `POST …/links/route-preview`, `POST …/links/follow-walls`                   | `links:edit` on the view                          |
| `POST /api/maps/{map}/publish`, `POST …/rollback`                                                                                                                                                     | `write`                                           |
| `GET /api/maps/{map}/versions`                                                                                                                                                                        | `write`                                           |
| `GET /api/maps/{map}/floors/{floor}/scene.json` and `scene.glb`                                                                                                                                       | `read` (published); `write` with `?version=draft` |
| `GET /api/maps/{map}/locations` (`?floor=`, `?prefix=`, `?limit=`), `GET …/locations/{code}` (the published map's storage locations, [maps.md](maps.md#storage-locations))                    | `read`                                            |
| `GET /api/maps/{map}/location-states` (`?floor=`, `?prefix=`), `GET …/location-states/{code}` (what the warehouse system says of them, [maps.md](maps.md#their-state))                       | `read`                                            |
| `POST /api/maps/{map}/location-states` (a batch), `PUT` or `DELETE …/location-states/{code}`                                                                                                          | `locations:write` on the map                      |

Source files are stored by content, so versions share them without copies.
Uploads are limited to `FLOORMESH_MAX_UPLOAD_MB` (100 MiB by default).

**Scenes as they are stored.** Every `scene.json` (of a map, a view, a share link) is sent
as the store keeps it, gzipped to clients that take gzip (`Content-Encoding: gzip`;
compressed once, when it was built), with an `ETag` naming the build it comes from: asked
again with `If-None-Match`, an unchanged scene is answered `304 Not Modified`, with no
body. A plant's scene of 55 MB goes out as about 3 MB, and the server neither reads nor
writes it again to send it.

**Editing a draft safely.** Every draft response carries the draft's `etag`
(also in the `ETag` header). Send it back as `If-Match` when changing the
manifest, a file or a sketch: if someone changed the draft in the meantime, the
change is refused with 412 and nothing is lost silently. Without `If-Match`,
the last write wins, which suits scripts.

**Sketches** are what the editor draws on a floor
([maps.md](maps.md#sketches)). Saving one stores `sketch/<floor>.geojson` in
the draft and adds it to the floor's sources. A floor's `suppress` list in the
manifest hides elements of its drawings by id, for instance a CAD wall redrawn
in the sketch. `POST …/draft/floors/{floor}/build` builds one floor and returns
its scene and warnings without storing anything, for a quick preview.

## View definition

Views are written as YAML (or JSON). The demo site ships three examples in
[`examples/sites/demo-plant/views`](../examples/sites/demo-plant/views).

```yaml
id: logistics-agv # used in URLs: /v/logistics-agv
title: Logistics – AGV fleet
maps: [demo-plant] # maps the view looks at (their published versions)
floors: [A1] # optional; default: every floor of those maps
mode: 2d # 2d | 3d: how the view opens; the map's toolbar switches it
camera: { center: [30, 15], zoom: 1.0 } # 3D also: position, target ([x, y, z] metres), fov
walls: # in 3D (iteration 19): high (whole) | cut (where the camera looks in) | low
  mode: cut
  locked: false # true: its viewers and the host of an embed may not change it
  plinth: 0.3 # metres left of a wall cut down, up to 2
layers: # visibility by layer name or semantic kind; * is a wildcard
  show: [] # empty: every layer
  hide: [anchors]
filters: # applied by the server, never by the client
  kinds: [agv, forklift] # empty: every kind
  tags_any: [line-3]
  where: "status != 'offline'" # expression language, docs/expressions.md
  zones: [picking-area] # only entities inside these zones
widget_overrides: {} # per-view widget tweaks (widget system)
links: # cables and relations drawn (ADR-0021), applied by the server
  show: [] # cable kinds and relation ids; empty: every one
  hide: [ap_candidates]
privacy:
  persons: anonymized # hidden | anonymized | aggregated | full
  min_count: 3 # fewer people than this are never counted in a zone or a heatmap cell
locations: false # the storage locations of its floors and their state (ADR-0040)
search: # what its viewers may look for (ADR-0040)
  entities: true # the entities it shows, by id or name, as it shows them
  locations: false # its floors' storage locations, by the start of their code
  articles: null # {} for the items of the locations' state, or ask an integration:
  # articles: { integration: wms-find, param: q, result: codes }
replay: false # share links may replay its past too (signed-in readers always can)
agent: true # signed-in readers may ask the agent about it, where the instance has it (ADR-0072)
agent_actions: true # and it may propose actions, carried out once they say yes (ADR-0073)
layout: # optional: the windows it opens with (ADR-0024), never people's
  areas: { right: { mode: tabs, size: 360 } } # left | right | bottom; column | tabs; pixels
  windows: # at most 12, each entity (with its template) or tool once
    - { entity: AP-01, dock: right } # an area's windows in the order of the list
    - { entity: agv-01, rect: { x: 20, y: 60, width: 300, height: 220 } } # floating
visibility: private # private | workspace | public
```

Saving checks the definition. The maps must exist and be readable by you, the
floors must belong to them, and `where` must parse and only use entity fields
(`id`, `kind`, `source`, `position`, `status`, `attributes`, `tags`).

`GET /api/views/{view}` returns an `ETag` with the view's revision. Send it
back as `If-Match` with `PUT /api/views/{view}`, and a concurrent change gets
`412` instead of being overwritten. `GET /api/views/{view}/yaml` exports the
definition.

**North** ([ADR-0059](adr/0059-a-site-s-north.md)): when the view's map gives its
`north` ([maps.md](maps.md#placing-a-drawing-on-the-site)), the map shows a compass
and its toolbar turns the 2D view **North up** or **Drawing up** (the default). The
choice is the browser's, kept for each view or share link; it moves no coordinate,
and in 3D the camera starts from it. Maps without a `north` show neither.

**Walls** in 3D ([engine-3d.md](engine-3d.md#in-the-web-client),
[ADR-0063](adr/0063-walls-cut-down-in-the-vertex-shader.md)) stand whole (`high`),
go down where the camera looks into a building (`cut`, the default) or all go down to
their plinth (`low`). Unless the view keeps its walls (`locked`), its toolbar lets who
looks pick another way, kept by the browser for each view or share link, and the host of
an embed may ask for one ([embed-protocol.md](../contracts/embed-protocol.md)).

`layout` is what a viewer sees who has not laid the view out their own way:
wall screens, control rooms, share links and embeds. A window shows an
`entity` (its `template`, `popup` by default) or a `tool` panel (unknown tools
are left out), docked in an area (`dock`, in the order of the list; `collapsed`,
or the `active` tab) or floating at `rect`. Saving refuses a layout that opens
a person's window. People write it with **Save layout as default** in the view
rather than by hand.

### People and privacy

`privacy.persons` decides what the view's subscribers get about people:
nothing (`hidden`), stable pseudonyms without identifying attributes
(`anonymized`), counts per zone (`aggregated`), or everything (`full`, and only
for users holding `persons:full`). The server enforces it on every
[WebSocket subscription](../contracts/ws-protocol.md#people). Filters are
evaluated on the anonymized person, so they cannot single anyone out by a
removed attribute. Who is assigned to an entity or a place now (`assigned`,
[people.md](people.md#who-is-assigned-now)) is names with `full`, pseudonyms of their
own with `anonymized`, nothing otherwise. Attributes of other entities naming people (type `person`,
[widgets.md](widgets.md#widgetyaml)) follow the same rule: the
person's pseudonym, or nothing.

**Public views** default to `hidden`. They may use `hidden` or `aggregated`.
Anything else needs an instance administrator and the explicit
`?confirm_public_persons=true` flag.

**Small numbers.** A head count tells who is where when it is small: a zone
with fewer than `privacy.min_count` people (3 by default) is left out of the
counts (the floor's count stays), and a heatmap shows nothing of people in a
cell with fewer of them.

**In the past.** Replays, events, heatmaps and analyses show people as the view
shows them **today**: pseudonyms are the live ones, and a view that hides
people now hides them in its past. People have **no trail**, live or replayed,
unless the view shows them as they are (`full`): where someone went is not
shown under a pseudonym. Their history is kept 7 days
([ADR-0023](adr/0023-history-and-replay.md)). Looking at the past of a view
showing people in `full` is written to the audit log (`view.replay`, at most
once every 10 minutes for a viewer and a view, with what was asked and the
range).

| Endpoint                                                     | Needs                                                                                  |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------------- |
| `GET /api/views`, `GET /api/views/{view}`, `GET …/yaml`      | `read`                                                                                 |
| `POST /api/views`                                            | a team with `views:create` (or instance administrator)                                  |
| `POST /api/views/check`                                      | signed in: validate a definition as saving would, without saving (`{valid, problems}`) |
| `PUT /api/views/{view}`                                      | `write`; `admin` to change the visibility                                              |
| `DELETE /api/views/{view}`                                   | `admin`                                                                                |
| `GET /api/views/{view}/maps/{map}/floors/{floor}/scene.json` | `read` on the view: a view opens the published scenes of its maps                      |
| `GET /api/views/{view}/floors/{floor}/scene.json`            | The same, by floor alone (floor ids are unique across published maps)                  |
| `GET /api/views/{view}/replay?from=…&to=…`                   | `read`: the view as it was ([below](#replays))                                         |
| `GET /api/views/{view}/events?from=…&to=…&type=…`            | `read`: the events of its entities then, for a timeline                                |
| `GET /api/views/{view}/heatmap?floor=…&metric=…&from=…`      | `read`: a heatmap of one of its floors over a range ([below](#heatmaps))               |
| `GET /api/views/{view}/analysis?from=…&to=…`                 | `read`: stays in zones, roaming, doors and gates over a range ([below](#analyses))     |
| `GET /api/views/{view}/energy?from=…&to=…&by=…`               | `read`: what its meters used by period, its places' energy and indicators ([energy.md](energy.md#consumption-over-periods)); share links too |
| `GET /api/views/{view}/oee?from=…&to=…&by=…&subject=…` | `read`: the OEE of its entities and places by period, the losses and the stop reasons ([oee.md](oee.md#over-periods)); share links too |

## Who sees a view

Its visibility says who reads it: those given access (`private`), everyone signed in
(`workspace`), anyone with a link (`public`, see below). Access is given to teams, on
every map and view or on chosen ones ([users and teams](architecture.md)); whoever may
change a view asks which teams see it with `GET /api/views/{view}/teams`: each team's
name, its level (`read`, `write`, `admin`), whether it has every view (`every`) and how
many members it has, never who they are. The view editor says it under **Who sees it**,
with a link to Users and teams for administrators.

## Share links

A share link opens a **public** view, read-only, for anyone holding its URL.

- `POST /api/views/{view}/shares` (needs `admin` on the view) with an optional
  `label`, `expires_at`, `password` and `embed`. The response contains the
  token **once**; only its hash is stored. `path` is the page to open:
  `/s/<token>`, with `?embed=1` for embed mode (no navigation, for iframes and
  wall screens).
- `GET /api/views/{view}/shares` lists links with their status (`active`,
  `expired`, `revoked`), last access and number of visits.
- `DELETE /api/views/{view}/shares/{link}` revokes a link immediately. Open
  WebSocket connections are closed at once.
- A link stops working when it expires, when it is revoked, or when its view
  is no longer public.

Visitors use `POST /api/share/{token}` (body `{"password": …}` for protected
links, answered `401` with `password_required` otherwise). It returns what the
page needs (title, maps, floors, camera, layers, embed, replay, the default
layout), never the view's filters. `GET /api/share/{token}/maps/{map}/floors/{floor}/scene.json` (with
`X-Share-Password` when protected) serves the scenes of the view's maps, and
`GET /api/share/{token}/floors/{floor}/scene.json` the same by floor alone. Wrong
passwords are throttled per link.

## Live entities

Entities come over the WebSocket at `/ws` ([protocol](../contracts/ws-protocol.md)).
Signed-in users subscribe with the view's slug. Share-link visitors use the
token, and the password when the link has one. The server sends a snapshot,
then deltas every 100 ms. It applies the view's floors, filters and privacy for
each subscriber. When a link is revoked or the view changes, it closes the
connection at once. It notices expired sessions and withdrawn permissions
within 30 seconds.

A visit is counted when the page opens the link (`POST /api/share/{token}`).
Wall screens that reconnect on their own do not add visits.

## Replays

The history ([ADR-0023](adr/0023-history-and-replay.md)) keeps positions,
states and events, so a view can be replayed **as it was**:

- `GET /api/views/{view}/replay?from=T` returns the view at `T`: its entities,
  head counts and links then. With `&to=T2` (at most 15 minutes later), also
  what changed until then, in order (entities appearing, changing or leaving
  the view; head counts; links), each entity's positions as a track, and the
  events of the entities it showed.
- `GET /api/views/{view}/events?from=T&to=T2` (at most a day; `to` defaults
  to now; `type=` repeated to choose) lists the events of that range whose
  entities the view showed then: zones entered and left (with how long they
  stayed), doors, connectors, badges at time clocks, alarms (a place's alarm when
  the place is on the view's floors and within its `zones` filter; none to share
  links), sirens that did not answer (`siren.fault`), widget events.

The view's filters are evaluated on the data of then: an entity appears only
while it matched them. Privacy and permissions are today's: people the view
hides now are hidden in the past, and pseudonyms are the live ones. Times are
ISO 8601, UTC when they have no zone. A user or share link may ask about 120
times a minute (`429` beyond).

Share links replay only views with `replay: true`
(`GET /api/share/{token}/replay`, `…/events`, with `X-Share-Password` when
protected; `403` otherwise). `POST /api/share/{token}` says whether (`replay`).

## Heatmaps

`GET /api/views/{view}/heatmap?floor=F&from=T&to=T2&metric=M` (at most a day;
`to` defaults to now) lays a grid over floor `F` (square cells of `cell`
metres: 1 by default, 0.25 to 10) and gives each cell a value over the range:

| `metric`              | A cell's value                                                                                       |
| --------------------- | ---------------------------------------------------------------------------------------------------- |
| `occupancy` (default) | Seconds spent there (each position counts until the next one of its entity, at most 5 minutes)       |
| `rssi`                | Mean signal of the access point the entities were on (`ap_rssi`), in dBm, weighted by the time spent |
| `dead_zones`          | Share of that time below `threshold` dBm (-75 by default)                                            |
| `roaming`             | How many times an entity changed access point (`ap`) there                                           |
| `energy`              | The electricity of the deepest place holding it, kWh a m² over the hours the range touches ([energy.md](energy.md#energy-on-the-map)) |
| `power`               | The same now, W a m², from its meters' power (the range is ignored)                                  |
| `oee`                 | The OEE of the deepest place holding it, or of an entity that produces standing there, over the hours the range touches ([oee.md](oee.md#oee-on-the-map)) |

It counts what the view showed then, as a replay does: its filters on the data
of then (a zone filter keeps the cells in its zones) and today's privacy.
People count only in cells where at least `privacy.min_count` of them were
(3 by default); elsewhere nothing of them shows. The answer has the grid (`origin`, its lowest corner,
`cell`, `columns`, `rows`), the values row by row from the origin (`null`:
nothing there), their `low`, `high` and `unit`, and how many positions went in.
At most 720 positions of an entity go in (one every 5 s over an hour). A
heatmap of a range that is over is kept, so asking again is instant.

Share links: `GET /api/share/{token}/heatmap`, for views with `replay: true`.
Heatmaps share the pace of replays (120 requests a minute).

## Analyses

`GET /api/views/{view}/analysis?from=T&to=T2` (at most a day; `to` defaults to
now) sums up that range of the view's past, as a replay would show it:

- **Stays in zones** (`zones`, busiest first, and every stay in `stays`): how
  many, by how many entities, their mean, median and longest length, and all
  of them together. They come from `zone.exited`, which says since when the
  entity was inside, and from the entries not left yet at the end of the
  range. A stay counts whole even when it began before the range, and entering
  again without leaving (the server restarted) continues it.
- **Roaming** (`roaming`, most ping-pongs first): pairs of access points
  entities went between (their `ap`), how many times, and how many
  **ping-pongs**: going back to the one just left within 30 s (`ping_pong`).
  People's phones are left out.
- **Doors and gates** (`openings`): how many times each opened (forced ones
  included), how many were forced or stuck, and how long it stayed open.
- **Alarms** (`alarms`, by rule, most raised first): of those raised in the
  range about what the view showed, how many, how many were taken in charge and
  how long that took (mean and longest), how long they were active, how many
  escalated or were shelved, and how many subjects they were about. Share links
  get none ([alarms.md](alarms.md)).
- **Sirens** (`siren_faults`): how many times a siren did not answer.

People appear under the view's privacy (pseudonyms, or not at all). With more
than 100 000 events, the numbers are partial (`truncated`). Share links:
`GET /api/share/{token}/analysis`, for views with `replay: true`.

## Places

`GET /api/views/{view}/places` gives the tree of the places the view shows
(zones with a `level`, [maps.md](maps.md#places)), root first, each followed
by the places under it (`depth`, `parent`). For each: what the view shows in
it and in the places under it, by kind (`entities`), and its head count
(`people`): as the view's filters and privacy make it, so `null` when it hides
people, or for a place with fewer people than its `min_count` (unless it shows
people as they are). And its entities' metrics (`metrics`,
[widgets.md](widgets.md#metrics)): rates, sums and counts added up, a ratio of
two of them the ratio of their sums (a hall's pieces an hour over its shift's,
not the mean of its benches' ratios), means, shares and other ratios averaged
over those that have them. Meters' metrics are not among them: `energy` says
what the place uses now, by carrier, and `indicators` its energy indicators
([energy.md](energy.md#what-places-use)). `shift` and `stop` say which shift the
place works now and which planned stop it is in, by its calendar
([shop-floor.md](shop-floor.md#shifts-and-planned-stops)). `present` says how
many people clocked in at its time clocks and those under it and not out
([shop-floor.md](shop-floor.md#the-time-clock)), as head counts are told:
`null` when the view hides people, for fewer than `min_count`, and for places
without time clocks. A view's `zones` filter takes in the places under the
zones it names, and only those are listed. Share links:
`GET /api/share/{token}/places`.

## Search

`GET /api/views/{view}/search?q=` looks for what the view's `search` offers, with the
viewer's rights ([ADR-0040](adr/0040-storage-locations.md)); share links:
`GET /api/share/{token}/search`. Each provider lists at most `limit` hits (20 by
default, 200 at most), and the answer says which found more (`more`):

- `locations`: the codes of the storage locations of the view's floors that start with
  the query, in any case, each with where it is (rack, bay, level, slot);
- `articles`: the locations holding an article, from the items of their state (an
  article starting with the query, or, from three characters, a description holding it),
  or, with an `integration` ([integrations.md](integrations.md)), from what it answers:
  FloorMesh calls it with the query as its parameter `param` and reads its result
  `result`, a list of location codes or of objects with a `code` (and maybe `map`,
  `article`, `description`, `qty`, `unit`, `lot`). Codes the view's floors do not have
  are left out; an integration that fails is told in `problems`;
- `entities`: the entities the view shows whose id or name holds the query, the same id
  first. It sees them as the view shows them: a person it pseudonymizes is found by the
  pseudonym only, one it hides or counts not at all.

Each hit has its `provider`, a `label` and a `detail`, its `floor`, and what to show:
a location (`map`, `code`) or an entity (`entity`, its id in the view).

## In the web client

`/v/<view>` opens a view for signed-in users, and `/s/<token>` a share link
(`?embed=1` for the map alone, for iframes and wall screens). Both show the
floors of the view, entities with their widgets, popups and tooltips from the
widget templates, and a side panel (entities, zone events, head counts;
connector health for signed-in users; the **Agent**, where the instance runs it, for
people signed in with their account: [agent.md](agent.md#asking-about-a-live-view)). `/views/new` makes a view and `/views/<view>/edit` edits it.
First what a view needs: its title (its address, `/v/<view>`, is made of it and can be
changed until the view is made), its maps (only published ones can be picked), who sees it,
and how it shows people, in words. The rest waits in sections to open, each saying what it
holds now: floors; entities, by the kinds the widget library draws and the zones of its
maps, with other kinds, tags, zones and a condition under **Advanced**; layers, those of its
maps' scenes, all ticked, with patterns under **Write patterns**; how it opens (2D or 3D,
the initial camera chosen on a preview, the windows it opens with); walls in 3D; search
and storage locations; the agent. A problem is said next to its field once the person has
written there, or tries to save. The YAML tab edits the same definition. Public views list
their share links there too. When a link is revoked while the page is
open, the page stops showing entities and says why.

**Windows.** A click on an entity opens its popup on the entity. **Detach**
(⧉), or dragging the popup by its header, keeps it open in a window: it stays
where it is put while the map and the entity move, keeps showing what the
entity is now, and resizes from its corner. The next click opens another
popup, and `Esc` closes only that one; up to 12 windows stay open. Hovering a
window rings its entity on the map, **Locate** (⌖) brings the entity to the
middle: its floor first, and in 3D the camera glides to it, at its height. **Follow**
(⇢) keeps it in the middle as it moves, from floor to floor: in 2D the map shows the floor
it is on, in 3D that floor is the current one and the camera climbs or goes down with it
([ADR-0065](adr/0065-journeys-between-floors.md)); press it again to stop. An entity in an
elevator's car (`riding`, [ADR-0068](adr/0068-who-rides-a-car.md)) says so at the top of its
window, **In lift-car**, the car's id opening the car's window when the view shows the car
(**In the shaft lift** in a shaft no car is reported for, as `riding_in` says); followed, a vehicle whose source still says the floor it got on
at goes up with the car all the same. A window whose entity leaves the view keeps what it showed, greyed,
and says so. **Popups** in the toolbar opens them in a window from the start
(the browser remembers it). Next to it, **on events** lets events open popups
by themselves (an AGV entering a danger zone, a door forced; on by default, and
remembered too): one that opens while you read a popup you opened goes in a
window of its own beside it, and closes when its event is over
([ADR-0043](adr/0043-popups-events-open.md)).

**Dock areas.** A window dragged to the left, right or bottom edge of the map
docks there (the area shows before it is dropped), and the floor takes what is
left. An area holds its windows in a **Column** (one above the other, each
collapsing to its header; side by side at the bottom), or as **Tabs**, one at a
time. Dragging a window within its area puts it elsewhere in the column;
dragging it out makes it float again. The inner edge of an area resizes it. On
a narrow screen every docked window goes to the bottom, as tabs. Each
viewer's windows, areas and sizes stay in their browser, per view.

**Actions.** People with `entities:operate` on the view (demo user
`operator`) find the actions an entity's widget offers in its window: a
button each, a small form for their fields, a question when they ask to be
confirmed ([widgets.md](widgets.md#actions)). Everyone sees the result live;
the window says how it went. Nothing is offered while replaying.

**Places.** On a floor with places ([maps.md](maps.md#places)), **Places**
in the toolbar opens their panel, docked at the right: the tree of the places
the view shows, what is in each (summed up the tree), its head count and its
metrics, as
[`/places`](#places) says, every 5 seconds. A click shows the place on the
map.

**Assignments.** Planners (`assignments:edit` on the view, or `people:manage`)
find **Assignments** in the toolbar: who is assigned to what the view shows, for a
shift of a day or the whole day, target by target, with the registry's names. With
`assignments:edit`, people are dragged from its list onto a bench on the map, or onto
a row, and taken off with ×
([people.md](people.md#the-assignments-panel)).

**Default layout.** A view can open with windows of its own, for viewers who
have not laid it out otherwise, share links and embeds included: a control
room with the alarm list at the right and three sirens at the bottom. Users
who can edit the view lay it out and press **Save layout as default** (people's
windows are left out); **Default layout** brings it back after changing it.
The view editor says how many windows the default has, and clears it.

**Going back in time.** **Replay** at the bottom of the map goes back ten
minutes: the live connection stops and the view plays as it was
([replays](#replays)), in the same map, with its popups. The timeline shows the
last 15 minutes to 24 hours around the instant, with markers for the notable
events (danger zones entered, doors forced or stuck, sources lost, badges at
time clocks, whose people are named as the view shows people; close ones
as one, the worst showing). A click on one goes there and opens its entity's
popup; dragging goes to any instant. Play, pause and the speed (1× to 60×) keep
the time going; **Live** comes back without reloading. The page's URL says the
instant shown (`?at=…`, when paused), so a link opens the view replaying it.
Share links show the timeline only for views with `replay: true`. Nothing is
moved or edited while replaying.

**Heatmaps.** Wherever the timeline is, **Heatmap** in the toolbar lays one on
the floor shown, in 2D and 3D: time spent, WiFi signal, dead zones or roaming
([heatmaps](#heatmaps)). Live, it covers the last 15 minutes to 24 hours
(again every minute); while replaying, the timeline's stretch. Its legend says
what the colours mean; the WiFi signal always goes from -90 dBm (red) to
-40 dBm (green), so two stretches compare at a glance.

**Analysis.** The side panel's **Analysis** tab ([analyses](#analyses)) takes a
range (the last 15 minutes to 24 hours, or any start and end) and shows the
stays in each zone, with every stay as CSV; the pairs of access points
entities roam between, ping-pongs in red; how the doors and gates were
used; and the alarms by rule, with how many times sirens did not answer.
**Heatmap on the map** lays the heatmap of that range on the floor.

**Moving things by hand.** Users with `entities:move` on a view (team
permission, [ADR-0017](adr/0017-manual-entities-and-dragging.md)) can drag the
entities whose widget allows it. Allowed zones light up while dragging, a red
ring marks a place the widget does not allow, and a refused move slides back
with the reason. A selected entity that can turn shows a rotation handle.
**Add** places a new entity of a widget that allows it, at the next click on
the map. The popup of an entity placed by hand offers **Lock**, **Edit** (the
attributes its widget declares) and **Delete**. Everyone sees the changes live.

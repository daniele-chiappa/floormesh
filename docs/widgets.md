# Widgets

A **widget** describes how one kind of entity looks and behaves: its 2D icon,
its 3D model, its tooltip and popup templates, and how all of these change with
the entity's **states** (battery low, error, loaded) and with **events** (it
entered a danger zone, its connector went offline). The server decides which
states and events are active and sends clients the result. Clients never
evaluate conditions ([ADR-0010](adr/0010-widgets.md)).

Sample widgets live in [`examples/widgets`](../examples/widgets) (AGV,
forklift, person, sensor, fire extinguisher, and, placed by hand, a cart, a
network cabinet, a switch and a WiFi access point), and two link widgets for
the AGVs' WiFi: the access point each is associated with, and the others it
hears. A built-in `generic` widget draws any entity that no other widget
matches, and `generic-link` any link. The backend loads the packages found
in `FLOORMESH_WIDGETS_DIR`.

Widgets also draw **fixtures**: objects placed on a map in the editor (a fire
extinguisher, a machine), which have no live state
([ADR-0016](adr/0016-non-destructive-editor.md)). A fixture shows its widget's
base icon and part colours. A widget without `match` is never chosen for live
entities, only where it is named, so fixture-only widgets leave it out.

The web client lists every widget at `/widgets`: its icon, what it draws, its
parts, states, events and templates. In the map editor, the same library is a
palette: pick a widget and place it, or drag it onto the map. Thumbnails are
drawn from the icon mesh the server built, with the base part colours.

## Package layout

```
widgets/agv-generic/
├── widget.yaml
├── icon.svg            # parts tagged with data-part="..."
├── model.glb           # optional; vertex colours + _PART attribute
├── tooltip.html        # hover template
├── popup.html          # click template
└── popup-error.html    # templates used by states or events
```

Packages are checked when the server starts. It refuses to start on an
invalid package and lists every problem: an unknown field or event, a missing
file, a part declared but not drawn, a template over 64 KiB.

## `widget.yaml`

```yaml
id: agv-generic
version: 0.1.0
match: { kind: agv } # also tags_any and where; the most specific widget wins
attributes_schema: { battery: number, load: boolean, lift_height: number }

parts: [body, beacon, fork, battery] # at most 16, shared by icon and model

base:
  view2d: { icon: icon.svg, size: [1.2, 0.8], rotate: true, trail: 30s }
  view3d:
    model: model.glb # optional
    rotation_offset: 0
    fallback: { generator: agv_box, params: { size: [1.2, 0.8, 0.4] } }
    bindings:
      "nodes.fork.position.y": attributes.lift_height
  templates: { tooltip: tooltip.html, popup: popup.html }

states: # persistent conditions of the entity
  - id: error
    priority: 100
    when: "status == 'error'"
    parts:
      beacon: { color: "#e24b4a", effect: blink }
      body: { color: "#791f1f" }
    templates: { popup: popup-error.html }
  - id: low-battery
    priority: 50
    when: "attributes.battery < 20"
    parts:
      battery: { color: "#ef9f27" }

events: # transient effects of bus events
  - id: danger-zone
    on: zone.entered
    when: "event.zone.type == 'danger'"
    duration: 10s
    parts:
      beacon: { color: "#e24b4a", effect: pulse }
    templates: { popup: popup-danger.html }
    auto_open: popup
  - id: offline
    on: connector.lost
    duration: until_cleared # ended by connector.restored
    view2d: { opacity: 0.4, badge: offline.svg }
```

**People in attributes.** An attribute of type `person` names someone: a
bench's operator, the badge that clocked in, a forklift's driver. Views show
it as they show people: as it is with `full`, as the pseudonym that
person's own entity has in the view with `anonymized` (so the two are linked,
never named), and not at all with `hidden` or `aggregated`. Filters see it the
same way, so they cannot single anyone out through it. The history does not
keep it: who worked where would outlive people's own 7 days. The server gives any
entity with people assigned to it now the attribute `assigned`
([people.md](people.md#who-is-assigned-now)), shown the same way: templates read it
as `attributes.assigned`, a list.

```yaml
attributes_schema: { phase: string, operator: person }
```

**Locations in attributes.** An attribute of type `location` holds the code of a
storage location ([maps.md](maps.md#their-state)): the slot a vehicle is heading for,
where a pallet was put. The entity's window lists it with a **Show on the map** link
that rings the location's cell.

```yaml
attributes_schema: { mission: string, target: location }
```

The history ([ADR-0023](adr/0023-history-and-replay.md)) keeps an entity's
status, tags, parent and the attributes its widget declares in
`attributes_schema` (all of them when it declares none). `history` leaves some
out, those that change all the time or say too much:

```yaml
history: { exclude: [ap_candidates] }
```

Numbers (a battery, a signal) are kept at most every 10 s, with their latest
value. `numbers_every` keeps them more often, as the survey robot does for its
signal, so that a heatmap cell gets its own readings:

```yaml
history: { numbers_every: 1s }
```

YAML note: `on:` is a plain key. FloorMesh reads configuration with YAML 1.2
booleans, so `on`, `off`, `yes` and `no` stay strings, and only `true` and
`false` are booleans.

### How the look is resolved

Every variant (state or event) is a **partial override** of the base. For an
entity, the server merges key by key: the base, then the view's
`widget_overrides`, then the active states by **increasing** priority, then the
active events from **oldest to newest**. Later layers win. Two states that
touch different keys therefore combine: an AGV in error with a low battery has
both a red beacon and an orange battery.

- **States** use the [expression language](expressions.md) over the entity
  (`status`, `attributes.*`, `tags`, `position.*`, ...).
- **Events** start when a bus event of type `on` happens and `when` holds.
  `when` sees the entity and `event.*` (for example `event.zone.type`). An event
  lasts `duration`, or with `until_cleared` until its clearing event:
  `zone.exited` of the same zone for `zone.entered`, `connector.restored` for
  `connector.lost`, or the event named in `until`. Connector events apply to
  every entity of that source, door events (`door.forced`, `door.fault`...)
  to the opening's entity. A repeated event restarts its occurrence.
- `auto_open` asks clients to open a template once per occurrence. The
  resolved state carries the occurrence's id. The web client opens it in place
  of the current popup only when an event opened that one too; next to a popup
  someone opened, in a window of its own, one at a time. Either closes when the
  occurrence ends. Viewers may turn them off (**on events**, next to **Popups**;
  [ADR-0043](adr/0043-popups-events-open.md)).
- `bindings` drive model nodes with entity values. The server evaluates them.
  In 3D, `nodes.<part>.position.<axis>` moves that part of the model by the
  value, metres along the model's axis (glTF: `y` up, `-z` the model's left), turned
  with the entity: node names are part names, as in the procedural stand-ins (the
  forks of `agv_box` are the part `fork`, an elevator car's leaves `door_left` and
  `door_right`).
  Rotation and scale bindings are not drawn yet
  ([ADR-0019](adr/0019-3d-rendering.md)).

### Size and route from the entity

Two things of `view2d` may come from the entity itself, as expressions:

```yaml
view2d:
  size: [1.2, 0.8]
  size_from: attributes.size   # length and width, metres: its first two numbers
  route_from: attributes.route # points [x, y] or [x, y, floor] of the site: where it is to go
view3d:
  fallback:
    generator: agv_box
    params: { size: [1.2, 0.8, 0.4] }
    params_from: { size: attributes.size } # the model's size too
```

- `size_from`: an entity that tells its size (a VDA 5050 vehicle's factsheet)
  is drawn at it; while it tells none, or a size that is not one (zero, more
  than 100 m), `size`.
- `route_from`: where the entity is to go (a vehicle's order), drawn dashed
  from where it is through its points, in 2D and on the floor in 3D; at most
  500 points. The resolved `view2d.route` carries them
  ([ADR-0047](adr/0047-vda5050-in-and-out.md)). A point may say its floor
  (`[x, y, floor]`, a VDA 5050 order through an elevator), and `view2d.route_floors`
  then has each point's (`null`: the entity's). Each floor shown draws its part of
  the route, even before the entity gets there. In 3D, two floors shown whose parts
  meet in plan (within 3 m: a shaft) are joined by a dashed line straight up;
  otherwise a label at each end says where the route goes (`↑ O1`) or where it
  comes from (`↑ from O0`), up or down by the floors' elevations
  ([ADR-0067](adr/0067-vda-5050-3-0.md)).

### What clients receive

With every entity, the [WebSocket](../contracts/ws-protocol.md) sends a `ResolvedWidget`: the
widget id, the active states and events, the style of each overridden part
(colour and `none`/`blink`/`pulse` effect), the resolved `view2d` and `view3d`,
the templates to use, `auto_open`, and `severity`: the worst of the active
states' (`info`, `warning`, `critical`), for summaries such as a cabinet that
shows how its switches are doing. A state gets one with `severity:`.
Administrators can inspect it for any
entity with `GET /api/widgets/resolve/{entity}`.

### Moving entities by hand

`interaction` lets authorized people place and move a widget's entities in a
view ([ADR-0017](adr/0017-manual-entities-and-dragging.md)):

```yaml
interaction:
  draggable: true
  rotatable: true
  snap: 0.5 # metres; the server rounds positions to this grid
  within: [picking, storage] # zone types it may be put in; empty: anywhere
  floors: [] # floors it may be put on; empty: any floor of the view
  create: true # people may add new ones from the view's palette
```

Moving also needs the team permission `entities:move` on the view (never
implicit, not even for administrators) and a source that accepts positions
from people. Entity tags override the widget: `draggable` allows it, `locked`
forbids it. Clients get the result in `ResolvedWidget.interaction` (`null` when
the entity cannot be moved by hand).

### Actions

`actions` are what people with the team permission `entities:operate` on a
view may do with a widget's entities, from their window
([ADR-0025](adr/0025-places-and-shop-floor-devices.md)): set some of their
attributes, send their device a command, or call another system about them.

```yaml
actions:
  - id: start
    label: Start the order
    when: "attributes.phase == 'setup'" # offered only while it holds
    fields: # asked in the window; checked again by the server
      - { id: order, label: Order, type: string, required: true }
      - { id: pieces, type: integer, min: 1, initial: 10 }
    set: { phase: running, order: "{order}", pieces: "{pieces}" }
    style: primary # default | primary | danger
  - id: test
    label: Test the siren
    command: { name: test, args: { seconds: 5, note: "test by {who}" } }
    confirm: Sound the siren for 5 seconds?
  - id: analyse
    label: Ask for an analysis
    fields:
      - { id: depth, type: integer, min: 1, max: 3, initial: 1 }
    call:
      integration: bench-analysis # an HTTP integration (docs/integrations.md)
      args: { depth: "{depth}" } # its parameters
      message: "The bench says {state}" # shown in the window, over its results
      attributes: { last_analysis: "{state}" } # set from its results
      post: { text: "Analysis: {state}", severity: "{level}", code: "{code}" } # its journal
```

An action does `set` (attributes the widget declares), `command` (sent to
the entity's device through its connector) or `call` (an
[HTTP integration](integrations.md), the entity as its `{entity.…}`). `"{field}"` stands for a field's
value, typed; in a longer text, for its text. Field types are `string`,
`integer`, `number`, `boolean` and `choice` (with `options`). Clients get the
actions offered now in `ResolvedWidget.actions`, only when they may run them.
`POST /api/views/{view}/entities/{id}/actions/{action}` with
`{"fields": {...}}` runs one: `409` when it is not offered now, `422` for
fields that do not fit. Each run is audited (`entity.action`), 60 a minute at
most per user. Attributes set on an entity from a connector live until the
connector reports them otherwise; on an entity placed by hand they are
stored. Commands go to the entity's connector, which says how they went
([connectors.md](connectors.md#commands)). The demo's carts are loaded and
emptied this way, and its AGVs stopped and resumed.

A `call` runs the integration with the operator's name in its log. Once it
answered (a 2xx, or the same request's cached answer), the window shows its
`message` and its result values until the next action, and its `attributes`
are set as `set` would; `"{name}"` there stands for a result, typed. An answer
of another status, a refused call (a host it may not reach, a parameter
missing) or one without an answer within its timeout is `refused` or
`timed_out`, with why, and sets nothing. An action that calls an integration
since removed answers `409`. Its `post` puts a message in the entity's journal
once it answered ([messages.md](messages.md)), from `action:<id>`: `{name}` is a
result, and a `severity` that is none of `info`, `warning`, `error` and
`critical` is `info`.

### Metrics

`metrics` are numbers the server works out from an entity's data over time
([ADR-0026](adr/0026-derived-metrics.md)), in `metrics` of the entity:

```yaml
metrics:
  - { id: rate, kind: rate, of: attributes.pieces, window: 15m, per: 1h } # pieces an hour
  - { id: hour, kind: rate, of: attributes.pieces, window: 1h }
  - { id: vs_hour, kind: ratio, ratio: [rate, hour] } # the last 15 min against the hour
  - {
      id: running,
      kind: time_in,
      when: "attributes.phase == 'running'",
      window: 1h,
    }
  - { id: stops, kind: count, when: "status == 'stopped'", window: 8h }
  - { id: mean_15m, kind: mean, of: attributes.temperature }
```

`rate` is how much a counter grows `per` unit of time (an hour by default;
a counter going back to less than half was reset, and grows again from zero;
going back less, a reading was off and it did not grow), `sum` how much it
grew, `mean` a number's mean weighted by time, `count` how many times `when`
became true, `time_in` the share of the time it held (0 to 1), `ratio` a
metric declared before it over another. The window is 15 minutes by default;
`window: shift` looks back to the start of the current shift, and
`productive: true` counts only the time in shifts and out of planned stops
([shop-floor.md](shop-floor.md#shifts-and-planned-stops)).
Until a window has seen a minute of data a metric is `null`, as is a ratio
over zero. A window sees data from the first value it reads: a bench on the map
before its counter reports covers nothing until then, so that a rate over the
shift and one over the last 15 minutes count the same minutes after a break. The server sets them every 2 seconds, to 4 significant digits: they
reach the views, the popups (`{{metrics.rate}}`), the expressions
(`metrics.vs_hour < 0.7` in a state or an alarm rule), the history and the
replays. At a restart they read their window back from the history. The
server keeps running totals of what each metric reads (growth, times it became
true, time held), so working one out costs the same however long its window,
a shift of readings included. People's entities have none. The demo's sensors show their mean temperature over the
last 15 minutes.

### Totals

`totals` are counters whose growth the server keeps by the hour, for years
([ADR-0048](adr/0048-energy.md)): energy from a meter, pieces from a workbench.
They are what reports over days and months, and energy per piece, are made of:

```yaml
totals:
  - { id: energy, of: attributes.energy, unit: kWh }
  - { id: pieces, of: attributes.pieces, unit: pieces }
```

`of` reads a number that grows; one that goes back to less than half of what it
read was reset (or the device replaced) and grows again from zero, one that goes
back less read wrong and did not grow. The growth between two readings is spread
over the hours between them in proportion to time, so an hour's total does not
depend on where readings fall. Each hour also says how much of it was
measured: the time between readings at most 15 minutes apart. An entity its
source reports without a change counts as read: a counter that stands still is
not a silent one. A source that tells a counter only when it changes (a device
that sends each piece as it is made, and nothing in between) leaves the hours
it stands still for more than 15 minutes unmeasured, though nothing was missed:
have it report now and then, or read its coverage as how often it spoke. A hole
in the readings is spread too, so sums stay right, but the hours it covers say
they were not measured; a hole longer than 7 days starts the counter again. People's entities have none. See
[history.md](history.md#hourly-totals) for where they are kept.

`meter` makes a widget's entities meters: what they measure (`carrier`), which
of its totals is their reading and which of its `rate` metrics their power or
flow ([energy.md](energy.md#meters)):

```yaml
meter: { carrier: electricity, total: energy, rate: power }
```

### OEE

`oee` says how a widget's entities produce, for their overall equipment effectiveness
([oee.md](oee.md), [ADR-0055](adr/0055-oee.md)): when they run, are set up or are
stopped by a problem (and why), which of its `totals` count the pieces made and those
scrapped, and their ideal cycle. The server keeps their time in each state by the hour,
for years, and works their OEE out:

```yaml
totals:
  - { id: pieces, of: attributes.pieces, unit: pieces }
  - { id: scrap, of: attributes.scrap, unit: pieces }
oee:
  running: "attributes.phase == 'running'"
  setup: "attributes.phase == 'setup'"
  stopped: "attributes.phase == 'stopped'"
  reason: attributes.reason
  pieces: pieces        # one of the totals above: every piece made, good or not
  scrap: scrap
  cycle: 45s            # the ideal cycle, a piece...
  cycle_of: attributes.cycle_time   # ...unless the entity says it (seconds), an order's
  micro_stop: 2m        # shorter stops count as run time, lost to performance
```

Its entities then have their live OEE among their metrics (`oee`, `availability`,
`performance`, `quality` of the current shift, `oee_hour` of the last hour, and
`unexplained`, how long the stop going on has gone without a reason), which its own
metrics do not name.

### Asset Administration Shells

`aas: {export: true}` serves a widget's entities as Asset Administration Shells:
each view that shows them is an AAS repository of them, at
`/api/views/{view}/aas/v3` ([aas.md](aas.md#floormesh-as-an-aas-server),
[ADR-0049](adr/0049-asset-administration-shell.md)), with their status, the
attributes `attributes_schema` declares (but those of type `person`), their metrics
and their totals. People's entities are never exported, whatever their widget says.
The example workbench and meters export theirs.

### Alarms

An entity with open alarms ([alarms.md](alarms.md)) has `alarm`, which states
may read: `alarm.priority` (the most pressing: `urgent`, `high`, `medium`,
`low`), `alarm.active`, `alarm.acknowledged` (all of them taken in charge) and
`alarm.count`; `null` without alarms, or with only shelved ones. The
workbench's screen blinks red while an alarm about it waits:

```yaml
- id: alarm
  priority: 80
  when: "alarm.active and not alarm.acknowledged"
  severity: critical
  parts: { screen: { color: "#e24b4a", effect: blink } }
```

### Presence

`presence` says how often a widget's entities are heard from
([ADR-0037](adr/0037-presence.md)). An entity its source has not spoken of for
`offline_after` (at least 5 s; since the server started, if never) gets the status
`offline`; its source's next message gives back the status it had, unless the
message says another. A repeated message that changes nothing counts as a sign
of life. `expected` says when it should be heard from: `always`, or `in_shift`
(while its place works, [shop-floor.md](shop-floor.md)).

```yaml
presence: { offline_after: 30s, expected: always }
states:
  - id: missing
    priority: 110
    when: "status == 'offline' and presence.expected"
    severity: critical
    view2d: { opacity: 0.5 }
```

The entity then has `presence`, which states, view filters and alarm rules read:
`presence.offline_since` (when it went silent, `null` while heard from),
`presence.expected` and `presence.status_before` (the status to give back). Its
window says since when it has not been heard from. The demo's sensors declare it,
`sensor-04` falls silent for two minutes every six, and the alarm rule
`device-offline` raises a medium alarm (no siren) for an expected device offline for
30 s.

### Probes

`probes` are [integrations](integrations.md) the server calls about an entity when
something happens to it: when a probe's `when` becomes true on the entity (it did
not hold before, or the entity just appeared holding it). Its answer goes into the
entity's [journal of messages](messages.md) (`post`) and its attributes
(`attributes`), as an action's `call` would.

```yaml
probes:
  - id: diagnose
    when: "status == 'error'"
    integration: agv-diagnosis
    args: { lot: "{attributes.lot}" } # its parameters, templates over the entity
    cooldown: 1m # at least this long between two calls for one entity (10 s at least)
    post: { text: "Diagnosis: {cause}. {advice}", severity: "{severity}" }
    attributes: { diagnosis: "{cause}" }
    failures: false # true: also a warning in the journal when the call fails
```

A probe never asks an offline entity (its status, or its [presence](#presence)): a
test bench that does not answer gets no request for a detailed analysis. Nor does
one start when the entity comes back from offline: what a device reports then is no
change seen live. Its calls
are `probe:<id>` in the integration's log, a few at a time. The demo's AGVs ask the
fleet manager why they stopped (`agv-diagnosis`, answered in development by the
token service, `scripts/dev-jwt.sh`); without it the calls fail quietly.

### Stations

`station` makes a widget's fixtures on maps live entities fed by their devices
by role ([shop-floor.md](shop-floor.md#stations-workbenches-time-clocks-sirens)):
`kind` (which `match.kind` must be), `devices` (a `role` each, the station's
`attributes` read from the device, and maybe its `status`) and the `offline`
status.

### Relations

An entity widget may say which other entities its entities are related to,
from their attributes. The server draws each relation as a link between the
two, with a link widget, when the view shows both
([ADR-0021](adr/0021-links.md)):

```yaml
relations:
  - id: ap # the relation, and the kind of its links
    to: attributes.ap # an id...
    max: 1
  - id: ap_candidates
    to: attributes.ap_candidates # ...a list of ids, or of objects with an `id`
    max: 3 # the first three
```

The fields of an object besides its `id` (`{id: AP-02, rssi: -71}`) become the
link's `relation.*`. Values that are not ids, the entity itself and repeats
are skipped.

## Link widgets

A widget of `type: link` draws **links**: the cables stored with a view and
the relations derived from attributes ([ADR-0021](adr/0021-links.md)). It has
a `line` instead of an icon and a model, and no parts, events or interaction.
Its `match.kind` is a cable's kind (`ethernet`, `fiber`) or a relation's id
(`ap`); `relations[].widget` or a cable's `widget` can also name it. The
built-in `generic-link` draws what no other link widget matches.

```yaml
id: wifi-association
type: link
match: { kind: ap }
endpoints: [agv, access_point] # kinds its cables may join; empty: any
base:
  line:
    color: "#378add"
    width: 1 # in `unit`
    unit: px # px: the same on screen at any zoom; m: metres on the floor
    dash: [4, 3] # dash and gap, repeated; [] solid
    casing: null # an outline under the line
    opacity: 1
    arrows: none # none | a | b | both
    flow: 0 # dashes moving along the line, `unit` per second (negative: b to a)
    effect: none # none | blink | pulse
states:
  - id: weak
    when: "relation.rssi < -75"
    line: { dash: [1, 3], opacity: 0.6 }
  - id: ap-offline
    priority: 100
    severity: critical
    when: "b.status == 'offline'"
    line: { color: "#e24b4a" }
```

States read the link: `kind`, `origin` (`link` or `relation`), `status` (a
cable's `planned`, `installed`, `faulty`, `retired`), `length` in metres,
`attributes`, `tags`, `relation.*`, and its two ends, `a` and `b`, each with
`id`, `kind`, `status`, `port` and `port_state` (what the entity's
`attributes.ports` holds for that port: `a.port_state.status == 'down'`).
Clients receive a `ResolvedLinkWidget` with every link: the widget, its active
states, the resolved `line`, the templates and the severity. Views restyle
links with `widget_overrides` like any widget. In the studio, **New widget**
with "Draws: links" starts one with a line; it is edited as YAML. The examples
(`examples/widgets/`) have `wifi-association` and `wifi-candidate` for the
AGVs' relations, `ethernet-cable` (red when a port is down, dashed red when an
end is offline, orange beyond 90 m) and `fiber-cable`.

## Parts: one mechanism for 2D and 3D

- **Icons** are SVG, with a `viewBox`. Its centre is the entity's position and
  its right (`+x`) is the entity's front. Each filled shape's `fill` is its base
  colour, and `data-part` (on the shape or a parent group) names its part.
  Shapes without a part are never recoloured. Strokes, text and images are
  ignored.
- On load, the server **triangulates the icon into a flat mesh**: vertex
  colours from the fills, and a custom glTF attribute `_PART` holding each
  vertex's part index (`-1` for none). Icons and models are thus the same kind
  of object, and clients recolour a part by changing one palette entry.
- **Models** (`.glb`) must carry vertex colours (`COLOR_0`, linear as glTF specifies) and `_PART` on every
  primitive. No UV or texture is needed. Every declared part must appear in the
  icon and in the model.
- **Procedural models** (`view3d.fallback`) stand in for missing models, or
  are the model ([ADR-0022](adr/0022-procedural-models-and-openings.md)). See
  below. Without any 3D, clients lay the flat icon on the floor.

## Procedural models

A mesh generator makes a model from parameters, in metres, standing on the
entity's position with its front towards the entity's heading. Plugins add
more ([plugins.md](plugins.md#mesh-generators)); `GET /api/widgets/generators`
lists those installed, with their parts and parameters (JSON Schema), and the
studio's **Icon & parts** tab shows them as a form, each parameter set there or
taken from the entity. The simulator's **3D** button shows the model.

| Generator      | Parts                               | Parameters (defaults)                                                                                         |
| -------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `box`          | `body`                              | `size` [l, w, h] (1, 1, 1)                                                                                    |
| `agv_box`      | `body`, `beacon`, `battery`, `fork` | `size` (1, 1, 1)                                                                                              |
| `access_point` | `body`, `ring`                      | `diameter` (0.35), `thickness` (0.06), `height` above the position (0), `mount` flat or wall                  |
| `rack_unit`    | `body`, `status`                    | `units` (1), `depth` (0.3), `width` (0.44), `ports` (24)                                                      |
| `sensor`       | `body`, `led`                       | `size` (0.12, 0.08, 0.05), `height` (0)                                                                       |
| `cylinder`     | `body`, `band`                      | `diameter` (0.16), `height` (0.55), `band` (yes)                                                              |
| `cart`         | `body`, `load`                      | `size` [l, w] (1.2, 0.8), `deck` (0.3), `handle` (1), `load` height (0.5; 0 for none)                         |
| `person`       | `body`, `head`                      | `height` (1.75), `width` (0.45)                                                                               |
| `camera`       | `body`, `lens`                      | `size` (0.3, 0.15, 0.15), `height` (0)                                                                        |
| `cabinet`      | `body`, `door`                      | `units` (42, 44.45 mm each), `width` (0.6), `depth` (0.8), `mount` floor or wall, `base_z` (0), `glass` (yes) |
| `workbench`    | `body`, `screen`, `light`           | `size` [l, d] of the top (1.6, 0.8), `height` (0.9), `terminal` (yes), `light` (yes)                          |
| `terminal`     | `body`, `screen`, `pad`, `light`    | `height` of the screen (1.2), `pedestal` (yes; no: on a wall)                                                 |
| `siren`        | `body`, `beacon`                    | `height` (2.6), `pole` (no: on a wall)                                                                        |
| `elevator_car` | `body`, `door_left`, `door_right`   | `size` [depth, width, height] (1.4, 1.1, 2.3), `door` width (0.9), `door_height` (2.1)                        |

`workbench` is a top on four legs with a shelf, a terminal on a pole and a stack
light, whose screen and lamp the widget colours by state; `terminal`, a time clock
or badge reader with its screen, badge pad and light
([shop-floor.md](shop-floor.md)); `siren`, a siren's horn with its beacon on top
([alarms.md](alarms.md#sirens)); `elevator_car`, an elevator's car, its door to the front,
whose two leaves the `elevator` widget slides apart with a binding on each, by how far the
server says they have slid (`attributes.car.leaf`,
[maps.md](maps.md#stairs-ramps-and-elevators)).

A generator can also say where its model holds other things: the `cabinet`'s
units. Devices inside an entity drawn with it (`parent`, with
`attributes.slot`, their lowest unit, and `attributes.units`, 1 by default)
are drawn in 3D inside it, at their height, their front on its rails; the
cabinet's popup lists their units and warns of two devices sharing one, or of
one that does not fit. Their cables start from there too. The example
`cabinet` takes `units`, `mount` and `base_z` from its entity, the `switch`
its `units`.

Every example widget has one ([ADR-0022](adr/0022-procedural-models-and-openings.md)),
so nothing lies flat on the floor in 3D: the access point, the cabinet and its
switch, the sensor, the extinguisher, the cart, the person, the camera, the
AGV and the forklift, the doors' devices and the built-in `generic` (a small
box).

The examples for doors, gates, sectional doors and windows (`door`, `gate`,
`sectional-door`, `window`) colour the part `leaf`, which the map's leaves
take, and a status lamp at the top of the opening (`params_from: {height:
attributes.head}`): green open, blue moving, orange at fault, blinking red
forced (with the popup opening by itself until it closes). Their devices are
`door-contact` (kind `contact`), `actuator` (kind `actuator`) and
`radio-receiver` (kind `receiver`); see [openings.md](openings.md).

`survey-robot` (kind `survey_robot`) is the demo's WiFi survey robot: its
antenna goes orange below -67 dBm, red below -75 dBm (a dead zone) and blinks
grey on no access point.

```yaml
view3d:
  fallback:
    generator: cabinet
    params: { units: 42, width: 0.6, depth: 0.8 }
    params_from: { units: attributes.units } # the entity's own, when it has one
    parts: { door: body, leds: status } # the generator's parts as the widget's
```

- `parts` maps the generator's parts onto the widget's. A generator's part
  the widget does not have (by name or here) goes to its `body`; pieces
  without a part keep their colour.
- `params_from` takes parameters from the entity. A missing value keeps the
  parameter of `params`, and parameters the generator refuses give the
  widget's own model. Each other combination is a model of its own
  (`fallback-<digest>`): the server builds it when a client first asks, and
  clients draw the widget's own model until it arrives.
- The generator and the names in `params_from` are checked when the widget
  is loaded or published.

## API

All public, since share-link visitors need them and they hold no site data:

| Endpoint                                    | Content                                                                                                      |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `GET /api/widgets`, `GET /api/widgets/{id}` | Definitions, with the URLs of their meshes and files                                                         |
| `GET /api/widgets/{id}/meshes/{name}.glb`   | Icon and model meshes (`fallback.glb` for the procedural model, `fallback-<digest>.glb` for an entity's own) |
| `GET /api/widgets/generators`               | The procedural generators installed: parts and parameters                                                    |
| `GET /api/widgets/{id}/files/{name}`        | Templates (served as `text/plain`) and badges (SVG, sandboxed)                                               |

Mesh and file URLs carry the package's checksum (`?v=…`), so browsers never
draw an old version from their cache.

Templates are Mustache: `{{id}}`, `{{attributes.battery}}`,
`{{#attributes.load}}…{{/attributes.load}}`. Clients render them and sanitize
the result with DOMPurify. `{{#number}}{{metrics.rate}}{{/number}}` writes a number as
the person's language does, two decimals at most (`19.97` in English, `19,97` in
Italian), or, in an intranet's `<floormesh-entity>` and `<floormesh-card>`, as the
page's language does ([embedding.md](embedding.md#their-language)); a value outside it is
written as it comes, so that a number in an attribute keeps its point. What a template can show is limited to what the
view lets through (people's names, for instance, are removed when the view
anonymizes them).

## Widgets defined in the web client

Besides packages on disk (**system widgets**: the built-in `generic` and those of
`FLOORMESH_WIDGETS_DIR`), widgets can be defined in the web client and stored in
the database, with versions like maps: at most one draft, created from the
published version on the first change; publishing archives the previous version;
a rollback publishes an archived one again
([ADR-0018](adr/0018-widgets-in-the-database.md)). System widgets are read only,
but they can be cloned: a published widget with the id of a system widget
replaces it, and deleting it brings the system one back.

The catalog is open to every signed-in user; everything else needs the
permission `widgets:manage` (a team permission for the whole workspace, which
instance administrators also have; the demo's team `Designers`, user
`designer`, holds it).

### The studio

**Widgets** is the catalog: every widget with its parts, states, events,
templates, what people may do with its entities, and, for those who manage
widgets, where it is used, its versions, and the actions **New widget**,
**Clone**, **Replace with my own** (a system widget), **Edit**, **Publish draft**,
**Roll back** and **Delete**.

**Edit** opens the widget's draft, in tabs:

- **Definition**: what it draws (kind, tags, condition), its attributes, parts,
  look (icon, size, heading, trail, opacity, badge, popup, tooltip) and whether
  people may move its entities; or the whole definition as **YAML**, kept in
  sync. Both are checked as you type against the published JSON Schema
  (`contracts/documents.schema.json`, `WidgetSpec`), and by the server when
  saved.
- **Icon & parts**: the icon as written; click a shape to put it in a part (a
  new part is declared at once), give parts their base colour, and compare with
  the mesh the server made of the saved icon, which is what clients draw.
  Warnings for declared parts no shape uses, and for a size that stretches the
  icon. The `.glb` model and the procedural stand-in are chosen here too.
- **States & events**: conditions and priorities; events with a duration or a
  clearing event (any event of the bus, suggested as you type), popups that open
  by themselves; part colours and effects.
  Next to them, a **simulator** draws a sample entity with the saved draft, with
  the status, attributes and tags you give it and events you fire by hand, which
  end after their duration, blinking and pulsing as clients draw it.
- **Templates & files**: each template next to its preview on the simulator's
  entity, rendered and sanitized as clients do it, with where it is used; other
  files (badges, extra icons) are uploaded or deleted.

Saving sends the changed files, then the definition, with the draft's ETag: if
someone else saved in between, reload theirs or overwrite with yours. A draft
that does not build can be saved, not published: its problems are listed.

### Checks and publishing

A version is checked like a package on disk (definition, files, parts, sizes),
and SVG files may not run or fetch anything: no scripts, event handlers,
embedded documents, or references to other files and sites.

Publishing, a rollback or a deletion takes effect at once, without a restart:
the server draws with the new widgets, keeps the event occurrences whose rule is
still there, and tells every live subscriber (a `widgets` message, then a fresh
snapshot; see [the WebSocket protocol](../contracts/ws-protocol.md)). Published
widgets are loaded again when the server starts.

### Studio API

| Endpoint                                                            | Does                                                                                                                                                                                                                                                                                              |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/widgets/catalog`                                          | Every widget: `system`, `custom` (defined here), published and draft version numbers, and whether you may manage them                                                                                                                                                                             |
| `POST /api/widgets`                                                 | `{id, name?, kind?, clone?}`: a new widget, from scratch (a starter icon) or cloned from another; its first version is a draft                                                                                                                                                                    |
| `DELETE /api/widgets/{id}`                                          | Deletes a widget defined here (refused while published maps place it and no system widget would replace it)                                                                                                                                                                                       |
| `GET /api/widgets/{id}/draft`                                       | The draft: definition, files, `problems`, `etag`                                                                                                                                                                                                                                                  |
| `PUT /api/widgets/{id}/draft/spec`                                  | Replaces the definition (JSON, or YAML with `Content-Type: application/yaml`)                                                                                                                                                                                                                     |
| `PUT`, `GET`, `DELETE /api/widgets/{id}/draft/files/{name}`         | A file of the draft: `.svg`, `.glb` (5 MiB) and templates `.html`, `.mustache`, `.txt` (64 KiB, UTF-8)                                                                                                                                                                                            |
| `POST /api/widgets/{id}/preview`                                    | `{entity?: {kind, status, attributes, tags}, events?: [{rule, age}]}`: how the **draft** draws a sample entity, with events as if they had happened `age` seconds ago; with the draft's definition and the URLs of its meshes (`/draft/meshes/{name}.glb`) and files. Nothing reaches the runtime |
| `POST /api/widgets/{id}/publish`, `POST /api/widgets/{id}/rollback` | Publishes the draft; publishes an archived version again (`{version}`)                                                                                                                                                                                                                            |
| `GET /api/widgets/{id}/versions`                                    | Its versions                                                                                                                                                                                                                                                                                      |
| `GET /api/widgets/{id}/usage`                                       | Published maps placing it as a fixture, views that tweak it or select its kind, the live entities it draws                                                                                                                                                                                        |

Changes to the draft accept `If-Match` with its `etag`, and are refused (412) if
someone else changed it in between. Every change is in the audit log.

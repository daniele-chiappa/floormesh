# Connectors

Connectors move data in and out of FloorMesh. **Inbound** connectors translate
an external source (a fleet manager, an MQTT broker, a simulator) into the
entity model. **Outbound** connectors forward bus events to other systems. The
backend only knows connector _types_ through a registry, so a third party can
ship a new type as a separate pip package.

## Configuring instances

Connector instances are kept in the database
([ADR-0032](adr/0032-connector-instances-in-the-database.md)), each as written,
with a revision and who manages it. They may come from the YAML file named by
`FLOORMESH_CONNECTORS_FILE`:

```yaml
connectors:
  - id: sim # instance id: the `source` of every entity it creates
    type: simulator # connector type (entry point name)
    enabled: true # optional, default true
    lost_after: 10s # optional: silence after which it counts as lost
    manual_positions: false # optional: people may place its entities in views
    config: # validated by the type's own config model
      floor: A1
      agvs: { count: 5, route: [[6, 6], [54, 6], [54, 24], [6, 24]] }
```

`manual_positions: true` is for connectors that know assets but cannot locate
them: people with `entities:move` may then place those entities in views
([ADR-0017](adr/0017-manual-entities-and-dragging.md)). The connector stays
their owner, and a position it sends later wins. The positions people gave are
kept in the database and given back when the connector brings the entity
back after a restart. Entities that people create belong to the system source
`manual`, an id no instance may take.

### The file and the database

At every start the backend reads the file and writes its instances into the
database: new ones are added, changed ones updated, and those the file no longer
has removed. They are **managed by the file**: read-only anywhere else. An
instance can be **taken over**: it is then managed in the database, changed
there, and the file's entry of that id is ignored from then on (the log says so
at start). Instances can also be made in the database directly, by users with
the permission `connectors:manage` (a team permission for the whole workspace;
administrators have it). Every change is audited.

The file is checked as a whole when the backend starts, every instance of it,
disabled ones too: one problem refuses the start, and every problem is listed,
so a typo never goes unnoticed. Unknown keys are errors too. An instance of the
database that cannot be built at start (a variable it reads is gone) leaves the
others running: its health is `error`, and says why.

Clearing `FLOORMESH_CONNECTORS_FILE` leaves the file's instances in the
database, read-only, until they are taken over.

The demo has both: its `connectors.yaml` is the file, and the instances of its
`connectors-database.yaml` (`sim-yard`, two forklifts) are written into the
database when they are missing (with the file only), for the Connectors page to
edit.

### Changes while running

A change to an instance of the database applies at once, to that instance only:
the others, the live views and the backend go on.

| Change                       | What happens                                                                     |
| ---------------------------- | -------------------------------------------------------------------------------- |
| Made                         | It starts                                                                        |
| Changed                      | It restarts with its new definition (an unchanged save does nothing)             |
| Disabled (`enabled: false`)  | It stops. Its entities stay, and are **not** offline: stopping on purpose is no loss, and nothing is recorded as one |
| Enabled                      | It starts again                                                                  |
| Restarted                    | It starts again as it is (the file's instances too: nothing they say changes)    |
| Removed                      | It stops, and the entities of its source go, as after a restart of the backend   |

An instance that was lost (its broker gone) and is changed or restarted
announces `connector.restored` once it connects again, so its entities are no
longer offline.

`GET /api/connectors` reports the health of each instance, and
`GET /api/connectors/types` lists the available types with the JSON Schema of
their config.

### In the web client

**Connectors** (in the header) lists every instance with its state, its
messages and their rate, and its last error, refreshed every two seconds.
Opening one shows its definition, as a **form** made from its type's schema or
as **YAML** (what the form cannot draw, such as a mapping's attributes, is YAML
in place), and its log. With `connectors:manage`: **Check** says whether it
could be saved, **Test connection** tries its connection without saving (an OPC UA
server's certificate not trusted yet comes back with it, to accept), **Save**
applies it at once, **Stop**/**Start** in the list disable and enable it,
**Restart** starts it again, **Remove connector** removes it and its entities,
and **Take over** makes an instance of the file editable here. Without the
permission, and for the file's instances until they are taken over, the page is
read-only. Secret fields ask for a reference, never the secret.

**New connector** starts from what is connected: each type is listed with what it
connects ("Devices that publish to an MQTT broker", "Another system that sends data
over HTTP"…). The form names each field in the person's language with its key beside it
(the key the YAML writes), marks the required ones with `*`, and opens the sections
right under the configuration. For the types that map messages (`mqtt-generic`,
`webhook-in`), **Start from an example** fills in a definition that works and a message
it maps, to change to the devices' topic, ids and floor; the message to try comes before
the mapping. **Check** (and **Create** or **Save** when refused) lists what is to fix
above the form, each problem where it is ("Subscriptions › 1 › Topic: Required: fill it
in."), shows each beside its field, and focuses the first field to fix. Without the
permission, the page says who adds and changes connectors.

For an MQTT inbound connector, **Try the mapping** takes a topic and a payload
as the broker would bring them (for `webhook-in`, a path and a body as they would be
pushed) and shows what they become with the definition
being edited, saved or not: the subscription whose topic matches and what its
`{name}`s captured, the patch (the fields it sets only) or the entity an empty
message removes, what is wrong with the message, and whether the entity is
another source's (its patch would be refused). Nothing is saved or sent: it runs
the connector's own mapping (`POST /api/connectors/instances/try-mapping`).

An outbound instance that delivers at least once ([below](#delivering-at-least-once))
shows its **Deliveries** too: the latest first, each with its event, where it went,
whether it is pending (and when it is tried again), delivered or given up, after how
many attempts, and its last error.

### The API

Anyone signed in reads the instances and their logs; the rest needs
`connectors:manage`. Definitions are JSON, or YAML with a YAML content type
(`application/yaml`), shaped as an entry of the connectors file.

| Request                                             | Does                                                               |
| --------------------------------------------------- | ------------------------------------------------------------------ |
| `GET /api/connectors/instances`                     | Every instance as written, who manages it, its revision            |
| `POST /api/connectors/instances`                    | Make one; it starts at once. `ETag: "<revision>"`                  |
| `POST /api/connectors/instances/check`              | `{valid, problems, issues}`: whether it could be saved, nothing saved; `issues` gives each problem with its `path` into the definition (`["config", "subscriptions", 0]`), its `type` (pydantic's, such as `missing` or `too_short`, or the definitions' own: `secret_literal`, `environment_missing`, `file_unreadable`, `variables_missing`, `type_unknown`, `id_reserved`), its `params` (never the input) and its English `message` |
| `POST /api/connectors/instances/test`               | `{ok, message, certificate}`: try its connection, nothing saved (`certificate`: an OPC UA server's not trusted yet) |
| `POST /api/connectors/instances/try-mapping`        | `{definition, topic, payload}`: what an MQTT message would become  |
| `GET /api/connectors/instances/{id}`, `/yaml`       | One, with its `ETag`; as YAML                                      |
| `PUT /api/connectors/instances/{id}`                | Change it (`If-Match: "<revision>"`); it restarts                  |
| `DELETE /api/connectors/instances/{id}`             | Remove it (`If-Match`), and the entities of its source             |
| `POST /api/connectors/instances/{id}/take-over`     | The file's instance becomes the database's                         |
| `POST /api/connectors/instances/{id}/restart`       | Start it again as it is                                            |

OPC UA has a few more, for FloorMesh's certificate and browsing a server
(`/api/connectors/opcua/…`): [opcua.md](opcua.md).
| `GET /api/connectors/instances/{id}/log`            | What happened to it since the backend started                     |
| `GET /api/connectors/instances/{id}/deliveries`     | Its latest deliveries through the outbox, and how many are pending or given up |
| `POST /api/connectors/{id}/push/{path}`             | A push to a `webhook-in` instance, by the accounts it names (`connectors:push`) |

A change with a stale `If-Match` answers 412, one to an instance of the file
409 (take it over first). Trying a connection connects to the broker as a
client of its own, so the running instance is not thrown off. The log keeps the
last 200 lines of each instance, across its restarts: what was asked (made,
changed, restarted, disabled), its states (connected, error and why, stale),
messages refused (a repeated line is counted, not repeated), and what the
connector warned about.

### Secrets

The fields a type declares as secrets (the MQTT broker's `password`, for
instance) hold a **reference**, never the secret, so that it stays out of the
database, the API, the web client and the logs:

```yaml
broker:
  password: env:MQTT_PASSWORD # the server's environment
  # password: file:/run/secrets/mqtt_password  # a Docker or Kubernetes secret
  # password: ${MQTT_PASSWORD}                 # the environment, as before
```

A secret written as it is (`password: hunter2`) is refused, naming the field and
not the value. References are read when the connector is built, in memory; a
reference that leads nowhere (a variable not set, a file missing) is refused
when the instance is saved, and at start leaves that instance out.

### Environment variables

Other string values can read environment variables, so that hosts and ports
stay out of the definitions too:

```yaml
broker:
  host: ${MQTT_HOST:-localhost} # default when MQTT_HOST is not set
  port: ${MQTT_PORT:-1883} # converted to a number by the config model
```

Variables are substituted after the YAML is parsed, and only inside string
values, so a value can never add keys or instances. `$$` is a literal `$`. Every
missing variable is reported at once. The instance is stored as written: the
variables are read again whenever the connector is built.

## Health and the `connector.lost` event

| State       | Meaning                                                   |
| ----------- | --------------------------------------------------------- |
| `starting`  | Configured and starting up                                |
| `connected` | Delivering (inbound) or accepting (outbound) messages     |
| `stale`     | Connected, but silent for longer than `lost_after`        |
| `error`     | Failed; an inbound `run()` loop is restarted with backoff |
| `stopped`   | Stopped on purpose                                        |

Leaving `connected` for `stale` or `error`, or a `run()` that ends on its own,
publishes `connector.lost` on the bus. Coming back publishes
`connector.restored`. Stopping a connector on purpose (a restart, a new
configuration) publishes neither: nothing would tell its entities are back,
and the history would keep them offline. Widgets
use this pair to show the entities of that source as offline. Health also
counts messages, rejected patches (for example an id owned by another source,
see [ADR-0005](adr/0005-ingestion-semantics.md)), what it dropped for not
keeping up (events out, messages in) and the recent message rate.

## Built-in types

### `simulator` (inbound)

Generates a deterministic scene for demos and development. The same `seed`
always gives the same story.

| Section   | Main keys                                                                                                                   | Entities                                                                                                    |
| --------- | --------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `agvs`    | `count`, `route` (closed loop), `speed`, `battery_start`, `battery_drain_per_minute`, `tags`, `faults`, `id_prefix`, `kind` | `agv-01`… (kind `agv` unless `kind` says) with `battery`, `load`, `lift_height`; status `moving` or `error` |
| `people`  | `count`, `area`, `speed`, `max_pause`                                                                                       | `person-01`… with `name`, `badge`, `role`                                                                   |
| `sensors` | `count`, `area`, `every`, `base`, `amplitude`, `period`, `alarm_above`, `height`, `silences`                                | `sensor-01`… with `temperature`; status `ok` or `alarm`; a silenced sensor says nothing for a while           |
| `wifi`    | `access_points` (a kind), `tx_power`, `exponent`, `noise`, `hysteresis`, `candidates`, `min_rssi`, `obstacles`, `every`     | none: the AGVs get `ap`, `ap_rssi` and `ap_candidates` (`[{id, rssi}]`)                                     |
| `doors`   | a list: `receiver`, `actuator`, `contact` (ids), `at`, `height`, `every`, `travel`, `open_for`, `faults`, `forced`          | per door, a receiver (`command`), an actuator (`position`, `moving`) and a contact (`contact`)              |
| `sirens`  | a list: `id`, `at` (none: no position), `height`, `test_for`, `broken`, `report_every`                                      | per siren, kind `siren` with `sound` (`off`, a tone, `test`); status `ok`                                   |
| `crew`    | `entrance`, `clock` (`reader`, `at`), `benches` (`id`, `at`, `counter`, `terminal`, `badge`, `rate`), `leader`, `shift`, `off`, `stagger` (shifts and breaks one operator after the other, not all at once), `break_every`, `break_for`, `needs_every`, `needs_for`, `slow_every`, `slow_factor`, `fix_for`, `speed`; for the OEE `pace`, `scrap`, `stop_every`, `stop_for`, `reasons`, `unexplained`, `setup_for` | an operator a bench (`op-01`…, kind `person`, `badge`), a team leader (`op-lead`), each bench's counter (`count`, `scrap`), terminal (`phase`: `running`, `paused`, `stopped`, `setup`; `order`, a stop's `reason`, the order's `cycle_time`) and badge reader, the time clock's reader |
| `stock`   | `map`, `articles`, `fill`, `group`, `blocked`, `every` | none: the state of the map's storage locations, and each AGV's `target` |
| `meters`  | `meters` (`id`, `carrier`, `at`, `parent`, `measures`, `base`, `benches`: `bench`, `running`, `paused`, `off`; `noise`, `start`), `every`, `intervention` (`base`, `paused`, `off`: the shares of those loads drawn now, [energy.md](energy.md#a-demos-past)) | a meter each (kind `meter`) with `carrier`, `energy` (its counter), `power` (the mean since its last report, the unit an hour), `measures`, `parent_meter` |
| `elevators` | a list: `id`, `elevator` (its shaft's id), `at`, `stops` (`floor`, `z`), `speed`, `acceleration`, `doors_travel`, `open_for`, `hold_for`, `wait`, `idle`, `report_every` | per car, kind `elevator` with `elevator`, `doors`, `direction` (`up`, `down`), `target` (a floor), `riders`, `vehicle`; status `ok` |
| `stations`, `vehicles` | `stations`: by name, `floor` and `at`; `vehicles`: a list, `id`, `profile` (the map's), `stations` (two or more), `dwell`, `kind`, `tags` | per vehicle (kind `agv` unless `kind` says) with `profile`, `size`, `route`, `mission` (`from`, `to`) or `station`; status `moving` or `idle` |

A sensor's `silences` (`sensor` number, `after`, `duration`, `every`, like the
AGVs' `faults`) keep it quiet for a while: with a widget's `presence`, it then
goes `offline` ([ADR-0037](adr/0037-presence.md)).

With `wifi`, each AGV hears the entities of kind `access_points` where they are
now, so an access point moved by hand in a view changes which AGVs use it. The
received power follows a log-distance model (`tx_power` at 1 m, then
`exponent` × 10 dB per decade), with seeded noise. Each of `obstacles` (a
`shape` and a `loss` in dB, 8 by default: a rack row, a wall) takes its loss
from a signal going through it. An AGV roams only when another access point is
stronger by `hysteresis` dB; offline ones, and those weaker than `min_rssi`,
are not heard. Out of reach of every one, it reports `ap: null`.

The demo runs a second simulator, `survey`: one robot of kind `survey_robot`
driving rows across the whole hall every 5 minutes, whose radio model counts
the racks (10 dB a row). The view **WiFi survey** shows its heatmaps: the
middle aisles, two rows away from every access point, are dead zones.

Each of `doors` is a motorised door, as its devices report it: in every
cycle (`every`) the receiver commands it open, the actuator opens it in
`travel`, it stays open `open_for`, then closes. In a share `faults` of the
cycles it does not move (a command not carried out), and in a share `forced`
it is opened by hand for a few seconds while closed. Link the three devices to
a door of the map ([maps.md](maps.md#doors-gates-and-windows)) to see it
open, stuck or forced.

Each of `sirens` sounds the tone it is told (`activate` with `tone`
`continuous`, `intermittent` or `evacuation`) until `silence`, and `test`s for
`test_for` (5 s). A `broken` one answers no command (`timed_out`), as a siren
out of order does: nobody knows until it is told to sound
([alarms.md](alarms.md#sirens)).

People walk the floor's walking routes when the maps are loaded
([maps.md](maps.md#walkways-and-amenities), `context.navigation`): the
`people` crowd goes from one random point of its area to another along them,
never through racks or walls. In an evacuation everyone goes to the muster point
they get to the quickest, on the simulator's `floor` or one of its `floors`, never
by elevator ([alarms.md](alarms.md#evacuation-and-roll-call)), and the crowd comes
back to its area afterwards.

Between floors ([ADR-0065](adr/0065-journeys-between-floors.md)), people walk
journeys: on a stairs or a ramp they climb along its flights or runs, `z` rising
above the floor they got on at (or going below it, down), and level on its
landings; on the landing they get off at, the floor changes and `z` is 0 again. An
elevator whose car a simulator of the server has (its `elevators`, below) they call where
they wait, get in once it is there with its doors open and room for them, ride at its
height and get off at their floor when it opens there. One whose car none has they wait
30 s for at its landing door, then get in, in the middle of its shaft, and ride at 1 m/s,
the floor changing once they are there; they get out in front of its door.

The `crew` works benches ([shop-floor.md](shop-floor.md)): each operator
comes in at the `entrance`, badges in at the time clock's reader, walks to
their bench and works there (its counter counts, its terminal says
`running`); they go to the toilet or the coffee machine now and then, and on
a break every `break_every` (to the amenity of the kind they get to the
quickest, on any of the simulator's floors: the canteen upstairs), while their
bench is `paused`; at the end of their `shift` they badge out, leave by the
nearest exit and come back after `off`. Benches slow down now and then; the
team leader (`leader`: where they wait), told of an urgent or high alarm about a
bench (`alarm.raised`), walks to it, sets it right in `fix_for` (a stop ends) and
walks back. For their OEE ([oee.md](oee.md)) benches keep `pace` of their orders'
ideal pace (`cycle_time`: a piece at `rate`), scrap `scrap` of their pieces, stop
every `stop_every` or so (one bench at a time) for `stop_for` or so, for one of
`reasons` (the first the most often) said at the terminal or, `unexplained` of the
time, none; with `setup_for`
each operator's shift starts with a setup for a new order.

With `meters`, the crew's benches draw energy through meters (ADR-0048,
[energy.md](energy.md)): each meter has a `base` load of its own, and each of
its `benches` draws `running` while it runs, `paused` while its operator is on shift
but away, or it is stopped or set up, `off` between shifts (the unit an hour). A meter
reads its own loads and its branches' (those naming it as `parent`), with a
relative `noise`; its counter grows by what it read, and every `every` it
reports the counter and the mean rate since its last report.

With `stock`, the simulator is a warehouse system too (ADR-0040): it keeps the state
of a map's storage locations, through the location service (a database is needed).
At first it gives every location without a state one, a pallet of an article (`SKU-0001`
to `articles`) about `fill` of the time, else empty, now and then (`blocked`) blocked;
locations whose codes share their first `group` characters (a rack's column) fill alike,
mostly full, mostly empty or mixed. Locations that have a state keep it, so a restart
goes on from where the warehouse was. Then every `every` comes a task: a pallet put away
in an empty location, or some of an article picked from one. With `agvs`, each task goes
to the next AGV in turn as its `target` attribute (a location's code, which its window
links to the map), and is done when that AGV gets its next one. The demo's `sim-wh`
keeps the stock of **Warehouse – W1**.

Each of `elevators` is an elevator's car
([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)): it waits at a stop with its
doors closed until it is called, goes there at `speed` (1 m/s), speeding up and slowing down
at `acceleration` (0.6 m/s²), opens its doors in `doors_travel` (2 s), holds them open
`open_for` (4 s), closes them, and waits again. Who takes it calls it: the people and crews
of any simulator of the server whose journey goes by its shaft (`elevator`) between two of
its `stops` call it where they wait, get in once it is there with its doors open, if it
goes their way and has room (the elevator's `capacity` of people, as the map says; a
vehicle rides alone), ride it at its height and get off at their floor
([ADR-0068](adr/0068-who-rides-a-car.md)). It goes to the oldest call, and from there on in
its direction, stopping at the nearest stop where one gets off or one calls to go its way,
until there is none: then it turns. One who has not said for 5 s that they take it (an
evacuation sent them down the stairs) is forgotten. With `idle: random`, nobody calling
it, it is called to another of its stops at random after up to `wait` (10 s), as the
demo's offices' car is; `idle: stay` (the default) keeps it where it is. It reports itself on its first stop's floor, `z` the height above it (each stop's
`z` says its own), as a lift controller would: the server puts it on the floor it is at, in
the middle of its shaft (`elevator`, the map's), and the landing door there opens with its
doors ([maps.md](maps.md#stairs-ramps-and-elevators)). It says how many ride it (`riders`)
and which vehicle, if one does (`vehicle`). It reports every step while it moves and every
`report_every` (10 s) while it waits.

A car takes **calls from outside** too, as its controller would (iteration 21), with the command
`call` (the sample `elevator` widget's actions **Call** and **Call for a vehicle**): to a
`floor`, where it opens, as a button does; or for a `vehicle` (its entity id) from a `floor`
`to` another, as a fleet books it for one of its vehicles. The vehicle is in once the car
opens at its floor and lets it in (alone: those who get off there make room as they get
out, and it goes before those who called after it), and off once the car has closed its
doors at the other; a booking its fleet has not said again for 3 minutes is forgotten.

A fleet may also say, with each call, whether its vehicle is in the car now (`aboard`,
`yes` or `no`), as an elevator's interface for vehicles has it (iteration 22). From its
first call that says it, the car's doors wait for the vehicle: open at its floor until
its fleet says it is in, and at the other until it says it is out, `hold_for` (30 s) at
most. Not in by then, the vehicle waits again for the car, its turn kept, and the car
comes back for it; still in at the other floor by then, it is out. A fleet that does not
say it has the doors as before, open `open_for`. The VDA 5050 emulator books cars so, and
says it ([below](#vda5050-inbound)).

Each of `vehicles` goes on missions between its `stations` (iteration 21): it starts at
the first, and once its `dwell` (30 s) at one is over, it goes to one of its others at
random (the `seed` says which), by the quickest way its `profile` of the map takes
([ADR-0066](adr/0066-movement-profiles.md)): its lanes, the ramps no steeper than it climbs,
the elevators it fits, at its speed. On the way it calls the simulated cars as a vehicle,
so it rides alone in one, and the server says which car it is in (`riding`,
[ADR-0068](adr/0068-who-rides-a-car.md)). It reports what a VDA 5050 vehicle would
([below](#vda5050-inbound)): status `moving`, or `idle` at a station or while it waits for
a car; `route`, the points ahead with their floors (`[x, y, floor]`, drawn a floor each
like an order's, [views.md](views.md)); `mission` (`from`, `to`) while it has one, else the
`station` it is at; its `profile`, and that profile's length and width (`size`) for its
widget. No battery, no faults. Its stations' map must have its profile: until it does (or
its routes are being built) it waits where it is, and if that lasts the instance's log
says why. Without maps it goes straight to a station of its floor, and to no other. The
demo's delivery robot is an emulated AMR ([below](#vda5050-inbound)), not a simulated one.

Top-level keys are `floor` (required), `floors` (others its people may go to:
the crew's amenities, muster points), `tick` (update period, default `200ms`)
and `seed`. A fault stops an AGV in status `error`:
`{agv: 3, after: 20s, duration: 30s, every: 2m}` (`every` is optional).

The simulator carries out **commands** ([below](#commands)) to its AGVs: `stop`
holds one where it is, in status `stopped`, and `resume` sends it on. Others
are refused.

### `log` (outbound)

Writes the selected events to the backend log:
`config: {events: [zone.entered, connector.lost]}`.

Outbound connectors choose among the bus's events: `entity.updated`,
`entity.removed`, `zone.entered`, `zone.exited`, `link.updated`,
`link.removed` ([links](links.md)), `door.opened`, `door.closed`,
`door.forced`, `door.fault` (doors, gates and windows of the maps,
[ADR-0022](adr/0022-procedural-models-and-openings.md)), the time clocks'
`attendance.*`, the alarms' `alarm.*` ([alarms.md](alarms.md)), `siren.fault`,
`evacuation.started` and `evacuation.ended`, `entity.message`, `connector.lost`
and `connector.restored`, `location.state` (the state of storage locations,
[maps.md](maps.md#their-state)), and `assignment.created`, `assignment.changed`
and `assignment.ended` ([people.md](people.md#assignments)).

### Nothing sent back where it came from

An outbound connector's `source` names the system it tells, by the name that
system's changes come with: what came from it is not sent back to it
([ADR-0042](adr/0042-exchanges-with-other-systems.md)).

```yaml
- id: mes-out
  type: webhook-out
  config:
    source: mes # assignments mes wrote are not told to mes again
    events: [assignment.created, assignment.changed, assignment.ended]
    requests: [{ url: "https://mes.example.com/api/assignments" }]
```

| Event                    | Comes from (`source`)                                                        |
| ------------------------ | ---------------------------------------------------------------------------- |
| `assignment.*`           | The assignment's `source`: `manual` from FloorMesh's pages, else the system that wrote it |
| `location.state`         | The connector that wrote the states, or `api:` and the account (`api:token-WMS`) |
| `entity.updated`, `entity.removed` | The entity's connector                                             |

Other events come from FloorMesh itself and always go.

### MQTT broker settings

The MQTT types share a `broker` section:

| Key                                       | Default                   |                                                               |
| ----------------------------------------- | ------------------------- | ------------------------------------------------------------- |
| `host`, `port`                            | `localhost`, `1883`       |                                                               |
| `username`, `password`                    | none                      | `password` is a secret: a reference (`env:`, `file:`)          |
| `client_id`                               | `floormesh-<instance id>` | Two clients with the same id disconnect each other            |
| `keepalive`                               | `30`                      | Seconds                                                       |
| `tls`, `ca_file`, `cert_file`, `key_file` | off                       | TLS with the system CAs, a CA bundle, or a client certificate |

A connector that loses the broker goes to `error`, which publishes
`connector.lost`, and reconnects with backoff (1 s to 30 s).

### `mqtt-generic` (inbound)

Maps MQTT messages to entities declaratively. Each subscription has a **topic
pattern**, an MQTT filter whose levels can be named (`{name}` matches one level
like `+` and captures it; `+` and a final `#` work as usual). Its **mapping**
says where every entity field comes from:

```yaml
- id: rtls
  type: mqtt-generic
  config:
    broker: { host: mosquitto }
    subscriptions:
      - topic: "rtls/{site}/badge/{badge}" # rtls/north/badge/4711
        qos: 1
        mapping:
          id: "badge-{badge}" # template: topic captures, {topic}, {$.json.path}
          kind: person # constant
          position:
            x: { path: $.pos.x, unit: mm } # JSONPath, converted to metres
            y: { path: $.pos.y, unit: mm }
            theta: { path: $.heading, unit: deg }
            floor: { path: $.floor, default: A1 }
            ts_source: { path: $.ts, unit: ms } # epoch milliseconds; or ISO 8601
          status: $.state
          attributes:
            battery: { path: $.batt, scale: 100 } # 0.42 → 42
            name: $.holder
          tags: $.labels # a list, or one source per tag: [visitor, "$.team"]
```

- A **source** is a JSONPath (strings starting with `$`, RFC 9535, first match),
  a **template** (strings with `{...}`), a **constant**, or the full form
  `{path | template | value, unit, scale, offset, default}`. Use
  `{value: "$5"}` for a literal `$` or brace.
- Numbers are converted as `value * unit * scale + offset`. Units: `mm cm m km
in ft` for lengths, `deg rad` for angles, `s ms us ns` for epoch timestamps.
- **Partial updates.** A field whose source finds nothing is left out of the
  patch, so the entity keeps its value. An explicit `null` clears it (and
  removes an attribute). A message without `x` and `y` keeps the position. A
  position sent without `ts_source` is stamped with its arrival time.
- `each: $.readings[*]` maps every match to its own entity (gateways that send
  many devices in one message); the mapping's paths are then relative to it.
- `format: text` reads the payload as a string (`$`).
- `remove_on_empty: true` removes the entity when a retained message is
  cleared (empty payload); its `id` must then come from the topic alone.
- `message` (`text`, `severity`, `code`, `data`, sources like the mapping's) makes
  a message about the entity too, for its journal ([messages.md](messages.md)), when
  `text` finds something.
- Templates may only use the topic's captures; this is checked on start.
- The first subscription whose pattern matches handles a message. Messages
  over `max_payload` (256 KiB by default), invalid JSON and patches the entity
  model refuses are counted as rejected, with the reason in the health.
- When the backend cannot keep up, messages wait. Past 1,000 waiting, a message
  on a topic already waiting takes the place of the one waiting: for a position
  only the latest counts, so the backend handles the latest of each topic instead
  of ever older ones ([ADR-0033](adr/0033-capacity-measured-at-start.md)). They are
  counted in `coalesced_total`. A topic that carries many entities in one
  message (`each`) can lose the readings of those not in its latest message.
  Past 10,000 topics waiting the client discards what comes after: counted in
  `dropped_total`. Both are told once a minute in the instance's log.

In the demo, `mosquitto_pub -t floormesh/demo-plant/entities/forklift/fork-01
-m '{"x": 20, "y": 12, "status": "moving"}'` creates a forklift on the map.

#### Storage locations over MQTT

A subscription may write the state of storage locations instead of entities
([maps.md](maps.md#their-state), [ADR-0040](adr/0040-storage-locations.md)): it has
`location` in place of `mapping`.

```yaml
- topic: "wms/{map}/slots/{code}"
  remove_on_empty: true # a cleared retained message forgets the state
  location:
    map: "{map}" # the map's slug: a constant, mostly
    code: "{code}"
    occupancy: $.status
    occupancy_values: { "0": empty, "1": partial, "2": full, "9": blocked }
    items: # or `$.items`: a list as the API takes it
      each: $.stock[*]
      article: $.sku
      description: $.text
      qty: $.qty
      unit: $.um
      lot: $.lot
    attributes: { weight: $.kg }
    at: { path: $.updated, unit: ms } # epoch milliseconds; or ISO 8601
```

- A message says a location's **whole state**, as a write of the API does: items and
  attributes it does not list are no longer there, and without an occupancy the state
  does not say one.
- `occupancy_values` translates the warehouse system's own values; the others must be
  `empty`, `partial`, `full` or `blocked`.
- With `at`, a message older than the state kept is dropped; without it, a message is
  as of when it arrives.
- `each: $.slots[*]` writes many locations from one message.
- Codes the published map does not have are dropped, and the message is counted as
  rejected with their codes in the health; so is a message without a code or with an
  occupancy it cannot read.
- States are written together a moment later (a tenth of a second), in the order they
  came, with the connector's id as their `source`. Past 50,000 waiting, more are
  dropped.
- A connector writes the locations of any map it names: whoever may configure
  connectors may, without `locations:write`. Without a database there are no states,
  and such messages are refused.
- When the backend falls behind, the latest message of a topic takes the place of
  those waiting (above): a topic per location loses nothing, since each message says
  the whole state.
- **Try the mapping** in the Connectors page shows the states a message would write,
  and the codes the published map does not have.

With `commands`, it also carries [commands](#commands) to the devices of its
entities:

```yaml
commands:
  topic: "plant/commands/{kind}/{id}" # {id}, {kind}, {command}
  replies: "plant/commands/+/+/reply" # optional: devices answer here
  timeout: 10s
  qos: 1
```

A command goes out as `{"id", "command", "args", "entity", "ts"}`. A device
answers on a topic of `replies` with `{"id": <the command's>, "outcome":
"done" | "accepted" | "refused", "message"}`; no answer within `timeout` is
`timed_out`. Without `replies`, a command published is `accepted`. The demo's
`mqtt-in` sends them on `floormesh/demo-plant/commands/{kind}/{id}` and waits
for answers on `.../reply`.

### `mqtt-generic-out` (outbound)

Publishes bus events. Each **publication** has an optional condition, a topic
template and a payload template. Placeholders read `event.*`, `entity.*`
(the entity's current state) and `connector`:

```yaml
- id: alerts
  type: mqtt-generic-out
  config:
    broker: { host: mosquitto }
    events: [zone.entered, connector.lost]
    publications:
      - on: [zone.entered] # default: all the connector's events
        when: "event.zone.type == 'danger' and entity.kind in ['agv', 'forklift']"
        topic: "alerts/{event.zone.id}/{event.entity_id}"
        qos: 1
        payload: # JSON; a lone placeholder keeps its type
          entity: "{event.entity_id}"
          zone: "{event.zone.name}"
          at: "{event.ts}"
          position: ["{entity.position.x}", "{entity.position.y}"]
      - on: [connector.lost]
        topic: "status/{event.source}"
        retain: true # no payload: the event as JSON
      - topic: "log/{event.type}"
        payload: "{event.type} at {event.ts}" # a string payload is text
```

- `when` uses the [expression language](expressions.md) with the roots `event`
  and `entity`.
- Values substituted into a topic have `/`, `+` and `#` replaced by `_`, so an
  event can never add topic levels or wildcards. Topics cannot contain
  wildcards of their own.
- There is no logic in templates: no loops, no conditions, no code.
- While the broker is away, an event waits up to `publish_timeout` (5 s) for
  the connection, then counts as rejected. Events wait in the connector's
  bounded queue meanwhile (`queue_size`); the oldest are dropped when it is full.
- Outbound connectors see every event: they are not filtered by views.
  Publishing people's positions or names is the administrator's decision.
- `delivery: at-least-once` publishes through the outbox
  ([below](#delivering-at-least-once)) instead: for changes the other side must not
  miss (alarms, assignments), not for positions at 5 Hz.

### `webhook-out` (outbound)

Sends bus events as HTTP requests to another system, signed, and **at least once**
by default ([ADR-0042](adr/0042-exchanges-with-other-systems.md)). Its `requests`
are as `mqtt-generic-out`'s publications: `on`, `when` and the same templates, with a
URL and a body instead of a topic and a payload.

```yaml
- id: mes-out
  type: webhook-out
  config:
    events: [alarm.raised, alarm.closed]
    secret: env:MES_WEBHOOK_SECRET # signs every request
    bearer: file:/run/secrets/mes_token # optional: Authorization: Bearer …
    timeout: 10s
    requests:
      - on: [alarm.raised]
        url: https://mes.example.com/api/alarms/{event.subject}
        method: POST # PUT, PATCH, DELETE
        headers: { X-Plant: P1 }
        body: # JSON; a lone placeholder keeps its type; none: the event as JSON
          alarm: "{event.occurrence}"
          title: "{event.title}"
          priority: "{event.priority}"
```

- **The URL's scheme and host are written in full**: placeholders go in its path and
  query only, their values percent-encoded, so no event can send a request
  elsewhere. Redirects are not followed.
- **Any 2xx answer delivers it**; anything else, or no answer in `timeout`, is tried
  again (below).
- Every request says which delivery it is (`X-FloorMesh-Delivery`, the same each
  time it is sent again: dedupe by it), its event (`X-FloorMesh-Event`) and when it
  was sent (`X-FloorMesh-Timestamp`, Unix seconds).
- **With a `secret`**, `X-FloorMesh-Signature` is `sha256=` and the hex HMAC-SHA256,
  keyed by the secret, of the timestamp, a dot and the raw body. The receiver
  computes the same, compares them in constant time, and refuses a timestamp more
  than a few minutes away from its clock:

  ```python
  expected = "sha256=" + hmac.new(secret, f"{timestamp}.".encode() + body, "sha256").hexdigest()
  ok = hmac.compare_digest(expected, signature) and abs(time.time() - int(timestamp)) < 300
  ```

- `secret` and `bearer` are references, as every secret ([below](#secrets)).
- `delivery: at-most-once` sends each request as its event comes, and loses it when
  the system does not take it.

The demo's `mes-out` tells the dev token service of the plant's alarms
(`http://localhost:8190/webhooks/mes` lists what it took; `/webhooks/flaky` refuses
each delivery the first time).

### Delivering at least once

An outbound instance with `delivery: at-least-once` (`webhook-out` by default,
`mqtt-generic-out` if it says so) writes each message an event produces to the
**outbox** (a table, `connector_outbox`), rendered as the event left it, and
delivers it from there:

- in order, a few at a time, each taken for two minutes (if the backend stops in
  between, it is taken again after that);
- one not delivered is tried again 5 s later, then 10 s, 20 s… at most 15 minutes
  apart, and given up after 12 attempts;
- what is pending survives a restart of the backend;
- after a failure, a retried message can come after newer ones: the event's time
  says which is the latest;
- the instance is in error while its destination does not take them, connected again
  with the next one delivered;
- deliveries are kept 7 days for the log, and removed with the instance.

Without a database, every instance delivers at most once.

### `webhook-in` (inbound)

Another system pushes JSON to FloorMesh over HTTP
([ADR-0042](adr/0042-exchanges-with-other-systems.md)): an instance takes
`POST /api/connectors/{instance}/push/{path}` from the accounts it names, each holding
the permission `connectors:push` (an API token's service account, as the **Tokens**
page shows it: `token-mes`). Its `routes` are `mqtt-generic`'s subscriptions with a
`path` in place of the topic: the same patterns (`{name}` captures a level), the same
`each`, and the same targets: an entity's `mapping` (and a `message`), a `location`'s
state, or an `assignment`.

```yaml
- id: mes
  type: webhook-in
  config:
    accounts: [token-mes]
    max_payload: 1048576 # bytes
    routes:
      - path: assignments # POST /api/connectors/mes/push/assignments
        each: "$.crew[*]"
        assignment:
          external_id: "$.id"
          person: "$.person"
          target: "$.bench"
          shift: "$.shift"
          date: "$.date"
          ended: "$.cancelled"
      - path: machines/{kind}
        mapping: { id: "$.id", kind: "{kind}", status: "$.state" }
```

```sh
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"crew": [{"id": "A-77", "person": "HR-0021", "bench": "wb-a1", "shift": "morning", "date": "2026-10-05"}]}' \
  https://floormesh.example.com/api/connectors/mes/push/assignments
```

The answer says which route took it and what it became: `{route, entities, messages,
locations, assignments, problems}`, the problems one per line (`A-77: no one in the
registry has the external_id 'HR-9'`). A path no route matches answers 404, an account
the instance does not name or without the permission 403. What it writes is the
instance's: its id is the source of its entities, of the locations' states (written a
moment later, as MQTT's) and of its assignments. An outbound connector telling the
same system names that id as its `source`, and nothing comes back.

### Assignments from other systems

An `assignment` target (in `mqtt-generic` subscriptions and `webhook-in` routes) writes
an assignment of a person of the registry ([people.md](people.md#assignments)) as the
connector's (its id is the `source`), found by the system's own id:

| Key           | Value                                                                           |
| ------------- | ------------------------------------------------------------------------------- |
| `external_id` | The system's id for the assignment: writing it again changes it                 |
| `person`      | The person's id in the personnel system (their `external_id` in the registry)   |
| `target`      | An entity's id (not a person), or a place's with `target_kind: place`           |
| `shift`, `date` | A shift of the target's calendar, and the day it starts                       |
| `start`, `end` | Or times: ISO 8601, or seconds since the epoch (`unit: ms`)                    |
| `ended`       | True: the assignment ended (cancelled), and is removed                          |

A message says the whole assignment; one that says what it already is changes nothing.
There is no view to check it against: the target must be on the maps. Assignments that
cannot be written are counted as refused messages, and their problems are in the log.

### `vda5050` (inbound)

Reads vehicles that speak [VDA 5050](https://github.com/VDA5050/VDA5050)
2.x or 3.0 over MQTT, on `<interface>/<major version>/<manufacturer>/<serial number>/…`
(`uagv/v2/…` by default; 3.0's examples use `vda5050/v3/…`). `major_version` is the
topics' (`v2` unless it says), or `any` for both: each message is read as its topic's
version says, else as its `version` field does
([ADR-0067](adr/0067-vda-5050-3-0.md)).

```yaml
- id: fleet
  type: vda5050
  config:
    broker: { host: mosquitto }
    interface: uagv
    major_version: v2 # v3, or any: both
    kind: agv
    id: "{manufacturer}-{serial_number}"
    maps: # VDA 5050 mapId → site floor and frame
      hall-1: { floor: A1, offset: [5, 1], rotation: 90 } # map origin and turn, in the site
    default_floor: null # floor for unknown mapIds; positions on them are dropped otherwise
    tags: [fleet-acme]
    profile: null # the vehicles' profile on the maps (ADR-0066), e.g. tugger
```

- `state` gives the position (only when `positionInitialized` and on a known
  map), and the attributes `battery`, `charging`, `driving`, `load`, `loads`,
  `operating_mode`, `order_id`, `last_node_id`, `errors`, `e_stop` and
  `localization_score`.
- The status is the most severe of `error` (a `FATAL` error), `emergency_stop`,
  `field_violation`, `paused`, `charging`, `moving`, `manual` and `idle`. The
  sample `agv-generic` widget shows `error` and a low battery.
- `state`'s `nodeStates` give the order's nodes still ahead, as points of the
  site on the maps it places, each with its floor (`[x, y, floor]`: an order may
  go from one map to another, by an elevator): `route` (released) and
  `route_horizon` (not yet). The sample `agv-generic` widget draws `route` dashed
  ahead of the vehicle, each floor its part
  ([widgets.md](widgets.md#size-and-route-from-the-entity)).
- `visualization` moves the vehicle (its position alone), as often as it is
  sent.
- `factsheet` gives `size` (length, width and `heightMax`, metres: the widget's
  icon and model take it), `speed_max`, `series`, `kinematic` and `agv_class`.
- `connection` with `OFFLINE` or `CONNECTIONBROKEN` sets the status `offline`.
- **3.0** says the same in other words, read as 2.x's: `mobileRobotPosition` (placed when
  `localized`), `powerSupply.stateOfCharge` (`battery`), `safetyState.activeEmergencyStop`
  (`e_stop`), the factsheet's `maximumSpeed`, `maximumHeight`, `mobileRobotKinematics` and
  `mobileRobotClass`, `CONNECTION_BROKEN`. What it adds: a `CRITICAL` error stops the
  vehicle as a `FATAL` one does (`error`), an `URGENT` one does not; `INTERVENED` and
  `TEACH_IN` are `manual`, `STARTUP` is `starting`; `HIBERNATING` (asleep, still
  connected, not moving) is `hibernating` until the presence says `offline`. A 3.0 vehicle
  also has the attributes `protocol_version` (its `version`), `error_level` (its errors'
  worst, or `null`), and when it says them `battery_health` (%), `range` (m) and
  `deviation_range` (m). A 2.x vehicle's attributes are what they were.
- With `profile`, each vehicle has it as its attribute `profile`, and `fits_profile` says
  whether its factsheet's length and width fit the profile of that name on the map of its
  floor ([ADR-0066](adr/0066-movement-profiles.md)): `false` for a vehicle larger than the
  map's profile, said once in the instance's log, as is a map without that profile (then
  `fits_profile` is not said, nor before the vehicle's size and floor are known). A
  vehicle on another map is checked against that map's profile of the name.

**Commands** ([ADR-0047](adr/0047-vda5050-in-and-out.md)), only with
`commands: true` on the instance (off by default: whether a fleet takes orders
from FloorMesh is the site's choice; without it, every command is refused,
saying so):

- Each vehicle is told in its version ([ADR-0067](adr/0067-vda-5050-3-0.md)): on its
  topics' major version, with `version` `2.0.0` or `3.0.0` in the header.
- `stop`, `resume` and `cancel_order` send the instant actions `startPause`,
  `stopPause` and `cancelOrder` on `…/instantActions`: `blockingType: HARD` to a 2.x
  vehicle, `NONE` (3.0's only one for instant actions) to a 3.0 one.
  The sample `agv-generic` widget offers them as actions (**Stop**, **Resume**,
  **Cancel its order**, the last while the vehicle has an `order_id`).
- An **order** goes through its own endpoint,
  `POST /api/views/{view}/entities/{entity}/vda5050/order` (`entities:operate`
  on the view, audited as `entity.command`): its nodes have even `sequenceId`s,
  its edges odd ones, each edge between two nodes. An edge may say the nodes it joins
  (`startNodeId`, `endNodeId`, as 2.x has them: checked) or not (as 3.0): the order is
  written once and a 2.x vehicle gets its edges with them, a 3.0 one without, and nodes
  and edges without `actions` have none (`[]`). The rest goes as written, on `…/order`,
  with the connector's header (`headerId`, `timestamp`, `version`, manufacturer and
  serial number). There is no order editor in the web client.
- A 3.0 vehicle whose operating mode leaves fleet control out is sent only what 3.0 lets
  it have: in `INTERVENED` only `cancel_order`, in `MANUAL`, `SERVICE` and `TEACH_IN`
  nothing. The rest is refused, saying the mode. A 2.x vehicle is sent its commands in
  any mode, as before.
- What is sent is `accepted`: the vehicle tells what became of it in its next
  `state`.

**An emulator** (iteration 21): `floormesh emulate vda5050 FILE` runs a small fleet as its
master control and its vehicles would, for this connector to read as it reads a real one
(the development stack's `vda5050-emulator`, and CI's). Each AMR speaks its `version`
(`2.0.0` or `3.0.0`) on `<interface>/v2/…` or `/v3/…`, over a connection of its own whose
broker publishes a broken `connection` as its last will.

```yaml
broker: { host: mosquitto }
interface: uagv
manufacturer: FloorMesh
site: ../offices # the site directory its master control knows (relative to the file)
profile: robot # its AMRs' profile on that map: their ways, speed and size
maps: { offices-0: O0, offices-1: O1, offices-street: OS } # a map a floor, in the site's frame
floormesh: # where it books elevators' cars (optional)
  url: http://backend:8000
  view: offices
  user: operator # who may run the cars' actions (entities:operate)
  password: "${FLOORMESH_EMULATOR_PASSWORD}"
  entity_id: "{manufacturer}-{serial_number}" # what the vda5050 instance calls them
  cars: { lift: lift-car } # an elevator's shaft (its id on the map) → its car's entity
stations: { dock: { floor: OS, at: [17, -7.5] }, canteen: { floor: O1, at: [27, 12.5] } }
vehicles:
  - { serial: AMR-01, version: "3.0.0", stations: [dock, canteen], dwell: 40s }
state_every: 1s
visualization_every: 250ms
seed: 50
```

- **Missions**: once its `dwell` at one of its `stations` is over, an AMR goes to another
  at random (the `seed` says which), by the quickest way its `profile` takes on the site's
  maps ([ADR-0066](adr/0066-movement-profiles.md)), as an order of its master control: a
  node at each turn, an edge between two, reported as a vehicle reports them (`orderId`,
  `nodeStates`, `edgeStates`, `lastNodeId`). It charges while it dwells at a station.
- **Orders by hand**: an order from FloorMesh (with `commands: true` on the instance)
  suspends the mission, is driven node to node, and the mission goes on once it is done.
  `startPause`, `stopPause`, `cancelOrder`, `stateRequest` and `factsheetRequest` are
  carried out and reported in `actionStates`; an order it cannot drive (a node without a
  position, on a map it has not) is a `WARNING` error in its state.
- **Elevators**: between two nodes on two floors' maps in an elevator's shaft, the AMR
  books the car through FloorMesh: the car's **Call for a vehicle** action, as a fleet
  calls a lift through its controller (above, [simulator](#simulator-inbound)). It waits
  on the landing until the car is there with its doors open and it alone booked in it
  (the car's `vehicle`), drives in, stays localised on the map of the floor it got on at
  while the car goes (the server makes it ride the car,
  [ADR-0068](adr/0068-who-rides-a-car.md)), and is on the other floor's map once the
  doors open there. Each booking says whether it is in the car (`aboard`): `no` while it
  waits, `yes` once in and every 20 s while the car goes, `no` once out, so the doors
  wait for it. It books again every 20 s while it waits. Without `floormesh`, or for
  a shaft whose car it does not know, it waits 10 s and rides at 1 m/s. Between two maps
  elsewhere (a ramp's ends) it drives on, and is on the other map once there.
- **The demo**: two AMRs in the offices (`examples/sites/demo-plant/emulators/vda5050.yaml`),
  read by the demo's `fleet` instance (`major_version: any`, a map a floor of the offices,
  `profile: robot`, `commands: true`). `AMR-01`, in 3.0, is the delivery robot: from its
  dock on the street (floor `OS`, 0.5 m below the grounds) up the entrance ramp, in at the
  entrance and by the elevator to the canteen, and back. `AMR-02`, in 2.0, goes between
  two offices, one on each floor. Each errand of either takes the elevator. They book the car as the demo user `operator`.

### `omlox` (inbound)

Reads an [omlox](https://omlox.com) hub: the open standard for real-time
locating systems, whose hub merges UWB, BLE, RFID or GPS into one `Location` per
locating provider, associated with trackables
([ADR-0046](adr/0046-omlox-hubs.md)).

```yaml
- id: rtls
  type: omlox
  config:
    hub_url: https://hub.example.com
    token: env:OMLOX_TOKEN        # a reference: the hub's access token
    floors: { "0": A1, "1": A2 }  # omlox floor → FloorMesh floor
    default_floor: A1
    georeference:                 # only for a hub locating in WGS 84
      latitude: 45.4642
      longitude: 9.1900
      at: [0, 0]                  # where that point is on the site
      bearing: 90                 # the site's x axis, degrees from north
    fences: true                  # follow the hub's fence events too
```

- It subscribes to the hub's WebSocket API (`/v2/ws/socket`) for
  `location_updates`, and `fence_events` with `fences: true`. The `token` goes
  in each subscription (`params.access_token`) and as a bearer to the REST API.
  When the hub refuses or the connection drops, the instance starts again,
  waiting longer each time (`connector.lost` tells).
- Each location becomes one entity per trackable, `trackable:<id>`, or one for
  the provider when it has none, `provider:<id>`; attributes `provider_type`,
  `provider_id`, `accuracy`. The trackables (`/v2/trackables`, read at start and
  every `trackables_every`, 5 minutes) give the entity its `name`, and its kind
  when a trackable's property `kind` (`kind_property`) names one; otherwise
  `kind` (`tag`).
- Frames: `crs: local` coordinates are the site's, as they are (place the hub's
  zones so). WGS 84 (`EPSG:4326`) needs `georeference`: the point of the earth
  at site coordinates `at`, and the compass bearing of the site's x axis. Points
  go on the plane tangent to the WGS 84 ellipsoid there, under a centimetre off
  within a few kilometres; a geographic `course` becomes the entity's heading.
  Other CRS are refused, a location at a time (counted in the instance's health,
  with the reason).
- Fences: `omlox_fences` on a trackable's entity lists the hub's fences it is
  in, as their entries and exits come. FloorMesh's own zones come from the
  maps.
- **Test connection** reads the trackables.

### `modbus` (inbound)

Reads devices over Modbus TCP, every `every`: energy meters above all
([ADR-0048](adr/0048-energy.md)), but any counter or sensor with registers. It
only reads: nothing is ever written to a device.

```yaml
- id: meters
  type: modbus
  manual_positions: true          # people place the meters without `at`
  config:
    every: 10s                    # how often each device is read (1 s at least)
    timeout: 3                    # seconds to connect, and for each request
    devices:
      - id: M-HALL                # its entity
        host: 10.0.4.21
        sunspec: true             # a SunSpec meter: its registers are found
        attributes: { carrier: electricity, measures: assembly-hall }
        floor: A1                 # where it is, or placed by hand
        at: [12.5, 3]
      - id: M-AIR
        host: 10.0.4.30           # a gateway to a serial line
        unit: 7                   # the Modbus unit id behind it
        kind: meter
        attributes: { carrier: compressed_air, parent_meter: M-AIR-MAIN }
        registers:
          - { attribute: energy, address: 4096, type: uint32, scale: 0.1 }
          - { attribute: power, address: 4100, type: float32, word_order: little }
          - { attribute: pressure, address: 30, table: input, type: int16, scale: 0.01 }
```

- `registers`: `address` as the request says it (from 0; a manual's "40001" is
  address 0 of the holding registers), `table` `holding` (function 3, by default)
  or `input` (function 4), `type` (`int16`, `uint16`, `int32`, `uint32`, `int64`,
  `uint64`, `float32`, `float64`), `word_order` (`big`: the first register holds
  the most significant part; `little`: the last) and `scale`, what the value
  read is multiplied by. Registers near one another are read in one request, at
  most 125 a request.
- `sunspec: true`: the device follows [SunSpec](https://sunspec.org). From
  `sunspec_base` (40000) it finds the marker, walks the models and reads the
  first meter model, 201 to 204 (single phase, split phase, wye, delta, with
  scale factors), which gives `energy` (imported, kWh), `energy_exported` (kWh),
  `power` (kW), `current` (A), `voltage` (V), `frequency` (Hz) and `power_factor`
  (0 to 1); what a meter does not implement is left out. The floating-point
  models (211 to 214) are not read yet.
- `attributes` are set as they are: what the meter measures and the meter it is
  a branch of ([energy.md](energy.md#what-a-meter-measures)).
- Devices on one host are read one request at a time, as gateways answer one at
  a time; hosts are read side by side. A device that does not answer is told of
  in the instance's log, at most once a minute, and its entity goes offline as
  its widget says (ADR-0037); the instance is `error` while no device answers.
- **Test connection** reads the first device.

### `aas` (inbound)

Reads an Asset Administration Shell repository (the AAS API v3, IDTA-01002) every
`every`: its shells, their submodels and the files those name, kept beside the
entities they describe as an imported AASX package is
([aas.md](aas.md#from-an-aas-repository), [ADR-0049](adr/0049-asset-administration-shell.md)).
It writes nothing, to the repository or to entities.

```yaml
- id: twins
  type: aas
  config:
    url: https://aas.example.com/api/v3.0   # the API's base: /shells and /submodels under it
    token: env:AAS_TOKEN          # a bearer token, as a reference (optional)
    every: 1h                     # a minute at least
    timeout: 10                   # seconds, for each request
    max_shells: 1000              # read at most that many
    max_response: 8388608         # bytes an answer, at most (8 MB)
    files: true                   # read the files the submodels name
    max_file: 20971520            # bytes a file, at most (20 MB)
```

- Shells are read page by page (`GET /shells?limit=100&cursor=…`), each submodel
  a shell refers to by its id (`GET /submodels/{id}`, base64url), and each `File`
  element's file (`…/submodel-elements/{path}/attachment`), unless its value is a
  URL, which is left as one.
- A shell the repository no longer has is deleted, with an audit record; a
  repository that fails to answer, or answers too much, changes nothing. The
  connector goes to `error` and reads again within 30 s, not after `every`, until
  a read succeeds: the restarts of every inbound connector, a second apart at
  first, twice as long each time.
- No redirect is followed. An AAS registry is not read: its descriptors point at
  any host, so the connector is pointed at each repository instead.
- **Test connection** reads the first page of shells.

### `opcua` (inbound)

A client of an OPC UA server, with security by default: signed and encrypted, the
server trusted by its certificate's thumbprint, FloorMesh's own certificate kept by
the server ([opcua.md](opcua.md), [ADR-0054](adr/0054-opc-ua-in.md)).

```yaml
- id: press-line
  type: opcua
  config:
    endpoint: opc.tcp://10.0.5.20:4840
    trusted: [3F:A2:…:9C]             # the server's certificate, SHA-256
    username: floormesh
    password: env:PRESS_LINE_PASSWORD
    devices:                          # each an entity
      - id: PRESS-1
        kind: press
        nodes:                        # each an attribute: by NodeId or by path
          - { attribute: pieces, node: "nsu=urn:maker:plc;s=Line1.Press1.Pieces" }
          - { attribute: temperature, path: Line1/Press1/Oil, deadband: 0.5 }
        status: { path: Line1/Press1/State, values: { 0: idle, 1: running } }
```

- `machinery: true`: the machines a server lists as OPC 40001-1 Machinery has them, each
  an entity, its nameplate (`asset_id` among it) and its states read with nothing to map.
- `devices`: nodes named by NodeId with their namespace's URI, or by a path of browse
  names; followed by one subscription (sampled every `sampling`, sent every
  `publishing`), or read every `every`. A node not found is told of, the others
  followed.
- `security`: `sign_and_encrypt` (by default), `sign` or `none`; `policy`, by default
  the strongest the server offers.
- A server whose certificate is not in `trusted` is not connected to: the health and
  **Test connection** give its thumbprint, to accept (a button in the editor).
- The editor browses the server and adds its variables to devices, and gives
  FloorMesh's own certificate to download for the server to trust.
- **Test connection** opens a session, reads the server's status and counts the nodes
  found.

## Commands

Widgets' actions may send a **command** to an entity's device
([widgets.md](widgets.md#actions), [ADR-0025](adr/0025-places-and-shop-floor-devices.md)):
FloorMesh hands it to the connector the entity comes from (its `source`),
which carries it out and says how it went: `done`, `accepted` (sent, not known
to be done yet), `refused` (with the device's reason) or `timed_out`. A
connector takes commands by overriding `command(entity, name, args)`; the
others refuse them (`409`). `mqtt-generic` publishes them
([above](#mqtt-generic-inbound)), `simulator` acts them out, `opcua` calls the methods
and writes the variables an instance declares, nothing else ([opcua.md](opcua.md#commands)).

## Writing a connector

A connector type is a class with a Pydantic `config_model`, registered under
the `floormesh.connectors` entry point group. Declare every secret of the config
as `pydantic.SecretStr`: that is what makes the backend accept only references
for it and never show its value (see [Secrets](#secrets)). A type that connects
somewhere other than an MQTT `broker` of its config may override the class
method `probe(config, context=None)` (`context`: the running instances', for what
they share, such as FloorMesh's OPC UA certificate): try the connection without
starting, return what was reached or raise saying why not; the web client's **Test**
calls it.

```toml
# pyproject.toml of your package
[project.entry-points."floormesh.connectors"]
acme-fleet = "acme_floormesh.fleet:AcmeFleetConnector"
```

### Inbound

Most inbound connectors are a loop. Override `run()`: the base class starts it,
restarts it with exponential backoff if it raises, and cancels it on stop.

```python
from floormesh.connectors.base import ConnectorConfig, InboundConnector


class AcmeFleetConfig(ConnectorConfig):
    url: str
    floor: str
    poll_every: float = 1.0


class AcmeFleetConnector(InboundConnector[AcmeFleetConfig]):
    config_model = AcmeFleetConfig

    async def run(self) -> None:
        async with AcmeClient(self.config.url) as client:
            self.health.connected()
            async for robot in client.stream():
                self.emit(
                    self.patch(
                        f"acme:{robot.name}",  # namespace ids that may collide
                        kind="agv",
                        status=robot.state,
                        position={
                            "x": robot.x_mm / 1000,  # FloorMesh works in meters
                            "y": robot.y_mm / 1000,
                            "theta": robot.yaw_rad,
                            "floor": self.config.floor,
                            "ts_source": robot.timestamp,
                        },
                        attributes={"battery": robot.battery},
                    )
                )
```

- `self.patch(entity_id, **fields)` builds an `EntityPatch` for this source.
  Only the fields you pass change. `null` clears a field, and `attributes`
  merge key by key.
- `self.emit(patch)` hands it to ingestion and returns an `IngestResult`
  (`created`, `updated`, `unchanged` or `rejected`, with a reason). Health counts
  it automatically; the first message marks the connector `connected`.
- Convert to the site frame at the edge: meters, radians counter-clockwise from
  `+x`, timezone-aware timestamps ([ADR-0002](adr/0002-coordinate-system-and-units.md)).
- Connectors that manage their own lifecycle (callbacks, client libraries with
  their own loop) override `start()` and `stop()` instead of `run()`, and call
  `self.health.connected()` / `self.health.error(reason)` themselves.

### Outbound

Outbound config models extend `OutboundConfig`, which provides `events` (the
bus events to receive) and `queue_size`. Implement `handle()`; optionally also
`open()` and `close()` for the connection.

```python
from floormesh.connectors.base import OutboundConfig, OutboundConnector
from floormesh.core.events import BaseEvent


class WebhookConfig(OutboundConfig):
    url: str


class WebhookConnector(OutboundConnector[WebhookConfig]):
    config_model = WebhookConfig

    async def handle(self, event: BaseEvent) -> None:
        await post_json(self.config.url, event.model_dump(mode="json"))
```

Raising from `handle()` counts the event as rejected and moves on. If the
connector cannot keep up, the bus drops its oldest queued events and counts
them in `dropped_total`.

To deliver at least once, extend `DeliveringConfig` and `DeliveringConnector`
instead, as `webhook-out` does: `outgoing(event)` renders the messages an event
produces as JSON (what the outbox keeps), and `send(message, delivery, event_type)`
delivers one, raising when it was not taken. The base class writes them to the
outbox, delivers them, tries them again and keeps the instance's health
([above](#delivering-at-least-once)).

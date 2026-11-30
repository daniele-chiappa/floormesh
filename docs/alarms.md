# Alarms

An alarm asks someone to act: a bench running below 70% of its shift for 5
minutes, a door forced, a siren that does not answer. Rules raise alarms;
people acknowledge them, shelve them for a while, and see who did what. The
design is in [ADR-0027](adr/0027-alarms.md).

## Rules

Rules are written like views, in YAML or JSON:

```yaml
id: slow-bench
title: A workbench slower than its shift
priority: high # urgent | high | medium | low
scope: entity # entity | place | event
kinds: [workbench] # empty: any kind (never people)
tags_any: []
places: [assembly] # entities in these places and those under them; empty: anywhere
where: "attributes.phase == 'running'" # which of them it watches
when: "metrics.vs_shift < 0.7" # active while it holds
delay: 5m # holding that long before the alarm is raised
clear_delay: 1m # no longer holding that long before it returns
latched: false # true: it stays until acknowledged, even returned
in_shift: true # only while its places work: not between shifts nor in planned stops
message: "{id} runs at {metrics.vs_shift:.0%} of its shift"
enabled: true # false: out of service
```

- **Entity rules** watch the entities of some kinds, tags or places; `when`
  reads the entity: its status, attributes, tags and metrics
  ([widgets.md](widgets.md#metrics)).
- **Place rules** (`scope: place`) watch places (`places`, `levels`); `when`
  reads the place's summary: `metrics.*`, `entities.<kind>`, `people`,
  `present` ([views.md](views.md#places)), what it uses now by carrier
  (`energy.electricity`, kW: its meters' power, a branch counted once;
  [energy.md](energy.md#energy-alarms)), and whether it works (`working`: in a
  shift and in no planned stop; `shift`, the shift's id, `null` out of shifts).
- **Event rules** (`scope: event`) raise an alarm for the entity of each event
  of a type (`on: door.forced`, `on: attendance.rejected`, `on: entity.message`
  for [messages](messages.md)), which returns after
  `clear_after` (1 minute by default) from the last one; `when` may read the
  event (`event.*`, but never the fields naming people, such as the badge of
  `attendance.rejected`). They have no `delay` nor `clear_delay`.

Rules never watch people: work and safety are watched through places and
devices ([shop-floor.md](shop-floor.md)).

## Occurrences

A rule has at most one open alarm per subject (an entity or a place). An
alarm is **active** or **returned** (to normal), **unacknowledged** or
**acknowledged** (who, when, a note). It closes once returned and
acknowledged; a returned alarm that nobody acknowledged closes by itself,
unless its rule is `latched`. It may be **shelved** until a time, silent but
still recorded, and **assigned** to someone. Everything that happens to it is
in its **journal**: raised, acknowledged, returned, shelved, unshelved,
assigned, commented, escalated, notified, closed, with who and why.

## How rules are watched

The engine looks at the rules every second:

- **Entity rules** read every update of the entities they watch, not only the
  last one of the second: a condition that stopped holding for a moment holds
  again from then (its `delay` starts again), and one holding for a moment
  raises an alarm when the rule has no `delay`. An update that changes
  nothing a rule reads (its kinds, tags, places, and the attributes and
  metrics its `where` and `when` name) leaves the rule as it was, unread.
- **Place rules** read every place's summary each second: what it holds, in it
  and under it, its head count, its entities' metrics, who clocked in (like a
  view's places, with nothing hidden, since rules only count people).
- **Event rules** read the events as they come.

A condition must hold for `delay` before the alarm is raised, and no longer
hold for `clear_delay` before it returns. With `in_shift`, it holds only while
its subject's place works: an alarm raised in a shift returns when the shift
ends or a planned stop starts, and the `delay` runs again when work resumes.
`message` is filled in when the alarm is raised: `{id}`, `{attributes.x}`,
`{metrics.x}`, `{event.x}` for an entity; `{id}`, `{name}`, `{people}`,
`{present}`, `{metrics.x}`, `{energy.x}`, `{shift}` for a place (`?` for a value
it does not have). A number may say its format after a colon, as Python's format
specification does: `{metrics.vs_shift:.0%}` writes `46%`, `{metrics.power:.1f}` one
decimal.

A rule disabled or deleted is out of service: its open alarms close, with a
note in their journal. After a restart the open alarms are taken back; their
entities have a minute to report again before their alarms return.

Each change is published as an event, and kept in the history
([history.md](history.md)):

| Event               | When                                                         |
| ------------------- | ------------------------------------------------------------ |
| `alarm.raised`      | a rule's condition held for its `delay`                      |
| `alarm.reactivated` | it holds again before the alarm closed (latched, not yet acknowledged) |
| `alarm.returned`    | it no longer held for its `clear_delay`                      |
| `alarm.acknowledged`, `alarm.shelved`, `alarm.unshelved`, `alarm.silenced`, `alarm.assigned` | what people do (a shelf also ends by itself) |
| `alarm.escalated`   | nobody acknowledged it in time: a new level (`level`)        |
| `alarm.closed`      | returned and acknowledged, or its rule out of service        |

Each carries the alarm (`occurrence`), its `rule`, `priority`, `subject` and
`subject_type` (`entity` or `place`), whether it is `active`, `acknowledged`
and `shelved`, its `message`, and who did it (`actor`) with their `note`, for
what people do.

## Escalation and notifications

Where alarms are told, and when, is the site's: a YAML file
(`FLOORMESH_ALARMS_FILE`, the demo's
[`alarms.yaml`](../examples/sites/demo-plant/alarms.yaml)), like the
connectors' file, because it holds addresses and secrets (`${VARIABLE}`s come
from the environment). Rules stay in the database. The file is read when the
server starts: a change needs a restart.

```yaml
channels:
  - id: control-room
    type: mqtt
    broker: { host: mosquitto }
    topic: "floormesh/alarms/{alarm.priority}/{alarm.rule}/{alarm.subject}"
    payload: null # the notification as JSON; or a text or JSON template
    qos: 1
  - id: maintenance
    type: webhook
    url: "${MAINTENANCE_WEBHOOK_URL}"
    headers: { authorization: "Bearer ${MAINTENANCE_WEBHOOK_TOKEN}" }
    body: { text: "{alarm.title}: {alarm.message}", id: "{notification}" }
  - id: shift-lead
    type: email
    host: smtp.example.com
    port: 587
    security: starttls # starttls | tls | none
    username: floormesh
    password: "${SMTP_PASSWORD}"
    sender: floormesh@example.com
    to: [shift-lead@example.com]
    subject: "[{alarm.priority}] {alarm.title}" # the default
escalation:
  - priorities: [urgent, high]
    levels:
      - { after: 0s, notify: [control-room] } # when raised
      - { after: 5m, notify: [maintenance, shift-lead], repeat: 15m }
```

An alarm **active, unacknowledged and not shelved** climbs its priority's
levels: each level, `after` the alarm was raised, tells its channels, and the
level reached tells them again every `repeat` until someone acknowledges the
alarm or the next level is due. A priority without a policy is never told
outside FloorMesh (people still see it in their views). Each new level is an
`alarm.escalated` event, and every escalation is in the alarm's journal.

An MQTT channel signs in to its broker as `floormesh-alarms-<channel id>` (for
the broker's ACLs), so its deliveries take turns: two connections with the same
id would throw each other off.

Notifications are written to an **outbox** in the same transaction as the
escalation, then delivered **at least once**: one not delivered (the broker
down, the webhook answering anything but 2xx, the mail server refusing) is
tried again after 5 s, 10 s, 20 s... at most every 15 minutes, and given up
after 12 attempts. Each delivery, or giving up, is in the journal (`notified`,
with the channel and the attempts), and `GET /api/views/{view}/alarms/{id}`
lists them (`notifications`). A receiver may get one twice: its
`notification` id tells.

Templates read:

| Name           | What                                                                         |
| -------------- | ---------------------------------------------------------------------------- |
| `alarm.*`      | The alarm when it escalated: `id`, `rule`, `title`, `priority`, `subject`, `subject_type`, `message`, `raised_at`, `escalation`... |
| `level`        | The level reached (1 is the first)                                           |
| `repeat`       | Whether it is told again                                                     |
| `notification` | The notification's id                                                        |
| `channel`, `ts` | The channel's id, when it escalated                                         |

Without a template, MQTT and webhooks carry the notification as JSON (those
names as keys); e-mails have a short text.

## Sirens

A siren (widget [`siren`](../examples/widgets/siren/widget.yaml), kind `siren`)
sounds a tone until it is silenced, with a beacon: `continuous`,
`intermittent` or `evacuation`. Its device reports what it does, `sound`
(`off`, a tone, `test`), and its status (`fault` when it knows it is broken);
it takes the commands `activate` (with `tone`), `silence` and `test` through
its connector, and answers (a command it does not answer times out). People
with `entities:operate` sound, silence and test it from its panel
([widgets.md](widgets.md#actions)). A siren reporting with its own position is
drawn as it is; one drawn on the map, fed by a device, is a fixture:
`{widget: siren, sources: "horn:SIR-1"}`. In 3D it hangs on a wall at 2.6 m
(generator `siren`, parts `body` and `beacon`; `pole: true` stands it on a
pole).

| State        | When                                  | Beacon           |
| ------------ | ------------------------------------- | ---------------- |
| `offline`    | its device stopped reporting          | dark             |
| `fault`      | status `fault`                        | amber, blinking  |
| `evacuation` | sounding the evacuation tone          | red, blinking    |
| `sounding`   | sounding `continuous` or `intermittent` | red, pulsing   |
| `testing`    | testing itself                        | blue, pulsing    |

The demo has two simulated sirens on floor A1: `SIR-01` on the north wall, and
`SIR-02`, out of order, answering nothing.

### Sirens sounded by alarms

With a `sirens` section in the alarms file, alarms sound sirens:

```yaml
sirens:
  tones: { urgent: continuous, high: intermittent } # a priority not listed: no siren
  kinds: [siren]
  answer_within: 10s # to report the sound (or the silence) it was told
  retry_after: 1m # a siren out of order is left alone this long
  fault_priority: high
```

An alarm **active, unacknowledged, not shelved and not silenced** sounds the
sirens of its place: the nearest place, from the alarm's subject up (an
entity's work centre, then its department...), that has sirens, or else the
sirens of its floor (so a site without places sounds all the floor's). A siren sounds the tone of the most pressing alarm that wants it,
and is silenced once none does. Within a second of a change the sirens are
told; FloorMesh only silences sirens it sounded (one sounded by hand from its
panel stays), and takes one sounding already as it is (after a restart).

People with `alarms:ack` may **silence** an alarm's sirens without taking it
in charge (`POST …/alarms/{id}/silence`, `alarm.silenced`); they sound again
if it is active again after returning. Silencing does not stop its escalation:
its levels are still told while it is active, unacknowledged and not shelved.

A siren that refuses a command, does not answer it, or does not report what it
was told within `answer_within` is **out of order**: a `siren.fault` event
(`command`, `reason`), shown on its beacon for 10 minutes, which FloorMesh's
own rule `siren-fault` makes an alarm, "A siren does not answer" (latched, of
`fault_priority`; a rule of the same id in the database replaces it). It is
left alone for `retry_after`, then told again. Alarms of that rule sound no
siren.

## Evacuation and roll call

People with `evacuation:call` on a view (the demo's Operators) call an
evacuation from its **Roll call** panel (`POST /api/views/{view}/evacuation`,
with a `note`), and end it (`DELETE …`). While it lasts:

- **every siren** (every entity of the `kinds` of the alarms file's `sirens`
  section, [above](#sirens-sounded-by-alarms), but one left alone after a
  fault) sounds the evacuation tone, whatever the alarms want. Without a
  `sirens` section, no siren sounds;
- simulated people walk to the **muster point** (an amenity zone of kind
  `muster_point`, [maps.md](maps.md#walkways-and-amenities)) they get to the
  quickest along the walking routes, never by elevator
  ([ADR-0065](adr/0065-journeys-between-floors.md)), and back to work when it
  is over: from upstairs, down the stairs, on any of their simulator's floors
  ([connectors.md](connectors.md#simulator-inbound)). One with no way to any
  is missing: in a crowd they stay where they are, and a crew's operator heads
  out by its entrance, on foot;
- the **roll call** (`GET …/evacuation`) counts, by place: who was
  **present** (clocked in when it was called, at the time clocks), who has
  **arrived** (seen in a muster point, by their badge, on whichever floor:
  people come down from the floors above; once there, arrived), who is
  **missing**. Places are those of the time clocks they clocked in at, and all
  of it. `missing_on` says where those missing were seen last, by floor of the
  view (`null`: not seen there, or in a privacy zone), for whoever looks for
  them: **Seen last: A2 3**. Only counts, unless the view shows people as they
  are (`persons:full`): then who is missing, by name, as the
  [registry of people](people.md) has it, else as the tracked person with the
  badge says, the floor they are on, and since when they are clocked in (a
  clock-in of yesterday stands out: more likely a clock-out forgotten than
  someone inside);
- someone counted who is not inside is **checked out** by hand, by those who
  call evacuations and see people as they are (**Out** next to their name,
  `POST …/evacuation/people/{badge}/out`): out of the roll call, and no longer
  clocked in (`attendance.cleared`, [shop-floor.md](shop-floor.md)). A person
  who has reached a muster point stays;
- the map shows a banner, `EVACUATION — n missing of m`.

Who counts as present has a limit: a clock-in with no clock-out expires after
16 hours ([ADR-0045](adr/0045-presence-expires.md)).

It lives in memory, one at a time; `evacuation.started` and `evacuation.ended`
(with how many arrived and were missing) are kept with the history. Calling and
ending one, and checking someone out (`attendance.checked_out`), are audited.

## In the web client

- **The alarm bar**, at the bottom of a view's map, counts the alarms waiting
  for someone (active, not acknowledged, not shelved) by priority, and shows
  the most pressing; a click shows it on the map. New ones play a short tone
  (more pressing, more beeps; **Sound on/off**, remembered in the browser)
  and, with **Notify me**, a browser notification.
- **The Alarms panel** (the toolbar's **Alarms**, or the bar's) is a tool
  window, docked at the right like Places: every alarm the view shows, most
  pressing first, with what it says and where it stands; **Acknowledge** (with
  a note), **Silence** its sirens, **Shelve** for 15 minutes to 8 hours or
  **Unshelve**, as the view allows; its **Journal**, and where it was told.
  What one person does, the others see at once.
- **An entity's window** lists its alarms above its panel, with the same
  buttons.
- **The Alarms page** (`/alarms`) lists the rules; people with
  `alarms:manage` create, edit (YAML, checked before saving) and delete them.

Share links show no alarms.

## In the history

Every `alarm.*` event, and `siren.fault`, is kept with the history (90 days;
[history.md](history.md)): the replay's timeline marks them, a replay shows
entities' alarms and the Alarms panel as they were, and the Analysis tab sums
them up by rule (raised, taken in charge, how long it took, how long active).
A view's past shows the alarms of what it showed then; a place's alarm, those
of the places on its floors and within its `zones` filter.

## Taking care of alarms

A view shows the alarms of what it shows: an entity's alarm when it shows the
entity as itself (its floors, filters and privacy decide), a place's alarm when
the place is on its floors and within its `zones` filter. An alarm about an
entity gone since is shown where the entity was when it was raised. What
people may do with them is given by team permissions on the view:

| Permission      | What                                                                                  |
| --------------- | ------------------------------------------------------------------------------------- |
| `alarms:ack`    | Acknowledge an alarm (a returned one closes), comment on it, assign it, silence its sirens |
| `alarms:shelve` | Shelve it for a while (at most a day): silent, still recorded; unshelve it             |
| `alarms:manage` | Write the rules; for the whole workspace, like `widgets:manage` (and administrators)  |
| `evacuation:call` | Call an evacuation from the view, and end it                                        |

Everything people do is in the alarm's journal and in the audit log
(`alarm.acknowledged`, `alarm.shelved`, `alarm.unshelved`, `alarm.silenced`,
`alarm.assigned`, `alarm.commented`, `alarm_rule.created`, `alarm_rule.updated`,
`alarm_rule.deleted`), and published on the bus but for comments. In the demo the team
`Operators` (user `operator`) acknowledges and shelves, `Editors` (user
`editor`) writes the rules.

## API

| Endpoint                                                                   | Needs                        | What                                                                   |
| -------------------------------------------------------------------------- | ---------------------------- | ---------------------------------------------------------------------- |
| `GET /api/views/{view}/alarms`                                             | `read` on the view           | Its open alarms, most pressing first, and `can_acknowledge`, `can_shelve` |
| `GET /api/views/{view}/alarms/{id}`                                        | `read` on the view           | An alarm, open or closed, with its journal                             |
| `POST …/alarms/{id}/acknowledge` `{note}`                                  | `alarms:ack` on the view     | Take it in charge (409 if someone did already)                         |
| `POST …/alarms/{id}/assign` `{to, note}`                                   | `alarms:ack` on the view     | Give it to a user (their username), or to nobody (`null`)             |
| `POST …/alarms/{id}/silence` `{note}`                                      | `alarms:ack` on the view     | Silence its sirens, without taking it in charge                         |
| `POST …/alarms/{id}/comments` `{note}`                                     | `alarms:ack` on the view     | A note in its journal                                                  |
| `POST …/alarms/{id}/shelve` `{duration, note}`, `POST …/alarms/{id}/unshelve` | `alarms:shelve` on the view | Silence it (`"30m"`, at most `"24h"`), or not any more                 |
| `GET /api/alarm-rules`, `GET /api/alarm-rules/{id}` (`ETag`), `GET …/{id}/yaml` | signed in                | The rules                                                              |
| `POST /api/alarm-rules`, `POST /api/alarm-rules/check` (JSON or YAML)      | `alarms:manage`              | Create a rule, or check one (its `places` must be on the maps)         |
| `PUT /api/alarm-rules/{id}` (`If-Match`), `DELETE /api/alarm-rules/{id}`   | `alarms:manage`              | Change or delete a rule: a deleted or disabled one closes its alarms   |

GraphQL reads the same: `View.alarms`, `View.alarm(id)` and `alarmRules`
([graphql.md](graphql.md)). Share links do not show alarms.

Live, the WebSocket tells each view its alarms: all of them in the snapshot,
then what changed in `alarms` messages, within a tick
([ws-protocol.md](../contracts/ws-protocol.md#alarms)). An entity with open
alarms (not shelved) carries `alarm` — the most pressing priority, whether one
is active, whether all were taken in charge, how many — which its widget reads
in its states: the workbench's screen blinks red while an alarm about it waits
(`when: "alarm.active and not alarm.acknowledged"`). Rules never read `alarm`.

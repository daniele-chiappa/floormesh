# Shop-floor devices, metrics and shifts

FloorMesh follows what happens at workplaces: places nested in departments
([maps.md](maps.md#places)), devices that people use there, the numbers their
work makes, and the shifts it follows. The design is in
[ADR-0025](adr/0025-places-and-shop-floor-devices.md) and
[ADR-0026](adr/0026-derived-metrics.md).

Work is measured by workplace, never by person: people's entities have no
metrics, and who works where is shown as the view shows people
([views.md](views.md#people-and-privacy)). In Italy, watching people at work
falls under art. 4 of Law 300/1970 and GDPR art. 88: check with whoever is in
charge before showing people as they are.

## Stations: workbenches, time clocks, sirens

A widget with a `station` makes each of its fixtures on the maps a live entity
(source `map`): drawn where the fixture stands, fed by the devices the fixture
names by role. The demo's [workbench](../examples/widgets/workbench) takes the
pieces made and scrapped from its counter and who is logged in from its badge
reader:

```yaml
# widget.yaml
match: { kind: workbench }
station:
  kind: workbench
  devices:
    - role: counter
      attributes: { pieces: attributes.count, scrap: attributes.scrap }
      status: status # the station's status, from its counter
    - role: terminal
      attributes: { phase: attributes.phase, order: attributes.order }
    - role: badge
      attributes: { operator: attributes.badge } # a `person`: shown as views show people
```

On the map, a fixture of it says its devices:
`{widget: workbench, sources: "counter:CNT-7, badge:BDG-7"}` (the map editor
asks for them by role). Without a device of a role, what that role gives is left
as it was; while none that gives a status reports, the station is `offline`.
Its actions set what no device reports (the phase, the order), and their
commands go to one of its devices (`command: {name: reset, role: counter}`).
A fixture's `asset_id` is its station's too: the machine standing there, whose
Asset Administration Shell its window shows ([aas.md](aas.md)). The demo's
machining centres have one.

**The workbench.** Its window shows the phase (set up, running, paused,
stopped with a reason, done), the order and its target, the pieces good and
scrapped, the pieces an hour over the last 15 minutes and over the shift and
the one against the other (on productive time: breaks do not lower them), and
its operator. Its light is green while running, orange when slower than 70%
of the shift, red and blinking when stopped. Its places add up its pieces and
average its shares. In 3D it is a bench with a terminal and a stack light (the
generator `workbench`).

## The time clock

A [time clock](../examples/widgets/time-clock) is a station of kind
`time_clock` fed by its badge reader, which tells each badge it reads: who
(`badge`, a person), `direction` (`in`, `out`), `result` (`ok`, `rejected`),
`reason` and when (`at`), all of them every time (a field left out keeps its
last value). Each new reading is an event: `attendance.clock_in`,
`attendance.clock_out` or `attendance.rejected`, for the clock's entity,
naming the person. The clock lights green for a clock-in, blue for a
clock-out, red for a badge refused; its window shows the last badge; the
timeline of a replay shows them all.

From these FloorMesh knows who is in and at which clock, and a place counts as
`present` those who clocked in at its clocks and those under it (the Places
panel: "3 clocked in"). Only counts leave it, as views tell head counts: none
when a view hides people, none below its `min_count`. People are named only as
views show people (a pseudonym when anonymized), and their badges are kept 7
days, as people are. FloorMesh is not the attendance system: it shows what the
clocks say, for the plant's floor; hours and pay belong elsewhere. At a
restart it reads the last day's badges back from the history.

A clock-in with no clock-out counts for `FLOORMESH_ATTENDANCE_MAX_PRESENCE` (16
hours by default: a shift, and then some), then no longer
([ADR-0045](adr/0045-presence-expires.md)): a clock-out forgotten, or a badge
changed, would otherwise leave someone missing from every roll call for good. It
ends as `attendance.cleared` (`reason: expired`, with `since`, when they clocked
in), kept with the history; whoever runs an evacuation may also check someone out
by hand ([alarms.md](alarms.md#evacuation-and-roll-call)), as `reason: by_hand`.

## Actions and commands

Widgets offer actions on their entities to people holding `entities:operate`
on a view: setting attributes, or sending the device a command through its
connector ([widgets.md](widgets.md#actions), [connectors.md](connectors.md#commands)).

## Metrics

Widgets declare numbers the server works out over time: a rate over the last
15 minutes, the share of an hour a machine ran, how many times it stopped
([widgets.md](widgets.md#metrics)). A view's places add them up
([views.md](views.md#places)).

## Shifts and planned stops

A site's calendars (`FLOORMESH_SHIFTS_FILE`, the demo's
[`shifts.yaml`](../examples/sites/demo-plant/shifts.yaml)) say when places work:

```yaml
timezone: Europe/Rome
calendars:
  - id: assembly
    places: [assembly-hall] # and the places under it; none: the site's default
    days: [mon, tue, wed, thu, fri] # every day when left out
    shifts:
      - { id: morning, start: "06:00", end: "14:00" }
      - { id: night, start: "22:00", end: "06:00" } # ends the next day
    stops: # planned: breaks, lunch, cleaning
      - { id: break, start: "10:00", end: "10:15", shifts: [morning] } # every shift when left out
      - { id: meal, start: "02:00", end: "02:30", shifts: [night] }
```

A shift belongs to the day it starts: a night shift on Friday runs into
Saturday. A place takes its own calendar, or the nearest one above it, or the
default; a place without any works all the time. A metric with
`productive: true` counts only the time in shifts and out of planned stops, so
a break does not lower a bench's pieces an hour; `window: shift` looks back to
the start of the shift. The Places panel says which shift each place works and
which stop it is in.

## The demo's production hall

The demo has a production hall, floor P1 (map `demo-production`,
[examples](../examples/README.md)), and two views of it:

- **Production – P1**: the departments Assembly and Machining, their work
  centres (Cell A1, A2, M1, M2) and ten workbenches, the time clocks at the
  departments' doors, walkways, the toilet (a privacy zone: nobody is seen in
  it), the coffee machine, the break area and the muster point in the yard.
  Its crews (the simulators `sim-asm` and `sim-mac`) badge in, work their
  benches, go to the toilet, the coffee machine and on breaks along the
  walkways, and badge out after a 40-minute shift; benches slow down now and
  then, stop (a reason said at the terminal, or none), scrap a few pieces and are
  set up when a shift starts; each department's team leader walks to a bench an
  urgent or high alarm is about and sets it right. Three presses, OPC UA machines
  read from the emulator, stand in the assembly hall ([opcua.md](opcua.md)).
- **Control room**: the same hall, people as counts, opening with the
  **Alarms**, **Roll call** and **Places** panels as tabs at the right and the
  three sirens' windows at the bottom (its default layout).

Its alarm rules (`alarm-rules/`, seeded at start when missing: one deleted comes
back, disable it instead): **slow-bench** (a workbench under 70% of its shift's
pace for a minute, high: its department's siren sounds intermittent),
**bench-unattended** (paused four minutes in the shift, medium), **door-forced**
(the demo plant's doors, medium), **device-offline** (a device
[offline](widgets.md#presence) for 30 s while it is expected to report, medium)
**device-error** (a device's [message](messages.md) of severity `error` or
`critical`, medium), **oee-low** (a press's shift OEE under 60 % for a quarter of an
hour, medium) and **stop-unexplained** (a stop going on ten
minutes with no reason, medium; it returns once someone gives one,
[oee.md](oee.md#alarms)). Their channels and escalation are the demo's `alarms.yaml`
(MQTT, `floormesh/demo-plant/alarms/#`). The team Operators (user `operator`) acknowledge, shelve and call evacuations.

# OEE

Overall equipment effectiveness: of the time a machine was planned to produce, the share
it produced good pieces at its ideal pace. FloorMesh works it out as ISO 22400-2 defines
it, from the time its machines and workbenches spend in each state and the pieces they
count, kept by the hour for years ([ADR-0055](adr/0055-oee.md)).

- **Availability**: the time it ran, of the time planned.
- **Performance**: the time the pieces it made should have taken (at its ideal cycle),
  of the time it ran.
- **Quality**: the good pieces, of those made.
- **OEE**: the product of the three.

## How a widget says it

A widget's `oee` says when its entities run, are set up or are stopped by a problem,
where a stop's reason is, which of its `totals` count the pieces made (good or not) and
those scrapped, and their ideal cycle ([widgets.md](widgets.md#oee)):

```yaml
totals:
  - { id: pieces, of: attributes.pieces, unit: pieces }
  - { id: scrap, of: attributes.scrap, unit: pieces }
oee:
  running: "attributes.phase == 'running'"
  setup: "attributes.phase == 'setup'"
  stopped: "attributes.phase == 'stopped'"
  reason: attributes.reason
  pieces: pieces
  scrap: scrap
  cycle: 45s
  cycle_of: attributes.cycle_time
  micro_stop: 2m
```

- `running`, `setup`, `stopped`: conditions on the entity, in that order: the first that
  holds is its state. An entity in none of them (paused, done, offline, no data) is in
  no state: its planned time is lost all the same, and shown apart.
- `reason`: an expression giving the stop's reason as text; it is kept as a short name
  (`Tooling change` as `tooling_change`).
- `cycle`: how long a piece should take; `cycle_of`: what the entity says, in seconds
  (an order's ideal cycle), `cycle` when it says nothing.
- `micro_stop`: stops shorter than this are no loss of availability: their time counts
  as run time, lost to performance instead. None by default.

## What is kept

For each entity of such a widget the server keeps, by the hour (UTC) and for years, in
the hourly totals ([history.md](history.md#hourly-totals)), in seconds:

| Total                   | What                                                               |
| ----------------------- | ------------------------------------------------------------------ |
| `oee.planned`           | The time planned: in shifts and out of planned stops, while known  |
| `oee.run`               | Of it, the time it ran                                             |
| `oee.setup`             | The time it was set up                                             |
| `oee.stop`              | The time it was stopped, with no reason                            |
| `oee.stop.<reason>`     | The time it was stopped for that reason                            |
| `oee.micro`             | Short stops (`micro_stop`): counted in `oee.run` too               |
| `oee.ideal`             | The time the pieces made should have taken, each at its cycle      |

- The time planned is its place's calendar
  ([shop-floor.md](shop-floor.md#shifts-and-planned-stops)): only the time in shifts
  and out of planned stops counts, for the planned time and for the states. A place
  without a calendar works all the time.
- A state lasts until it changes: its time is given as it passes, every 10 seconds and
  at each change. While the server is down nothing is given: those hours have less
  planned time, not losses. Of the pieces made meanwhile, only those that fall in the
  time it is followed again are ideal time: the others have no run time to weigh on (the
  widget's totals keep them all, for quality).
- A stop's reason, said while it lasts or given afterwards, counts for all of its time
  ([below](#stop-reasons)).
- The pieces and the scrap are the widget's totals themselves.

An entity writes four to six rows an hour: 200 workbenches, about 40,000 a day.

## Stop reasons

A widget lists the reasons its entities stop for, each in a category of loss
(`breakdown`, `material`, `tooling`, `quality`, `organisation`, `other`), for the
cascade and the Pareto:

```yaml
oee:
  ...
  reasons:
    - { id: material, label: Material, category: material }
    - { id: breakdown, label: Breakdown, category: breakdown }
```

- A stop's reason is what `reason` reads on the entity: the one an operator chose when
  stopping a workbench, the one a machine says (its stop reason read over OPC UA).
- **A stop's reason counts for all its time**: said while the stop lasts, or given
  afterwards, the time already kept moves to it, hour by hour.
- **Given afterwards**: the entity's window lists its stops of the last day, the one
  going on first, with how long each lasted and why. Someone with `entities:operate` on
  the view gives a stop its reason, from the widget's list (any short text without a
  list): `PUT /api/views/{view}/entities/{id}/stops/{stop}` with `{reason}`. A stop of
  the last 7 days may be given one; the window says who gave it. While a stop goes on,
  the reason given stays until its source says another. Each reason given is in the
  audit log (`stop.reason_given`, with the view, the stop, the reason and the one before).
- Each stop is kept one by one (`oee_stops`): when it began and ended, its reason and who
  gave it. `GET /api/views/{view}/entities/{id}/stops` lists them (`since`, the last day
  by default). A stop shorter than `micro_stop` is listed as short: its time is run time.
  Stops are kept as long as the hourly totals that hold their time
  (`FLOORMESH_HISTORY_TOTALS_RETENTION`, three years), then forgotten.
- A stop open when the server stopped without saying so ends when it starts again.

## The ratios

Whatever the period (an hour, a shift, a month) and whoever it is of (an entity, or a
place: its entities and those of the places under it), the same sums give the same
ratios:

- availability = `oee.run` / `oee.planned`;
- performance = `oee.ideal` / `oee.run`;
- quality = (pieces − scrap) / pieces, from the widget's totals;
- OEE = availability × performance × quality.

A place's are ratios of its sums, never means of its entities' ratios: a machine planned
for an hour weighs an hour. A ratio over nothing is none: no time planned (out of
shifts), nothing run, no pieces. An OEE with no time run is 0. A cycle set longer than
the real one gives a performance over 100 %, shown as it is.

The planned time no state took, the **unaccounted** time (paused, done, offline, no
data), is a loss of availability, shown apart from the stops and the setups. Short stops
are in the run time, and their time is a loss of performance.

## Over periods

`GET /api/views/{view}/oee?from=…&to=…&by=…&subject=…` (and through share links,
`GET /api/share/{token}/oee`) tells the OEE of the entities the view shows that produce,
and of its places, from their hourly totals:

- `by`: `hour`, `day` (the default), `week`, `month` or `shift`, in the site's time
  zone, as for energy ([energy.md](energy.md#consumption-over-periods)); `to` is now
  when left out.
- `entities`: each entity's hours `planned`, `availability`, `performance`, `quality`
  and `oee` a period (`null` over nothing), and the same over the `whole` span.
- `places`: the same for each place the view shows that has entities producing, from
  the sums of those in it and in the places under it.
- `overall`: the same for the subject (below).
- `losses`: for `subject` (an entity, a place; the whole view without one) over the
  whole span, the cascade from the hours planned to those of the good pieces: the
  stops by category of their reason (`unspecified`: none given), the setups, the
  unaccounted time, down to `run`; the short stops and the speed, down to `ideal`; the
  scrap (each entity's ideal time for the pieces it scrapped), down to `good`.
- `pareto`: the subject's stop reasons, the longest first, with their hours and how
  many stops began in the span with each (short ones too, whose time is run time).
- `format=csv`: a line a subject and period (`subject`, `kind`: the entity's or
  `place`, `period`, `start`, `planned_h`, `availability`, `performance`, `quality`,
  `oee`).

An hour's total falls in the period its hour starts in. Entities and places are those
the view shows now, where they are now.

## The OEE panel

A live view has an **OEE** tool next to **Energy**: the OEE of what the view shows that
produces over a range (today by hour, the last three days by shift, the last 7 or 30
days by day, the last 12 months by month; the last 7 days at first), from the API
above, asked again every minute. Its subject is the whole view, a place or an entity,
chosen in the list or by a name in the tables below. Views embedded in another page
have no OEE tool.

- **OEE**: the subject's over the range, with its hours planned, its availability,
  performance and quality; green from 85 %, amber from 60 %, red under. Below, its OEE
  period by period, the period under way fainter, with a dashed line at 85 %.
- **Where the time went**: the losses as a waterfall, from the hours planned down to
  those of the good pieces: each level a bar from nothing, each loss taken off the end
  of what is left above it.
- **Why it stopped**: the stop reasons, the longest first, with their hours and how
  many stops; the time with no reason given in italics.
- **Places** and **Entities**: each one's OEE and factors over the range, entities the
  worst first; **Show** shows a place on the map, **Open** opens an entity's window.
- **CSV**: the range as a spreadsheet; **Report**: the printable report of the subject
  over the range (views only).

## The OEE report

`/v/{view}/oee?from=…&to=…&by=…&subject=…` is the OEE of a view, a place or an entity
over a range on a page of its own, to print or keep (**Print**, and the same as CSV):
its OEE, availability, performance, quality and hours planned; its OEE period by period
as a chart, with the line at 85 %; where the time went, each loss in hours and as a
share of the time planned; why it stopped, each reason with its hours, its stops, its
share of the time stopped and the running share; a table of the periods; for the whole
view, each entity's figures; and how they were worked out. The OEE panel's **Report**
opens it for its subject and range.

## OEE on the map

The map's **Heatmap** has an **OEE** metric (`oee`): each place coloured by the OEE of
the entities that produce in it and in the places under it, the ratio of their sums as
everywhere, and each of those entities a disc of 1.2 m radius where it stands, coloured by its
own over its place's colour. Both are over the hours the range touches: live, the last
15 minutes to 24 hours; while replaying, the timeline's stretch. One scale whatever the
values, from red (0 %) through yellow (50 %) to green (100 % and over). A place or an
entity with no time planned then stays clear; entities are where they are now.

## Live

An entity with `oee` has its live OEE among its metrics ([widgets.md](widgets.md#metrics)),
set every 2 seconds with the others: for widgets' states, alarm rules
(`metrics.oee < 0.6`) and the map.

| Metric         | What                                                           |
| -------------- | -------------------------------------------------------------- |
| `oee`          | The current shift's OEE; none out of shifts                    |
| `availability` | The current shift's availability                               |
| `performance`  | Its performance                                                |
| `quality`      | Its quality                                                    |
| `oee_hour`     | The last hour's OEE (whatever the shifts)                      |
| `unexplained`  | Seconds the stop going on has lasted with no reason; none when it is not stopped, or its stop has one |

A widget with `oee` declares no metric of these names. The live sums start with the
server: after a restart, the shift's is the part since. Its whole shift, from the hours
kept, is the API's and the panel's. The shift's figures need shifts: where no calendar
holds (every moment planned), `oee` and its ratios stay none, and `oee_hour` tells the
last hour.

## A demo's past

A demo starts with no OEE kept. With its pieces and meters
([energy.md](energy.md#a-demos-past)), `FLOORMESH_HISTORY_TOTALS_BACKFILL` makes up the
OEE of its simulators' benches and of the machines its OPC UA emulator serves, hour by
hour, before their first real hour, at a fresh stack's first start
(`floormesh energy backfill --machines FILE` on a stack already running):

- a bench runs its share of the time planned, a little slower than its orders' ideal
  cycle; the rest of that time goes to a setup when a shift starts, to stops nobody
  planned (its crew's `reasons`, `unexplained` of them with none) and to nothing (its
  operator away); its crew's `scrap` of its pieces are scrapped;
- an emulated machine is set up when a shift starts, stops `stops` times an hour of
  work for `stop_for` or so, for a reason it says, and makes a piece every `cycle` or
  so at its program's `ideal`, `scrap` of them scrapped.

Each stop is kept one by one too, for the Pareto's counts. The live demo goes on alike:
its crews set up, stop and scrap (`examples/sites/demo-plant/connectors.yaml`), its
presses are the emulator's.

## Alarms

The live metrics go in alarm rules as any other ([alarms.md](alarms.md)). The demo
has two:

```yaml
id: oee-low
title: The shift's OEE under 60 %
kinds: [machine]
when: "metrics.oee != null and metrics.oee < 0.6"
delay: 15m           # a slow start of the shift does not ring
in_shift: true
---
id: stop-unexplained
title: A stop without its reason
kinds: [workbench, machine]
when: "metrics.unexplained != null and metrics.unexplained >= 600"
in_shift: true
```

`unexplained` counts from the stop's start, and is none as soon as the stop has a
reason, said by its source or given in the entity's window: the alarm returns then.

The demo's `oee-low` is its presses': its benches run a compressed day (40-minute shifts,
a break every 12 minutes, their operators walking to and fro), and their live OEE is
always low, far under that of their past made up as real shifts. Their slowness has a
rule of its own, `slow-bench`.

## Energy per good piece

An energy indicator can leave the scrap out of what it is per (`per.less`,
[energy.md](energy.md#indicators)): energy per good piece, the energy of the pieces
scrapped lost with them. The demo has `assembly-kwh-per-good-piece` beside
`assembly-kwh-per-piece`; the workbench widget counts `scrapped` in the shift for it.

## In the Asset Administration Shells

A widget with `oee` that exports its entities as shells ([aas.md](aas.md)) gives each
an **OEE** submodel: its time in each state and its ratios for each of the last 24
hours and 31 days, and its stops' time by reason; its live OEE is in its
operational data's metrics.

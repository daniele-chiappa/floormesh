# Energy

FloorMesh shows what a site uses: electricity, gas, water, compressed air, by
machine, line and hall, live and over months. Meters are entities like any other;
their counters are kept by the hour for years, so that a month can be compared
with the same month a year before, and energy can be told per piece made. The
design is in [ADR-0048](adr/0048-energy.md).

## Meters

A meter is an entity of kind `meter` drawn by a widget that says it is one:

```yaml
totals:
  - { id: energy, of: attributes.energy, unit: kWh }
metrics:
  - { id: power, kind: rate, of: attributes.energy, window: 15m }
meter: { carrier: electricity, total: energy, rate: power }
```

`carrier` is what it measures: `electricity`, `gas`, `water`, `compressed_air` or
`heat`. `total` names the widget's total that is its reading, a counter that only
grows (kWh, Sm3, m3, Nm3); its `unit` is the meter's
([widgets.md](widgets.md#totals)). A counter that goes back to less than half was
reset or the meter replaced: it grows again from zero; going back less, a reading
was off and it did not grow. `rate`, when given, names one of its `rate`
metrics: what it uses an hour, kW for electricity, which places add up live.

The example widgets draw meters by their `carrier` attribute:

| Widget         | `carrier`                 | Unit  |
| -------------- | ------------------------- | ----- |
| `energy-meter` | `electricity`, or none    | kWh   |
| `gas-meter`    | `gas`                     | Sm3   |
| `water-meter`  | `water`                   | m3    |
| `air-meter`    | `compressed_air`          | Nm3   |

Each works out, from its reading, the mean rate over the last quarter of an hour
(`metrics.power`: kW for electricity) and over the last minute (`power_1m`), and
what was used in the last hour (`hour`) and in the shift (`shift`). Their window
shows these, and the rate the meter reads itself now (`attributes.power`, **Now**)
when it reports one, as SunSpec meters and the simulated ones do.

### What a meter measures

Two attributes say where a meter stands:

- `measures`: what it measures, an entity's id (a press, a compressor) or a
  place's;
- `parent_meter`: the meter it is a branch of, a meter of the same carrier. A
  branch that names something else, or that would make a loop, is left out.

Both are drawn as links when the view shows both ends: `meter-branch`, dashed,
from a meter to its parent, and `meter-measures`, dotted, to what it measures.

A meter with branches has an **unmetered share**: its own energy less its
branches'. A hall's main meter at 100 kWh with lines at 60 and 30 kWh leaves 10 kWh
that no branch accounts for (lighting, a forgotten machine, losses). Meters that
disagree give a negative share: FloorMesh shows it rather than hiding it.

## What places use

A view's places ([views.md](views.md#places)) say what they use now, a line per
carrier: the rates of the meters counting for them added up (`energy`: `rate` in
the unit an hour, kW for electricity, and how many meters).

A meter counts for the place it measures (`measures` naming a place), or for the
places of the entity it measures, or else for the places it stands in; and for
the places above them. Of the meters counting for a place, a branch of another
one counting there too is left out: a hall's main meter is added, its lines are in
it already. Meters' own metrics are not added up with the other entities'.

## Indicators

An energy performance indicator (ISO 50006) is a place's energy over what it made.
The site's `energy.yaml` (`FLOORMESH_ENERGY_FILE`) declares them:

```yaml
indicators:
  - id: kwh_per_piece
    name: Energy per piece
    place: assembly-hall
    energy: { carrier: electricity } # or `meters: [M-LINE-A, M-LINE-B]`
    per: { kinds: [workbench], metric: made, total: pieces }
    unit: kWh/piece
```

- `energy`: the meters of a `carrier` counting for the place (branches counted
  once, as above), or the `meters` named. Live, their `metric` is added up: `shift`
  by default, what they used in the shift.
- `per`: the place's entities of `kinds`; live, their `metric` is added up (`made`,
  the workbench's pieces in the shift); over the past, their `total` (`pieces`).
- `per.less`: what of it does not count, its own `metric` and `total`: with the
  pieces scrapped (`less: { metric: scrapped, total: scrap }`), energy per **good**
  piece, the scrap's energy lost with it ([oee.md](oee.md)).
- An indicator is a ratio of sums, the place's energy over its production, never
  a mean of its machines' ratios. It is `null` until both are known and the
  production is more than zero.

The Places panel shows a place's energy and its indicators, live, with the energy
and production they come from on hover.

## Baselines and savings

A baseline (ISO 50006) is an indicator's energy over a reference period, as a
model of what was made. Against it, a later period tells what was saved. The site's
`energy.yaml` declares baselines next to the indicators:

```yaml
baselines:
  - id: assembly-2025
    name: Assembly, before the new lighting
    indicator: assembly-kwh-per-piece # its place, its energy and what it is per
    from: 2025-01-01 # the reference period: `from` included, `to` not
    to: 2026-01-01 # dates, days ago (`-30d`), or days after the first (`first+365d`)
    model: regression # or `ratio`
```

- **The model** is made day by day over the reference period: `ratio`, energy =
  k · production, or `regression`, energy = a + b · production, a share that does
  not depend on what is made (lighting, heating, machines idling) and one that does.
  Days its meters did not measure whole (95 %) are left out, and so are days with
  no production: a plant shut is another regime, which a line through the working
  days does not describe ([ADR-0050](adr/0050-baselines-without-days-of-no-production.md)).
  Fewer than 14 days, and there is no baseline. How well it fits: R² (regression)
  and CV(RMSE), the error over the mean day.
- **The reference period** is given in dates, in days ago (`-30d`: it moves with
  today), or in days after the first day its indicator's meters have hourly totals
  (`first`, `first+365d`): the first year measured, which stays put however long the
  site runs ([ADR-0051](adr/0051-the-demo-s-intervention-live.md)). Before any
  totals, `first` is today, and the baseline says that nothing was measured.
- **A year** of reference keeps seasons in: shorter, the baseline says so. The
  model has no term for weather (degree days) or anything but production: what
  else changed shows in the savings. Days unlike most of the reference's are where
  it is least sure: a slow week, machines on and waiting, uses more a piece than a
  line through the year's days expects, and a month with the slow weeks between
  Christmas and Epiphany in it shows the demo's saving about a point short.
- **Savings** over a range, day by day, added up by day, week or month: what the
  model expects for what was made, what was measured, the saving (expected less
  measured: below zero, more was used) and its running sum, CUSUM, whose slope
  shows when things changed. Days nothing was made are not compared: what they
  used (`idle`, a plant shut with its lights or machines left on) is told apart,
  beside the saving and not in it.

`GET /api/views/{view}/energy/baselines` lists the baselines of the indicators of
the places the view shows, each with its fit (kept an hour);
`GET /api/views/{view}/energy/baselines/{id}?from=…&to=…&by=day|week|month` tells
the savings (and through share links; `format=csv` for a spreadsheet).

The Energy panel shows each baseline's model, how well it fits and what was saved
over its range, with the CUSUM as a line, and what days nothing was made used;
**Report** opens a page of its own to print or keep: the totals, the model, the
CUSUM, the periods and the method.

FloorMesh measures and documents a saving; it does not certify one. The meters
isolate what they measure, as IPMVP's option B does; a saving claimed for an
incentive or a contract is for an assessor to verify.

## Energy alarms

Alarm rules ([alarms.md](alarms.md)) watch energy with what they already have:

- **Out of work**: a place rule reads what the place uses now, by carrier, and
  whether it works: `when: "not working and energy.electricity > 25"`, with a
  `delay`, catches machines left on in a planned stop or between shifts;
- **Power peaks**: a meter's `power` metric is the mean power of the last quarter of
  an hour, as the grid bills it: an entity rule on the main meter,
  `when: "metrics.power > 55"`, warns before the contracted power is passed;
- **Silent meters**: a meter whose widget expects it always (`presence`) goes
  offline when it stops reporting, and the usual rule on silent devices raises it.

The demo plant has the first two (`electricity-off-work`, `power-peak`).

## Conversion factors

What a unit of a carrier is in CO2 equivalent and in primary energy (tonnes of oil
equivalent) depends on the country, the supplier and the year. FloorMesh ships no
factor: a wrong or old one is worse than none. A site sets its own in `energy.yaml`,
each with its source:

```yaml
factors:
  - carrier: electricity
    toe: 0.000187 # a kWh: 0.187 toe a MWh
    co2e: 0.0 # kg CO2e a kWh: your supplier's, or the national mix's, of the year
    source: "Italy, primary energy of electricity: 0.187 toe/MWh (AEEG EEN 3/08); CO2e: …"
```

The consumption API then gives each place's `co2e` (kg) and `toe` by period for the
carriers with a factor, and the factors with their sources (`factors`); the CSV
adds a line each (`place-co2e`, `place-toe`), and the Energy panel a column each,
with the sources below the table. The demo sets the Italian primary energy of
electricity only.

## Consumption over periods

`GET /api/views/{view}/energy?from=…&to=…&by=…` (and through share links,
`GET /api/share/{token}/energy`) tells what the meters the view shows used, from
their hourly totals:

- `by`: `hour`, `day` (the default), `week`, `month` or `shift`, in the site's time
  zone (`shifts.yaml`'s `timezone`): days start at its midnight, so the day summer
  time ends has 25 hours; weeks are ISO weeks, from Monday; shifts are those of
  the site's default calendar. `to` is now when left out; at most three years, and
  2,000 periods, at a time.
- `meters`: each meter's `values` a period (`null` without a measured hour),
  `measured` (the share of the period, as far as it has passed, its hours were
  measured: 0 to 1), its `parent`, what it `measures` and, with branches, its
  `unmetered` share.
- `places`: for each place the view shows, by carrier, its meters added up (a
  branch of a meter there counted once), and the least measured of them.
- `indicators`: each indicator of the places shown, with its `energy` and what it
  is `per` (the totals of the place's entities of its kinds).
- `format=csv`: the same as a spreadsheet, a line a series and period (`period`,
  `start`, `end`, `series`, `id`, `carrier`, `unit`, `value`, `measured`).

An hour's total falls in the period its hour starts in. Meters and production
are those the view shows now, where they are now.

## The Energy panel

A live view with places has an **Energy** tool next to **Places**: what the view's
meters used over a range (today by hour, the last three days by shift, the last 7
or 30 days by day, the last 12 months by month), from the consumption API above,
asked again every minute.

- **Indicators**: each one's value over the last period that is over, its change on
  the period before, and a small chart of its periods, the current one highlighted
  and the one under way drawn fainter (hover a column for its value).
- **Places**: what each place used by carrier over the range, and the least
  measured share of its meters (in the warning colour below 95 %); a place's name
  shows it on the map.
- **Meters**: each meter followed by its branches, what it used, a parent's
  unmetered share, and how much was measured when readings were missing.
- **CSV**: the same range as a spreadsheet.

## Energy on the map

The map's **Heatmap** colours places by their electricity, a square metre so that
a cell and the hall around it read on one scale, from light to dark orange:

- **Electricity used** (`energy`): kWh a m² over the range (live, the last 15
  minutes to 24 hours; while replaying, the timeline's stretch), from the hourly
  totals of the hours the range touches;
- **Power now** (`power`): W a m², now, from the meters' power.

A place's value is its electricity (the meters counting for it, a branch of one
there counted once) over its area; each cell of the grid takes the value of the
deepest place holding it that has one, so a cell with its own meter shows its own
and the rest of the hall shows the hall's. Places without meters stay clear.

## Simulated and emulated meters

The demo needs no meters of its own:

- a simulator's `meters` ([connectors.md](connectors.md#simulator-inbound)) draw
  what its crew's benches use, by what each bench does; the demo plant has a meter
  for each department and cell, and compressed air for machining;
- `floormesh emulate modbus FILE` serves meters over Modbus TCP, for the `modbus`
  connector to read as it would read real ones (the development stack's
  `modbus-emulator`, with the demo's utilities: the compressor's electricity, gas,
  water). Each meter is at a unit of its own, either a SunSpec meter (model 203,
  at 40000) or the emulator's own map: the counter as a `uint32` in hundredths of
  the unit at holding registers 0-1, the rate as a `float32` at 2-3, both most
  significant register first. What they draw follows the site's shifts: `running`
  in a shift, `paused` in a planned stop, `off` out of shifts, over a `base`; an
  `intervention` (as a simulator's, below) scales them.

```yaml
port: 5020
every: 5s # how often the registers change
shifts: ../shifts.yaml # relative to this file
meters:
  - { id: M-COMP, unit: 1, sunspec: true, base: 4, running: 18, paused: 9, start: 182340 }
  - { id: M-GAS, unit: 2, sunspec: false, carrier: gas, base: 1.2, running: 6, paused: 5 }
```

## A demo's past

A baseline needs a year, and a demo starts with none. At the first start of a
stack, `FLOORMESH_HISTORY_TOTALS_BACKFILL` (13 months in the development stack)
makes up the hourly totals of the simulators' meters and benches;
`floormesh energy backfill` does it on a stack already running (`--days`, 396 by
default; `--emulator FILE` for emulated meters too, `--machines FILE` for the OEE of
an OPC UA emulator's machines). Only the hours before a counter's first real one are
made up, so running it again changes nothing.

With them the benches' OEE, and that of the machines a demo site's OPC UA emulator
serves (`emulators/opcua.yaml`): their time in each state, their scrap and each of
their stops ([oee.md](oee.md#a-demos-past)), before their first real hour.

The past follows the site's shifts: in a shift a bench runs most of the time, in a
planned stop it is paused, out of shifts it is off; the plant shuts for two weeks
in August and works less between Christmas and Epiphany. A month before its end
(`--intervention-days`, 30) the plant started switching machines off between
shifts, idling them less and changed its lighting: the saving a baseline shows,
within a fraction of a point of the one the past was made with.

By how much is each simulator's (and emulator's) `intervention`, the share of its
loads they draw after it (the demo's: 0.85 of the base, 0.7 paused, 0.3 off), and
they draw it live too: the days after the past go on as it ended. The demo's
baselines are the past's first 366 days (`from: first`, `to: first+366d`), the year
before the intervention, so the saving they show stays the same however long the
stack runs ([ADR-0051](adr/0051-the-demo-s-intervention-live.md)). With a past of
another length, or an intervention on another day, `to` moves with it.

Base loads stay the same all year. A real plant's do not (lighting, heating's
pumps), and a baseline's model knows only production: a winter's extra base load in
the reference year shows as a saving in an autumn after it. Made up with seasons,
the demo's month after the intervention claimed a third more saving than it held.

## Hourly totals

A meter's reading is kept by the hour, three years by default, with how much of
each hour was measured ([history.md](history.md#hourly-totals)). Pieces are kept
the same way by the workbenches' widget, so that energy can be told per piece.

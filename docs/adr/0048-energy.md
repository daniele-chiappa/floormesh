# 0048. Energy: meters as entities, hourly totals kept for years, indicators by place, baselines

- **Status:** accepted; the days without production in baselines superseded by [0050](0050-baselines-without-days-of-no-production.md)
- **Date:** 2026-10-06

## Context

A site measures energy with meters: electricity on the main board and on lines or
machines, gas, compressed air, water. A meter reports a cumulative reading (kWh, m³)
and often an instantaneous power. People want to know what a machine, a line or a
hall used in an hour, a shift, a day, a month; what it used for each piece made (an
energy performance indicator, ISO 50006); and whether a change saved anything,
against a reference period of usually a year, adjusted for how much was produced
(ISO 50015, IPMVP).

FloorMesh already has part of it. Derived metrics ([ADR-0026](0026-derived-metrics.md))
give a counter's rate and growth over a window of at most a day. The history
([ADR-0023](0023-history-and-replay.md)) keeps states 90 days, numbers at most every
10 seconds, and analyses cover at most a day. Places add up rates and sums but
average ratios, so a hall's energy per piece would be the mean of its machines'
ratios, not its energy over its pieces. Energy and pieces are on different entities
(the meter, the workbench), so they are not one entity's ratio either.

## Decision

**Meters are entities.** Of kind `meter`, drawn by a widget that says what it
measures (`carrier`: `electricity`, `gas`, `water`, `compressed_air`, `heat`) and in
which unit. Their main reading is the cumulative counter (`attributes.energy`, in the
carrier's unit); an instantaneous power is optional. The existing metrics give power
(`rate`) and energy over a window (`sum`) from the counter. What a meter measures is
an attribute: `measures` (an entity, such as a machine, or a place) and
`parent_meter` (the meter it is a branch of); both are relations, drawn as links. A
place's unmetered share is its parent meter less the sum of its branches.

**Hourly totals, kept for years.** A widget declares counters to total
(`totals: [{id: energy, of: attributes.energy, unit: kWh}]`), whatever they count:
energy, and pieces too, which indicators need. The server keeps each counter's growth
per hour (UTC) in `hourly_totals`, partitioned by month and kept 3 years by default
(`FLOORMESH_HISTORY_TOTALS_RETENTION`):

- the growth between two readings is spread over the hours between them in
  proportion to time, so an hour's total does not depend on where readings fall;
- a counter that goes back to less than half of what it read was reset (or
  replaced) and grows again from zero; one that goes back less read wrong (a device
  restarted, a hiccup) and did not grow: it carries on from the higher reading, so
  nothing is counted twice. Metrics count no growth either;
- each hour says how much of it was covered: the time between readings at most
  `gap` apart (15 minutes). An hour without readings has no row and an hour with
  holes says so: totals are never filled with zero, and a growth spread over a hole
  keeps the sum right without claiming the hole was measured;
- an entity whose source reports it without a change counts as read then (its
  source spoke: a counter that stands still is not a silent one);
- rows hold increments, added to a row already there, written at most every minute;
  the row of a counter's last reading keeps that reading, so a restart carries on
  from it and the time the server was down is a hole, spread like any other (at most
  7 days; a longer one starts the counter again);
- people's entities have none, as for metrics.

**Indicators by place.** A site file (`energy.yaml`) declares indicators: a place,
an energy (meters of a carrier, or a total) and what it is per (a total of the
place's entities of some kinds). An indicator is a ratio of sums over the place and
the places under it, live (over a window or the shift) and over the past (by hour,
day, week, month and shift, from the hourly totals). Places' ratios of metrics
become ratios of sums when both terms are summed metrics; others stay means.

**Baselines and savings.** A baseline is a reference period (12 months by default;
a shorter one is allowed with a warning) and a model: a plain ratio, or a linear
regression of energy on production. Against it, a later period gives expected and
measured energy, the saving and its cumulative sum (CUSUM). FloorMesh measures and
documents; it does not certify a saving, which is an assessor's job.

**Sources.** MQTT as today; a `modbus` connector (Modbus TCP, read-only, polled) whose
register maps are declared, with the SunSpec meter models ready to use. Factors that
turn a carrier into CO2e or primary energy are the site's to set, with their source:
none is shipped, since a wrong or old factor is worse than none.

## Alternatives considered

- **A time-series database** (TimescaleDB, InfluxDB): another service to run, as in
  ADR-0026, for one row per counter and hour. PostgreSQL with monthly partitions
  carries it (500 counters for 3 years are about 13 million rows).
- **Totals worked out from the states' history when asked**: 90 days of states and
  numbers every 10 s give neither a year nor fast answers.
- **Each reading's growth in the hour it was read in**: readings every 10 seconds
  would move up to 0.3 % of an hour into the next one, and sparse readings much more.
- **Metrics only**: no year to compare with, so no saving to show.
- **Rewriting the open hour's absolute values**: a restart would have to rebuild
  the hour from the states' history; adding increments needs nothing but the last
  reading.

## Consequences

- Writes are one upsert per counter and hour that changed, at most every minute; a
  year of one counter is 8,760 rows to read.
- Totals start when a widget declares them: there is no past to compute them from
  beyond the states' history (a backfill for demos makes up the past).
- Indicators read where entities are now: equipment that moved between places counts
  in its current place for the past too.
- A sum over a hole is right, but how it is spread over the hole's hours is a guess;
  the coverage says which hours were measured.

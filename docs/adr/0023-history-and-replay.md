# 0023. History of states and events, in daily partitions; replays as it was

- **Status:** accepted
- **Date:** 2026-09-28

## Context

Since the first iteration, positions are sampled into `position_history` (at
most once a second, 30 days) and GraphQL replays the positions of the
entities a view shows **now**. Nothing else is kept: a replay draws
yesterday's AGV with today's battery, and a danger zone entered or a door
forced open is gone once it is over. An entity the view no longer shows has no
past, and one it shows now appears in the past even where the view's filters
would have hidden it then.

The second part of iteration 8 (replays, a timeline of events, heatmaps,
analyses) needs states and events over time. It also needs the old data to go
cheaply, at a volume a site with hundreds of moving things produces. And no
new infrastructure: PostgreSQL only ([ADR-0006](0006-persistence-and-object-storage.md)).

## Decision

- **Three history tables, partitioned by day.** `position_history` (now
  partitioned), `entity_history` (states) and `event_history`. Each is
  partitioned by range on its time, one partition per UTC day, named
  `<table>_pYYYYMMDD`. The server makes partitions two days ahead, and on
  demand for late rows (a restart after a pause). Rows more than a day in the
  future (a device's clock) are dropped and logged.
- **Retention by table and by kind.** Positions are kept 30 days, states and
  events 90 days. People are kept 7 days in all three tables (settings
  `FLOORMESH_HISTORY_{POSITIONS,STATES,EVENTS}_RETENTION` and
  `FLOORMESH_HISTORY_KINDS_RETENTION`). A kind's retention only shortens its
  table's. An hourly maintenance drops whole days, and deletes the rows of
  the boundary day and those of kinds kept less.
- **States as keyframes and changes.** An `entity_history` row is one of:
  - `full`: the whole state (`source`, `status`, `tags`, `parent` and the
    attributes) and where it is, written when an entity is first seen and
    every 5 minutes (things placed by hand long ago keep a position);
  - `change`: only what changed since the row before;
  - `removed`.

  Positions stay in `position_history`. What is recorded, and when:
  - `status`, `tags` and `parent`: at once;
  - the attributes the entity's widget declares (`attributes_schema`),
    except those it leaves out (`history: {exclude: [...]}`); all of them for
    a widget that declares none, such as the generic one;
  - numbers (a battery, a signal, a list of signals whose items are the same
    but for their numbers, in any order when they have ids): at most every 10 s,
    or as often as the widget says (`history: {numbers_every: 1s}`, for a
    survey robot's signal);
  - any other change: at once.

  Changes within one tick are merged, and a row holds at most 4 KB (a larger
  attribute is replaced by a marker). States have no source time, so their
  time is the server's.

- **Events as the bus had them.** `zone.*`, `link.*` (with the cable's spec and
  route, so the cables at an instant are known), `door.*`, `connector.*`, and
  widget events when they start (`widget.event`, with the rule and the entity)
  and when they end before expiring (`widget.event.ended`).
  `entity.*` events are not kept: they are the states.
- **Replays as it was, with today's rights.**
  - **Reconstruction.** The state at an instant is the last keyframe before it
    (at most 5 minutes back) with the changes after that keyframe. Positions
    are interpolated between samples.
  - **What the view shows.** The view's filters are evaluated on the data of
    then, so an entity appears only while it matched them.
  - **Rights.** Privacy and permissions are today's: someone who may not see
    people now does not see them in the past. Pseudonyms are the same keyed
    hashes as live.
  - **People.** No zone head count and no heatmap cell below the view's
    `privacy.min_count` (3 by default). No trail of people, live or
    replayed, unless the view shows them in `full`. Looking at the past of a
    view in `full` is audited (`view.replay`, at most once every 10 minutes per
    viewer and view).
  - **Relations, cables and doors.** Relations come from the attributes of
    then. Cables are as their last `link.updated` before the instant. Doors are
    as open as their `openness` of then.
  - **Share links** replay only when their view says `replay: true`.
- **Heatmaps on demand, from the history.** A grid over a floor (1 m cells by
  default) with one value a cell over a range of at most a day: time spent
  (`occupancy`), mean signal (`rssi`, from `ap_rssi`), share of that time
  below -75 dBm (`dead_zones`), changes of access point (`roaming`, from `ap`).
  - **Counted through the view**, as a replay: filters on the data of then,
    today's privacy. People count only in cells where at least 3 of them were.
  - **Bounded work.** The database picks at most 720 positions an entity (the
    first of each stretch of the range), and numpy sums them. Heatmaps of
    ranges that are over are kept in memory (the last 64).
  - **Drawn by the client** as a texture on the floor, one texel a cell, with a
    colour map per metric. The signal has a fixed scale (-90 to -40 dBm), so
    two ranges compare.
- **Analyses from the events and states of then.** Stays in zones come from
  `zone.exited` and its `since`; roaming from the changes of `ap` in the
  states, with ping-pongs (back to the access point just left within 30 s);
  doors and gates from `door.*`. Through the view, as a replay, over at most a
  day.
- **A made-up past for demos.** With `FLOORMESH_HISTORY_BACKFILL` and no
  history yet, the site's simulators run over that stretch before now in
  simulated time, through the same recorders, so a fresh demo has an hour to
  replay and analyse. Door events are not made up (the doors' own service
  does not take part).
- **History is written by the recorders only**; replays and analyses read it.

## Volume

`floormesh history measure` writes the history of a simulated site into a
database of its own and weighs it. The site has 500 entities:

- 100 vehicles always moving, roaming between access points;
- 300 people, half of them walking;
- 100 fixed sensors.

It simulated 10 minutes on PostgreSQL 18 on the development machine:

| Table              | Rows a day | Bytes a row | MB a day | Kept              | GB kept |
| ------------------ | ---------: | ----------: | -------: | ----------------- | ------: |
| `position_history` | 21 672 000 |         175 |    3 794 | 30 d (people 7 d) |    61.5 |
| `entity_history`   |  1 814 400 |         276 |      500 | 90 d (people 7 d) |    43.0 |
| `event_history`    |    360 000 |         419 |      151 | 90 d (people 7 d) |     6.1 |

Writing one second of it took 23 ms (median), 31 ms at the 95th percentile.
Positions weigh most: replays need each moving thing about once a second to
look smooth. `FLOORMESH_HISTORY_POSITIONS_EVERY=2s` halves them, and shorter
retentions cut the rest.

## Alternatives considered

- **TimescaleDB** (hypertables, compression). It is a new extension to
  install and follow, and its compression comes under its own licence.
  Dropping daily partitions gives the retention in plain PostgreSQL.
  Compression may be reconsidered if volumes call for it.
- **Every patch as an event** (event sourcing): 500 entities at 10 Hz are
  5 000 rows a second, most of them positions that a sample describes.
- **A snapshot of every entity every second**: 43 million rows a day, for
  states that seldom change.
- **Changes without keyframes**: the state at an instant would need every
  change since the start of the retention.
- **Deleting old rows** (as before) instead of dropping days: every delete
  leaves dead rows for the vacuum, in tables written all the time. Dropping a
  day is instant and leaves nothing behind.
- **Replays with the rights of then**: access and privacy change for a reason
  (someone left a team, people were hidden). Today's apply.

## Consequences

- The migration rewrites `position_history` into partitions, copying its rows.
  Queries on the table work as before; PostgreSQL reads only the days asked.
- Partitions are made at run time, not by migrations, so Alembic's
  comparisons ignore them.
- Operators size the storage with `floormesh history measure --entities N`
  before choosing retentions.
- The recorders of states and events, the replay API and the replays
  themselves build on these tables in the next steps.
- A one-hour heatmap of 500 moving entities takes about 1.1 s to compute on the
  development machine, plus reading its states and positions; the demo's
  takes 0.3 to 0.7 s in all.

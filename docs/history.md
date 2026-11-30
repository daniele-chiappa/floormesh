# History, replays and analyses

FloorMesh keeps what happened on the site, and lets people go back to it: a
view replayed as it was, heatmaps of a floor, and analyses of zones, WiFi and
doors. The design is in [ADR-0023](adr/0023-history-and-replay.md).

## What is kept

Three tables in PostgreSQL, one partition per UTC day, and the hourly totals
([below](#hourly-totals)), one partition a month:

| Table              | What                                                                                   | Kept    |
| ------------------ | -------------------------------------------------------------------------------------- | ------- |
| `position_history` | Positions, at most once a second for a moving entity                                   | 30 days |
| `entity_history`   | States: a keyframe at first sight and every 5 minutes, then what changed, and removals | 90 days |
| `event_history`    | Zones entered and left, badges at time clocks, alarms, sirens that did not answer, evacuations, links, doors, connectors, entities' messages, widget events, the state of storage locations (a row per location, its code the subject) | 90 days |

The events kept are `zone.entered` and `zone.exited`, `attendance.*`,
`alarm.*`, `siren.fault`, `evacuation.started` and `evacuation.ended`,
`link.updated` and `link.removed`, `door.*`, `connector.lost` and
`connector.restored`, `entity.message` ([messages.md](messages.md)),
`location.state`, and widget events (`widget.event` as one starts,
`widget.event.ended` when one ends before it expires). Nothing reads the
storage locations' rows and the evacuations back yet: replays and analyses
leave them out.

People are kept 7 days in all three, and so are the badges at time clocks
(`attendance.*`, whose clock is their entity: they are people's own events).
Attributes naming people (who worked at a bench) are not kept at all. A state holds the status, tags, parent
and the attributes the entity's widget declares, except those it leaves out
(`history: {exclude: [...]}`). Numbers (a battery, a signal) are kept at most
every 10 s unless the widget says otherwise (`history: {numbers_every: 1s}`).
A row holds at most 4 KB.

Settings (environment variables):

| Setting                                 | Default            | What                                                          |
| --------------------------------------- | ------------------ | ------------------------------------------------------------- |
| `FLOORMESH_HISTORY_POSITIONS_EVERY`     | `1s`               | How often a moving entity's position is kept                  |
| `FLOORMESH_HISTORY_POSITIONS_RETENTION` | `30d`              |                                                               |
| `FLOORMESH_HISTORY_STATES_RETENTION`    | `90d`              |                                                               |
| `FLOORMESH_HISTORY_EVENTS_RETENTION`    | `90d`              |                                                               |
| `FLOORMESH_HISTORY_TOTALS_RETENTION`    | `1095d`            | Hourly totals: three years, to compare with a year before; the OEE's stops alike |
| `FLOORMESH_HISTORY_KINDS_RETENTION`     | `{"person": "7d"}` | Kinds kept less, as JSON                                      |
| `FLOORMESH_HISTORY_BACKFILL`            | `0s`               | At the first start, make up this much of the past (for demos) |
| `FLOORMESH_HISTORY_TOTALS_BACKFILL`     | `0s`               | At the first start, make up this much of the hourly totals (demos, [energy.md](energy.md#a-demos-past)) |

An hourly maintenance drops the days past their retention (the development stack,
`deploy/docker-compose.yml`, keeps 7 days of positions and 14 of states and events). To size the
storage, `floormesh history measure --entities 500 --minutes 10` simulates a
site in a database of its own and weighs each table: 500 entities take about
3.8 GB a day of positions, 0.5 of states and 0.15 of events.

## Hourly totals

Counters a widget declares (`totals`, [widgets.md](widgets.md#totals)) are kept
by the hour in `hourly_totals` ([ADR-0048](adr/0048-energy.md)), three years by
default: one row per entity, counter and UTC hour, with the growth, how many
readings fell in the hour and how many of its seconds were measured (`covered`,
out of 3,600). An hour without readings has no row. The server writes what it
gathered every minute and when an hour ends, adding to the rows already there;
the row of a counter's last reading keeps that reading, so after a restart the
counter carries on from it and the time the server was down is a hole like any
other. 500 counters for three years are about 13 million rows;
`floormesh history measure` weighs a day of them with the rest.

Reports by day, week and month (energy, OEE) read the hours added up by day in
the site's time zone (the one of `shifts.yaml`), kept in `daily_totals`
([ADR-0056](adr/0056-daily-totals.md)): every write of hours makes the days it
touched again from their hours, and the days go when their hours do. A server
that starts with a time zone whose days are not made yet (a new database, one
restored from an older backup, a site moved to another zone) makes them from
the hours kept, a month at a time, in the background; meanwhile reports add up
the hours, as they also do for the parts of days at a period's edges.

## Replays

Every view can be replayed, by signed-in users who can read it, and through
share links when the view says `replay: true`. **Replay** at the bottom of the
map goes back in time without reloading the page: play and pause, 1× to 60×,
drag to any instant, and **Live** again. The timeline marks the notable events
(danger zones entered, doors forced or stuck, sources lost), the badges at
time clocks, and what happened to alarms (raised, taken in charge, shelved,
returned, closed) and sirens that did not answer; a click goes there
and opens the entity's popup. The page's URL says the instant shown
(`?at=...`), so a link opens the view replaying it.

A replay shows the view **as it was**:

- its filters are evaluated on the data of then, so an entity appears only
  while it matched them;
- widgets draw the states and events of then; relations come from the
  attributes of then, cables are routed as they were, doors are as open as
  they were;
- entities' alarms are as they were (`alarm`, which their widgets read), and
  the Alarms panel lists the alarms open then, from the alarms' events (one
  open since before a day, with nothing happening to it, is not seen);
- privacy and permissions are **today's**: share links get no alarms.

The REST endpoints are in [views.md](views.md#replays); GraphQL has the same
([graphql.md](graphql.md)). Agents read the same history through the MCP server
(`view_events`, [mcp.md](mcp.md)): a view's events over a day at most and, for one entity,
how its status changed as the view showed it; people, and what the view shows under a
pseudonym, have no status history.

## Heatmaps

**Heatmap** in the map's toolbar lays one on the floor, in 2D and 3D:

- **Time spent** (`occupancy`): seconds spent in each cell;
- **WiFi signal** (`rssi`): the mean signal of the access point the entities
  were on (`ap_rssi`), from -90 dBm (red) to -40 dBm (green) whatever the
  range, so two ranges compare;
- **Dead zones** (`dead_zones`): the share of the time below -75 dBm, or on no
  access point at all;
- **Roaming** (`roaming`): how many times an entity changed access point there;
- **Electricity used** (`energy`) and **Power now** (`power`): places coloured by
  their electricity a square metre ([energy.md](energy.md#energy-on-the-map)).

Live, it covers the last 15 minutes to 24 hours; while replaying, the
timeline's stretch; from the Analysis tab, any range. Cells are 1 m by default.
See [views.md](views.md#heatmaps) for the API.

## Analyses

The side panel's **Analysis** tab sums up a range of the view's past (at most
a day):

- **stays in zones**: how many, by how many entities, their mean, median and
  longest length, and a CSV of every stay (entity, zone, entered, left,
  seconds). Zones have hysteresis (`exit_margin`, `min_dwell`,
  [maps.md](maps.md)), so an entity on the edge does not enter again and again;
- **roaming**: the pairs of access points entities go between, and their
  **ping-pongs**, going back to the one just left within 30 s;
- **doors and gates**: how many times each opened, how many were forced or
  stuck, and how long they stayed open;
- **alarms**, by rule, of those raised in the range about what the view showed:
  how many, how many were taken in charge and how long that took, how long they
  were active, how often they escalated or were shelved; and how many times
  sirens did not answer ([alarms.md](alarms.md)).

See [views.md](views.md#analyses) for the API.

## People

The past shows people as the view shows them now:

- pseudonyms are the live ones, and a view that hides people hides them in its
  past;
- a zone head count below the view's `privacy.min_count` (3 by default) is left
  out, and a heatmap shows nothing of people in a cell with fewer of them;
- people have no trail unless the view shows them as they are (`full`);
- looking at the past of a view showing people as they are is written to the
  audit log (`view.replay`, at most once every 10 minutes per viewer and view).


People in privacy zones (`people: hidden`, [maps.md](maps.md#privacy-zones)) are not
recorded at all while they are in them: no positions, a removal in the states, no
zone events.
## The demo

The demo plant has two views for the history:

- **WiFi survey**: a survey robot drives rows across the hall every 5 minutes
  and measures the signal. The simulator's radio model counts the racks (10 dB
  a row, `wifi.obstacles` in [connectors.md](connectors.md#simulator-inbound)), so the
  middle aisles are dead zones. Move an access point by hand in the network
  view, and the heatmap of the next stretch changes.
- **Occupancy – people and vehicles**: time-spent heatmaps and the stays in
  each zone, with people only as counts.

The development stack sets `FLOORMESH_HISTORY_BACKFILL=1h`: on a fresh
database, the simulators make up the last hour in simulated time, through the
same recorders, while the live site starts. Doors' events are not made up.

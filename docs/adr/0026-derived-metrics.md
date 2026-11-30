# 0026. Derived metrics, worked out by the server over windows, set on the entity

- **Status:** accepted
- **Date:** 2026-09-28

## Context

Widgets decide an entity's look from what it is now (`states`) and from events
while they last (`events`). A workbench's worth is in its numbers over time:
pieces an hour over the last quarter of an hour, against its shift's; the share
of an hour a machine ran; how many times it stopped. Alarm rules, the tree of
places and the views need them too, live and in replays. Devices seldom report
them, and each client working them out would give each its own numbers, and
none in the history.

## Decision

- **Widgets declare metrics** (`metrics:`), each read from the entity's data
  with the expression language: `rate` (how much a counter `of` grows `per`
  unit of time), `sum` (how much it grew), `mean` (a number's mean, weighted by
  time), `count` (how many times `when` became true), `time_in` (the share of
  the time `when` held), over a `window` (15 minutes by default); and `ratio`,
  one metric declared before it over another. The expression language stays
  without arithmetic ([ADR-0004](0004-expression-language.md)): ratios are a
  kind of metric, not an expression.
- **The server works them out**, one engine for all views
  (`floormesh.widgets.metrics`): it watches the entities of such widgets,
  keeps what each metric reads over its window, and every 2 seconds sets the
  values that changed (4 significant digits) on the entity, `Entity.metrics`,
  through the ingestor. From there they go where the rest of the entity goes:
  to the views (`LiveEntity.metrics`), into expressions (`metrics.rate < 30`,
  for states, filters and alarm rules), into the history as numbers are kept,
  and back in replays. A window that has seen less than a minute gives
  `null`; so does a ratio over zero.
- **They survive a restart**: at start the engine reads the last window of the
  history as if it were happening.
- **Never people's**: entities of people have no metrics. Work is measured by
  workplace, not by person (in Italy art. 4 of Law 300/1970).

## Alternatives considered

- **Metrics in the clients**: every client with its own numbers, none in the
  history or for alarm rules.
- **Arithmetic in the expression language**: more to check and to explain for
  what a few kinds of metric cover.
- **A time-series database**: another service to run for a few numbers per
  entity; PostgreSQL keeps them with the states ([ADR-0023](0023-history-and-replay.md)).
- **Computing on every change**: a counter reporting every second would send a
  delta to every view every second; every 2 seconds is enough to watch.

## Consequences

- Shifts and planned stops (next) make windows follow the shift and leave
  planned stops out of the means.
- Places sum up their entities' metrics; alarm rules read them.
- The engine's cost grows with the entities with metrics and the points in
  their windows: identical successive readings are kept once.

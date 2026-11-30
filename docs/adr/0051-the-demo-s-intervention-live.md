# 0051. The demo's intervention drawn live; baselines from the first day of their meters' totals

- **Status:** accepted
- **Date:** 2026-10-10

## Context

A baseline needs a year of past, and a demo starts with none: at the first start of
a stack, a backfill makes up the hourly totals of the simulators' meters and benches
([0048](0048-energy.md)). That past has an intervention 30 days before its end (the
plant switches machines off between shifts, idles them less, changes its lighting),
and the demo's baselines took their reference from `-395d` to `-30d`, days before
today, so that a saving shows at once.

Two things came apart as the stack kept running:

- the simulators drew their loads as written in `connectors.yaml`, the levels from
  before the intervention: the live days after the made-up past had no saving in them;
- the reference, counted from today, slid over the made-up days after the
  intervention, and then over the live ones.

The saving the demo shows faded towards nothing: a sixth less after two months, none
after a year. Fixing either alone leaves the other: with the intervention live, the
reference still slides; with the reference anchored, the live days still save nothing.

## Decision

- **The intervention is configuration.** A simulator's `meters` and an emulator's
  file take an `intervention`: the shares of the `base`, `paused` and `off` loads they
  draw after it (running loads do not change). The simulators and the emulator draw
  it live; the backfill reads the same factors and decides only when the loads changed
  (`--intervention-days`, 30 before the end of the past). One source for both, so the
  live days go on as the past ended.
- **A baseline's reference can count from the first day of its meters' totals.**
  `from` and `to` take `first` and `first+Nd` besides dates and days ago: the days after
  the first site day the indicator's meters (as the view counts them) have hourly
  totals. It is found with a query on those meters only, and kept an hour like a fit.
  Before any totals, `first` is today, and the baseline says that nothing was measured.
- **The demo** sets the intervention it had in code (0.85 of the base, 0.7 paused, 0.3
  off) on its two simulators and its utility emulator, and its baselines take the past's
  first 366 days, `first` to `first+366d`: with the backfill's 396 days and the
  intervention 30 days before its end, the year before the intervention.

## Alternatives considered

- **Dates written in `energy.yaml`**: they would need the day the stack first started,
  which no file knows in advance.
- **Recording the intervention's day** in the database and anchoring baselines to it:
  a demo's notion in the model of every site. The first day of the totals means
  something for any site, the first year measured.
- **Making the past again now and then**, so that it always ends today: history that
  changes under the user, and live readings replaced by made-up ones.

## Consequences

- The demo's saving stays the same however long a stack runs: the reference is the
  year before the intervention, and every day after it, made up or live, has the
  intervention in it.
- A real site can take its first year measured as its reference without writing dates.
- The anchor is the first day of the totals: a backfill of another length, or a
  backfill run again over an earlier start, moves it. The demo's `to` holds only with
  the backfill's 396 days and 30-day intervention, which `energy.yaml` says.
- The demo's meters draw less out of shifts and in breaks than their written loads, as
  they have since the intervention: rules that look at idle power see that too.

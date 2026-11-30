# 0056. Daily totals kept as hours are written

- **Status:** accepted
- **Date:** 2026-10-11

## Context

Counters' growth and the time entities spend in each state are kept by the hour, for
years (`hourly_totals`, ADR-0048, ADR-0055). Reports by day, week and month (energy,
OEE) added the hours up by day in the site's time on every request. On the demo's 13
months (13 entities that produce, about 710,000 hours in the period), that query alone
took 422 ms and the OEE report 0.9 to 1.3 s; the cost grows with entities times hours,
so a plant with a hundred machines would wait several seconds.

## Decision

**Days are kept in `daily_totals`**: by time zone, entity, total, day in that zone and
kind (as the sum by day grouped them), the growth, readings and covered seconds of the
day's hours. One time zone is kept, the site's (`shifts.yaml`).

**A batch of hours makes its days again**, in its own transaction: the days it touched
(entity, total, local day) are deleted and added up again from their hours. A sum
remade from the hours is exact whatever an increment did to an hour (its covered time
stops at 3,600 s, its kind changes), which adding increments to the days would not be.
It reads about a day of hours per day touched: a minute's flush touches a few days, a
backfill's batch about as many hours as it wrote.

**The days of a time zone are made from every hour kept** when a server first starts
with it (a new database, one restored from an older backup, a site moved to another
time zone), a month at a time, and the zone is then recorded as made
(`daily_totals_zones`); the days of another zone are forgotten. Until then reports add
the hours up as before.

**A report reads the whole days of its period from `daily_totals`**, and the parts of
days at its edges (today until now, a period from a time of day) from the hours, in one
query. By week (from Monday) or month, the database adds the days of each up too: a
report reads a row per period, entity and total, whatever the number of days.

**Retention follows the hours**: once the hourly maintenance pruned them, the days
before the cutoff are forgotten and the day on it is made again from the hours left, for
the kinds kept for less time too.

**One advisory lock** orders whatever changes days: batches of hours, the making of a
month, a pruning. Two batches touching the same day cannot interleave their deletes and
inserts; a month made while hours are written includes them, or is made again by them.

## Consequences

- The demo's 13 months: the OEE report by month in 0.08 s instead of 0.6 to 0.9, by day
  in 0.36 s instead of 0.7; energy likewise (`docs/performance.md`).
- Writing hours costs a little more: the days touched are read back and written in the
  same transaction (the demo's backfill: 5 to 10 % longer).
- A server's first start with days to make reads every hour kept once, a month per
  transaction (the demo's 13 months: under a second); writes wait for each month.
- `daily_totals` is about 1/24 of `hourly_totals`, is backed up with it, and needs no
  partitions. A backup of an earlier version comes back without days; the server makes
  them when it starts.
- Hours written by something else than FloorMesh's sink (by hand, in SQL) leave the days
  wrong until they are touched again; deleting the row of the zone in
  `daily_totals_zones` makes them again on the next start.

## Alternatives considered

- **Adding increments to the days**: cheaper, but a day's covered seconds are the sum of
  hours capped at 3,600, which increments do not say; and a kind that changes leaves a
  wrong row.
- **A materialized view refreshed every hour**: it would add every hour up again each
  time, which is the cost being avoided, and the current day would still come from the
  hours.
- **Days in UTC**: a site's day is not a UTC day, and UTC days cannot be cut at another
  zone's midnight.

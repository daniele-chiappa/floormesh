# 0050. Baselines leave out the days nothing was made, and tell their energy apart

- **Status:** accepted
- **Date:** 2026-10-10

## Context

A baseline ([0048](0048-energy.md)) models a place's energy by what it made, day by
day over a reference period: a ratio (energy = k · production) or a linear
regression (energy = a + b · production). A later period is then compared with it
day by day: what the model expects for what was made, what was measured, the
saving.

The days nothing was made were handled two ways. A ratio's fit left them out, a
regression's kept them; neither left them out of the comparison. Yet a plant shut
(two weeks in August, a holiday) is another regime, machines off and the lights or
heating on, that a line through the working days does not describe:

- in a regression's fit, the shut days pull the line towards them, and the working
  days after are expected wrong;
- in the comparison, a ratio expects nothing of a shut day, so all its energy
  counts as more used; a regression expects its intercept, the working day's share
  that does not depend on production, which is not what a shut plant uses.

On the demo's past, made with a known saving, a month with the August shutdown in
it found the saving 1.4 and 2.3 points off, and a month with Christmas's slow weeks
2.4 and 4.2 points short, against a tenth of a point in other months.

## Decision

Days with no production are left out of every baseline's fit and of the comparison,
for both models. Their energy is told apart, period by period and in total
(`idle`, `idle_total` in `BaselineReport`, an `idle` column at the end of the CSV),
and shown in the Energy panel and the printable report as what was used on days
nothing was made. A period of shut days only has production 0, not unknown, and no
saving.

## Alternatives considered

- **Keeping the days in, with a model per regime** (working and shut days, or a
  term for the slow weeks): more parameters for a reference year that has two weeks
  of one regime; and what a shut plant uses is better seen as it is than as a saving
  against a model of a fortnight.
- **Leaving them out of the fit only:** the comparison would still count a shut
  day's energy against a model of working days (the August month went from +1.4 to
  +4 points off).
- **Dropping their energy:** what a plant uses when it makes nothing (machines left
  on in August) is a saving to look for; it has to stay in sight.

## Consequences

- On the demo's past, the month with the shutdown is within 0.7 and 1 point of the
  saving made, and the month with Christmas within 0.7 and 1.2; the other months do
  not change (`tests/energy/test_backfill.py`).
- A reference year has fewer days in its fit (the demo's: the year less its 13 shut
  days).
- The slow weeks, when little is made and machines wait, are still a regime the model
  does not see: a month with them is less sure than others, now by about a point.
- Savings no longer include what shut days use, nor what an intervention changed on
  them: that energy is shown beside the saving, not in it.

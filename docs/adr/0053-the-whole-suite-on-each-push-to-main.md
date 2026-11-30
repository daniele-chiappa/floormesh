# 0053. The gates and the whole acceptance suite on each push to main

- **Status:** accepted
- **Date:** 2026-10-10

## Context

[0039](0039-acceptance-suite-nightly.md) took CI off the pushes to `main`. The
project's runner was on the development machine, two cores shared with other
projects' CI, and each push took the whole machine for half an hour. The gates ran
each night and on demand, followed by the whole acceptance suite. 0039 named the way
back: a runner on a machine of its own.

The runner now has one. It runs beside development, not on the same machine, with
more cores, and at a lower priority than development's work. A push no longer slows
the person who made it. Meanwhile, a change that breaks another iteration is still
seen only the next morning.

## Decision

- A push to `main` runs what the night's run does: the gates (`scripts/check.sh` and
  the pre-commit hooks), then the whole acceptance suite on a fresh stack of its own.
- A pull request runs the gates, as before, and not the suite. The night's run and the
  run on demand stay.
- A newer push to `main` cancels the run of the one before (Gitea does so for pushes
  to the same branch): the latest commit is the one tested. The `e2e` job's first step
  removes a stack that a cancelled run left behind.
- A push's run counts for a release: `scripts/full-suite-passed.mjs` takes an `e2e`
  job of a push, a night or a run on demand, green on the release's commit.

## Alternatives considered

- **The gates alone on a push, the suite at night.** A change that breaks another
  iteration would still wait for the morning, and the gates alone repeat what the
  pre-commit hook and `scripts/check.sh` ran before the commit.
- **A quick part of the suite on a push** (`@smoke` and the current iteration's
  criteria). CI has had no quick part since 0039. Bringing it back means two suites to
  keep apart, and it misses what the whole suite finds: regressions in other
  iterations.
- **Nothing on a push, as in 0039.** That was the cost of a shared machine, which the
  runner no longer has.

## Consequences

- Each push takes the runner for about 75 minutes: 10 to 15 for the gates, about an
  hour for the suite. Of pushes closer together than that, only the last is tested
  whole. Pushing changes together costs less than pushing them one at a time.
- A release's commit usually already has its green run when it is tagged: no run on
  demand to wait for.
- Developers still run `scripts/check.sh` before a push. The gates in CI add a clean
  checkout, not a first check.
- The night's run stays as 0039 has it. On a day without pushes, it repeats the last
  push's run on the same commit.

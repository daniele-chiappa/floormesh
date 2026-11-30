# 0039. The acceptance suite nightly and on demand; nothing on a push

- **Status:** accepted; nothing on a push superseded by [0053](0053-the-whole-suite-on-each-push-to-main.md)
- **Date:** 2026-10-03

## Context

The project's runner (label `floormesh`) is on the development machine: two
shared cores, which other projects' CI also uses. Since iteration 11's first
step, each push to `main` ran the gates (`scripts/check.sh` and the pre-commit
hooks, 11 to 16 minutes with the image's build) and then the quick part of the
acceptance suite (the `@smoke` criteria and the current iteration's, 14 to 18
minutes). Each push took the whole machine for about half an hour, and a working
day has about twenty commits.

The gates on a push repeat what their author ran a moment before: the pre-commit
hook and `scripts/check.sh`, in the same containers, on the same machine. They
add only a clean checkout.

The acceptance suite is slow because it waits rather than computes: the
simulator's vehicles take minutes to show each behaviour, alarms clear after a
minute, history is replayed from half an hour ago, and its tests run one at a
time, since they share one stack and one simulator. The stack it needs is heavy
for two cores: about ten containers, among them Keycloak, the Vite dev server
and a Chromium that, without a GPU, draws the 3D map on the CPU. When other work
shares the machine, everything slows down: the gates took 52 minutes once, a
whole suite 101 minutes, and tests slower than their waits fail and are tried
again.

The whole suite is worth its hour. Run on iteration 11's last commits, it found
what the steps' own specs had not: the dev server reloading pages for the
suite's own traces, a card's window replaced by windows that open by
themselves, and regressions in iterations 3, 7 and 8.

## Decision

- A push to `main` runs nothing in CI. The gates before a commit are its
  author's: the pre-commit hook and `scripts/check.sh`.
- A pull request runs the gates, as before, and not the suite.
- Each night at 01:30 UTC, `main` runs the gates and the whole acceptance suite,
  on a fresh stack of its own. A run on demand (Actions → ci → Run workflow) does
  the same: at the end of an iteration and before a release.
- A release still needs a whole suite green on its commit
  (`scripts/full-suite-passed.mjs`), from the night or on demand.
- The quick part (`--grep "@smoke|<current iteration>-"`) is for developers, on
  their own stack, before pushing a change that other iterations' pages share.
  CI no longer has a quick part (`FLOORMESH_E2E_QUICK` is gone).

## Alternatives considered

- **The quick part on each push, without the gates.** It halves the cost, but
  the quick part is the heavy half, and it still runs while someone works on the
  same machine.
- **A bigger machine or a runner of its own.** It is the way back to checks on
  each push, when the project has one. It would make the suite steadier rather
  than much shorter, since most of its hour is waiting.
- **Tests in parallel.** They share one simulator and one stack: alarms,
  positions and history would mix. Several stacks need more than two cores.

## Consequences

- A change that breaks another iteration is seen the next morning instead of
  within half an hour; a release cannot miss it.
- Developers run `scripts/check.sh` before each push, and the quick part when a
  change reaches beyond its own iteration.
- The night's run takes the machine for about 70 minutes, when no one works on
  it, even when `main` did not change.
- A commit no longer needs `[skip ci]` to spare the runner, and the commit of a
  release must not have it: Gitea skips the tag's release workflow too. Gitea reads
  the whole message of a push's last commit, so not even quoted in its body: a push
  so skipped also leaves the night's run on the commit before (it is scheduled
  again at each push to `main`), as happened to 0.2.0.
- With a runner on a machine of its own, the quick part can go back to each
  push; this ADR then gives way to one that says so.

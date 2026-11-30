# 0043. Popups that events open by themselves: never in place of one opened by hand, and a viewer may turn them off

- **Status:** accepted
- **Date:** 2026-10-05

## Context

A widget's event may open a template by itself (`auto_open`: an AGV entering a danger
zone, a door forced). ADR-0024 gave such popups the current popup only: the one a click
opens. So the popup someone was reading (a vehicle's window, its actions half done) gave
way to the next event of any other entity, and on a busy site that is every few seconds.
Cards were kept apart from it in iteration 11; nothing else was.

The acceptance suite saw the same thing: tests reading a popup they opened found another
entity's danger popup in its place, or a popup over the point they were about to click.

## Decision

- **A popup opened by hand stays.** An event's popup takes the current popup's place
  only when an event opened that one too, or there is none. Next to a popup someone
  opened, it opens in a window of its own, floating (a kept window, as a card's): one at
  a time, the next event's taking its place. It closes when its occurrence ends, as the
  current popup does, and is never part of a viewer's layout. The selection stays.
- **A viewer may turn them off.** **on events**, next to **Popups** in the map's
  toolbar, is on by default; the browser remembers the choice (`floormesh.auto-open`),
  as it does the popup mode. Events still mark their entities (states, effects, the
  timeline); only the popups stay closed.
- **The acceptance suite turns them off** in every browser it opens
  (`playwright.config.ts`), and on again in the tests of them (`autoOpen` in
  `e2e/support.ts`).

## Alternatives considered

- **Only the option.** People reading a popup would still lose it to the next event.
- **Only never in place of a popup opened by hand.** A window of its own can still open
  over the point a test, or a person, is about to click.
- **Queueing events' popups until the one opened by hand closes.** A danger shown late
  is a danger not shown.

## Consequences

- A kept window may carry an occurrence (`MapWindow.occurrence`); `WindowSet.openAside`
  opens it. The page marks it `.entity-window.by-itself`.
- ADR-0024's rule that an event's `auto_open` only ever uses the current popup gives way
  to this one.
- Tests that need popups to open by themselves call `autoOpen(context)` before their pages
  open.

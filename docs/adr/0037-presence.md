# 0037. Presence: entities silent past their widget's `offline_after` go offline

- **Status:** accepted
- **Date:** 2026-10-02

## Context

A device that stops reporting looks the same on the map as one that reports
nothing new: its last position, its last status. A test bench that lost power
keeps showing `testing`. Connectors tell when *they* lose their source
(`connector.lost`, ADR-0011), but a broker that still works says nothing about one
of its devices going quiet, and a connector cannot know how often each of its
devices should speak.

What should hold:

- an entity silent for longer than its kind of device ever is should look offline,
  and come back as it was when its source speaks again;
- a device off outside working hours is no problem; one off during a shift is;
- it must work with every connector, and change nothing for entities whose widget
  does not ask for it.

## Decision

- **A widget may declare `presence`**: `offline_after` (a duration, at least 5 s)
  and `expected` (`always`, `in_shift`, or nothing).
- **The ingestor notes when it last heard of each entity**, at every patch it
  accepts, including those that change nothing: a device that repeats the same
  values is alive.
- **A watcher looks every 5 seconds** at the entities whose widget has a
  `presence`. One not heard of for `offline_after` (or since the server started)
  gets the status `offline`, and `presence.offline_since`; the status it had is kept
  in `presence.status_before`.
- **Its source's next patch brings it back**, in the ingestor, at once: the status
  it had, unless the patch says another, and `offline_since` cleared.
- **`presence.expected`** says whether it should be heard from now: always, or
  while its place works (in a shift and in no planned stop, ADR-0026).
- **`presence` is a server field of the entity**, like `alarm` and `metrics`: never
  from a source, sent to live clients (an addition to protocol 1), and in the
  entity's context for widget states, view filters and alarm rules
  (`status == 'offline' and presence.expected`).
- The demo's sensors declare it (30 s, expected always), one of them falls silent
  now and then, and an example alarm rule (`device-offline`) raises a medium alarm
  for a device expected and offline for 30 s.

## Alternatives considered

- **Each connector marking its devices offline.** Every connector would need it,
  with a period for each kind of device; the widget already says what a device is.
- **An attribute (`offline_since`) written into the entity.** Attributes are the
  source's: a source overwriting them would undo the server's, and widgets'
  attribute schemas would have to declare it.
- **Offline as a widget state only** (`when` on the age of the last update). States
  are evaluated when the entity changes, and a silent entity does not change: nothing
  would ever evaluate it.

## Consequences

- An entity can be `offline` without its source saying so; its history has the
  status change like any other.
- A source that sends an entity rarely on purpose needs an `offline_after` longer
  than its period, or no `presence`.
- Entities placed by hand never speak: a widget of them with `presence` would mark
  them offline, so such widgets do not declare it.

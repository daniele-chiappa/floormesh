# 0027. Alarms: rules in the database, occurrences with an ISA-18.2 lifecycle, a journal

- **Status:** accepted
- **Date:** 2026-09-29

## Context

FloorMesh shows what goes wrong (a state's severity, a danger zone entered, a
door forced), but nothing asks anyone to act, and nothing remembers who did.
A plant needs alarms: a bench running below 70% of its shift for 5 minutes, a
door forced, a siren that does not answer. Each needs someone to take it in
charge, the others to see that someone did, a way to silence it for a while
without losing it, escalation when nobody answers, notifications outside
FloorMesh, and sirens. ISA-18.2 (IEC 62682) describes how alarms live:
raised, acknowledged, returned to normal; shelved, out of service; with delays
so that a value hovering on a limit does not raise a flood.

## Decision

- **Rules are documents, like views**: YAML or JSON, checked on saving,
  stored with a revision, exported. The team permission `alarms:manage`
  writes them. A rule watches
  - **entities** (`scope: entity`): those of some kinds, tags or places, and
    maybe a `where`; it is active while its `when` holds (on the entity's
    state and metrics, `metrics.vs_shift < 0.7`);
  - **places** (`scope: place`): its `when` reads the place's summary (its
    metrics, what it holds, who is in);
  - **events** (`scope: event`): each event of a type (`door.forced`,
    `attendance.rejected`) raises it for the event's entity; it returns after
    `clear_after`.
    A rule has a priority (`urgent`, `high`, `medium`, `low`), an on-delay
    (`delay`: its condition must hold that long) and an off-delay
    (`clear_delay`), may be `latched` (it stays until acknowledged, even once
    returned), may watch only while its places work (`in_shift`: not between
    shifts nor in planned stops), and says what happened (`message`, a
    template). Rules never watch people: work and safety are watched through
    places and devices, never named people.
- **Occurrences**: a rule has at most one open occurrence per subject. It is
  **active** or **returned**, **unacknowledged** or **acknowledged** (who,
  when, a note), and it closes once returned and acknowledged (or returned,
  unless latched and not yet acknowledged). It may be **shelved** until a time
  (silent, still recorded; it comes back when the shelf ends) and assigned to
  someone. A disabled rule is out of service: its occurrences close.
- **A journal** records every change of an occurrence: raised, acknowledged,
  returned, shelved, unshelved, assigned, commented, escalated, notified,
  closed, with who and why. Manual changes are also in the audit log.
- **Events on the bus**: `alarm.raised`, `alarm.acknowledged`,
  `alarm.returned`, `alarm.shelved`, `alarm.closed`, and the others; the
  history keeps them (the timeline, replays, analyses), outbound connectors
  may publish them.
- **Views show the alarms of what they show**: an alarm on an entity or a
  place the view shows, with the view's privacy. The team permissions
  `alarms:ack` and `alarms:shelve` on a view let people acknowledge and shelve
  its alarms.
- **Escalation and notifications**: by priority, an alarm nobody acknowledged
  climbs levels, each telling channels (MQTT, webhooks, e-mail) `after` a
  while, again every `repeat`. Channels and escalation policies are the
  site's file (`alarms.yaml`), not documents in the database: they hold
  addresses and secrets, taken from the environment like the connectors'.
  Notifications go through an **outbox** written in the same transaction as
  the escalation, delivered at least once (retried with backoff, given up
  after 12 attempts, journaled either way); in-app, views hear the `alarm.*`
  events.
- **Sirens** are devices (widget `siren`): alarms sound those of their place
  (the nearest place with sirens, from the subject up) with their priority's
  tone, and silence them once acknowledged, returned, shelved or silenced by
  hand (`alarms:ack`). A controller reconciles each second what alarms want
  with what the sirens were told. A siren that does not do what it is told is
  out of order (`siren.fault`), an alarm of FloorMesh's own rule `siren-fault`.

## Alternatives considered

- **Alarms outside FloorMesh** (Alertmanager, PagerDuty): they are good at
  paging; FloorMesh knows the places, the devices and the map. Webhooks feed
  them.
- **Alarms as widget events with a flag**: no lifecycle, no escalation, no
  rules on places.
- **Rules in files**: sites change their alarms often, and want who changed
  them; files stay possible as an export.
- **Occurrences only in memory**: acknowledgements and shelving would not
  survive a restart.

## Consequences

- A new package `floormesh.alarms`: the rules' model, their store, the
  engine, the lifecycle, escalation and notifications.
- Flooding is kept down by delays, one open occurrence per rule and subject,
  shelving and latching; rules raise nothing about people.
- Tables: `alarm_rules`, `alarm_occurrences`, `alarm_journal`, `alarm_outbox`.

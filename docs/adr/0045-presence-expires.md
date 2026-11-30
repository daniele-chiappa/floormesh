# 0045. Presence at the time clocks expires; a roll call tells since when, and checks out by hand

- **Status:** accepted
- **Date:** 2026-10-06

## Context

Who is in comes from the time clocks (ADR-0025): a clock-in makes someone present
until their clock-out. A clock-out forgotten, a badge changed or a clock out of order
left a person present for good: after a restart too, when it was of the last day. An
evacuation's roll call (ADR-0028) then counted them missing, every time, and the
person running it could neither tell an old clock-in from a recent one nor take it
out. The development database showed it: five badges of a crew renumbered the day
before, missing from every roll call.

## Decision

- **A clock-in counts for `attendance_max_presence`**
  (`FLOORMESH_ATTENDANCE_MAX_PRESENCE`, 16 hours by default: a shift and then some).
  Past it the person is no longer present: `attendance.cleared`, with `reason:
  expired`, the clock they clocked in at and `since`, is published and kept with the
  history, as people's own events are. At start, the clock-ins read back from the
  history expire the same way.
- **The roll call tells when each person clocked in** (`clocked_in_at`), to those who
  see people as they are; the web client marks a clock-in older than 12 hours.
- **Whoever runs the evacuation checks someone out by hand**: `evacuation:call` and
  people shown as they are on the view (only they see the badges). The person leaves
  the roll call and is no longer clocked in (`attendance.cleared`, `reason: by_hand`,
  `by`); it is audited (`attendance.checked_out`). Someone who has reached a muster
  point stays.
- One limit for the site, not one per clock: shifts are the site's, and a clock that
  needs another limit has not been seen yet.

## Alternatives considered

- **Expire at the end of the person's shift**, from the shifts file. Most sites
  clock in without a roster FloorMesh knows; a fixed limit works for all.
- **Only show the time of the clock-in.** The roll call would still count a forgotten
  clock-out as missing, and say so on the banner.
- **Let anyone with `evacuation:call` check out**, people shown as they are or not.
  Those who see only counts cannot tell who they are checking out.

## Consequences

- A person who really stays longer than the limit without clocking out is no longer
  counted: the limit is a setting for sites with longer shifts.
- `attendance.cleared` is a new event type, recorded, in the replay's timeline, and
  named as views show people (`person`).
- The evacuation service needs who is clocked in since when, and a way to clock out:
  the runtime hands it the attendance service's.

# 0025. Places are zones in a tree; shop-floor devices act through their widgets and connectors

- **Status:** accepted
- **Date:** 2026-09-28

## Context

Zones are flat: polygons with a type (`zone:danger`), which the zone engine
tests positions against. A plant thinks in places inside places: a department,
its work centres, a work centre inside another. It wants to know what is in
each, summed up the tree (how many AGVs, how many people, the worst alarm).
It also has devices that stand at a place and that people use: a **workbench**
counting pieces and showing the phase of the work and who works at it; a
**time clock** where people clock in and out; a **siren** that alarms sound.
Nothing in FloorMesh lets a viewer act on a device, or sends a device a
command: the only actions are moving and editing entities placed by hand.

ISA-95 (IEC 62264) names the levels of such a tree: enterprise, site, area,
work centre, work unit. Sites name them their own way.

## Decision

- **A place is a zone with a `level`.** Zones get two properties, from the
  map like the others (a shape's own, or its rule's): `level`, a free label
  (`department`, `work_centre`, `work_unit`, suggested after ISA-95), and
  `parent`, the id of the zone it belongs to. A place without a `parent` has
  as parent the smallest place of its floor that contains it: drawing work
  centres inside a department is enough. Zones without a level (danger areas,
  walkways) stay plain zones, in no tree unless they name a parent.
- **Resolved and checked when the map is built.** The build writes each
  zone's parent into the scene. A parent that is not a zone of the same
  floor, a cycle, or a place more than 6 deep are warnings, and the zone keeps
  no parent; a place reaching outside the parent it names keeps it, with a
  warning. The zone engine is unchanged: an entity inside a work centre is
  inside its department too.
- **A view's places**: the tree of the places it shows, with what is inside
  each (entities by kind, people as the view shows them, with `min_count`),
  summed up the tree. A view's `zones` filter takes in the descendants.
- **Shop-floor devices are map elements with a live entity**, as openings are
  ([ADR-0022](0022-procedural-models-and-openings.md)): a workbench or a time
  clock is drawn on the map at its place, and its state comes from the devices
  that report for it, by role (`counter`, `terminal`, `badge`).
- **Widgets declare actions**: fields and buttons in the entity's window
  (`set` an attribute, or send the device a `command`), shown only to people
  with `entities:operate` on the view. Commands go to the connector the
  entity comes from (an MQTT command topic; the simulator carries them out),
  and their outcome (accepted, done, refused, timed out) comes back to the
  window. Every action is audited and rate limited.
- **People in attributes and events** are typed as `person`: a
  workbench's operator, a clock's badge holder. A view shows them as it shows
  people: pseudonymous when anonymized, left out when hidden or aggregated, as
  they are when `full`; live and in the history alike.

## Alternatives considered

- **Places as their own documents**, apart from the map: a second geometry to
  keep in step with the drawing, for what zones already are.
- **Parent only by geometry**: a work centre on a mezzanine, or two
  overlapping ones, need saying which is whose.
- **A fixed ISA-95 hierarchy**: sites name and nest their levels their own
  way; the levels are labels, the tree is what counts.
- **Devices as plain entities** placed by hand: they have no place in the map
  and no devices of their own; a workbench is part of the layout, like a door.
- **Actions as a generic REST call to a device**: the widget knows what the
  device accepts, and the connector how to reach it; FloorMesh keeps the
  permission, the audit and the outcome.

## Consequences

- Metrics summed up per place, shifts and attendance (per place, as counts)
  build on this tree (ADR on derived metrics).
- Alarm rules can target places; the worst alarm of a place shows in its
  tree.
- The map editor sets a zone's level and parent, and draws the tree of the
  draft.
- Watching people at their workplace is regulated (in Italy art. 4 of Law
  300/1970, GDPR art. 88): metrics are per workplace, not per person, and
  people stay as the view shows them.

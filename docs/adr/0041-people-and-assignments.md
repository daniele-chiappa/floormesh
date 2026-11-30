# 0041. People: a registry, and who is assigned to what

- **Status:** accepted
- **Date:** 2026-10-04

## Context

FloorMesh knows people only as live entities of kind `person`, which connectors
bring with a `name` and a `badge` among their attributes. A person who is not
tracked, which is most people on most sites, does not exist for it. The roll call
of an evacuation knows the badges clocked in at the time clocks (ADR-0028), but
names them only when a tracked entity carries the same badge.

Planners want to say who works where: a person on a bench for a shift, or on a
line from one date to another. They do it in FloorMesh, and a personnel or
production system learns of it, or the other way round: the other system plans and
FloorMesh shows it. Either way, neither may overwrite the other without noticing.

What should hold:

- the personnel system stays the reference for who works here: FloorMesh keeps the
  least it needs to name people and to plan, and takes it from a file or an API;
- planning is not tracking. Knowing that someone is assigned to a bench says
  nothing of where they are, and views keep showing people as their privacy says
  (ADR-0009);
- the registry holds personal data: who reads and writes it is an explicit
  decision, as seeing people unanonymized is (`persons:full`).

## Decision

- **A registry of people**, the workspace's: an id, an `external_id` (the
  personnel system's, unique when given), a `display_name`, a `badge` (unique when
  given), a `department`, whether they are `active`, and a few free scalar
  `attributes` (a role, a skill). Nothing more: no contact details, no dates of
  birth.
  - **The permission `people:manage`** reads and writes it, for the whole
    workspace. Administrators do not have it by themselves: a team, or an API token
    for the personnel system, gives it.
  - **Written one person at a time** (`/api/people`), with the revision as `ETag`
    and `If-Match` (412 on a stale one), or **upserted by `external_id`**: one person
    (`PUT /api/people/external/{external_id}`), or a CSV file. An import reports
    its errors line by line and applies the rest; a dry run tells what it would do.
    It may deactivate the people of the personnel system the file no longer lists.
  - **Columns the registry does not know are ignored**, and the report names them:
    an export of a personnel system carries more than FloorMesh should keep.
    `attributes.<name>` columns are attributes.
  - Removing a person removes them; deactivating them keeps them for the plans
    that named them.
  - The registry is in the database, and in memory: one process serves a site.
- **A person is linked to a tracked entity by badge**: the live entity of kind
  `person` whose `badge` attribute is theirs. The registry shows whether someone
  is tracked now; the roll call names the badges clocked in by the registry, then
  by the entities, still only to those who see people as they are.
- **Assignments** say that a person of the registry is assigned to a target, an
  entity (a bench, a line; not a person) or a place, for a shift on a date or
  from one time to another, open or not. A shift takes its times from the calendar
  of the target's place (ADR-0026) when it is written. Each has a `source`
  (`manual` from FloorMesh's pages, else the name of the system that wrote it: a
  connector's id, an API client's), the other system's `external_id` when it has
  one, and a revision. The API takes `If-Match` (412), and upserts by `source` and
  `external_id`, so that a system writing the same assignment again changes
  nothing.
  - **They are planned in a view**: the permission `assignments:edit` on a view
    writes the assignments of what it shows. Planners read them there, with
    `assignments:edit` or `people:manage`.
  - Ending one removes it; its revisions stay.
- **A target shows who is assigned to it now** as a derived attribute `assigned`,
  the server's: the registry's ids of the people, worked out again when an
  assignment changes, starts or ends. Each view shows it as it shows people: their
  names in `full`, pseudonyms when `anonymized` (their own, never those of the
  people the view tracks: planning stays apart from tracking), nothing when
  `hidden` or `aggregated`. The history never keeps it. A place shows its own in
  the Places panel. Planners (`people:manage` or `assignments:edit`) see the names
  in the Assignments panel, whatever the view's privacy: they plan with them.
- **Changes are events** (`assignment.created`, `assignment.changed`,
  `assignment.ended`), for outbound connectors to tell the other system (ADR-0042).
  An outbound connector does not get the changes whose `source` is its own, so
  nothing comes back where it came from.
- **The history of assignments is their revisions**, read with `persons:full`.

## Alternatives considered

- **People only as entities.** An untracked person has no entity, and planning
  would need tracking.
- **Users as people.** Most people on a shop floor never sign in to FloorMesh,
  and a user account is not a personnel record.
- **The whole personnel record.** More data to protect, for nothing FloorMesh
  does.
- **Linking by the entity's id.** Connectors name people as their systems do; the
  badge is what the site's readers, the time clocks and the personnel system share.
- **Last write wins between FloorMesh and the other system.** A planner's change
  could vanish under a sync without anyone noticing; revisions and `If-Match` make
  the conflict visible.

## Consequences

- A new table, `people`, and later the assignments'; the backup takes them with
  the rest.
- Two new permissions, `people:manage` and `assignments:edit`. The demo has a
  `Planners` team and a `planner` user, and a registry of its simulated crews.
- The registry is kept in memory, as the locations' state is: a second process
  serving the same site would not see the first one's changes.
- Removing a person from the registry removes their assignments with them.
- Real-time location of workers is regulated (in Italy, art. 4 of the Statuto dei
  lavoratori, and the GDPR everywhere): the docs say so where tracking is set up.
  The registry and the assignments are planning data and are kept apart from it.

# People

FloorMesh keeps a **registry of people**: who works here, as the personnel system
says, with the least it needs to name them and to plan with them
([ADR-0041](adr/0041-people-and-assignments.md)). A person need not be tracked to be
in it: most people on a site never are.

The personnel system stays the reference. FloorMesh takes from it, by file or by API,
a name, a badge, a department and whether someone works here now, and nothing else
it has no use for.

## What it keeps

| Field          | Meaning                                                                                                |
| -------------- | ------------------------------------------------------------------------------------------------------ |
| `display_name` | The name people are shown by (200 characters at most)                                                   |
| `external_id`  | The personnel system's id. Unique when given: imports and upserts find people by it                     |
| `badge`        | What the site's badge readers read. Unique when given: it links the person to a tracked entity          |
| `department`   | Free text, to find and group people                                                                     |
| `active`       | Works here now. Inactive people stay for the plans that named them                                      |
| `attributes`   | Up to 20 free values: text (200 characters), numbers, true or false (a role, a skill)                  |

Each person has an `id`, a `revision` (their `ETag`) and when they were created and
last changed.

## Who reads and writes it

The team permission **`people:manage`** reads and writes the registry, for the whole
workspace. Administrators do not have it by themselves: it names people, and who
reads it is decided as for `persons:full`. Give it to the planners' team, and to the
API token of the personnel system's sync ([api-tokens.md](api-tokens.md)). The demo
has a `Planners` team (`people:manage` and `assignments:edit`) and a `planner`
user.

People with it find the **People** page in the menu: the registry by name, found by
name, badge, department or external id, inactive people on demand; a person's form;
**Import CSV…** and **Export CSV**. Without it, the page (`/people`) says who reads the
registry and asks the server nothing.

Every change is in the audit log (`person.create`, `person.update` with the fields
changed, `person.delete`, `people.import` with its counts), without the values: the
audit log is not a second copy of the registry.

## Tracked people

A person is **tracked** when a live entity of kind `person` has their badge as its
`badge` attribute, as the demo's simulated people and crews do. The registry shows
which entity, now; nothing of where it is.

The [roll call](alarms.md#evacuation-and-roll-call) of an evacuation names the badges
clocked in by the registry, else by the tracked person with the badge, still only to
those who see the view's people as they are (`persons:full`). Badges clocked in
without a tracked entity get a name too.

## Importing a CSV file

```csv
external_id;display_name;badge;department;active;attributes.role
HR-0021;Chiara Esposito;B-2001;Assembly;true;operator
HR-0045;Carla Testa;;Assembly;false;operator
```

- **The header** names the columns, in any order. `external_id` and `display_name`
  (or `name`) are needed; `badge`, `department`, `active` and `attributes.<name>`
  are read when there. Case and spaces do not matter (`External ID` is
  `external_id`).
- **Other columns are left out**, and the report names them: an export of a
  personnel system carries more than the registry keeps (dates of birth, addresses).
  Keep only what you need with `attributes.<name>`.
- **People are found by `external_id`**: a line creates the person or changes them.
  It sets what its columns say and leaves the rest as it is. An empty cell clears a
  badge, a department or an attribute; an empty `active` is `true` (`yes`, `no`,
  `1`, `0` are read too). Saying what someone already is changes nothing.
- **Values** are separated by commas, semicolons or tabs (the header's most
  frequent). The file is UTF-8, with or without a byte order mark, else
  Windows-1252, as spreadsheets save it. 20,000 people and 5 MB at most.
- **A line with a problem is not applied**, and the report says why, by line: no
  external id or name, an `active` that is not true or false, a value too long, a
  line with more or fewer values than the header, an external id twice in the file,
  a badge someone else keeps. The other lines are applied, in one transaction.
- **Deactivating the missing**, when asked, makes inactive the people with an
  external id that the file does not list (a line with a problem still lists its
  person). People without an external id, written by hand, are left alone.

On the page, **Check** sends the file as a dry run and shows the report;
**Import** applies it. **Export CSV** gives the registry in the same format, so a
file exported, changed in a spreadsheet and imported again changes only what was
changed.

## The API

Everything needs `people:manage`. People carry their revision as an `ETag`; changes
take `If-Match`, and a stale one is refused with 412.

| Endpoint                                      | Does                                                                                     |
| --------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `GET /api/people?q=&active=&department=`      | People by name, 100 at a time (`limit` up to 1,000, `offset`), and how many match (`total`) |
| `POST /api/people`                            | Adds a person (201); 409 when their badge or external id is someone else's               |
| `GET /api/people/{id}`                        | A person, with `entity`, the tracked entity with their badge, if any                     |
| `PUT /api/people/{id}`                        | Writes a person as given                                                                 |
| `DELETE /api/people/{id}`                     | Removes them; deactivating them instead keeps them for the plans naming them             |
| `PUT /api/people/external/{external_id}`      | Creates (201) or writes the person with this external id: what a personnel system sends when someone joins or changes |
| `POST /api/people/import?dry_run=&deactivate_missing=` | A CSV file (the body), as above: `{created, updated, unchanged, deactivated, rejected, problems, ignored_columns}` |
| `GET /api/people/export`                      | The registry as CSV                                                                      |

A personnel system that keeps FloorMesh in step either sends each change to
`PUT /api/people/external/{external_id}`, or its whole export every night to
`POST /api/people/import?deactivate_missing=true`:

```sh
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: text/csv" \
  --data-binary @people.csv \
  "https://floormesh.example.com/api/people/import?deactivate_missing=true"
```

## Assignments

An assignment says that a person of the registry is assigned to something a view
shows, for a shift on a date or from one time to another
([ADR-0041](adr/0041-people-and-assignments.md)).

- **What**: an entity the view shows (a bench, a line, a machine; not a person), or one
  of its places (a department, a work centre).
- **When**: a `shift` and its `date`, whose times come from the calendar of the
  target's place ([shop-floor.md](shop-floor.md#shifts-and-planned-stops)), taken when
  the assignment is written; or a `start` and an `end`, or no end for "until further
  notice". A night shift belongs to the day it starts. Without a shifts file, only
  times.
- **Who**: the person's `id` in the registry (`person`), or their
  `person_external_id`. Inactive people are not assigned.
- **From where**: `source` is `manual` for what people write in FloorMesh, else the
  name of the system that wrote it (`mes`, a connector's id), with that system's own
  `external_id`. A source writing its assignment again by its id changes it, or
  nothing when it says the same.

```json
{
  "person_external_id": "HR-0021",
  "target": { "kind": "entity", "id": "wb-a1" },
  "shift": "morning",
  "date": "2026-10-05"
}
```

**Other systems write theirs** through the API (`PUT …/assignments/external/{source}/{id}`,
with `assignments:edit` on the view), or as a connector: an `assignment` mapping of
`mqtt-generic` or of `webhook-in` writes them as the connector's, found by the system's
own id ([connectors.md](connectors.md#assignments-from-other-systems)).

**Other systems learn of them** through outbound connectors: each change is an event,
`assignment.created`, `assignment.changed` or `assignment.ended` (also when the person
is removed from the registry), with the assignment's id and revision, the person's ids
in the registry and in the personnel system (never their name), the target, the shift
or the times, the `source`, its `external_id` and who changed it. A `webhook-out`
instance with `source: mes` tells a system called `mes` of every change but those it
made ([connectors.md](connectors.md#nothing-sent-back-where-it-came-from)). Outbound
connectors see every event: who may read the assignments is decided by who writes the
connectors (`connectors:manage`).

They are planned in a view: **`assignments:edit` on the view** writes the assignments of
what it shows, and reads them; `people:manage` reads them too. Planners see the names,
whatever the view's privacy: they plan with them. An assignment of something another
view does not show is not found there.

Every assignment carries its revision as an `ETag`, and changes take `If-Match` (412 on
a stale one). Each change is kept as a revision, also after the assignment ends:
**the history**, which `persons:full` on the view reads. Removing a person from the
registry removes their assignments and their history. What people change through a view
(with their account or an API token's) is in the audit log as well:
`assignment.created`, `assignment.changed` and `assignment.ended`, with the view, the
assignment's id and revision and its source, without the values, which the history keeps.
A connector's plans are in the history and the events only.

| Endpoint                                                              | Does                                                                                           |
| --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `GET /api/views/{view}/assignments?from=&to=&target=&person=`         | Those running at some time in the range (now and the next 24 hours by default; 92 days at most), by start, and whether you may write them (`can_edit`) |
| `POST /api/views/{view}/assignments`                                  | Assigns (201)                                                                                  |
| `GET`, `PUT` or `DELETE /api/views/{view}/assignments/{id}`           | Reads, writes or ends one                                                                      |
| `PUT /api/views/{view}/assignments/external/{source}/{external_id}`   | Creates (201) or writes the source's assignment with this id                                   |
| `GET /api/views/{view}/assignments/{id}/revisions`                    | Its history, oldest first: `created`, `changed`, `ended`, with who and when                    |

## The Assignments panel

In a view, planners (`assignments:edit` on it, or `people:manage`) find
**Assignments** in the toolbar:

- a day and one of its shifts, as the calendars of the view's places run them that day
  (the shift running now by default), or the whole day;
- who is assigned then, target by target, by name whatever the view's privacy, with
  their times when they are not the shift's; a click on a target shows it on the map;
- with `assignments:edit`, the people of the registry who are active, found by name,
  department or badge. **Drag someone onto a bench on the map** (or anything the view
  shows but people), or onto a row of the table: they are assigned to it for the shift
  chosen, or for the whole day. **×** takes someone off.

The panel reads them again every 30 seconds and after each change; the map shows who
is assigned at once (below). It uses `GET …/assignments/shifts?date=` (the shifts
starting that day, each with the stops planned in it, its breaks) and
`GET …/assignments/people?q=`, which planners read too.

## Who is assigned now

What an assignment names shows who is assigned to it **now**:

- **An entity** gets the attribute `assigned`, the server's: the registry's ids of the
  people assigned to it now. It is worked out again when an assignment is written or
  ended, and when one starts or ends: a shift's people come and go with the shift.
  An entity that comes back (a connector restarted) gets it again.
- **A place** shows its own in the view's Places panel (`assigned` in
  `GET /api/views/{view}/places`).

Views show it as they show people: the names with `full`; with `anonymized`,
pseudonyms of their own, never the ones the people the view tracks have, so a plan
cannot be matched to someone's whereabouts; nothing with `hidden` or `aggregated`.
An entity's window lists it, and templates read it as `attributes.assigned`. The
history never keeps it, alarm rules see the ids, and outbound connectors, which see
every entity as it is, get the ids too.

## Privacy

The registry holds personal data: keep it to what the plant's planning needs, and
give `people:manage` and `assignments:edit` to the few who plan. It is planning data,
kept apart from where people are: the registry and the assignments say nothing of
positions, and views keep showing tracked people as their privacy says
([views.md](views.md#people-and-privacy)).

Tracking workers in real time is regulated: in Italy, art. 4 of the Statuto dei
lavoratori (law 300/1970) asks for an agreement with the unions or the labour
inspectorate's authorization; everywhere in the EU, the GDPR asks for a legal basis,
information to the people tracked and, usually, a data protection impact assessment.
Settle these before connecting a location system that tracks people.

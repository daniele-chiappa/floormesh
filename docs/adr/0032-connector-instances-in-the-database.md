# 0032. Connector instances in the database; secrets only as references

- **Status:** accepted
- **Date:** 2026-09-29

## Context

Connector instances have lived in `connectors.yaml` ([connectors](../connectors.md)),
read when the backend starts. Adding an MQTT topic at a plant meant editing a file
on the server and restarting FloorMesh, which stops every live view and every other
connector. Widgets ([ADR 0018](0018-widgets-in-the-database.md)) and alarm rules
([ADR 0027](0027-alarms.md)) already moved to the database for the same reason: the
people who know the plant are not the people with a shell on the server.

What has to hold:

- Instances can be written from the web client by the people allowed to, audited,
  with optimistic locking (two administrators do not silently overwrite each other).
- A site that keeps its configuration in files (in git, deployed by Ansible) keeps
  doing so.
- **Secrets never reach the database**, the API, the web client or the logs: the MQTT
  password is on the server (an environment variable, a Docker secret), not in a
  row that a backup or a screenshot carries away.

## Decision

### Instances in the database

`connector_instances (workspace, id)`: the instance **as written** (`id`, `type`,
`enabled`, `lost_after`, `manual_positions`, `config`), a `revision` bumped at every
change (`If-Match`, as for alarm rules), and who manages it:

- **`database`**: made or changed through the API and the web client, by users with
  the permission `connectors:manage` (a team permission for the whole workspace, like
  `alarms:manage`; administrators have it).
- **`file`**: an instance of `FLOORMESH_CONNECTORS_FILE`. At every start the file is
  read and its instances are written into the database: added, updated when the file
  changed, removed when the file no longer has them. They are **read-only** in the API
  and the web client, which say so. An instance can be **taken over**: it becomes
  `database`, and from then on the file's entry of that id is ignored (with a warning
  at start), so that a site can move from the file to the web client one instance at a
  time.

The file is still checked as a whole when the backend starts, and a problem in it
still refuses the start, listing every problem: a typo in a file never goes
unnoticed. An instance of the database that cannot be built at start (a variable it
reads is gone) does not stop the others: its health says `error` and why.

Every change is audited (`connector.create`, `.update`, `.delete`, `.take_over`,
`.sync` for the file's), with the definition, which holds no secret.

### Secrets are references

The fields a connector type declares as secrets (`SecretStr` in its config model:
the MQTT broker's `password`, for instance) must hold a **reference**, never the
secret:

| Reference            | Read from                                          |
| -------------------- | -------------------------------------------------- |
| `env:MQTT_PASSWORD`  | The server's environment                           |
| `file:/run/secrets/mqtt_password` | A file on the server (a Docker or Kubernetes secret), less its line end |
| `${MQTT_PASSWORD}`   | The environment, as the file has always allowed     |

A literal in a secret field is refused when the instance is saved or the file is
read, naming the field and not its value. References are resolved only when the
connector is built, in memory; the stored definition, the API's answers, the audit
log and the health never hold the resolved value. Validation errors are reported
without the values they were about.

The other strings of `config` keep `${NAME}` and `${NAME:-default}` for the
environment, resolved at the same moment (in the file, the instance's own fields,
such as `type`, are resolved when it is read).

## Alternatives considered

- **The file as the only source, the web client read-only**: nothing to lose, but it
  leaves the plant's people with a shell and a restart for every topic.
- **Secrets in the database, encrypted with a key of the server**: the web client
  could then take a password, but a backup, a restore elsewhere and a key rotation all
  get harder, and a plant's secrets usually already live in its secret store.
  References leave them there. Encrypted values can be added if plants ask for them.
- **Versions kept as rows** (as widgets are): widgets are drawn in views that must not
  change under a replay; a connector's past configuration matters to nobody but the
  audit log, which has it.

## Consequences

- Connector types from plugins must declare their secrets as `SecretStr` to get this
  protection ([plugins](../plugins.md)).
- A change applies to the running backend at once, to that instance only: made, it
  starts; changed, it restarts; disabled, it stops on purpose, which is no loss (its
  entities stay, not offline); removed, the entities of its source go with it, as a
  restart of the backend would have them.
- Clearing `FLOORMESH_CONNECTORS_FILE` leaves the file's instances in the database,
  still read-only, until they are taken over or the file comes back: removing a whole
  site's connectors should not be one missing variable away.

# 0012. Declarative MQTT connectors: JSONPath, placeholders, no code

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Most sites already publish their devices on MQTT, each with its own topics and
payloads. FloorMesh must read them without a line of code per site (spec §7),
announce its own events the same way, and read AGV fleets that follow
VDA 5050. Connector configuration is written by administrators, but it runs
inside the backend, and its values may come from the environment.

## Decision

- **A mapping per entity field.** Each field names its source: a JSONPath into
  the message, a template with `{placeholders}`, or a constant, optionally
  with `unit`, `scale`, `offset` and `default`. A shorthand string is
  classified by its first character or its braces. A source that finds nothing
  leaves the field out of the patch, so partial messages are partial updates
  (ADR-0005); an explicit `null` clears.
- **Standard JSONPath.** RFC 9535 in strict mode (`python-jsonpath`, pure
  Python), not a dialect. It is compiled once and cached.
- **Named topic levels.** `rtls/{site}/badge/{badge}` is both the MQTT filter
  (`rtls/+/badge/+`) and the captures that templates read. Templates are
  checked against the captures on start.
- **One placeholder syntax, no logic.** `{name}` everywhere: captures and
  JSONPaths inbound, dotted paths into `event` and `entity` outbound. `{{` and
  `}}` escape. A lone placeholder keeps its type, so JSON payload templates
  produce numbers and objects. Conditions reuse the expression language
  (ADR-0004). There are no loops, filters or functions, and no template engine
  that runs code.
- **Topics cannot be forged by data.** Values substituted into an outbound
  topic have `/`, `+` and `#` replaced, so an entity id or a zone name can
  neither add levels nor publish on wildcards.
- **Environment variables after parsing.** `${NAME:-default}` is substituted in
  string values of the parsed YAML, never in its text, so a value cannot inject
  structure. Every missing variable is reported at once.
- **Connections that come back.** Inbound MQTT runs in the supervised `run()`
  loop (backoff 1 to 30 s). Outbound keeps its own connection. It reports
  `connected`/`error` itself (`reports_connection`), and events wait for it up
  to `publish_timeout` in the connector's bounded queue. Either way,
  `connector.lost` and `connector.restored` follow the broker.
- **VDA 5050 as a type of its own**, not as a mapping. Its status is derived
  from several fields (errors, safety, paused, charging, driving), and maps
  need frame transforms. The first version reads `state` and `connection`.
- **omlox stays an interface.** The `Location` translation is written and
  tested. The type is not registered until the hub transport exists, so it
  cannot be configured by mistake.

## Alternatives considered

- **`jsonpath-ng`.** It is popular, but its syntax differs from RFC 9535 and it
  has extensions whose behaviour depends on the library. Clients and
  documentation would drift from the standard.
- **Jinja2 or Mustache for payloads.** More power than the job needs. Jinja
  runs expressions in a sandbox that has to be trusted. Mustache cannot keep
  value types in JSON.
- **Plugin code per site** (a Python hook per subscription). Flexible, but
  every site would need a developer and a deployment for a topic change.
- **Substituting variables in the YAML text.** It is simple, but a value with a
  newline or a colon rewrites the file.
- **Dropping events while the broker is away.** Simpler, but a broker restart
  would lose the alarm that matters. Waiting in the bounded queue loses only
  what overflows it.

## Consequences

- Most MQTT sources need only a YAML block. Sources whose payloads need real
  computation need a connector type (a pip package, as for VDA 5050).
- Outbound connectors see every event, unfiltered by views. What they publish
  about people is the administrator's responsibility, and the docs say so.
- VDA 5050 orders and instant actions (sending commands) are future work. So
  are the omlox transport, geographic frames and fences.
- Tests run against a real Mosquitto in the dev stack and in CI.

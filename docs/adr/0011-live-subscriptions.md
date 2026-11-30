# 0011. Live subscriptions: server-side views over one WebSocket protocol

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Views and share links (ADR-0009) decide what a subscriber may see. A public
client must never receive an entity, an attribute or a person outside its
view, not even one the UI would hide (spec §10.5). Hundreds of entities change
several times per second, subscribers range from a signed-in operator to an
anonymous wall screen, and access can end while a connection is open.

## Decision

- **One hub, one tick.** A single `LiveHub` per process drains the bus and the
  widget engine every tick (100 ms). It tells every session which entities
  changed. There is one bus subscription for all WebSocket clients, and the
  widget engine's `drain_changed()` keeps a single consumer.
- **Coalescing per session instead of queues.** A session keeps the set of
  changed entity ids and sends each changed entity complete, as the view shows
  it now. A slow client gets fewer and larger deltas, and memory does not grow
  with its lag. When the hub itself loses bus events, every session gets a
  fresh snapshot.
- **The subject, then the filters.** For each entity the server first builds
  what the view may know: nothing without a position on the view's floors;
  people hidden, pseudonymized (HMAC of view id and entity id, keyed by
  `FLOORMESH_SECRET_KEY`, without attributes and tags) or counted. The view's
  filters and the widget's states are evaluated on that subject, never on the
  original. Payloads leave out the internal `source`.
- **`full` is earned, never implicit.** On a public view, `full` exists only
  after an administrator confirmed it, and applies to everyone. On other views,
  only users holding `persons:full` on the view get `full`; the others get
  `anonymized`. Instance administrators included.
- **Authentication in the first message.** The client sends `subscribe` with a
  view slug (the session cookie authenticates) or a share token and password.
  Tokens therefore never appear in URLs or access logs. Sessions are accepted
  only from the backend's origin or configured ones, because browsers send
  cookies with cross-site WebSocket handshakes. Share tokens work from any
  origin.
- **Closing is part of the protocol.** Every end is an `error` message followed
  by a close code that mirrors HTTP (4401, 4404, 4409, 4410, 4429...). The hub
  closes sessions at once on share revocation, view change and map
  publication. It re-checks sessions, links and permissions every 30 s for
  what has no event (a session that expired, a team membership removed).
  Closing cancels the session's writer immediately, so no data follows a
  revocation even to a client that does not read.
- **Limits.** Connections per share link and per user, connection attempts per
  client address, a subscribe timeout, bounded client messages, and the share
  password throttle of ADR-0009.
- **A view opens its maps.** Reading a view is enough to read the published
  scenes of its maps (`/api/views/{view}/maps/{map}/floors/{floor}/scene.json`),
  as it is for share links. The view's editor could read those maps when
  saving it.

## Alternatives considered

- **A bounded queue of messages per client**, as for bus subscribers. A slow
  client would either lag further and further or lose messages, and would then
  need a resync anyway.
- **Field-level patches.** Smaller messages, but clients would need patch
  semantics, and the resolved widget changes as a whole anyway.
- **Token in the URL** (`/ws?share=...`). Simpler to open, but tokens would end
  up in proxy and access logs.
- **Filtering in the client.** Excluded by the spec: what a client receives is
  what it can read.
- **Re-evaluating open subscriptions when a view changes**, instead of closing
  them. Clients need to reload the view and its scenes anyway, and a new
  subscription goes through every check again.

## Consequences

- Clients handle one reconnect path: on `view_changed`, reload and subscribe
  again. On `access_ended` and `not_found`, stop.
- Logging out, an expired session, or a removed permission is noticed within
  the revalidation interval, not at once. A revoked share link or a changed
  view is noticed at once.
- Head counts per zone can reveal that one person is in a zone. Minimum counts
  are left for later.
- Widget packages are trusted server configuration: an event rule whose
  condition reads a person's attributes can reveal that condition through the
  active event, even in an anonymized view.
- The backend stays a single process (ADR-0005). Several processes would need
  the hub to consume a shared bus.

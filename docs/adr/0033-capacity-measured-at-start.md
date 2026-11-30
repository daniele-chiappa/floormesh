# 0033. Capacity measured at start, load watched, limits past it

- **Status:** accepted
- **Date:** 2026-09-30

## Context

One backend is one process ([ADR 0005](0005-ingestion-semantics.md)). The load
bench ([performance.md](../performance.md)) showed how far that goes on the
development machine, two shared vCPUs: about 1,000 messages a second with no
live session, and far less with a hundred. Iteration 10's criterion 11 asked for
6,000 messages a second with 100 sessions, about four cores of ingestion: not
what one process gives, on this machine or on its CI runner, which is the same
machine.

What a plant needs first is not a bigger number but knowing its number. The
people who run FloorMesh should know what their server carries before it falls
behind, see how close it is, be told when it gets there, and have the server
protect itself and its users rather than queue for minutes.

Several processes stay out for now: the decision is to work within the
resources at hand.

## Decision

### Measured at start (DL4)

When the server starts, before the connectors bring any load, it measures itself
for about a second (`floormesh.capacity.calibrate`):

- how much of a core it gets on this machine (CPU time over wall time, busy):
  less than one when other work on the machine takes the CPU from it;
- what a message costs: synthetic MQTT messages go through the real mapping,
  ingestion with the published maps' zones, and a bus with as many subscribers as
  the real one;
- what an entity's update costs a live view: its look resolved with the real
  widget registry, its JSON. A view's feed does this once, whatever the number
  of sessions showing it ([DL2](0011-live-subscriptions.md));
- what an update costs each session receiving it: compressed as uvicorn
  compresses it (a `zlib.compressobj(wbits=-12, memLevel=5)` per connection).

Everything runs on private copies: nothing reaches the database, the shared bus
or the history.

The measure of a message covers most of its work, not all of it: what follows
it elsewhere (the bus's subscribers, the history's records, the MQTT client) is
not in it. A factor brings it to the real cost, `INGEST_FACTOR`, about 1.8, from
the load bench on the development machine: 555 µs of a core for each message
ingested, against about 300 measured. The live views' costs need none. Two runs of
the bench with different numbers of sessions give them apart: 93 µs for an update
a view works out, and 5 µs for each session receiving it, as measured.

The factor is a constant of the code, so the measure scales with the machine while
the shape of the work stays what the bench saw. Performance work that changes that
shape recomputes it ([performance.md](../performance.md) says how).

From the costs and the share of a core it gets, the server works out what it can
take while using 70% of a core (`TARGET`; the rest is for bursts, the web
client's requests and the periodic work):

- messages it can ingest a second, with no live session;
- entity updates its live views can work out a second, each different view once;
- entity updates it can send to live sessions a second.

These are estimates, told as such. They are in the server's log at start, in
`GET /api/system` and on the System page, and in `/metrics`
(`floormesh_capacity_*`). `FLOORMESH_CAPACITY_CHECK=false` turns the measure
off; a measure that fails is logged and stops nothing.

### The load, watched (DL5)

The estimate says where the limit is; what the server does now says how close it
is. It tells:

- the event loop's lag: how late a task runs after it should, the first sign that
  the process has more work than time;
- its load: the CPU the current rates of messages, updates worked out by the
  views and updates sent to sessions cost at the measured costs, over what it may
  use (`TARGET` of what it gets);
- how far it could go at the current mix: the messages a second it could take on
  besides (each feeding the views and sessions it feeds now), or the sessions,
  seeing what the open ones see;
- the CPU it really uses.

The load is on the System page, next to the capacity, and in `/metrics`, with
example alerts: `FloorMeshNearCapacity` (load over 80% for 5 minutes) and
`FloorMeshOverloaded` (over its capacity for 2 minutes, `floormesh_overloaded`).

The server is **over** its capacity while MQTT messages coalesce (next section:
ingestion does not keep up) or its loop runs 250 ms late: the bench showed that
the loop can stay near 200 ms while messages wait for seconds. A late loop counts
only after the first minute: starting is busy work (seeding, reading the history
back), and after a restart every client reconnects at once, and should be let in.

### Limits past it (DL6)

Past its capacity, a server that queues everything answers minutes late, and the
positions it shows are all old. It protects its users instead.

- **MQTT messages coalesce.** Once an inbound client has 1,000 messages waiting, a
  new message on a topic already waiting replaces the waiting one: for a position
  only the latest counts. Messages replaced this way are counted
  (`coalesced_total`), and the queue still stops at 10,000 topics.
- **New live sessions wait for the load to go down.** While ingestion does not keep
  up (messages coalesce), a new subscription is refused with `server_busy` (close
  code 4503): the client tries again, backing off. A late loop alone refuses no one:
  in CI the browser beside the server made its loop late, and refusing the server's
  users relieves nothing when the CPU goes elsewhere. Sessions already open go on, and each one's backlog is bounded
  (DL2, [ADR 0011](0011-live-subscriptions.md)).
- `FLOORMESH_WS_MAX_SESSIONS` caps the live sessions for a site that wants a hard
  limit.

## Consequences

- Operators see what their server carries on their machine before it falls behind,
  and are told when it gets close. Capacity planning starts from a number measured
  where it runs.
- Starting takes about a second longer. Tests turn the measure off
  (`FLOORMESH_CAPACITY_CHECK=false`), except those of the measure.
- The estimate is only as good as the factor and the model: a message, an update
  a view works out, an update a session receives. On the development machine the
  model gives the CPU the bench measures within a few percent, with 20 and with
  100 sessions. What it leaves out (the paho client reading messages that
  coalesce away, the web client's requests) shows past the capacity. The load
  watched at run time is the ground truth, and the estimate says it is one.
- Coalescing drops messages the server could not have handled in time anyway, and
  counts them. Topics that carry many entities in one message (a gateway's
  readings) can lose readings of the entities not in the latest message; below
  1,000 waiting messages nothing coalesces.
- Criterion 11 of iteration 10 becomes:
  - the server measures and tells its capacity on this machine;
  - under it, updates reach sessions within 500 ms at the 95th percentile;
  - past it, the alerts fire, what is kept stays recent, and sessions past the
    limit are refused with a message.
- Several processes remain the way past one core.

## Amendment (2026-10-06)

Views that draw an entity alike (the same widget overrides, people shown alike) now
share its look: the feeds resolve each update once between them. The model
splits what was one cost, an update a view works out, in two: the look, worked out
once for the views that share it (`look_us`, with the looks actually worked out
counted at run time), and the update's JSON in each view's message (`update_us`).
Live messages may also go uncompressed (`FLOORMESH_WS_COMPRESSION=false`):
the measure then counts a session's update as its frame written, not compressed.

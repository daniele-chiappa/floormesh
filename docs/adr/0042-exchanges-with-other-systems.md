# 0042. Exchanges with other systems: an outbox for outbound connectors, signed webhooks, an inbound webhook

- **Status:** accepted
- **Date:** 2026-10-04

## Context

A planner assigns people in FloorMesh, and the production or personnel system must
learn of it; a warehouse system tells the state of its locations, and another
system its own assignments (ADR-0040, ADR-0041). Outbound connectors already turn
bus events into messages (`mqtt-generic-out`), at most once: an event that finds the
broker away is lost, and so is everything queued when the backend stops. Alarms
have their own outbox (ADR-0027), tied to their occurrences.

Many of the systems to tell take HTTP, not MQTT, and want to know a call is
FloorMesh's. Some can only call FloorMesh, not take a connection.

What should hold:

- a change that another system must learn of reaches it, even when that system is
  away for a while or FloorMesh restarts, and its receiver can tell a repeat;
- what is sent is the connector's, written by those with `connectors:manage`, as
  today: no second place to configure exchanges;
- what comes back from a system does not go back to it.

## Decision

- **An outbox for outbound connectors.** An instance chooses `delivery:
  at-least-once` (where its type supports it): each message an event produces is
  written to `connector_outbox`, rendered as the event left it, and its connector
  delivers it from there, in order, taking a few at a time for a while (a lease of
  two minutes). One not taken is tried again later and later (5 s, 10 s… at most 15
  minutes), and given up after 12 attempts, as alarms' notifications are. Each
  delivery has an id, for the receiver to tell a repeat. What is pending survives a
  restart. Removing the instance removes its deliveries; they are kept 7 days.
- **`at-most-once` stays the default** of `mqtt-generic-out`: it is what high rates of
  events want. `mqtt-generic-out` may choose the outbox too.
- **The deliveries are a log**: the last ones of an instance, pending, delivered or
  given up, with their attempts and their last error, on the Connectors page.
- **`webhook-out`, a connector type**: the same events, `on`, `when` and templates
  as `mqtt-generic-out`, as HTTP requests to a URL whose host is written in full
  (placeholders only in its path and query). Every request carries its delivery id,
  its event type, a timestamp, and, with a `secret`, an HMAC-SHA256 signature of the
  timestamp and the body. The secret is a reference (`env:`, `file:`), as every
  connector secret. Any 2xx answer delivers it; it delivers at least once by
  default.
- **Outbound connectors see every event**, as today: their writers decide what
  leaves. An event that came from a source (an assignment written by `mes`) is not
  sent to a connector whose `source` is that one: nothing echoes.
- **`webhook-in`, a connector type**: a system pushes JSON to
  `POST /api/connectors/{instance}/push/{path}`, mapped as `mqtt-generic` maps a
  message (entities, messages, the state of locations, assignments), the path in
  place of the topic. The instance names the accounts that may push to it (an API
  token's), and they must hold the permission `connectors:push`. What it writes is
  the instance's: its id is the source. The answer tells what the push became, and
  what could not be mapped or written. `mqtt-generic` maps assignments too.

## Alternatives considered

- **Subscriptions of their own** (a page, a store, permissions): a second way to
  configure what leaves FloorMesh, next to connectors that already do it.
- **The alarms' outbox for everything.** It belongs to occurrences, and its
  notifications are a channel's; connectors' messages are their own.
- **Delivering straight from the event, retried in memory.** Lost at a restart, and
  a slow receiver would hold the bus's queue.
- **Polling other systems** (an HTTP inbound connector that asks). Systems that
  hold the data push it, through MQTT or `webhook-in`; polling can come later.

## Consequences

- A table, `connector_outbox`, written for each event an at-least-once instance
  takes: such instances suit changes (assignments, alarms, locations), not
  positions at 5 Hz.
- Receivers get a message again when FloorMesh could not tell it was delivered:
  the delivery id dedupes. After a failure, a retried message can arrive after newer
  ones: the event's time says which is the latest.
- Instances without a database deliver at most once, whatever they say.
- New permission: `connectors:push`, given to the API tokens of other systems; the
  instances say whose pushes they take.

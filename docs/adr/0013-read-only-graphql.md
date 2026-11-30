# 0013. Read-only GraphQL over the live pipeline; replay of what a view shows now

- **Status:** accepted
- **Date:** 2026-09-26

## Context

The spec asks for GraphQL over configuration, maps, views, entity snapshots
and position history for replay (§11). The rules for what a caller may see
already exist: access to maps and views (ADR-0007, ADR-0009), and the view
pipeline with privacy (ADR-0011). A second way in must not become a second
set of rules. History samples keep an entity's id, kind and position, but not
its tags, status or attributes.

## Decision

- **Strawberry, read-only.** Queries only: changes stay on REST, live updates
  on the WebSocket. The schema is typed where the shape is stable (maps, views,
  positions, trails, counts). Free-form data (entity attributes, the resolved
  widget, a view's definition, a scene) is `JSON`, whose shape the JSON Schema
  contracts already describe.
- **One access path.** Resolvers call the same services as REST, with the
  caller's principal. `floormesh.live.access.ViewAccess` grants a view to a
  user or a share link for both the WebSocket and GraphQL, and
  `LiveView.snapshot` is the WebSocket's own pipeline. Unreadable maps and
  views are `null`, like unknown ones.
- **Replay of what the view shows now.** The past cannot be filtered by tags,
  status or attributes. Replay therefore returns the trails of the entities the
  view admits now, under their presented ids, restricted to the view's floors
  and, for zone-filtered views, to samples inside the zones. People the view
  hides or counts have no trail. The window is limited to 24 h and to 20 000
  points.
- **Same protections as REST.** POST with the CSRF header only (no queries over
  GET), no multipart, no subscriptions. Queries are limited to 8 levels of
  nesting, 15 aliases and 2000 tokens. Unexpected errors are masked, while
  errors meant for the client carry an `extensions.code`.
- **Published schema.** `contracts/floormesh.graphql` is generated and
  drift-tested like the JSON Schema bundle.

## Alternatives considered

- **Strawberry's Pydantic integration** for every type. It is experimental,
  and it struggles with our PEP 695 aliases, tuples and constrained types. Two
  descriptions of the same payload would drift.
- **Replaying by kind and floor only.** Simple, but a view filtered by tag or
  condition would replay entities it never shows, which is a leak.
- **Storing tags, status and attributes in history** to re-evaluate filters in
  the past. Heavier rows and a migration, and `where` over attributes would
  still need the full entity. It may come later if replay fidelity matters.

## Consequences

- An entity that left the view (or the site) has no trail, even for the time
  it was visible. An entity that entered the view recently shows its trail on
  the view's floors from before, within the zones for zone-filtered views.
- Asking for `live` on every view of `views` computes one snapshot per view. It
  is fine at demo scale and bounded by the alias limit.
- GraphiQL is served by default. Deployments that do not want it set
  `FLOORMESH_GRAPHQL_IDE=false`.

## Amendment (2026-10-06)

People have a trail only in views that show them as they are (`full`): since
[ADR-0023](0023-history-and-replay.md), where someone went is not shown under a
pseudonym. `View.history` leaves out the people of a view that hides,
pseudonymizes or counts them (`floormesh.live.history.replay`), and a person's
live look has no trail either (`LiveView.present`).

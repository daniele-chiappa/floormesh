# 0017. Entities placed and moved by hand: a widget capability, a team permission, REST moves

- **Status:** accepted
- **Date:** 2026-09-27

## Context

Some things on a site have no localization system, but where they are matters:
carts, bins, mobile barriers, a truck at a dock, a WiFi access point being
planned. People who know should be able to drag them in a view, and everyone
else should see them move in real time, with widgets, zone events, history and
outbound connectors, as for any entity. This must not open a way to move what
a view does not show, to overwrite what connectors locate (ADR-0005: the source
that created an entity owns it), or to move anything through a share link.

## Decision

- **A widget capability.** `interaction` in `widget.yaml` says whether its
  entities can be dragged, turned, where (zone types, floors), on which grid,
  and whether people may create new ones. Entity tags override it:
  `draggable` allows, `locked` forbids. The server resolves it with the rest of
  the widget (`ResolvedWidget.interaction`).
- **A team permission.** `entities:move`, like `persons:full`, comes only from
  teams covering the view. Neither write access nor being an instance
  administrator implies it.
- **A source that accepts it.** Entities of the system source `manual`, which
  people create, are persisted in the database and emitted again at startup.
  A connector may accept positions from people for its own entities
  (`manual_positions: true`, for assets it knows but cannot locate). Entities
  that connectors locate never move by hand: the next message would move them
  back.
- **Moves go through REST, under the view.** The WebSocket stays read only
  (ADR-0011). The view decides what can be moved: an entity it does not show,
  on another floor or filtered out, is not found. The server applies the
  constraints (floors, zone types, snapping), checks the entity's revision
  (`If-Match`), limits the rate, and records who moved what in the audit log
  and the history. Everyone sees the move as an ordinary delta.
- **Never through share links**: their visitors are anonymous.

## Alternatives considered

- **Moves over the WebSocket.** It is the fastest path, but it would make the
  live protocol read-write, with its own authentication, CSRF-like and error
  semantics. A REST call on release (and optimistic display while dragging)
  is fast enough.
- **Write access as the permission.** Editors change maps and views; moving
  operational objects is another job, often someone else's (operators).
- **Letting people override any entity's position.** Connectors are the
  authority on what they locate; mixing both makes positions unreliable.

## Consequences

- A source's ownership rule stays: `manual_positions` is an explicit choice
  per connector.
- Who moved an entity is personal data: it follows the view's privacy.
- Manual entities are the base for the network demo (cabinets, switches,
  access points) and for the links of iteration 7.

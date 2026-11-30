# 0047. VDA 5050: a vehicle's size and route in; instant actions and orders out, off unless an instance allows them

- **Status:** accepted
- **Date:** 2026-10-06

## Context

The `vda5050` connector read `state` and `connection` only. A fleet also
sends `visualization` (positions, often), a `factsheet` per vehicle (its size, its
kind), and the nodes of each order; and it takes `instantActions` (pause, resume,
cancel the order) and `order`s. Drawing every vehicle at one size, without where it
is going, hid what the fleet manager knows; and an operator who sees a vehicle about
to block an aisle had no way to pause it from FloorMesh.

## Decision

**In.**

- `visualization` moves the vehicle: a patch of its position alone.
- `factsheet` gives the attribute `size` (length, width, `heightMax`), `speed_max`,
  `series`, `kinematic`, `agv_class`. A widget draws an entity at a size it tells with
  `view2d.size_from` (and its procedural model with `params_from`).
- `state`'s `nodeStates` give `route` (the released nodes ahead, as site points, on
  the maps the instance places) and `route_horizon` (those not released). A widget
  draws a route with `view2d.route_from`: dashed, from where the entity is drawn,
  resolved by the server like every look (`view2d.route`, at most 500 points). Edges'
  trajectories are not drawn: the nodes say where it goes, which is what one asks.

**Out.**

- Commands to a vehicle go the way commands go (ADR-0025): `stop`
  (`startPause`), `resume` (`stopPause`) and `cancel_order` (`cancelOrder`) as
  `instantActions`, offered by the sample widget as actions (`entities:operate`,
  audited as actions are); and `order`, a VDA 5050 order validated before it is sent,
  through its own endpoint on a view (`entities:operate`, audited), with no editor in
  the web client.
- **Off unless the instance allows them** (`commands: true`): FloorMesh shows a fleet;
  telling it what to do is a choice the site makes, instance by instance. Without it,
  every command is refused, saying why.
- What is sent is said to be `accepted`: the vehicle tells what it did in its next
  `state` (`actionStates`, the order's id).

## Alternatives considered

- **An order editor on the map.** Orders are the fleet manager's: FloorMesh would
  have to know the vehicles' graph and their constraints. An endpoint lets a site send
  one when it must.
- **Commands always on, behind the permission only.** A permission is given to
  people for a view; whether a fleet takes orders from FloorMesh at all is the site's.
- **Drawing edges' NURBS trajectories.** More exact, more work, and many vehicles do
  not send them.

## Consequences

- Widgets gain `view2d.size_from` and `view2d.route_from`; `ResolvedView2D` gains
  `route`. The engine draws routes as it draws trails (one buffer of segments).
- The demo's `fleet` instance does not allow commands.

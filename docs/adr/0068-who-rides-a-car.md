# 0068. Who rides a car: the server puts riders on its floor and at its height

- **Status:** accepted
- **Date:** 2026-11-13

## Context

An elevator's car is an entity its connector reports ([ADR-0064](0064-stairs-ramps-and-elevators-join-floors.md)):
the server places it in its shaft, on the floor it is at and `z` above it. Who is in it was
not: a VDA 5050 vehicle in a car says where it is on its map, a floor's, and nothing of how
high it is; a person with a 2D tag likewise. While the car went up, they stayed on the floor
they got on at, and then jumped to the other floor, if their source ever said it.

A fleet's vehicles change maps in an elevator ([ADR-0067](0067-vda-5050-3-0.md)): the fleet
switches the vehicle to the other floor's map when the car is there, and the vehicle then
reports positions on it. Many sites have no live car at all: the shaft is drawn, the lift
controller is not connected.

Simulated people ride elevators of their own: their source says how high they are on the
way (`z`, [ADR-0065](0065-journeys-between-floors.md)), as would a 3D locating system.

## Decision

**A rider is placed by the server, as its source says where it is.** An entity other than a
car (a person, a vehicle, a tagged thing) whose source says where it is on a floor and `z` 0
gets in a car inside the car's footprint (5 cm of slack), on the floor the car is level
with, and is in it while it stays inside its footprint, on whatever floor its source says: a
vehicle's map may still be the floor it got on at, or already the other. Each time its
source says where it is, the server puts it on the car's floor and at the car's height, in
the ingestion's `places` hook, before it is stored: views, the history and replays have the
ride. Its `x` and `y` stay its source's.

**`riding` says it**: the car's id while it is in the car, gone once it is out, where its
source says it is again. Since iteration 22 `riding_in` goes with it, `car` or `shaft`: a
view that leaves the car out (its filters) still knows it is a car the entity is in.

**A shaft without a car** has no height to give: one in it rides the shaft (`riding`: the
shaft's id). A vehicle that goes from one map to another there is on the first floor, then
on the other; clients move it between the two on the absolute height, as they do any entity
whose floor changes, so that it goes up the shaft rather than jumping.

**One that says how high it is rides nothing.** An entity whose source ever said it is above
its floor (`z` over 2 cm) is never placed in a car: the server never undoes what its source
says.

**Simulated cars are called by who takes them** (iteration 21, step 8). A simulator's
car waits where it is until called; the people and crews of every simulator of the server
whose journeys go by its shaft call it at their landing, get in when it is there with its
doors open, room and going their way, ride it at its height and get off at their floor.
It goes to the oldest call and on in its direction, stopping where one gets off or one
calls to go its way (collective control, the simplest), then turns. It carries the
elevator's `capacity` of people, as the map says (journeys' elevator legs say it), or one
vehicle alone. `idle: random` keeps a car going at random between calls, as the demo's.

A simulated person says how high it is, so it is never placed in a car; it is `riding` the
car whose footprint it is in at the car's height (within 30 cm), its position as its source
says.

## Consequences

- A rider follows the car when its source speaks, not when the car moves: a VDA 5050
  vehicle sends its `visualization` several times a second and its `state` at least every
  30 s; a rider that says nothing for the whole ride is seen on arrival.
- A source that does not change floors (one map for the whole building) has its rider back
  on the floor it got on at once out of the car: only the source knows where it went.
- A patch that does not say where the entity is leaves it where it was placed, `riding` and
  all.
- Getting on needs the car level with the rider's floor: one in the shaft's outline while
  the car is elsewhere (a simulated person stepping in) is not carried off.
- Clients move an entity whose floor changes on the absolute height with the view's floors'
  elevations (`elevations`, sent with its floors), not only those of the floors they have
  loaded: in 2D, or in 3D with one floor shown, a vehicle going from one map to another in a
  shaft goes up rather than jumping, in the time between its two positions, as it was
  reported (no lift's speed is made up: what is shown is what the history has).
- An entity's window says the car it is in (**In lift-car**, opening the car's window), and
  **Follow** takes the map to the floor the car takes it to, its source's floor whatever.
- **A car booked from outside** (step 10): a simulated car takes the command `call`, to a
  floor (a button) or for a vehicle from a floor to another (a fleet booking it through its
  controller, as the VDA 5050 emulator does through FloorMesh). The booked vehicle is let
  in alone when the car opens at its floor and is off once the car has closed its doors at
  the other, the simulator not seeing it drive: its fleet drives it in and out while the
  doors are open, and says the booking again while it waits (a booking not said again for
  3 minutes is forgotten). The car says the vehicle in it (`vehicle`), which is how the
  fleet knows it may drive in.
  - Iteration 22: a fleet may say with each call whether its vehicle is in the car now
    (`aboard`, `yes` or `no`), as an elevator's interface for vehicles has it. From its
    first call that says it, the doors wait for the vehicle to be in, and at the other
    floor to be out, `hold_for` (30 s) at most: not in by then, it waits again with its
    turn kept; still in by then, it is out. Before, a fleet that saw the doors open late
    (a busy machine) missed the 4 s they stayed open, and the car went with the vehicle
    still on the landing, counted aboard. A fleet that does not say it has the doors as
    before.

- **Who is on stairs or a ramp** (step 16): one whose source says no height is put on the
  stairs or the ramp it is on, the same way: inside its footprint, on the floor it is drawn
  on or on the floor it reaches where that floor has no floor of its own, it is on the floor
  it is drawn on, as high as the flights or the runs are there along its axis (journeys'
  heights, `climb_knots`). The demo's delivery robot is on the street's map up the entrance
  ramp, and on the grounds' map down it: without this it rode under the ramp going up and
  over it going down, to jump half a metre at an end. Nothing is said of it (`riding` is
  for cars): its height is enough.

## Alternatives considered

- **Riders moved when the car moves**, without their sources: the server would write
  positions on entities of other sources, which ingestion refuses so that an entity has one
  owner.
- **An imaginary car at a lift's speed** for shafts without a live one: when the ride
  starts is not known (a vehicle may wait in the car on the old map), so the server would
  make up positions it cannot know.
- **Only vehicles ride**: people with 2D tags ride elevators too.
- **Simulated cars serving calls one at a time**, in order: simpler, but a car going up past
  a floor where someone waits to go up would not stop for them.
- **Cars that stay put with no calls**, the demo's too: the demo's elevator would stand
  still most of the time, its people taking the stairs to the canteen.
- **A fleet waiting for a car it cannot call**, watching it only: a car that stays put
  without calls would never come, and one called by others would take people with the
  vehicle.
- **A fleet's vehicle taking a car as a walker does**, saying so at each step: each step
  would be an action run through the server, audited, many times a second.

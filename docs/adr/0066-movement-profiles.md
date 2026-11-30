# 0066. Movement profiles: how people and vehicles get about a map

- **Status:** accepted
- **Date:** 2026-11-13

## Context

Routes and journeys ([ADR-0028](0028-walking-routes.md), [ADR-0065](0065-journeys-between-floors.md))
know one way of getting about: walking. A route keeps 0.4 m from walls and racks on the
floor's walkways, a journey takes stairs, ramps and elevators at people's pace, and
`avoid: [stairs]` leaves out stairs and ramps steeper than 8 % for people in wheelchairs.

Vehicles get about otherwise. An AGV or an AMR is wider than a person and keeps further
from walls. It goes along its lanes (zones of type `agv`), never takes stairs, climbs only
gentle ramps, and needs an elevator that takes goods, with a car it fits in and a door it
gets through. Elevators said none of this: they had their floors, walls and landing doors,
but nothing about who they are for or how many they carry.

## Decision

**A profile says how someone or something gets about.** Two are built in:
- `person`: walks, at 1.2 m/s, 0.4 m from walls and racks, on walkways and amenities, by
  any stairs or ramp;
- `wheelchair`: the same, by no stairs and no ramp steeper than 8 % (what `avoid: [stairs]`
  meant).

A map adds its own in its manifest (`profiles`), and one of a built-in id is the map's
version of it, as with wall types ([ADR-0062](0062-buildings-walls-and-rooms.md)). A map
has no vehicles unless it says, so a map without them changes nothing, and what is checked
for vehicles is checked only where there are some.

| Field             | People                          | Vehicles                              |
| ----------------- | ------------------------------- | ------------------------------------- |
| `kind`            | `person`                        | `vehicle` (the default)               |
| `speed`           | metres a second (1.2)           | metres a second (1.0)                 |
| `max_slope`       | the steepest ramp (any)         | the steepest ramp, a fraction (0.05)  |
| `stairs`          | whether they take stairs (true) | never                                 |
| `width`, `length` | refused                         | metres, required                      |
| `clearance`       | refused                         | its margin on each side, metres (0.1) |
| `lanes`           | refused                         | the types of zone it goes on (`agv`)  |

People share one grid: whatever their profile, they keep 0.4 m from walls and racks. A
vehicle keeps half its width and its margin. It goes on zones of its lanes where a floor has
some, and wherever there is floor where it has none, as people do without walkways.

**What each may take between floors:**

- **stairs**: people whose profile takes them;
- **a ramp**: whoever climbs as steep as its slope, and a vehicle only if the ramp is as
  wide as the vehicle with its margins;
- **an elevator**: who it is `for` (`people`, `goods`, `both`; `both` unless it says).
  People ride `people` and `both`, vehicles `goods` and `both`. A vehicle gets in when its
  length and width, each with a margin on both sides, fit the car's depth and width, and its
  width with them the door's. The car is the shaft's inside, 5 cm in from its walls.

A car carries one vehicle a ride, or `capacity` people: one each 0.2 m² of its floor when it
does not say, at least one. Elevators' primitives say both (`for`, `capacity`), so clients,
checks and simulators read them as drawn, and so do its voids on the floors above, for
journeys there; the pipeline's revision went to 14 for them (15 with the checks for
vehicles, and drawing stairs that join no floor saying so).

Who has which profile (an entity's kind, its connector, a VDA 5050 factsheet) is decided
where it is used: by connectors and simulators.

## Consequences

- A map without profiles builds as before, but for elevators' two new properties.
- **Journeys by profile**: people share one grid a floor, whatever their profile; each
  vehicle of a published map has its own, made with people's when the map is published, on
  its lanes and `reach` from walls and racks. It goes through doors, gates and sectional
  doors it fits, its middle as far from their sides as half its width and its margin (a
  cell and a half at least, so that a vehicle that just fits gets through on the grid).
  A journey's stairs, ramps and elevators are those its profile takes, the walks at its
  pace, ramps 20 % longer as for people. `avoid` still applies; `wheelchair` journeys are
  `avoid: [stairs]`'s. On the bench's three floors of 200 m by 100 m with rows of racks, an
  AGV 0.8 m wide takes the elevators (their doors 1.2 m wide): its grids take 0.4 s to make,
  and a journey 5 to 12 ms.
- What a vehicle fits is a rectangle in a rectangle: a car's floor is its shaft's inside,
  turned to face the door one gets in at.
- **In the editor** (step 11): **Try a route** goes as a profile of the map (**As**), a
  vehicle's drawn with the band it takes; a selected elevator, stairs or ramp says who takes
  it, profile by profile, and why not. The reasons (`refusal`) are those journeys go by: a
  floor's navigation (`/api/maps/{slug}/floors/{floor}/navigation`) lists its verticals and
  who takes them, an elevator by its landings on every floor it serves.
- **Checks** (step 12), on a map with vehicles only, warnings all: an elevator for goods, or
  for both, that none of them gets into (`elevator-too-small`, each one's reason, and for an
  elevator meant for people the `for: people` that says so); for each vehicle with lanes on
  some floor, the floors with its lanes that no ramp or elevator it takes joins to the
  ground floor (`floor-unreachable-by`; a floor nothing joins is `floor-unreachable`
  already); and a lane narrower somewhere than the widest vehicle on it with its margins,
  where it is narrowest (`lane-too-narrow`). Lanes side by side count as one, since a
  vehicle goes across them. The reasons are journeys' (`refusal`). Agents: `route` takes a
  `profile`, `describe_map` lists the profiles with what their kind gives them, and
  `edit_features` refuses an elevator's `for` or `capacity` the build would ignore.
- **Simulated vehicles on missions** (iteration 21) go by their profile's journeys too: a
  simulator's `vehicles` name a profile of the map, and go from station to station at its
  pace, by the ramps and elevators it takes, alone in the simulated cars. They report the
  `route` ahead with its floors and their profile's `size`, as a VDA 5050 vehicle's would,
  so the same widget draws both.

## Alternatives considered

- **Vehicles as wider people**, a `clearance` and nothing else: it says neither which
  ramps and elevators suit whom nor where vehicles may go.
- **A built-in `agv`**: every map would have a vehicle, and the checks for vehicles
  (an elevator too small, a floor no vehicle reaches) would warn where there are none.
- **People of their own widths**, a wheelchair 0.8 m wide: a grid for each kind of person,
  and `wheelchair` no longer what `avoid: [stairs]` was.
- **A car's capacity by its rated load** (kilograms, as lift standards have it): drawings
  do not say it, and the area of the car is known.
- **Profiles for a whole site rather than a map**: a map is what is published, and its
  manifest is where its walls' kinds already are.

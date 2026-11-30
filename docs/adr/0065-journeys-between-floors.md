# 0065. Journeys between floors: the floors' grids joined at the landings

- **Status:** accepted
- **Date:** 2026-10-25

## Context

Walking routes ([ADR-0028](0028-walking-routes.md), [ADR-0029](0029-routes-on-a-mesh-of-rectangles.md))
stayed on one floor: each published floor had its grid, its mesh of rectangles and its
routes, and nothing went from one floor to another. Stairs, ramps and elevators now join
floors ([ADR-0064](0064-stairs-ramps-and-elevators-join-floors.md)), and say where one gets
on and off them: a stairs' or a ramp's `step_on`, 30 cm before its foot, and the `step_off`
of the void it leaves on the floor it reaches, 30 cm past its top; an elevator's landing
doors on the floors it serves. Their areas, though, were walkable: on the floor a stairs
starts from, a route could cross it as flat floor, and on a floor with walkways, over the
void it leaves above.

Iteration 20's criterion for routes between floors: under 50 ms on three floors of 200 m by
100 m.

## Decision

**Stairs, ramps and elevators' shafts are not walked across.** Their areas, and the voids
they leave in the floors above, are off a floor's walkable area, walkways or not. They are
not obstacles: nothing is kept 0.4 m away from them, as from walls, so that one reaches
where one steps on and off them. A floor's grid keeps where one gets on and off its
verticals (`VerticalEnd`): a stairs' or a ramp's foot, with its axis and the floor it
reaches; its top; and in front of each landing door of an elevator, 30 cm past its wall,
where one waits for the car (the spot the checks look at).

**A journey is a search over the landings.** The landings of every published floor are the
nodes of a graph. A stairs or a ramp joins its foot and its top; an elevator joins its
landings on every two floors it serves with a door. On a floor, one walks from the start or
from where one got off to a landing, or to the end. One walks to a landing only to take its
stairs, ramp or elevator, never on to another: a landing is not a way through. Times:

| What                | Time                                               |
| ------------------- | -------------------------------------------------- |
| walking             | 1.2 m/s                                            |
| stairs              | along their line: 0.5 m/s up, 0.6 m/s down         |
| ramps               | 20 % longer than as much floor                     |
| elevators           | 30 s waiting, then 1 m/s up or down                |

`avoid: [stairs]` leaves out stairs and ramps steeper than 8 %, which a wheelchair cannot
take; `avoid: [elevators]`, elevators. A journey is legs, in order: a walk on a floor (its
points at each turn, metres, seconds), or a stairs, a ramp or an elevator taken (its id,
the floor one gets on at, the floor one gets off at, its line the way it is taken or the
elevator's two landings, metres, seconds). The per-floor routes and their APIs stay; a
journey on one floor is that floor's route.

**Walks are guessed, then worked out where the journey goes.** The search is Dijkstra's over
the landings. A walk is first guessed: one search over a floor's mesh from a point reaches
every rectangle, entering each at the nearest point of its opening, and the way to any other
point is then pulled taut through the openings it went through. That guesses the walks from
a point to every landing at once (1.3 ms for 24 landings on 200 m by 100 m), and a walk is
guessed the shorter of the ways from its two ends. The walks on the quickest journey found
are then worked out as routes (`NavGrid.path`), and the search starts again, until every
walk on the quickest is a route. The graph is made when the floors are published, with the
walks between landings guessed then; the walks worked out are kept until the floors change.

**Where:**

- REST: `GET /api/maps/{map}/route?from=F1:x,y&to=F0:x,y&avoid=stairs` (the map's floors;
  `?version=draft` builds the draft's floors on the spot), `GET /api/views/{view}/route`
  (the view's floors only: a journey never goes by a floor the view does not show);
- MCP: `route` takes `to_floor` and `avoid`, and answers with the journey;
- the map editor: **Try a route** ends on any floor of the draft, and draws the journey,
  its legs on other floors faded, climbing in 3D (polylines whose points say their
  heights, `properties.z`);
- connectors: `context.navigation.journey(start, goal, avoid)`, and `nearest(start, kind,
  avoid, floors)`: the amenity of a kind people get to the quickest, all of them the
  search's ends at once.

**Simulated people walk journeys** (`connectors.walks`). A vertical leg says how high
each of its points is above the floor one gets on at (`z`): on stairs and ramps it rises
along their flights or runs, level on their landings, and goes below that floor going
down; an elevator's goes from where one waits to its car, up or down, and out. Walkers keep
the floor they got on at until they are off, on the landing of the floor they get off at:
there the floor changes and `z` is 0 again. They wait 30 s for an elevator. The crew goes
to the nearest amenity of a kind on any of its simulator's floors (`floors`), and back.

**On the map, entities change floor without a jump.** Between two positions on different
floors, the client moves an entity on the absolute height (the floors' elevations and its
`z`), on the floor of the position nearer in time. Its trail keeps each point's floor and
`z`: in 2D the floor shown has its own part of it, in 3D the trail goes up the stairs.
Following an entity (**Follow** in its window, or a host page's `follow`) shows the floor
it is on, in 3D as the current floor with the camera at its height; **Locate** does the same
once, the camera gliding to it.

**Evacuations go on foot.** People evacuating go to the muster point they get to the
quickest, on any floor, never by elevator; with no way to any, a crowd's people stay and
a crew's operators head out by its entrance on foot, and the roll call counts them missing. A muster point on another floor counts as one on theirs, and the
roll call says on which floor those missing were seen last.

## Consequences

- On three floors of 200 m by 100 m with rows of racks, 20 stairs and 4 elevators, a
  journey takes 7 to 13 ms. Making the graph takes about 60 ms, in a worker thread.
- A journey is not always the quickest. A guess may be longer than the walk it guesses
  (a search entering rectangles at their nearest points may go the wrong way round a rack),
  and a journey hidden behind one is never looked at. On the bench, 14 journeys in 150
  random ones were slower than the quickest: 0.85 % at the 95th percentile, 3 % at worst.
  A floor's route already takes up to 5 % more to keep a body's width from the edges.
  `Journeys(exact=True)` guesses walks as the crow flies instead, never longer than they
  are, so that the journey is the quickest; the tests check guessed journeys against it.
- Stairs, ramps and shafts drawn where people walk across today change routes on that
  floor. No published map had any.

## Alternatives considered

- **Lazy and exact, walks guessed as the crow flies** (the first choice). The journey is
  the quickest. But among racks a walk is about 12 % longer than the straight line, so most
  landings stay in the running and 20 to 50 walks were worked out for each journey: 26 to
  330 ms on the bench, and still 6 to 114 ms with every walk between landings worked out
  beforehand (458 walks, 0.55 s). Kept as `exact`.
- **A lower bound through the mesh's openings** (the shortest way from opening to opening,
  each crossed at its nearest point): never longer than the walk, so still exact, but no
  closer than the straight line (0.878 against 0.877 of a walk on average): a way slides
  along a long opening for nothing.
- **Bounds from walks already worked out** (the triangle inequality between landings):
  20 walks worked out instead of 22.
- **One graph of every floor's cells, or of their rectangles, joined at the verticals**:
  one search, but over every floor at once, where the landings are a few dozen nodes.
- **Positions on different floors not blended**, an entity held at the first until the
  second (as before): a jump on every stairs and at every floor an elevator's car passes.
- **A trail cut when its entity changes floor**: in 3D, the part on the stairs would be
  lost, and in 2D the floor left would forget where the entity went.

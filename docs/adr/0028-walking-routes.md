# 0028. Walking routes: walkways and amenities as zones, a grid, A*

- **Status:** accepted; how routes are searched superseded by [0029](0029-routes-on-a-mesh-of-rectangles.md)
- **Date:** 2026-09-29

## Context

People on a shop floor walk along aisles and walkways, around racks and
benches, through doors; they go to the time clock, their bench, the toilet,
the coffee machine, the break area, the muster point. Simulated operators
(and later, evacuation drills) must walk that way, not in straight lines
through racks, and the map's author must know when a walkway leads nowhere
or an amenity cannot be reached.

## Decision

- **Walkways and amenities are zones**, drawn like any other: of type
  `walkway`, and of type `amenity` with what it is for (`amenity: toilet`,
  `coffee`, `break_area`, `exit`, `muster_point`, or any other name). A floor
  with walkways is walkable on them and its amenities only; one without is
  walkable wherever it has floor. Walkways raise no zone events (crossing one
  is not news).
- **Obstacles are what the scene draws below head height**: extrusions
  starting under 1.8 m (walls, racks, benches, sills), kept 0.4 m away from.
  Doors, gates and sectional doors let people through the walls they cut;
  windows do not.
- **A grid, A\*, pulled straight**: the walkable area is laid on 0.25 m cells;
  a route is an A\* search in eight directions that never cuts a corner, then
  pulled straight wherever the way is clear, so people walk in straight lines
  and turn at corners. Starts and ends off the area within 5 m are taken to
  its nearest cell.
- **Checks**: before publishing, a floor with walkways or amenities is checked
  for walkable parts nothing connects (`walkways-apart`) and amenities people
  cannot get into or reach (`amenity-unreachable`).
- The grid is built from the published floor scene, and cached by its map's
  version by the navigation service that serves routes.
- **Privacy zones** (`people: hidden`, a toilet): a person in one is kept
  without a position (so no view shows or counts them), nothing of them is
  recorded (a removal for the replays until they come out), and entering or
  leaving it raises no event; the zone engine still knows, to tell when they
  are out.
- **Evacuations** (`evacuation:call`): every siren sounds the evacuation tone,
  simulated people walk to their nearest muster point, and the roll call
  counts, by the places of the time clocks, who was present (clocked in when
  it was called), who arrived at a muster point and who is missing; names only
  with `persons:full`.

## Alternatives considered

- **A navigation mesh** (polygons and portals): smaller and exact, but its
  building and funnelling are much more code for the same routes at a
  shop-floor's scale.
- **A graph of walkway centre lines**: simple, but people would walk on
  lines, not areas, and every walkway would need its line drawn.
- **Walkways as a layer of their own**: zones already have types, names,
  places and the editor; one more concept for the same drawing.

## Consequences

- A floor of 300 m by 200 m is about a million cells: built in a second or two
  and cached; routes are searched in milliseconds on shop-floor distances.
- Obstacles not drawn as extrusions (fixtures placed as models) are not
  avoided; a bench that matters is drawn as a rack or a wall, or its fixture's
  model gets a footprint later.

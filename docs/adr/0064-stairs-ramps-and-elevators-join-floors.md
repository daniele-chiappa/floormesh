# 0064. Stairs, ramps and elevators: drawn once, on the floor they start from

- **Status:** accepted
- **Date:** 2026-10-24

## Context

A site's floors were islands. A building had storeys, slabs and ceilings
([ADR-0062](0062-buildings-walls-and-rooms.md), [ADR-0063](0063-walls-cut-down-in-the-vertex-shader.md)),
but nothing joined one floor to another: walking routes, evacuations and simulated people
stayed on their floor, and the only thing that crossed floors was a cable's riser. Each floor
was built on its own: a generator knew only its floor, and a building of the same id on
another floor was another building. Floors could have holes, and the 3D client drew a slab or
a ceiling with them, but a building's floor is worked out from its walls, outside ring only,
so a hole drawn in it by hand would go the next time its rooms were worked out.

## Decision

**A stairs, a ramp or an elevator is one feature, in the sketch of the floor it starts
from.** It names the floor it reaches (`to`), the next floor up when it does not say. An
elevator also names the floors it serves (`serves`), every floor it reaches unless it says:
one it passes by is gone through without a door. Stairs and ramps are drawn by their walking
line, `width` wide (1.2 m for stairs and 1.5 m for ramps unless they say), on its axis or to
its `left` or `right` (`side`, as a wall's). An elevator is drawn by its shaft's outline. The
generators `stairs`, `ramp` and `elevator` draw the area each takes up on the floor it starts
from, with `to`, `floors` (the floors it joins, from its own up) and an elevator's `serves`.

**The build reads every floor's sketch first.** Before any floor is generated, the build
gathers the stairs, ramps and elevators of every floor's sketch, with the floors they join,
and gives each floor those that reach it. A floor's preview built alone reads the other
floors' sketches for the same reason. Only sketches are read: stairs from a drawing stay on
their floor.

**The floors they go through are cut in the build, never in the sketch.** On every floor
above the one it starts from, up to the one it reaches:

- every floor (a building's, or a floor drawn on its own) is cut where it goes through, the
  larger piece keeping its id;
- a `void` lies there: its outline, nothing to stand on, which the checks count as floor so
  that the rooms across it are on the floor.

Every floor it goes on above (the one it starts from, and those it goes through but does not
end at) has its building's ceiling cut there, and the false ceiling of its rooms: the
outlines left are the primitive's `ceiling_parts`, which a client draws instead of the
floor's own outline. A building's floor cut from below keeps its ceiling whole in
`ceiling_parts`. The hole is the whole area the stairs or the shaft take up.

**Stairs' steps come from their walking line.** Along the stairs' axis, each corner is a
landing as deep as the corner needs (the square the width makes, at a right angle), and a
segment too short for a tread once its landings are taken is a landing all along, the
middle of a U: straight stairs, L, U and flights round a well are drawn alike. The fewest
risers no higher than `riser_max` (0.18 m) climb the rise; the treads, all of one depth,
share the flights' length while twice a riser and a tread make 0.60 to 0.66 m (Blondel's
rule). A longer line takes a riser more; a shorter one is too steep, and the checks say so
with the length of line that would fit (`stairs-steep`). A flight of more than 15 risers
in a row is told too (`stairs-long`), many codes asking for a landing. The server and the
editor's engine work them out alike (`contracts/editing/stairs.json`).

**Ramps climb at one slope**, along the same axis: their corners, and segments too short to
slope, are level landings. Steeper than `max_slope` (8 % for people, a vehicles' ramp saying
its own) they are told (`ramp-steep`).

**An elevator's shaft has its walls and landing doors on every floor**: walls inside its
outline (0.2 m), as high as the storey, walls as the others are; on every floor it serves a
landing door, two leaves sliding apart in the middle of a side of the outline, numbered from
its first point (`door`, `doors` floor by floor, as text since a sketch's properties are
plain), cutting the wall as a door does. The build adds them on every floor the shaft joins,
before the doors cut the walls.

**In 2D they are drawn as plans show them**, cut 1.2 m above the floor: stairs' risers up to
the cut, a break line and an arrow from a dot at their foot on the floor they start from;
the risers above the cut and the arrow on to the top over their void on the floor they
reach, which says what that needs. A ramp has an arrow along its axis, a shaft a cross on
every floor. The client draws the symbol from what the build says; there are no labels.

**In 3D they are drawn from the same numbers**: stairs' steps, risers and treads, on a
sloping slab between two steel stringers, a handrail on posts each side of every flight; a
ramp a sloping slab with handrails for people or kerbs for vehicles; landings as slabs. A
floor's stairs and ramps are merged by layer, kind and material, as its walls are, and stay
whole when the walls go down: with the floors below shown, the stairs are seen climbing
through the hole from the floor above. An elevator's shaft needs nothing of its own: its walls
are the floor's walls, cut down as they are, and its landing doors are doors, two leaves a
seam apart; its pit is dark on the floor it starts from.

**The editor draws stairs with a tool of their own** (`S`), by their walking line as the
Wall tool draws a wall: the editor's engine works their steps out as the line is drawn,
with the same code as its preview, and says when the line is too short for the floor
they climb to. The line snaps to the walls' faces as built. A ramp is drawn with the same
tool. A shaft is an outline whose panel picks its floors and doors' sides, a click on a
side. What the build puts on the floors above (voids, a shaft's walls and doors) says the
floor it is drawn on (`from`): the editor of those floors shows it as it shows the
drawings, whatever its id, and opens the floor it is drawn on to edit it.

**An elevator's car is an entity of kind `elevator`**, its shaft's id in `attributes.elevator`,
reported on any floor the shaft joins, `z` above it, with how open its doors are (`doors`, 0
to 1). The server places it as it takes it in: on the highest floor the shaft serves at or
below it, the rest in `z`, in the middle of the shaft, facing out of the landing door there.
A connector need not know the floors' elevations, nor where the shaft is: a lift controller
knows its height. The server adds what drawing it takes (`car`): its size, the shaft's inside
less its walls; its footprint on the map; its door's width, the landing door's; how far each
leaf has slid; and the floor it is level with, within 2 cm. The landing door of that floor is
as open as the car's doors, the others stay closed: landing doors are live openings as the
other doors are (ADR-0022), with their status and events, driven by the car unless devices
of their own are linked to them. A landing door's id says its floor (`lift:door:F1`): the
entities of openings have their primitives' ids, unique on a floor alone, and two floors with
an opening of the same id are told (`opening-id-taken`), only the first being live. The
`elevator` widget draws the car as big as the server says, its door's two leaves sliding
apart; in 2D a rectangle, an arrow the way it goes. The simulator calls cars from stop to
stop (`elevators`).

**Checks and agents.** In a map whose floors they join, the checks tell a floor none of
them joins to the ground floor, the one at the elevation nearest 0
(`floor-unreachable`), and one with no way out on foot, by elevator only
(`floor-no-way-out`): warnings, worked out from the floors they join, not from the
walking routes. Agents draw them with `edit_features` (presets `stairs`, `ramps`,
`elevators`), which refuses what the build would ignore, or with `make_stairs`, which
works a stairs' or a ramp's line out from where it starts and which way it climbs, so that
the steps come out right; `render_floor` draws stairs' risers and their arrow up, a ramp's
arrow and a shaft's cross, without the plans' cut.

**From the drawings.** A plan's elements convert to them, in the editor and through
`convert_drawing` alike (ADR-0057, the same cases in `contracts/editing/convert.json`): stairs
or a ramp on a line, their walking line; stairs or a ramp filling an outline that is a
rectangle, 90 % of its smallest rectangle at least, as CAD draws a stairwell: one flight
along it, as wide as it, or two flights side by side, 10 cm apart, a landing at the far end
as deep as they are wide; an elevator's shaft from an outline as it is. Which end they climb
from cannot be read from an outline: from its first corner, or the corner nearest the point
an agent gives (`foot`), and **Reverse** turns stairs round in the editor. Telling stairs from
other outlines in a plan, by their treads' lines, is left out: a plan's stairs are many
parallel lines, and its other rectangles too.

**What reaches no floor stays on its own**, saying why (`unreached`), which the checks tell
(`vertical-floor-missing`); where one steps on and off stairs and ramps (`step_on`, and
`step_off` on the floor they reach) must be on the floor and clear (`landing-blocked`), and
where one waits at a landing door too (`elevator-no-door`).

The pipeline's revision went to 11, then to 12 with the landing doors' ids: maps built
before are built again once.

## Alternatives considered

- **A feature on each floor, tied by an id**: the same stairs in two places, which part as
  soon as one is moved.
- **Holes drawn by hand on the floor above**: the same, and the rooms worked out from the
  walls would lose them.
- **Drawn on either floor**, going down from the one above: the same stairs could be drawn
  twice, once from each end.
- **The hole only where headroom needs it** (the slab over the first steps kept): closer to a
  real building, but the hole would depend on the storey and the slab, harder to read in 2D.
- **Treads of a fixed depth**, what the line has over a landing at the top: the stairs would
  not fill the hole they make, and a line drawn by hand rarely has the right length.
- **Flights and landings by the number of segments** (one straight, two an L, three a U):
  flights round a well, or a landing at the foot, would need more words.
- **Landing doors' sides by the compass** (`south`): a shaft turned on the site would have
  none quite to the south; a side's number is the same however the shaft is turned.
- **The whole stairs on the floor they start from**, as in a section: the floor above would
  show a hole with nothing in it, and the risers above the cut would hide what is under them.
- **Stairs as solid blocks down to the floor**: the simplest, but a wall under every flight;
  and **open steel stairs** (treads without risers), lighter, but further from most
  buildings' stairs.
- **No walls for shafts**, left to whoever draws the map: most shafts would be drawn
  without them, and their doors would stand in nothing.
- **A generator that sees the whole site**: a big change to every generator for three of
  them; gathering beforehand keeps generators as they are.
- **A car reporting the floor it is at**: every connector would have to know the floors'
  elevations and where the shaft stands; and a car moving between floors would change
  floor as each connector sees fit.
- **Landing doors with devices only**: most installations have none the plant can read; the
  car's doors say what the landing doors do, and devices linked to one still win.
- **The leaves slid by an expression** (`doors * door / 2`): the expression language has no
  arithmetic, and the door's width is the shaft's; the server says how far they slide.

## Consequences

- Maps without stairs, ramps or elevators are built as before: the same primitives for every
  published map and for a real plant's drafts.
- A change to the stairs drawn on one floor changes the floors above. The whole build already
  depends on every file. A floor's preview built alone now reads every floor's sketch, so a
  stairs moved on one floor changes the previews of the floors above.
- A storey of 3.5 m climbed in one straight flight has 20 risers in a row, and is told
  (`stairs-long`).
- Routes between floors are ADR-0065's.
- A published map's landing doors become entities of new ids once it is built again
  (`lift:door` was every floor's): the history of the old ones stays under their ids.
- A car's connector reports what a lift controller knows; its `x` and `y` matter little,
  the server putting it in its shaft.
- A floor's stairs and ramps are a few meshes, but a shaft's landing doors, its walls and
  the voids are objects of their own: on the buildings bench, 20 stairs and 4 elevators on
  three floors are 113 objects more, about 2.5 ms a frame
  ([performance.md](../performance.md)). Merging them, as the walls are, is left for later.
- Landing doors are entities with labels, so a view in 3D checks them against the walls
  between them and the camera: those checks follow the walls' lines in plan, not their
  triangles, which took 9 ms a label on three floors of the bench.

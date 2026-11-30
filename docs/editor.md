# Map editor

The map editor draws on a floor of a map's draft, in the browser: zones,
walls, racks, floors, markings and objects from the widget library. It never
changes the uploaded drawings. What you draw is the floor's **sketch**, a
GeoJSON document in site metres that the map pipeline builds like any other
source ([ADR-0016](adr/0016-non-destructive-editor.md)). Drafts, previews,
publishing and rollback work as they do for drawings: viewers see nothing
until the draft is published.

Open it from a map's page (**Open in the editor** beside a floor, with `write` access), from
**Drafts in progress** on the home page, or create a map with **New map** → **Draw it**,
which opens it on the new map's ground floor.

## The screen

- **Toolbar**, in groups: the floor, a menu of the draft's floors to open another one
  (this one's changes saved first) or to add one (**Add a floor**, as on the map's page:
  the editor then opens on it); the **view** (2D or 3D, walls in 3D, the other floors as
  ghosts, **Drawing up** or **North up** when the site knows its north); the **tools**, and
  next to those that draw shapes (rectangle, polygon, line, object), **Draw as**, with the
  kinds of shape that tool draws; **editing** (undo and redo, snapping, every wall's
  dimensions, the grid, copying the selection to another floor); the save status and the
  **draft** (**Save**, **Preview**, the server's build of the floor, the **Agent** where the
  instance runs it, and **Publish**). Under it, a line says how the tool chosen is used.
- **Left**: the sketch's layers (show, lock; with nothing drawn yet, where to start),
  the drawings (how opaque, each file and each layer shown or not, snap to
  them), elements hidden from the drawings, and the widget library.
- **Map**: the drawings, read only, with the sketch drawn on top, and a compass
  when the site knows its north.
- **Right**: the selection's properties, or the picked drawing element, and
  the draft's check.

The toolbar, the panels and their messages speak the person's language, English or Italian
([ADR-0074](adr/0074-the-interface-in-more-languages.md)); what the server says (a build's
warnings, the check's issues) stays in English.

## Drawing

Choose a tool, then what it draws as (**Draw as**, next to the tools that draw shapes):

| Draw as                                | Shapes                       | Becomes                                                           |
| -------------------------------------- | ---------------------------- | ----------------------------------------------------------------- |
| Floor                                  | areas                        | the floor, drawn below everything                                 |
| Walls                                  | lines, outlines              | walls `thickness` wide and `height` high                          |
| Racks                                  | areas, centre lines          | racks of `levels` levels                                          |
| Zone: danger, …                        | areas                        | zones of that type, for `zone.entered` and `zone.exited`          |
| Fixtures                               | points                       | objects of the widget library, placed with a rotation and a scale |
| Cable trays                            | lines                        | trays `width` wide hung at `base_z` (3 m), which cables run in    |
| Doors, Gates, Sectional doors, Windows | lines (jamb to jamb), points | openings that cut their wall ([below](#doors-gates-and-windows))  |
| Stairs, Ramps                          | walking lines                | stairs or a ramp to the next floor up ([maps.md](maps.md#stairs-ramps-and-elevators)) |
| Elevators                              | outlines                     | a shaft through the floors above                                  |
| Lines and markings                     | lines, outlines              | lines as drawn                                                    |

| Tool (key)        | Use                                                                                                                                                |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| Select (`V`)      | Click to select, Shift-click to add; drag to move; drag from empty space for a box (left to right: what is inside, right to left: what it touches) |
| Rectangle (`R`)   | Drag, or click two corners                                                                                                                         |
| Polygon (`P`)     | Click the vertices; close on the first one, with a double click or `Enter`                                                                         |
| Line (`L`)        | The same, open: finish with a double click or `Enter`                                                                                              |
| Wall (`W`)        | Walls with a thickness, a side and a height; closed round, a building ([below](#walls-and-buildings))                                              |
| Stairs (`S`)      | Stairs or a ramp by their walking line, their steps or slope worked out as it is drawn ([below](#stairs-ramps-and-elevators))                       |
| Object (`O`)      | Click to place the widget chosen in the library                                                                                                    |
| Fill area (`F`)   | Click inside a space closed by walls or lines: its outline, kept as a zone or a floor ([below](#filling-an-area))                                  |
| Measure (`M`)     | Click points: lengths, their total and the area they enclose; nothing is drawn                                                                     |

Walls of a building, and walls marked **Meets the walls it touches**, meet one another as
they are drawn, as the draft will build them ([maps.md](maps.md#walls-that-meet)): their
faces joined at each corner, crossing and T, the taller (then the thicker) wall owning the
corner. Walls drawn on one another overlap in the editor until the draft is built.

A selected shape shows its vertices: drag one to move it, drag the small
square in the middle of an edge to add one, Alt-click to remove one. The round
handle above the selection rotates it (in 15° steps with Shift). `Delete`
removes the selection. Drag a widget from the library onto the map to place
it as a fixture.

**Snapping** (`G` to turn it off, Alt to ignore it while held): vertices, then
where two edges cross, then edge midpoints, then the foot of the perpendicular
from the previous point to an edge, then 45° directions from the previous point
(with Shift), then points on edges, then alignment with vertices elsewhere, then
the grid. The marker says which: a diamond on a vertex or a midpoint, × where
edges cross, ⟂ for a perpendicular, + for the rest. Shapes snap to the drawings
too, and to where the sketch crosses them, unless you turn that off. Measures
(lengths, areas, angles) are in metres, to the centimetre.

**Measuring**: **Measure** (`M`) takes points as drawing does, snapped the same
way, and draws nothing. Each segment shows its length, the one being drawn its
direction too, the path its total, and three points or more the area they
enclose. A double click or `Enter` ends a measure, which stays until the next
click; a click on the first point closes it; `Escape` clears it.

**The drawings**, on the left: **Opacity** fades them to trace over them (the
sketch keeps its colours), and each file of the floor can be hidden whole, as
each layer can; what is hidden is not snapped to. This browser remembers the
opacity for each map.

**North up**: when the site knows its north ([maps.md](maps.md)), the editor
turns as views do, kept by this browser for each map, and shows a compass.
Shapes keep to the drawing's axes, which are the site's: rectangles, Shift's
directions, the grid, alignment and selection boxes are square to the drawing,
not to the screen.

**Properties** depend on what a shape becomes: a zone's type, a wall's height,
thickness and base (above the floor, for a wall on a mezzanine), what stands on its line
(its axis, or a face with the wall on one side) and whether it reaches the floor above, a
rack's levels, level height and base, a fixture's widget, rotation, scale and height, a
building's number, a room's use and number ([maps.md](maps.md#buildings-and-rooms)).
Every shape has a name and an **id**. Views filter zones by id, and zone ids
are unique across published maps, so give zones ids that mean something. The ids the
editor gives new shapes never take one of the floor's drawings, nor a zone's of another
published map, which publishing would refuse.

**Places** ([maps.md](maps.md#places)): a zone's **Place level** (`department`,
`work_centre`, `work_unit`, or a label of your own) makes it a place, and **In
the place** names its parent when the place around it is not the one. The
**Places** list under the properties shows the floor's tree as the server
last built the draft; a click selects the zone. The check warns about a zone
reaching outside the place it names.

`Ctrl+Z` undoes and `Ctrl+Y` (or `Ctrl+Shift+Z`) redoes everything, property
edits included.

### Walls and buildings

**Wall** (`W`) draws walls as the plan has them ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)).
Before the first point, its panel says what the wall is: its **thickness**, whether it keeps
the **same thickness all along**, where it stands **on the line** (inside it, with its outer
face on the line; centred; or outside it, with its inner face on the line) and its
**height**, or **up to the floor above** (the floor's height in the map). The panel keeps
what was last used in this browser; the first time, up to the floor above.

- **Types**: the panel's **Type** gives the wall a kind (*Masonry 30 cm*, *Drywall 10 cm*,
  *Fence 2 m*, *Glass wall*, *Sandwich panel 10 cm*, *Concrete 20 cm*, *Exposed brick
  25 cm*, and the map's own) and takes its thickness, side and height. A wall then says
  its type and only what differs from it: changing the type later changes its walls.
  **Save as a type of this map** keeps the panel's values as a new kind of wall of the map
  (saved with the draft), with its **opacity** (glass less than 1) and how views cut its
  walls down in 3D (**In views**: as the view says, never, or always low when walls are
  cut); a map's own type can be updated or deleted there. A wall's type, for exposed
  bricks the face they show on (both, its inside or its outside one, for a building's
  wall), and whether it is **never cut down** or **always low when walls are cut** (yes,
  no, or as its type says) are in its properties.
- **Heights by segment**: a selected wall of several segments lists them in its properties,
  in the order drawn, with their lengths; a height typed there is that segment's own
  (`heights`), a blank one the wall's (iteration 19). A point added in a segment leaves both
  halves its height; a point taken away between two segments leaves the taller's; a wall
  cut in two keeps each segment's height on its side.
- Click the wall's points. `Enter` ends an open wall; a double click, or a click on the
  first point, closes a wall of three points or more. `Backspace` takes the last point
  back, `Escape` gives the wall up, and `Tab` turns it to the other side of its line.
- **Arcs**: `A` makes the next segments arcs, each leaving along the end of the segment
  before (as a CAD polyline's arcs) and ending where you click; `A` again goes straight.
  A selected wall's segment bends with `Alt` dragging the square at its middle, and
  straightens back when dragged onto its chord. Doors and windows go on straight segments
  only.
- Without the same thickness all along, each segment's end asks the next one's in a field
  by the point, the last one's in it: type it and `Enter`, or `Enter` to keep it. A
  thickness change starts another wall at that point, and the walls meet there.
- Until a wall is closed, which side is its inside is the way it turns: counter-clockwise
  while it is straight. Closed, it is the inside of the ring.
- **Closed round, a wall makes a building**, out of any building: the building's floor up
  to the walls' outer face, numbered 1, 2... on the floor, and the walls say they are its.
  A building has no name until it is given one: the editor calls it *Building 1* in the
  person's language. Closed inside a building, a wall is that building's (rooms, not another
  building). An open wall that starts or ends on a building's wall, or lies in a building,
  is that building's; else it stands on its own and meets the walls it touches.
- One gesture is one undo: the building and its walls go together.
- The line under the toolbar says so: a new building at once, then, when the server has
  worked them out, its number and its rooms', building and rooms outlined for a moment.
  Select the building whole with `B` to change its number.
- **Typed lengths**: with a point placed, type the next segment's length in metres (a comma
  or a point for decimals) and `Enter`: the segment goes that long towards the pointer.
  After `<`, an angle turns it from the segment before, left when positive: `5,20<90`
  makes a left turn of 5.20 m, `3<-90` a right one; the first segment's angle is from the
  drawing's axis. What is typed shows by the pointer; `Backspace` edits it, `Escape` drops
  it. `Shift` keeps directions to steps of 45°, as elsewhere.

**Editing walls** that meet:

- Moving a wall, a corner of it or its dimension takes along the corners of the walls and
  buildings that were there: moving one wall of a room stretches its neighbours.
- A wall standing at a T on another one stays on it: moved with it, where it was along it;
  its end, dragged, slides along the wall it stands on (`Alt` lets it go).
- `Alt`-click on a selected wall's line cuts it there in two walls that meet (on an arc,
  two arcs); a closed wall opens there. To take a piece out, cut it at both ends and
  delete it. (`Alt`-click on a corner still takes the corner out.)
- **Make a building**, in the properties of walls of no building (drawn as lines,
  converted from a drawing or its double lines) that close a ring (one closed wall, or
  lines whose ends meet in one loop), makes them a building: its floor along their outer
  faces, the walls its own.

**Rooms** come by themselves: after each change to a building's walls, or to the room
separations (lines drawn as *Room separations*, where an open space has areas but no wall),
the backend works its rooms out again from the walls as the editor has them, unsaved
changes too, and the editor adds them to that change: one undo takes the walls and their
rooms back. The rooms that stay keep their names, numbers, uses and false ceilings; new
ones are numbered after the building's last (*1.04*), in reading order (from the top of the
plan down, then from left to right), and a space under 0.5 m² is no room.
While a wall is dragged nothing is asked; a room worked out after other changes is an undo
step of its own (*Rooms*). When the walls no longer close a ring, the building's rooms go.

A room shows its number and name (*1.02 Offices*) where it has the most room, while it is
wide enough on screen to hold them. A click inside a room selects the room: its use, number
and name are in its properties, with its area and perimeter, and its *False ceiling*: metres
above its floor, under the building's ceiling, drawn in 3D seen from inside the room.
Changing the building's number numbers its rooms after it again, in the same undo.

**A building moved as one**: `B` (or *Select the building* in the properties of any of its
parts) selects the building with what goes with it: its walls, rooms and areas outside its
walls, the doors and windows on its walls, and what stands wholly inside it (racks,
locations, objects, zones). What lies across its outline stays, as do the walls of the
buildings it touches: they meet again where they still touch.

- Drag it: it snaps as any selection. While dragging, type a distance (`10`, or `10<90`
  for 10 m at 90° from the drawing's axis) and `Enter`: it goes that far from where the drag
  began, to a tenth of a millimetre, and the pointer moves it no more.
- `,` and `.` turn the selection a quarter, to the left and to the right, about the
  building's middle (as in The Sims); a selection without a building turns about its own.
- *Move and turn*, in the building's properties, turns it by the degrees given
  (counter-clockwise) about its middle, then moves it by `x` and `y`.

Its rooms keep their ids, names and numbers. Agents move a building with `move_building`.

**A zone of their union**: select rooms, floors, buildings or zones (of one building or
several) and, in their properties, give the zones' **use** (`agv`, `walkway` for people,
`robot`, any type), a **name** and how thick a wall between them may be bridged (0.5 m):
*Make a zone of their union* adds a copy as zones of that use, in one undo, selected. Pieces
that stay apart make a zone each. The zones do not follow the areas afterwards.

**Areas outside the walls**: draw a courtyard, a yard or a dock as an *Outdoor area*, a
lawn as a *Lawn* (green, with grass on it). Their properties give their **use**, which
colours them, a **colour** of their own, and the **building** they go with.

**Dimensions**: the segments of the wall being drawn show their lengths, as do the selected
walls'; **Dimensions** in the toolbar shows every wall's (up to 400 at once), and this
browser remembers it. Click a wall's dimension to type another length: the segment's end
moves along it (the end it was drawn towards), and the walls and buildings with a corner
there move with it, in one undo. An arc's dimension is its length along it, not typed.
With **Door or window**, dimensions take no clicks: a click over a wall places the opening
where the pointer is, a dimension's label in the way or not.

### Stairs, ramps and elevators

**Stairs** (`S`) draws stairs, or a ramp, by their walking line, from their foot up, on the
floor they start from ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md),
[maps.md](maps.md#stairs-ramps-and-elevators)). A click adds a point, `Enter` or a double
click ends them, `Backspace` takes the last point back and `Escape` gives them up; a length
typed (`3,5`, or `3,5<90` turned from the segment before) and `Enter` place the next point.
`Tab` moves the line from the stairs' axis to their right edge (the stairs to its left), to
their left edge, and back. Besides what every tool snaps to, the line snaps to the walls'
faces as built, so that stairs drawn by an edge stand against a wall.

While they are drawn, their area is shown and a label at the pointer counts their steps as
the draft will build them: how many risers, how high and how deep the treads are, in red
when the line is too short for the floor they climb to (with the length it needs) or there
is no floor above. The panel sets their width (1.2 m), where the line is, their highest
riser (0.18 m) and the floor they reach (the next one up), and counts the same. Stairs end
as one step to undo, selected, and the tool stays for the next; they say only what differs
from those defaults. In the editor's preview they are drawn as they are built, their
symbol in 2D and their steps in 3D.

A **ramp** is chosen in the same panel (**What**): 1.5 m wide unless it says, for people (8 %
at most, with handrails) or for vehicles, with its steepest slope (kerbs instead). The label
says its slope and how many sloped runs it has, in red with the length of line it needs
when it is too steep.

An **elevator's shaft** is drawn as an outline (the **Elevators** preset, with the Rectangle
or Polygon tool). Selected, its sides are numbered on the plan from the outline's first
point, and its panel sets the floor it reaches, the floors it serves (two at least; all it
goes through unless it says) and the side of its landing door: one for every floor, and the
floors where it differs, a side or none. **Pick** and a click on a side of the shaft choose
it; `Escape` gives it up. The preview draws its walls inside it and its landing door, as the
draft will build them. **For** says who it carries (people and goods, people, or goods: then
vehicles), and **Capacity** how many people (left empty: one each 0.2 m² of its car's floor,
the number shown).

Once the draft is built, the panel of a selected shaft, stairs or ramp says **who takes it**,
each profile of the map ([ADR-0066](adr/0066-movement-profiles.md)) with ✓, or ✗ and why: it
takes no stairs (a wheelchair, every vehicle), a ramp too steep or too narrow for it, an
elevator for people only (a vehicle) or for goods only (a person), its car too small for it or
a landing door too narrow, on any floor the elevator serves. A ramp's panel also says its
slope, as built. It is what journeys go by, as the floor was last built.

On the floors stairs, a ramp or a shaft reach, what the build puts there is shown as the
drawings are: the hole and the stairs' upper part, a shaft's walls and doors. They cannot be
edited there: a click on one says where it is drawn, and **Edit on** opens that floor's
editor with it selected.

### Doors, gates and windows

**Door or window** (`D`) places openings on walls with a click
([ADR-0062](adr/0062-buildings-walls-and-rooms.md)). Its bar says what (a door, a gate, a
sectional door, a window) and how wide, with its kind's standard widths. Over a wall's
straight segment the opening follows the pointer along the wall's axis, within the segment,
showing its distances from the segment's corners; it opens towards the side of the wall the
pointer is on (`Tab` turns it), hinged on the left (`H`: on the right). Type a distance,
from the nearer corner to the opening's nearer side, and `Enter` to place it there. The
opening names its wall:

- dragged, it slides along its wall, within its segment (`Alt` lets it go); a jamb dragged
  makes it wider or narrower at its kind's standard widths (`Alt`: any);
- selected, it shows its distances from the corners: click one to type another;
- when the wall moves, stretches or turns, the opening stays where it was along it; cut in
  two, it stays on the part it stands on; deleted, its openings go with it, in one undo;
- in 3D, it goes on the wall face under the pointer, and its head and sill have handles
  ([In 3D](#in-3d)).

Draw an opening with the line tool from one jamb to the other, left to right
as seen from its front: it snaps onto the wall's line, and swinging leaves
open towards its front, on the right of the line. **Flip** in the properties
turns it round. Its jambs are its vertices: drag them to make it wider. A
point placed with its width and rotation works too (a door block of a CAD
drawing becomes one). Its properties are its height, sill, leaves, hinges,
how it opens (swing, slide, roll, tilt, fold like an accordion, slide into the wall),
its panels (a folding or sectional door's) or panes (a window's), the time a command has,
and its **devices**: the entity of its opening contact, its actuator and what
commands it, suggested among the live entities of the views of the map
([maps.md](maps.md#doors-gates-and-windows)). The preview draws it; the wall
is cut when the draft is built.

### Walkways, amenities and privacy zones

Walkways and amenities are zones ([maps.md](maps.md#walkways-and-amenities)):
**Zone: walkway** and **Zone: amenity** in **Draw as**, and the zone's
**Amenity** (toilet, coffee, break area, exit, muster point) in its
properties; **People inside: hidden** makes a privacy zone
([maps.md](maps.md#privacy-zones)).

**Walking routes** on the right, once the draft is built, tries a route: **Try
a route**, then click where it starts and where it ends. On a map of several
floors, **Ends on** chooses the floor of the second click (the same coordinates
as this floor's; changed once a route is drawn, the route ends at the same point of
that floor), and **No stairs** and **No elevators** leave those out
([ADR-0065](adr/0065-journeys-between-floors.md)). **As** tries it as someone or something
of a profile of the map ([ADR-0066](adr/0066-movement-profiles.md)): a person (the default),
a wheelchair, or one of the map's vehicles, which goes on its lanes, never by stairs, by the
ramps and elevators it takes. A vehicle's route has the band it takes going by under its line
(its width and its margin on each side), and its legs drive (**Drive 12.0 m on F0**).
The draft is saved first, and the way people would walk is worked out on it, by
the stairs, ramps and elevators between floors: it is drawn, its legs on this
floor plain and those on other floors faded, with its length, how long it takes
and how many times it changes floor, and its legs listed (**Walk 10.4 m on F1**,
**Stairs st1 down to F0**, each with its time). In 3D the line climbs the stairs
and the ramps, and goes up and down the elevators' shafts. It also says whether
this floor's walkable area is all connected, and lists its amenities. The
**Check** warns about walkways nothing connects and amenities out of reach.

## In 3D

**2D / 3D** in the toolbar switches the editor without reloading: the same
sketch, the same tools and one undo history, whichever mode an edit was made
in ([ADR-0020](adr/0020-3d-editor.md)). Drag from empty space to orbit,
right-drag to pan, scroll to zoom.

- **Walls**: as in a view ([engine-3d.md](engine-3d.md#in-the-web-client)), they stand
  whole (**high**), go down where the camera looks into a building (**cut**) or all go
  down to a plinth of 0.3 m (**low**). The editor opens with them cut, until this browser
  picks otherwise for the map. The walls selected stand whole, their lintels and sills
  with them, to see what is edited, and with the **Opening** tool the wall under the
  pointer and the one the opening would go on; a click on a plinth selects its wall, and
  a click over it reaches what is behind.

- **Selecting**: a click selects what is in front, a wall's face or a fixture
  on it. Drawing, moving, rotating and editing vertices work on the floor's
  plane, as in 2D.
- **Faces**: over a selected wall, the face under the pointer lights up (iteration 19):
  its top, its face on the left or the right of its line as drawn, or an end, along the
  whole segment it is on, as it is drawn (mitred corners, an arc's chords).
- **Pulling a wall's top**: drag a selected wall's top up or down to give its segment a
  height of its own (`heights`), by 5 cm; with `Shift`, the whole wall's one height
  (`height`; its segments' own heights and `to_storey` go). Within a few pixels the top is
  caught by the floor above, the wall's height, its other segments' tops and those of the
  walls it meets, shown by a dashed guide and named by the label; `Alt` (or snapping off,
  `G`) leaves it free. Type a height while dragging (`2,40`) and `Enter` to take it;
  `Escape` gives the pull up. A segment pulled to the wall's height follows the wall
  again. One pull is one step to undo.
- **Pulling a wall's side**: drag a selected wall's left or right face to move its segment
  parallel to itself, by 5 cm: the segments beside it keep their direction and grow or
  shrink, the walls meeting it follow (corners, and ends at a T, which stay across from
  where they were), its doors and windows stay on it. With `Alt` the wall gets thicker or
  thinner (by 1 cm) on that face, the other face standing. Within a few pixels the face is
  caught where it was and by the faces of the walls parallel to it; `Shift` (or snapping
  off) leaves it free. A distance typed (`1,20`, or `-0,5` inwards), or with `Alt` a
  thickness, and `Enter` takes it. Arcs are not moved this way.
- **Pulling a wall's end**: drag an open wall's end face to draw the wall out or back
  along its segment, by 5 cm, caught where it meets other walls (their faces and lines);
  type its segment's length and `Enter`.
- **The whole wall**: with `Ctrl` (or `Cmd`), dragging a selected wall moves it on the floor
  as in 2D, its faces left as they are.
- **Doors and windows** (`D`): over a wall's face the opening follows the point of the
  face under the pointer, at whatever height, and opens towards that face; a cut wall
  rises whole when the pointer is on it. A selected door, gate or window has a handle at
  its head (`height`, from its sill) and a window, or an opening with a sill, one at its
  sill: dragged, the sill leaves the head where it is (the opening's `height` takes the
  difference). By 5 cm, caught within a few pixels by its wall's top and the heads of the
  other openings on the wall, the sill by the floor and the other windows' sills; `Alt`
  (or snapping off) leaves it free. Neither goes above the wall's top there.
- **Heights**: the selection has handles, a ball on a stem with its value.
  Drag them up or down: a wall's top (`height`, where the wall is built: its type's
  height, or the floor above, which a wall dragged from it no longer follows) and base
  (`base_z`), a rack's
  top (a level at a time) and base, a fixture's height (its handle stands
  0.5 m above it, so that the fixture itself can still be dragged). Values
  are rounded to 5 cm, and the properties panel follows.
- **Walls and ceilings**: an object placed on a wall sticks to its face at the
  height clicked and faces the room (`mount: wall`, `z`, `rotation` from the
  wall's direction); placed under a ceiling, it hangs from it. Dragged, a
  mounted object stays on the surfaces under the pointer and turns with them.
- **Other floors**: **Other floors** shows the map's other floors as
  translucent ghosts at their elevation, those below the floor edited or all of them;
  their walls go down as the floor's do. With a selection, **Copy to floor**
  copies it into another floor's sketch (ids get the floor as a suffix), for
  columns and stairwells that line up.
- **Entities placed by hand** are dragged in a live map's 3D view as in 2D,
  with the same permissions and constraints ([manual-entities.md](manual-entities.md)).

## Correcting the drawings

Click an element of the drawings, where the sketch has nothing. Shift adds an
element or takes it away, and a box drawn over no shape of the sketch picks the
elements in it (left to right: those wholly inside; right to left: those it
touches). A box crosses every layer: **only these** next to a layer keeps that
layer's elements alone. Then:

- **Hide** adds them to the floor's `suppress` list in the manifest;
- **Convert to sketch** copies them into the sketch with their id, layer and
  meaning (a zone's type and name, a wall's footprint and height, a pillar's
  kind `column`, a rack's levels), then hides the originals, so that they can be
  edited;
- **Convert to** makes them something else, what their shape allows:
  - **walls**, from a line or an outline, with a thickness and a height, and
    where they stand: their axis on the line, or one of their faces, the wall to
    the left or the right of a line, inside or outside an outline (a wall of
    20 cm with its outer face on the plan's line has its axis 10 cm in);
  - **a zone** of a type, or **the floor**, from a closed outline (a polyline
    whose ends meet counts);
  - **racks**, from footprints: a box over a row of blocks drawn as footprints
    (`blocks`, [maps.md](maps.md#what-a-drawing-leaves-out)) makes the whole row
    racks in one go;
  - **storage locations**, from outlines or points; **doors**, from a line,
    jamb to jamb;
  - **stairs** and **a ramp**, on a line, their walking line (with a width, and
    the line their axis or one of their edges), or filling an outline that is a
    rectangle, 90 % of it at least, as CAD draws a stairwell: one flight along
    it, as wide as it, or (stairs) two flights side by side, a landing as deep as
    they are wide at the far end; **an elevator's shaft**, from an outline as it
    is. They reach the floor the panel says, the one above by default
    ([ADR-0064](adr/0064-stairs-ramps-and-elevators-join-floors.md)). Stairs
    climb from the line's start, or from the outline's first corner: **Reverse**,
    in the properties of selected stairs or a ramp, makes them climb from the
    other end, where they are, in one step;
  - **walls from double lines**, from two lines or more: CAD draws a wall as its two
    faces ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)). Parallel lines 5 to 60 cm
    apart (as the panel says) pair up, the nearest first, into walls on the axis between
    them, as thick as they are apart; their ends reach the walls they meet, at corners and
    T junctions, and the walls meet one another. Stretches under 20 cm are left out (frames,
    jambs); the panel says how many picked elements found no line to pair with. A box over
    a whole plan's walls layer converts them in one go; select the walls round a building
    and **Make a building** then makes it one.

Converted elements keep their id, so the views that use a converted zone keep
working. A conversion is one step: undoing it takes the shapes out of the sketch
and shows the originals again, redoing it hides them again. Hidden elements are
listed on the left, each with a restore button (folded when there are many). The
drawings themselves never change.

**Draw as**, in the properties of selected shapes, draws them as another preset
their shape fits (an outline a zone, a floor, walls or a rack; a line walls or a
door), in one undoable step: what the former generator read goes, the id and
the name stay.

## Copies and series

**Copies**, under the properties of the selected shapes, makes copies of them in one
undoable step. Copies have ids of their own and keep every other property but the
devices (`sources`): a copied door is another door, to be linked to its own.

- **Duplicate** (`Ctrl+D`): one copy, a grid step right and down.
- **Series**: the selection repeated on a grid of columns and rows, itself the first,
  so 1 × 12 with a step of 2.8 m makes twelve racks in all, 2.8 m apart. The
  columns go along the direction (degrees from the site's x axis), the rows to its
  left. The direction starts as the one the selection is drawn along, square to its
  longest edge, and the steps as its size: copies touching it, in line with a turned
  hall.
- **Rack row**, for a single rectangle: split it into a row of racks with aisles
  between them, running along its long side or its short one, each as deep as the
  rest leaves. The first rack keeps the rectangle's id and name (and its rack
  properties, if it was drawn as racks); the others copy them.

## Filling an area

**Fill area** (`F`) makes a zone or a floor of a space with one click inside it.
The server works the area out on the floor as last saved (the editor saves
first), from what stands on it: walls, the drawings' lines and outlines, racks
and columns, and openings from jamb to jamb, so that a room is closed at its
door. Floors, zones, places, storage locations, fixtures and cable trays bound
nothing.

Gaps up to the tolerance (5 cm by default, at most 50) are closed: plans drawn
in CAD often stop a line a few centimetres short of the next one. The area is
drawn over the map with its measure: **Keep it** adds it as the zone type or
the floor chosen, in one undoable step, and selects it; `Escape` gives it up.
What is drawn inside the space, a table or a column, punches no hole in it.
When the space is not closed, the panel says so: a wider tolerance closes it, or
a wall drawn across the gap.

The ends of open lines are pushed as far as the tolerance along their last
segments; the lines around the click, in a window that grows up to the whole
floor, are cut into faces, and the face holding the click is the area, exact at
its corners. A window holding more than 20,000 lines ends the search: a click in
a vast open space of a dense plan answers within seconds that no closed area is
near. The floor is built as for the preview, once for each revision of the
draft, and kept in memory for the next clicks.

## Saving and other editors

The sketch is saved a moment after each change (or with `Ctrl+S`), with the
draft's ETag. If another editor saved the draft in between, the editor stops
saving and says so. You then choose: **reload** the draft (your unsaved
changes are lost) or **overwrite** it with yours. Nothing is overwritten
silently. After each save, the server builds the floor again for the preview
and its warnings, without reloading the page.

**Agent**, in the toolbar, opens a chat with the map's agent when the instance runs one
([agent.md](agent.md)): ask for changes in words and watch them made.

What someone else changes on the floor you are on, a person or an agent, loads at
once when you have nothing unsaved, outlined in green for a few seconds (red where
something was taken away); **Show what changed** frames it. While someone's agent is at
work on the draft ([agent.md](agent.md)), every editor of the draft says so and stays
read-only until the agent is done: you may look and select, not change. When
the agent you asked changes another floor, the editor goes to it, looking at the same
place.

## Checking and publishing

**Check the draft** lists, for every floor:

- **errors**, which stop publishing: a floor or zone id another published map
  uses, a location code given to two slots, a draft that does not build;
- **warnings**, for you to judge: build warnings (a layer no rule matches, an
  unknown widget), zones that partly overlap (a zone inside another is fine),
  fixtures, racks and zones off the floor, sketch shapes built under another
  id because the drawings use theirs; in 3D, fixtures inside a wall or rack,
  racks going into a wall or another rack, and headroom under what is raised
  above the floor lower than the manifest's `checks.min_headroom` (2.1 m by
  default, see [maps.md](maps.md#site-manifest)); doors and windows in no
  wall, wider than their wall there, or overlapping each other; of buildings drawn by their
  walls, rooms with no door nor opening into another room, rooms under 1 m², walls drawn on
  other walls over more than 0.5 m, doors and windows within 10 cm of a corner, and
  buildings their walls do not close; stairs too steep (with the length of line that would
  fit) or with too many risers in a row, ramps too steep, stairs, ramps and elevators that
  reach no floor above, where one steps on or off them blocked, floors an elevator serves
  without a landing door; openings of the same id on two floors; floors no stairs, ramp or
  elevator joins to the ground floor, and floors left with no way out on foot (see
  [maps.md](maps.md)).

Click an issue to select and show what it is about (in 3D the camera moves
to it), or to open the floor it is on. **Publish** saves, checks, stops on errors, asks about warnings, then
publishes: every view of the map switches to the new version, and the zone
engine to its zones. A map's page can publish again any archived version
(rollback), and throw the draft away (**Discard draft**): a new one starts from
the published version.

## Under the hood

- The sketch is `sketch/<floor>.geojson` in the draft (`GET`/`PUT
/api/maps/{map}/draft/floors/{floor}/sketch`), validated by
  `SketchDocument` in `contracts/documents.schema.json`. See
  [maps.md](maps.md#sketches) for its format and how floors are built: the
  drawings first, then `suppress`, then the sketch. Converting and hiding save
  the sketch and `suppress` in one request (`POST …/draft/floors/{floor}/edit`):
  one revision of the draft, never one without the other.
- The editor follows the draft it is open on over the WebSocket
  ([protocol](../contracts/ws-protocol.md#following-a-maps-draft)): what an agent or
  another person changes there loads again at once when nothing is unsaved; with unsaved
  changes, the editor stops saving and says who changed the draft, an agent through MCP
  included. The map's page says so too.
- The editor's logic (documents, commands, undo/redo, hit-testing, snapping,
  tools) is framework-free, in `frontend/packages/engine/src/floormesh/editor/`
  ([README](../frontend/packages/engine/README.md#editor-core-editor)). In 3D,
  `vertical.ts` holds the handles' math, `handles3d.ts` draws them and
  `mount.ts` turns a surface under the pointer into a fixture's placement.
- `POST /api/maps/{map}/draft/floors/{floor}/build` builds one floor for the
  preview, with what each drawing file made (`sources`: the primitives' ids,
  or `null` for the floor's only drawing); `POST …/draft/floors/{floor}/fill`
  (`FillRequest`: a point and a tolerance) answers the area a click lands in
  (`FillResult`), from the same build. `POST /api/maps/{map}/draft/check` runs the checks.

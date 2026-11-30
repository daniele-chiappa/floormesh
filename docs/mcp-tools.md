# MCP tools

What FloorMesh's MCP server offers agents ([mcp.md](mcp.md),
[ADR-0060](adr/0060-an-mcp-server-for-maps.md)). Generated from the server by
`python -m floormesh.api.mcp.reference`: do not edit by hand.

Every tool answers within 50 KB of text; lists come a page at a time. Coordinates are the
site's metres, angles radians, unless a parameter says degrees. A tool's refusal (a map
not found, a stale `expect`, too little access) is a tool error with the reason. What a
parameter's type names (`FloorFields`, `ProposedAction`) is under [Types](#types).

## Tools

### `analyse_drawing`

*Reads only.* What a DXF or DWG of the draft holds, before any rule: its units and extent, its layers with their state in CAD (off, frozen) and what each holds, its blocks with how often each is placed and its size. Read once for each content of the file.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `file` | string |  | The drawing's path in the draft, e.g. `maps/plan.dxf`. |

### `arrange`

*Changes the draft.* Copies of sketch features, as the editor makes them: a series on a grid (1 x 12 at 2.8 m makes twelve), a duplicate, or a rectangle split into a row of racks with aisles between them (the first keeps the rectangle's id). Copies get new ids and leave the originals' devices behind. Elements of the drawings are converted first (`convert_drawing`).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `how` | `series` or `duplicate` or `rack_row` |  | `series`: copies on a grid; `duplicate`: one copy moved; `rack_row`: one rectangle split into a row of racks with aisles. |
| `ids` | list of string |  | Sketch features. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `columns` | integer | `1` | Series: along `angle`. |
| `rows` | integer | `1` | Series: to its left. |
| `column_step` | number | `0` | Series: metres between columns. |
| `row_step` | number | `0` | Series: metres between rows. |
| `angle` | number | `0` | Series: degrees from the x axis. |
| `offset` | [Vec2](#vec2) | `[0, 0]` | Duplicate: `[dx, dy]` metres. |
| `count` | integer | `2` | Rack row: racks. |
| `aisle` | number | `3` | Rack row: metres between racks. |
| `along` | `long` or `short` | `"long"` | Rack row: the side racks run along. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `build_floor`

*Reads only.* Build a floor of the draft as last saved, as the editor's preview does (nothing is published): what it holds by kind, its zones, what its sources left out, its warnings. A large CAD plan takes a minute or more; progress is reported meanwhile.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |

### `building_rooms`

*Changes the draft.* A building's rooms worked out again from its walls and room separations, as the editor does after each change to them (ADR-0062): rooms are zones of type `room` numbered after the building's (`1.03`); those that stay keep their ids, names and uses, and are numbered after the building again when its number changed. Its floor runs along its walls' outer faces. Draw them first with `edit_features`: the building (preset `buildings`, with its `number`), its walls (`walls`, `building` set to its id) and the lines parting rooms no wall parts (`room-separations`).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `building` | string |  | The building's id: a feature of the `building` generator. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `check_draft`

*Reads only.* Check the whole draft as publishing will: errors stop it (a floor or zone id another map uses, a location code given twice, a draft that does not build), warnings are for a person to judge. Builds every floor.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |

### `convert_drawing`

*Changes the draft.* Convert elements of a floor's drawings (an imported DXF's lines, outlines and blocks) into sketch features: walls, zones, floors, racks, storage locations, doors, stairs, ramps or elevators' shafts. Each keeps its id, and its original is hidden: one revision for them all. What cannot become `to`, or is already in the sketch, is listed in `skipped`. Stairs and ramps walk along a line, or fill an outline that is a rectangle (90 % of it at least): one flight along it as wide as it, or (stairs, `shape: U`) two side by side with a landing at the far end; they climb from the end, or the corner, nearest `foot`. A shaft is the outline as it is. All reach `to_floor`, the next floor up if not given; `get_element` on the draft then tells their steps and the floors they join, and `check_draft` what is wrong with them. `double-wall` makes walls of a CAD plan's double lines (ADR-0062): parallel lines `apart` apart pair up, the nearest first, into walls on the axis between them, as thick as they are apart, their ends reaching the walls they meet; the walls join one another (make a building of them with `make_building`). Their ids are their lines' (`A..B`); lines that found no pair are listed in `skipped`.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `to` | [ConvertTarget](#converttarget) or `double-wall` |  | What the elements become; `double-wall`: walls of their double lines. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `ids` | list of string | `[]` | Elements of the drawings, by id. |
| `layer` | string, or null | `null` | Or a drawing's layer, whole. |
| `within` | [Box](#box), or null | `null` | Or those touching a box (with `layer`: of it). |
| `thickness` | number | `0.2` | Walls: metres. |
| `height` | number | `3.0` | Walls: metres. |
| `side` | [WallSide](#wallside) | `"axis"` | Walls: their `axis` on the line, or a face: `left`/`right` of a line, `inside`/`outside` an outline. |
| `zone_type` | string | `"zone"` | Zones: their type. |
| `shape` | `straight` or `U` | `"straight"` | Stairs in an outline: one flight along it; or two side by side, a landing at the far end. |
| `width` | number, or null | `null` | Stairs and ramps on a line: metres (1.2, 1.5). |
| `foot` | [Vec2](#vec2), or null | `null` | Stairs and ramps: where they climb from, the line's end or the outline's corner nearest it; the line's start or the outline's first corner if not given. |
| `to_floor` | string, or null | `null` | Stairs, ramps and shafts: the floor they reach; the next one up. |
| `apart` | [number, number] | `[0.05, 0.6]` | Double lines: how far apart a wall's faces may be, metres. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `delete_file`

*May take things away or publish.* Take a file away from the draft: a drawing no floor draws any more. One a floor draws is refused: take it out of the floor's sources first (`edit_floors`).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `file` | string |  | The drawing's path in the draft, e.g. `maps/plan.dxf`. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |

### `describe_map`

*Reads only.* A map's floors (bounds, north, how many elements of each kind and layer), who gets about it (its profiles: people, wheelchairs, its vehicles and their sizes), the warnings of its last build and, for the draft, its drawings, rules and files.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |

### `discard_draft`

*May take things away or publish.* Throw the map's draft away, every change made to it since it was published: a new one starts from the published version. What views show does not change.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |

### `drawing_texts`

*Reads only.* The texts of a DXF or DWG of the draft, a page at a time: its rooms' and halls' names, a north arrow's letter, racks' labels; TEXT and MTEXT, block attributes and what blocks write, with their layer, insertion point, height and rotation. In the site's metres once a source places the file (`write_source`).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `file` | string |  | The drawing's path in the draft, e.g. `maps/plan.dxf`. |
| `layer` | string, or null | `null` | Only this layer's, in any case. |
| `contains` | string, or null | `null` | Only texts holding this, in any case. |
| `within` | [Box](#box), or null | `null` | Only those placed in `[min x, min y, max x, max y]`. |
| `limit` | integer | `200` |  |
| `cursor` | string, or null | `null` | `next_cursor` of the page before. |

### `edit_features`

*May take things away or publish.* Draw, change and take away features of a floor's sketch in the draft, and hide or show elements of its drawings: all at once, one revision. A feature is drawn as a preset (walls, racks, zones, doors...); its id is new unless given. A door or window naming its wall in `wall` stays on it when the wall changes, and goes with it. A wall's segments may have heights of their own (`heights`, one a segment, `null` for the wall's: give them again when its points change), and a wall may be never cut down (`keep_whole`) or always low (`always_low`) when a view in 3D looks into a building; a room (`zone:room`) may have a false `ceiling`, metres above its floor. Values the build would ignore are refused, and nothing is written.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `add` | list of [NewFeature](#newfeature) | `[]` | Features to draw. |
| `change` | list of [FeatureChange](#featurechange) | `[]` | Features to change. |
| `remove` | list of string | `[]` | Ids of features to take away. |
| `hide` | list of string | `[]` | Ids of elements of the drawings to hide. |
| `show` | list of string | `[]` | Ids of elements of the drawings to show again. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `edit_floors`

*Changes the draft.* Add floors to the draft, change their names, elevations, heights and slabs or the drawings they draw, or take them away: one revision. A new floor without an elevation goes above the top one. A floor with drawings or a sketch is taken away only with `force`, and the answer says what went with it (its sketch; the drawings stay in the draft's files). A map has a floor at least: an empty map starts with one, then its drawing (`write_source`) or what is drawn on it (`edit_features`).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `add` | list of [FloorFields](#floorfields) | `[]` | New floors, by ids the draft has not. |
| `change` | list of [FloorFields](#floorfields) | `[]` | Floors whose name, levels or sources change. |
| `remove` | list of string | `[]` | Floors to take away, by their ids. |
| `force` | boolean | `false` | Take away floors that have drawings or a sketch all the same. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |

### `elements_at`

*Reads only.* What is at a point of a floor: the outlines holding it (zones, rooms, racks, the floor), the smallest first; the published map's storage locations there; and the other elements nearest to it.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `x` | number |  |  |
| `y` | number |  |  |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |
| `radius` | number | `3.0` | Metres to look around. |
| `limit` | integer | `10` | Nearest elements at most. |

### `estimate_source`

*Reads only.* What a source's rules would make of its drawing, imported as a build imports it: shapes, what was left out and why, primitives, and the scene's weight, before writing the source or building anything.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `source` | [SourceSpec](#sourcespec) |  | A drawing's source, as the site manifest has it. |

### `fill_area`

*Changes the draft.* The area of a floor of the draft a point lands in, closed by what is drawn around it (gaps of a few centimetres closed): its outline and area, as the editor's fill. With `keep_as`, it is drawn into the sketch as that preset.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `x` | number |  |  |
| `y` | number |  |  |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `tolerance` | number | `0.05` | The widest gap closed, metres. |
| `keep_as` | string, or null | `null` | Keep it as a feature: `floor`, `zone:storage`, `locations`... |
| `name` | string, or null | `null` | The kept feature's name. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `find_elements`

*Reads only.* Elements of a floor by kind, layer, name, box or nearness, a page at a time: id, kind, layer, name, box and a few properties of each, and how many match by kind. `get_element` gives one's whole geometry.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |
| `kinds` | list of string | `[]` | Kinds wanted, e.g. `rack`, `zone`, `wall`; any if none. |
| `layers` | list of string | `[]` | Layers wanted; any if none. |
| `name` | string, or null | `null` | Text the id or the name holds, in any case. |
| `within` | [Box](#box), or null | `null` | A box `[min x, min y, max x, max y]` they touch. |
| `near` | [Vec2](#vec2), or null | `null` | A point `[x, y]`: the nearest first, within `radius`. |
| `radius` | number | `5.0` | Metres around `near`. |
| `limit` | integer | `50` |  |
| `cursor` | string, or null | `null` | `next_cursor` of the page before. |

### `find_people`

*Reads only.* The registry's active people matching what the person you talk with wrote, at most 10, each as a reference (`who-…`) with their department, never by name: who to name in an assignment you propose. Needs their `assignments:edit` in the view. For FloorMesh's agent in a live view only.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `query` | string |  | What the person wrote of who it is: a surname, a department. |

### `get_element`

*Reads only.* One element of a floor whole: its geometry in site metres, kind, layer, tags, properties and style.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `id` | string |  | The element's id, as `find_elements` gives it. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |

### `list_maps`

*Reads only.* The maps you may read: their slug, which other tools name them by, title and floors; what you may do on each (`access`); their published version, and with `write` their draft and its ETag.

### `list_views`

*Reads only.* The views you may open: what each shows (maps, floors) and how it shows people.

### `make_building`

*Changes the draft.* Walls drawn before (converted from a drawing, its double lines...) made a building, as the editor's *Make a building* (ADR-0062): lines whose ends meet in one loop, or one closed wall. The building's floor runs along their outer faces, it is numbered after the floor's others (`number` 3), with no name: people's screens call it *Building 3* in their language until it is given one; the walls say they are its. Then `building_rooms` works its rooms out.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `walls` | list of string |  | Walls of the sketch that close one ring. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `make_stairs`

*Changes the draft.* Draw stairs or a ramp from a floor to one above, from where it starts and which way it sets off: the walking line is worked out so that the steps come out right (the fewest risers under `riser_max`, treads of a stride of 0.63 m) or the ramp as steep as `max_slope`; an `L` turns at a right angle, a `U` comes back alongside, a landing at every corner. Drawn into the floor's sketch as `edit_features` draws, one revision; it answers the line, the risers and their riser and going (or the slope).

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `start` | [Vec2](#vec2) |  | Its foot, where one steps on: site metres. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `toward` | [Vec2](#vec2), or null | `null` | A point it sets off toward from `start`. |
| `direction` | number, or null | `null` | Or the way it sets off: degrees counter-clockwise from +x. |
| `to` | string, or null | `null` | The floor it reaches: the next one up if not given. |
| `kind` | `stairs` or `ramp` | `"stairs"` |  |
| `shape` | `straight` or `L` or `U` | `"straight"` | One flight; two at a right angle; two side by side. |
| `turn` | `left` or `right` | `"left"` | L and U: the way it turns. |
| `width` | number, or null | `null` | Metres: 1.2 (stairs), 1.5 (ramp). |
| `riser_max` | number | `0.18` | Stairs: the highest riser, metres. |
| `max_slope` | number | `0.08` | A ramp: its steepest, rise a metre. |
| `id` | string, or null | `null` | Its id: a new one if not given. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `move_building`

*Changes the draft.* A building moved as one, as the editor moves it (ADR-0062): turned, then moved, with its walls, rooms and areas outside its walls, the doors and windows on its walls, and what stands wholly inside its outline (racks, locations, fixtures, zones). What lies across its outline stays, as do other buildings and their walls; ids do not change.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `building` | string |  | The building's id: a feature of the `building` generator. |
| `dx` | number | `0` | Metres along x. |
| `dy` | number | `0` | Metres along y. |
| `turn` | number | `0` | Degrees, counter-clockwise, about the middle of its outline's box. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

### `propose_action`

*Proposes; the person carries it out with a yes.* Propose to the person you talk with an action they could take in the view, and wait for their answer, up to 2 minutes unless the instance says otherwise. FloorMesh shows it to them in its own words, with what it acts on highlighted; on yes it carries it out as them, with their permissions; on no, nothing happens. You get how it ended. One at a time, only what they asked for or agreed to (`view_actions` says what they may do), never an evacuation, never again after a no. What they could not do is refused at once, with why. For FloorMesh's agent in a live view only.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `action` | [ProposedAction](#proposedaction) |  | One action, by `kind`: `alarm` (`alarm`: its id; `do`: `acknowledge` with a `note`, `silence`, `shelve` for a `duration` of a day at most, `unshelve`); `entity_action` (`entity`, `action`, `fields`, as `view_actions` lists them); `stop_reason` (`entity`, `stop`, `reason`); `assignment` (`do`: `assign` a `person` reference to a `target` `{kind, id}` for a `shift` on a `date`, or from `start` to `end`; `end` an `assignment` by id). |
| `why` | string, or null | `null` | A line on why, shown to the person as yours. |

### `publish_draft`

*May take things away or publish.* Publish the draft: every view of the map switches to it. Off unless the instance allows agents to (`FLOORMESH_MCP_PUBLISH`): a person publishes it from the map's page otherwise. The agent in the map's editor publishes as the person it acts for may, unless `FLOORMESH_AGENT_PUBLISH` is off. The draft is checked first; errors stop it.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `accept_warnings` | boolean | `false` | Publish though the check found warnings. |

### `render_floor`

*Reads only.* An image of a floor's plan, the plan's up at the top, with a scale bar and an arrow to north: to see what a floor holds, or what you changed. Then, as text, the part drawn, metres per pixel, and the ids highlighted or not found.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |
| `width` | integer | `1200` | Pixels. |
| `highlight` | list of string | `[]` | Ids of elements to draw on top, in magenta. |
| `box` | [Box](#box), or null | `null` | Part of the floor `[min x, min y, max x, max y]`. |
| `labels` | boolean | `true` | Names of zones and rooms written. |

### `rollback_map`

*May take things away or publish.* Publish an earlier version of the map again: every view of it switches to it; the draft stays as it is. As publishing, off unless the instance allows it, and nothing takes it back but another rollback.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `version` | integer |  | A version published before. |

### `route`

*Reads only.* The quickest way people walk between two points, of a floor or of two, or a vehicle goes (`profile`): walks along the walkways (a vehicle's lanes) and around what stands in the way, and the stairs, ramps or elevators between floors that it takes. Each leg with its points (at each turn), its metres and its seconds.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `start` | [Vec2](#vec2) |  | Where from, `[x, y]` in metres. |
| `goal` | [Vec2](#vec2) |  | Where to, `[x, y]` in metres. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `to_floor` | string, or null | `null` | The floor `goal` is on, when not `floor`. |
| `avoid` | list of [Avoid](#avoid) | `[]` | What not to take: `stairs` (and ramps too steep for a wheelchair), `elevators`. |
| `version` | [Version](#version) | `"published"` | `published`, what views show, or `draft`, being edited (needs `write`). |
| `profile` | string, or null | `null` | Whose way it is: `person` (the default), `wheelchair`, or another of the map's profiles (`describe_map` lists them), a vehicle's. |

### `show_on_view`

*Changes only what one person's map highlights.* Show the person you talk with, on their map of the view, what you speak of: entities and zones highlighted, storage locations ringed, all framed, with a note; in place of what you showed before in this answer. For FloorMesh's agent in a live view only. Entities and zones the view does not show are left out, and named.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `entities` | list of string | `[]` | Entities, by the ids the view shows. |
| `zones` | list of string | `[]` | Zones and places, by their ids. |
| `locations` | list of string | `[]` | Storage locations, by code. |
| `floor` | string, or null | `null` | The floor to show; the first one's by default. |
| `note` | string, or null | `null` | A line the map shows by them. |

### `update_map`

*Changes the draft.* Give the map a new title, as people see it in lists and views. Its slug stays.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `title` | string |  | Its new title. |

### `view_actions`

*Reads only.* What the person you talk with may do in the view, for you to propose: whether proposals are on here, their permissions (`alarms:ack`, `alarms:shelve`, `entities:operate`, `assignments:edit`) and, for an entity, the actions its widget offers them now with their fields, its stops of the last 7 days with no reason and the reasons it may be given, and its assignments of today and tomorrow, people as references; for whoever may assign, the view's shifts of today and tomorrow. For FloorMesh's agent in a live view only.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `entity` | string, or null | `null` | An entity, by the id the view shows: the actions its widget offers them now, its stops without a reason, its assignments. |

### `view_alarms`

*Reads only.* The open alarms a view shows, the most pressing first: what, about what, since when, whether they hold now and whether someone acknowledged them.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |

### `view_events`

*Reads only.* What happened in a view, as its watchers see it, the latest first: zones entered and left, doors, time clocks, alarms raised and cleared, the widgets' events (a vehicle blocked, a machine stopped), connectors lost. With `entity`, its own, and how its status changed: the answer to "since when?". A day at most, a page at a time.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `since` | string, or null | `null` | From when (UTC); an hour before `until`. |
| `until` | string, or null | `null` | Until when (UTC); now. A day at most. |
| `entity` | string, or null | `null` | Only this entity's, as the view shows it; its status changes too. |
| `types` | list of string | `[]` | Event types wanted (`alarm.raised`, `zone.entered`); any if none. |
| `limit` | integer | `100` |  |
| `cursor` | string, or null | `null` | `next_cursor` of the page before. |

### `view_now`

*Reads only.* What a view shows now, as the people watching it see it (its filters and privacy applied): its devices, vehicles and people with where they are, their status, the zones they are in, their alarms, their simple attributes (a bench's phase, order, pieces) and their metrics (rates, OEE); counts by kind and status; head counts where it shows people as numbers. A page at a time.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `floor` | string, or null | `null` | Only this floor's. |
| `kinds` | list of string | `[]` | Kinds wanted; any if none. |
| `zone` | string, or null | `null` | Only those in this zone. |
| `status` | string, or null | `null` | Only those in this status. |
| `limit` | integer | `50` |  |
| `cursor` | string, or null | `null` | `next_cursor` of the page before. |

### `view_places`

*Reads only.* The places a view shows (departments, lines, workbenches, rooms), as a tree: what it shows in each by kind, who is there as the view may tell it, the shift each works now and its break, and their metrics (pieces, OEE). A page at a time.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `view` | string |  | The view's slug, as `list_views` gives it. |
| `floor` | string, or null | `null` | Only this floor's. |
| `limit` | integer | `100` |  |
| `cursor` | string, or null | `null` | `next_cursor` of the page before. |

### `write_source`

*Changes the draft.* Write a drawing's source into the draft's manifest, as the import assistant does: in place of the source of the same file on the floor (what it does not manage kept), with a rule drawing every other layer as it is unless there is one.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `floor` | string |  | The floor's id: a new one is added. |
| `source` | [SourceSpec](#sourcespec) |  | As `estimate_source` takes it. |
| `floor_name` | string, or null | `null` | A new floor's name. |
| `draw_every_layer` | boolean | `true` | Add a rule drawing layers no rule names, as they are. |
| `north` | number, or null | `null` | Degrees counter-clockwise from the plan's up to north. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |

### `zone_from_union`

*Changes the draft.* Areas united into a copy as zones of a use (ADR-0062), as the editor's *Make a zone of their union*: where AGVs, people or robots go. The walls between them are bridged up to `gap` thick; pieces that stay apart make a zone each (`AGV 1`, `AGV 2`). The zones are copies: they do not follow the areas afterwards.

| Parameter | Type | Default | |
| --- | --- | --- | --- |
| `map` | string |  | The map's slug, as `list_maps` gives it. |
| `ids` | list of string |  | Areas of the sketch: rooms, floors, buildings, zones. |
| `use` | string |  | What the zones are for: `agv`, `walkway`, `robot`, any type. |
| `name` | string, or null | `null` | The zones' name. |
| `gap` | number | `0.5` | Metres: the thickest wall bridged. |
| `floor` | string, or null | `null` | The floor's id; may be left out on a map of one floor. |
| `expect` | string, or null | `null` | The draft's ETag you read: nothing is written if the draft changed since. |
| `check` | boolean | `true` | Check the floor after the change (it is built again: slow on huge plans). |

## Resources

| URI | |
| --- | --- |
| `floormesh://generators` | What layer rules may make of a drawing's layers, with their parameters. |
| `floormesh://guides/cad-plans` | From a CAD plan to a map, step by step. |
| `floormesh://guides/editor` | The map editor: drawing, converting a drawing, copies, checks. |
| `floormesh://guides/maps` | Maps: sources, layer rules, generators, the sketch, publishing. |
| `floormesh://maps/{map}/draft/floors/{floor}/sketch` | A floor's sketch in the draft, GeoJSON in site metres, with the ETag. |
| `floormesh://maps/{map}/draft/manifest` | A map's draft manifest: its floors, their drawings and the layer rules. |
| `floormesh://presets` | What features are drawn as: a layer, a generator, first properties. |

## Prompts

- `answer_on_view` (`view`, `question`): A question on what is happening, answered from a view's live state.
- `rack_rows` (`map`, `floor`, `area`): Racks in rows with their aisles, in an area of a floor.
- `start_map` (`map`, `file`): From an empty map to its first floor: from a drawing uploaded to its draft, or drawn from scratch.
- `trace_drawing` (`map`, `file`, `floor`): From a drawing uploaded to a map's draft to a floor ready for a person to check and publish.

## Types

What the tools' parameters name, each once: its fields, or what it may be.

### `AlarmProposal`

Take an alarm in charge (with a note), silence its sirens, shelve it for a while or take it back from the shelf: what the Alarms panel does.

| Field | Type | Default | |
| --- | --- | --- | --- |
| `kind` | `alarm` | `"alarm"` |  |
| `alarm` | string |  |  |
| `do` | `acknowledge` or `silence` or `shelve` or `unshelve` |  |  |
| `note` | string, or null | `null` |  |
| `duration` | string, or null | `null` | How long it stays shelved: `shelve` only, a day at most. |

### `AssignmentProposal`

Someone assigned to an entity or a place of the view, for a shift on a day or from `start` (until `end`, or further notice); or an assignment ended.

| Field | Type | Default | |
| --- | --- | --- | --- |
| `kind` | `assignment` | `"assignment"` |  |
| `do` | `assign` or `end` |  |  |
| `person` | string, or null | `null` | Who, as the agent knows them: a reference, never a name (ADR-0072). |
| `target` | [AssignmentTarget](#assignmenttarget), or null | `null` |  |
| `shift` | string, or null | `null` |  |
| `date` | string, or null | `null` |  |
| `start` | string, or null | `null` |  |
| `end` | string, or null | `null` |  |
| `assignment` | string, or null | `null` | The one to end. |

### `AssignmentTarget`

What someone is assigned to: an entity the view shows (not a person), or one of its places.

| Field | Type | Default | |
| --- | --- | --- | --- |
| `kind` | [TargetKind](#targetkind) | `"entity"` |  |
| `id` | string |  |  |

### `Avoid`

`stairs` or `elevators`.

### `BlockAction`

`explode` or `footprint` or `point` or `drop`.

### `BlockRule`

What becomes of the references to the blocks a pattern names (ADR-0057).

| Field | Type | Default | |
| --- | --- | --- | --- |
| `match` | string |  |  |
| `action` | [BlockAction](#blockaction) |  |  |

### `Box`

[number, number, number, number].

### `Calibration`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `anchors_layer` | string |  |  |

### `ConvertTarget`

`wall` or `zone` or `floor` or `rack` or `location` or `door` or `stairs` or `ramp` or `elevator`.

### `EntityActionProposal`

One of the actions an entity's widget declares (a bench's start, a vehicle's stop, a siren's test), with its fields.

| Field | Type | Default | |
| --- | --- | --- | --- |
| `kind` | `entity_action` | `"entity_action"` |  |
| `entity` | string |  |  |
| `action` | string |  |  |
| `fields` | object | `null` |  |

### `FeatureChange`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `id` | string |  |  |
| `geometry` | [SketchGeometry](#sketchgeometry), or null | `null` | Its new shape; the one it has when left out. |
| `preset` | string, or null | `null` | Drawn as another preset: what the former one's generator read goes. |
| `properties` | object | `null` | Set over its own; `null` takes one away. |

### `FloorFields`

A floor of the draft, as editing the floors adds or changes it: only what it gives.

| Field | Type | Default | |
| --- | --- | --- | --- |
| `id` | string |  |  |
| `name` | string, or null | `null` |  |
| `elevation` | number, or null | `null` | Metres above the site's level. A new floor without it goes above the top one. |
| `height` | number, or null | `null` | Metres to the floor above: walls drawn to the storey reach it. |
| `slab` | number, or null | `null` | Metres of the slab under its level. |
| `drop_sources` | list of string | `[]` | Drawings it no longer draws, by their paths (its sketch stays). |

### `JsonValue`

Any JSON value.

### `LayerFilter`

The layers of a drawing to keep, by pattern (RE2, searched in the layer name).

| Field | Type | Default | |
| --- | --- | --- | --- |
| `include` | list of string | `[]` |  |
| `exclude` | list of string | `[]` |  |

### `LengthUnit`

`m` or `cm` or `mm` or `in` or `ft`.

### `LineStringGeometry`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `type` | `LineString` |  |  |
| `coordinates` | list of [SketchPosition](#sketchposition) |  |  |

### `NewFeature`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `geometry` | [SketchGeometry](#sketchgeometry) |  | GeoJSON in site metres: a `Polygon`, a `LineString` or a `Point`. |
| `preset` | string |  | What it is drawn as: `walls`, `racks`, `floor`, `doors`, `zone:<type>` (`storage`, `picking`, `loading`... any type)... (the resource `floormesh://presets` lists them). |
| `id` | string, or null | `null` | Its id; a new one from its layer when left out. |
| `properties` | object | `null` | Over the preset's: `name`, `levels`, `height`... (see the generators). |

### `PointGeometry`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `type` | `Point` |  |  |
| `coordinates` | [SketchPosition](#sketchposition) |  |  |

### `PolygonGeometry`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `type` | `Polygon` |  |  |
| `coordinates` | list of list of [SketchPosition](#sketchposition) |  |  |

### `ProposedAction`

[AlarmProposal](#alarmproposal) or [EntityActionProposal](#entityactionproposal) or [StopReasonProposal](#stopreasonproposal) or [AssignmentProposal](#assignmentproposal).

### `SketchGeometry`

[PointGeometry](#pointgeometry) or [LineStringGeometry](#linestringgeometry) or [PolygonGeometry](#polygongeometry).

### `SketchPosition`

list of number.

### `SourceSpec`

| Field | Type | Default | |
| --- | --- | --- | --- |
| `file` | string |  |  |
| `units` | [LengthUnit](#lengthunit), or null | `null` |  |
| `offset` | [Vec2](#vec2) | `[0.0, 0.0]` |  |
| `rotation` | number | `0.0` |  |
| `calibration` | [Calibration](#calibration), or null | `null` |  |
| `blocks_as_points` | list of string | `[]` |  |
| `skip_hidden` | boolean | `false` |  |
| `layers` | [LayerFilter](#layerfilter), or null | `null` |  |
| `blocks` | list of [BlockRule](#blockrule) | `[]` |  |
| `crop` | list of [Vec2](#vec2), or null | `null` |  |
| `merge` | boolean | `false` |  |
| `simplify` | number, or null | `null` |  |
| `min_size` | number, or null | `null` |  |

### `StopReasonProposal`

A stop's reason, for a stop that has none (OEE).

| Field | Type | Default | |
| --- | --- | --- | --- |
| `kind` | `stop_reason` | `"stop_reason"` |  |
| `entity` | string |  |  |
| `stop` | string |  |  |
| `reason` | string |  |  |

### `TargetKind`

`entity` or `place`.

### `Vec2`

[number, number].

### `Version`

`published` or `draft`.

### `WallSide`

`axis` or `left` or `right` or `inside` or `outside`.

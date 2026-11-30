# 0022. Procedural models as plugins; openings in walls with a live state

- **Status:** accepted
- **Date:** 2026-09-28

## Context

In 3D, most widgets have no model: an access point, a cabinet, a switch or a
sensor is drawn as its icon, flat on the floor. Uploading a `.glb` for each
is heavy, and many things on a site come in standard shapes of a few sizes:
a 19" cabinet is a number of rack units high, stands on the floor or hangs
on a wall, and holds devices at given slots. The only procedural models were
two built-in boxes (`box`, `agv_box`), hard-coded in the backend.

Sites also have doors, gates, sectional doors and windows. They are part of
the building: a door is a hole in a wall, with a leaf that turns, slides or
rolls up. But they have a state that matters live: open, closed, moving,
forced open, stuck. That state comes from other devices, often several: an
opening contact, a piston or a motor, a radio receiver that commands it.

## Decision

- **Procedural models are plugins.** A mesh generator is a Python class
  registered in the entry point group `floormesh.mesh_generators`, like
  connectors, importers and map generators. It declares a title, the parts
  its pieces belong to, and its parameters as a Pydantic model (clients get
  them as JSON Schema: `GET /api/widgets/generators`). It returns pieces of
  triangle mesh with a base colour and a part. `box` and `agv_box` become
  built-in plugins.
- **A widget chooses a generator and maps its parts.** `view3d.fallback`
  names the generator and gives its `params`. `parts` maps the generator's
  parts onto the widget's (`{ring: signal}`). A generator's part the widget
  does not have goes to its `body`, and pieces without a part are never
  recoloured. Unknown generators and parameters are errors when the widget is
  loaded or published.
- **Parameters from the entity.** `params_from` takes parameters from the
  entity (`units: attributes.units`). The model with the widget's own
  parameters is its `fallback` mesh. Any other combination, from an entity or
  from a state that changes the parameters, is a **variant** named
  `fallback-<digest>`, registered when an entity is resolved with it, and
  built on the first request. Clients fetch a variant when an entity first
  needs it, drawing the widget's own model meanwhile. The server never builds
  parameters a client chooses: a name no entity was resolved with is unknown
  (404). Parameters the generator refuses fall back to the widget's own model.
- **Cabinets and slots.** A 19" cabinet generator takes its height from its
  rack units (44.45 mm each), its width and depth, and whether it stands on
  the floor or hangs on a wall at a height. Devices inside it (`parent`, from
  [ADR-0021](0021-links.md)) with `attributes.slot` (their lowest unit) and
  `attributes.units` are drawn inside it at that height. Two devices in one
  slot, or a device sticking out, are warnings.
- **Openings are part of the map.** Doors, gates, sectional doors and windows
  are shapes of a map's sketch (layer `openings`, generators `door`, `gate`,
  `sectional-door`, `window`), versioned with the map. The wall they sit in is
  cut: the wall generator makes the pieces beside the opening, its lintel and
  its sill as extrusions, without solid modelling. An opening's primitive
  carries its kinematics (a hinge, a slide, a roll).
- **Openings are live entities too.** When a map is published, each opening
  is presented as an entity of source `map`, kind `door`, `gate` or `window`,
  with the shape's id. Widgets, views, filters, privacy, events, outbound
  connectors and history then apply to it as to any entity. Its state comes
  from the entities linked to it by role (`sources: [{entity, role}]`, with
  roles `contact`, `actuator` and `command`). The widget reads them as
  `sources.<role>.*`, as link widgets read `a` and `b`. Derived attributes
  (`openness` 0..1, `moving`, `commanded`) drive the widget's states
  (`open`, `closed`, `opening`, `closing`, `partial`, `fault`, `forced`,
  `offline`) and how clients draw it: an opening's primitive carries its
  hinges and how its leaves move (swing, slide, roll, tilt), and clients
  turn, slide or roll them by `openness`. Its leaves take the colour of its
  widget's part `leaf`.

## Alternatives considered

- **Only uploaded models.** Every cabinet size and every door would need its
  own file, and a cabinet's height could not follow its units.
- **Parameters in the mesh URL.** Anyone could make the server build
  arbitrary meshes; digests of combinations the server resolved itself cannot
  be abused that way.
- **Openings as entities placed by hand.** They would not cut the walls, and
  the building's plan would live in two places.
- **Computing an opening's state in the client.** Clients would need every
  sensor behind it, which a view may not show; derived on the server, the
  state is the same for everyone and can be recorded and published.
- **Rotating parts of entity models by bindings** (the first idea for door
  leaves). A part of an instanced model has no pivot to turn about; an
  opening's primitive knows its hinges, so leaves move there instead.

## Consequences

- Widget packages can use any installed generator; a package naming one that
  is not installed does not load, like any other invalid package.
- A widget with `params_from` may have many meshes: the server keeps at most
  4 096 combinations and 256 built meshes per widget, the oldest forgotten.
- Map primitives gain openings; the routing of cables sees them as gaps, as it
  saw doors drawn as gaps in walls.
- Entities of source `map` are created, updated or removed when a map is
  published or rolled back.

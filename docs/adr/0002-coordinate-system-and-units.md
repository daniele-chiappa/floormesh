# 0002. Coordinate system, units and orientation

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Positions arrive from very different sources: robot fleets (VDA 5050, ROS),
indoor positioning systems, CAD drawings in millimeters, SVG files in pixels
with a y axis pointing down. Clients use their own conventions (Three.js and
glTF are y-up). Without one canonical frame, conversions end up scattered and
inconsistent.

## Decision

All FloorMesh contracts use a single **site-local Cartesian frame**:

- **Units:** meters for lengths, radians for angles, seconds for durations.
- **Axes:** right-handed and **z-up**. `x` and `y` span the floor plane (on a
  plan view `x` points right and `y` points up), `z` points upwards. The origin
  and the alignment of the axes are defined per site; they are not geodetic.
- **Floors:** every position carries a mandatory `floor` id from the site
  manifest. `z` is the **height above that floor's elevation**; the absolute
  height is `floor.elevation + z`. `x, y, z` are always present (`z = 0` on the
  floor).
- **Orientation:** `theta` is the yaw in radians, counter-clockwise seen from
  above, measured from `+x` around `+z`, normalized to `(-π, π]`. An optional
  unit quaternion `orientation` (`x, y, z, w`) in the same frame is reserved for
  full 3D attitude. When present it is authoritative and the backend derives
  `theta` from it at ingestion, so 2D consumers only ever read `theta`.
- **Time:** timestamps are timezone-aware UTC (ISO 8601 in JSON).

Conversions happen at the edges, once:

- **Inbound:** connectors and mapping rules convert units and angles into this
  frame. Importers scale DXF drawings from the manifest units or the `$INSUNITS`
  header, flip the SVG y axis, and apply the calibration transform (uniform
  scale, rotation, translation fitted on 2–3 anchor points with known site
  coordinates).
- **Clients:** a y-up renderer maps site coordinates as
  `(x, y, z) → (x, z, -y)`, a −90° rotation about `x` that preserves
  handedness; yaw `theta` becomes a rotation about the renderer's `+y`. In the
  web client this happens only inside the scene engine. `scene.glb` follows the
  glTF y-up convention by applying the same rotation when baking.

## Alternatives considered

- **y-up everywhere, like Three.js and glTF.** Convenient for one renderer, but
  CAD and robotics (VDA 5050, ROS REP 103) are z-up and treat `(x, y)` as the
  floor plane; every connector and importer would need a conversion instead of
  one place in each client.
- **Absolute z.** Changing a floor's elevation would rewrite live data and
  history, and 2D consumers would have to know elevations to place entities.
- **Degrees.** Friendlier to read, but the standards we ingest use radians.

## Consequences

- VDA 5050 positions (meters, radians, counter-clockwise) map directly.
- The calibration fit and the SVG y flip need dedicated tests.
- Every client documents its single conversion point from the site frame.

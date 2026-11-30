# 0059. A site's north: a compass and a view turned to it, coordinates unchanged

- **Status:** accepted
- **Date:** 2026-10-19

## Context

A site's frame is local, not geodetic ([ADR-0002](0002-coordinate-system-and-units.md)):
its axes are those of the drawing it was made from, and plants are rarely drawn with
north up. The first real one is turned by 113.42°. People find their way by north, by the
road or the gate, while connectors, zones, history and the API all speak in the site
frame, and must go on doing so whatever the screen shows. The omlox connector's
`georeference` ties the frame to WGS84 for its own messages only.

## Decision

**A site manifest may give its `north`**: the direction of geographic north on the
plan, in degrees counter-clockwise from the site's `+y` axis (up on the plan), as a
source's `rotation` is given. Without it, north is unknown. Each floor's scene carries
it as `north`, in radians as every angle of a contract (ADR-0002).

**North moves no coordinate.** Positions, zones, routes, history and the API stay in the
site frame; north only orients what is drawn on a screen.

- **The 2D view turns**: its state has a rotation, which screen-to-site conversions,
  panning, zooming and fitting take into account, so that a point clicked is the same
  site point whichever way the view is turned. A view whose map knows its north shows
  a compass and turns either way, north up or the drawing up (the default, as before);
  the choice is the browser's, for each view.
- **In 3D** the compass follows the camera's heading, and the camera starts from the 2D
  view's orientation.
- **The import assistant sets it** with an angle on the drawing, or with two points of
  its north arrow (its tail, its head); either is turned by the source's `rotation` into
  the site frame.

The omlox `georeference` stays as it is; taking the map's north as its default is left
for later.

## Alternatives considered

- **Turning the site frame itself to north**: every coordinate would change, with the
  connectors' mappings, the zones and the history kept in the old frame.
- **A georeference in WGS84 for the whole site**: more than orientation needs, and a
  second frame for every API to choose from.
- **A north per floor**: one site has one north; floors share the site frame.

## Consequences

- `FloorScene` gains `north` (`null` without one): scenes cached before parse as `null`,
  and a manifest without `north` builds the same scene, so `PIPELINE_REVISION` stays.
- The editor turns the same way once its tools are written for a turned view (iteration
  15, part R): its snaps and shift-locked angles are in site or screen terms and need
  checking then.
  Done in iteration 15 (part R): shapes keep to the site's axes, which are the
  drawing's; see [the editor](../editor.md).
- Wallboards keep the drawing up unless the browser showing them was turned once.

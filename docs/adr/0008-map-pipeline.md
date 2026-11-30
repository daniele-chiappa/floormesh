# 0008. Map pipeline: shapes, layer rules and generators

- **Status:** accepted; the safety of rule patterns superseded by [0044](0044-layer-rule-patterns-re2.md)
- **Date:** 2026-09-26

## Context

Sites are drawn in heterogeneous tools: architects deliver DXF/DWG in
millimetres, operations teams sketch zones in SVG editors, and some sites will
bring BIM models later. Layer naming follows each company's CAD standard.
Clients need renderer-neutral primitives ([ADR-0001](0001-renderer-agnostic-scene.md)).

## Decision

- **Three stages with plugin points.** *Importers* (per file type) produce
  `Shape`s: shapely polygons, lines and points, already in site metres, with
  their layer name and properties. *Layer rules* (first regex match wins,
  named groups become parameters) pick a *generator* for each layer.
  *Generators* turn a layer's shapes into primitives. Importers and generators
  are entry-point plugins.
- **Units and placement at import time.** Each source has `units`, `offset`
  and `rotation`, or an anchor-based calibration (a similarity fitted by least
  squares after flipping the SVG y axis, so no reflection is ever fitted).
- **Explicit rather than clever.** Whether a closed outline on a wall layer is
  a centre line or the wall itself is a parameter (`mode`), not a guess.
  Unmatched layers are skipped with a warning, never silently drawn.
- **Safe parsing.** SVG goes through defusedxml. DWG conversion runs an
  external program with a fixed argument list and a timeout. Rule patterns are
  length-limited.
- **Stable output.** Ids come from `data-id` or from the layer name and a
  counter; coordinates are rounded to millimetres; primitives are sorted. The
  same inputs always give the same scene, identified by a hash of the manifest,
  the files, the FloorMesh version and `PIPELINE_REVISION`, which keys the
  scene cache.
- **Zones are a by-product of the scene.** Zone primitives also become `Zone`s
  for the zone engine, so what users see and what raises `zone.entered` are the
  same polygons.
- **`scene.glb` is a convenience.** It contains only filled polygons and
  extrusions; `scene.json` remains the contract.

## Alternatives considered

- **Parse CAD on the client.** Rejected by ADR-0001.
- **Guess semantics from geometry** (thin rectangles are walls, …). Fragile
  and surprising; layer names are what CAD standards are for.
- **Converting DWG in pure Python.** No reliable library exists. Shipping a
  converter would bring GPL (LibreDWG) or proprietary (ODA) terms into the
  image.
- **One regex dialect safe against catastrophic backtracking (RE2).** An extra
  native dependency. Patterns come from authenticated editors and layer names
  are short, so length limits are enough for now.

## Consequences

- DXF layer names cannot contain `:`. Rules written as `zone[:_-]…` cover both
  CAD and SVG naming.
- Changing an importer's or generator's output requires bumping
  `PIPELINE_REVISION`, otherwise cached scenes stay stale.
- Builds are CPU-bound and synchronous; the service layer (step 9) runs them in
  a worker thread and caches them in the asset storage.

## Amendment (2026-10-06)

Length limits were not enough: a short pattern that backtracks can still hold a
build for minutes. Layer rule patterns, and a DXF source's `blocks_as_points`, now
run on RE2 ([ADR-0044](0044-layer-rule-patterns-re2.md)), which supersedes the
rejection of RE2 above. The 200-character limit stays.

## Amendment (2026-10-20)

Builds no longer run in worker threads: analyses, estimates and builds run in processes
of their own, bounded in time and memory ([ADR-0061](0061-map-jobs-in-processes.md)).

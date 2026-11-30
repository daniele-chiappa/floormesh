# 0016. A non-destructive map editor: one GeoJSON sketch per floor, over the CAD sources

- **Status:** accepted
- **Date:** 2026-09-27

## Context

Maps are built from uploaded drawings (SVG, DXF, DWG) by the pipeline:
importers, then layer rules, then generators (ADR-0008). Drafts,
previews, publishing and rollback rely on it (ADR-0009). Editors now need to
draw and correct zones, walls, racks and floors in the browser, place objects of
the widget library, and create maps without any drawing. The derived scene
cannot be edited in place: the next build would overwrite it, and it no longer
knows where its primitives came from.

## Decision

- **A sketch per floor.** What people draw is a GeoJSON `FeatureCollection` in
  site metres (`sketch/<floor>.geojson` in the draft), one more source of the
  floor next to its drawings. It goes through the same pipeline with a
  `geojson` importer, so versions, previews and rollback need nothing new.
- **Uploaded drawings are never modified.** Their elements can be hidden by
  id (`suppress` in the manifest) or copied into the sketch ("convert") and then
  hidden. The drawing itself stays as uploaded.
- **Features carry their meaning.** `properties.layer` names the layer and
  `properties.generator` may name the generator directly. What the editor
  draws is therefore independent of the layer rules, which still apply to
  everything else. Other properties are generator parameters (`height`,
  `levels`, `type`...), as SVG `data-*` attributes are.
- **Fixtures are points with a `widget`.** Objects of the widget library placed
  on the map (extinguishers, machines, doors) are versioned with the map and
  have no live state. They become `model` primitives referencing `widget:<id>`.
  Live, movable objects are entities, not map content (ADR-0018).
- **Metres, not degrees.** Sketch coordinates are site metres (ADR-0002), never
  geographic. The manifest's `units`, `offset` and `rotation` do not apply to
  sketches.

## Alternatives considered

- **Editing the built primitives.** The next build overwrites them, and
  nothing links them back to their source.
- **Writing into the uploaded SVG or DXF.** It needs a writer per format and
  loses what the tools that made the drawing understood, and uploads would no
  longer be what people uploaded.
- **A proprietary sketch format.** GeoJSON is readable, diffable and opened
  by common tools (QGIS, geojson.io with a local frame), and JSON Schema
  describes it.

## Consequences

- A floor builds in three phases: its drawings, then what `suppress` hides,
  then its sketch. Drawing ids never depend on the sketch, and a converted
  element keeps its id (and the views filtering on it). `suppress` hides only
  drawings. A sketch shape whose id is taken is built under another id, with
  a warning, and the editor avoids giving new shapes the drawings' ids.

- A moved CAD wall is a hidden wall plus a drawn one. "Convert to sketch" makes
  that one action.
- Sketch features without `generator` depend on the rules like any layer, so the
  editor always sets it.
- The contract bundle and `contracts/documents.schema.json` include
  `SketchDocument`, so editors validate sketches like views and manifests.

# 0057. Real drawings: what CAD hides, source filters, block rules and simplification

- **Status:** accepted
- **Date:** 2026-10-19

## Context

A plant's real drawing is not a tidy layer per concept. The first one imported (a
36 MB DXF of four halls) gave 212,000 primitives and a 68 MB scene once cropped by
hand: layers turned off in CAD, furniture and forklifts drawn as blocks, racks drawn
bay by bay, polylines cut into thousands of segments. Bringing it down to 17,000
primitives took a script outside the product that skipped the hidden layers, reduced
racks, pallets and carts to their outline, dropped the forklifts, joined the segments,
dropped what was under 3 cm and simplified within 5 mm. A plant trying FloorMesh on its
own stops there.

Layer rules ([ADR-0008](0008-map-pipeline.md)) cannot do it: they choose a generator
per layer once the importer has exploded every block and flattened every curve, and the
`ignore` generator throws the work away afterwards.

## Decision

**A DXF source says what to leave out**, in its `SourceSpec`, next to `units` and
`offset`: the manifest keeps why an element is missing, and the uploaded file stays the
source. DWG files get the same, through the DXF their converter writes. Each field is
off by default, so an existing manifest builds the same scene and `PIPELINE_REVISION`
stays as it is.

- **`skip_hidden: true`** leaves out what CAD does not show in the model space: entities
  on layers turned off or frozen, and entities flagged invisible. Inside a block,
  entities on layer `0` take the reference's layer (as before), so they follow its
  state; a reference on a frozen layer is left out whole, as CAD does, while one on a
  layer turned off still shows what it draws on other layers. A layer missing from the
  table counts as shown.
- **`layers: {include: [...], exclude: [...]}`**: RE2 patterns
  ([ADR-0044](0044-layer-rule-patterns-re2.md)) searched in the layer name, as above for
  layer `0`. No `include` means every layer; `exclude` wins. A block reference on an
  excluded layer is left out whole, without being exploded.
- **`blocks: [{match, action}]`**: rules by block name (RE2), the first match winning.
  `explode` is today's behaviour; `footprint` makes the reference a polygon on its
  layer, the smallest rotated rectangle around what the block draws, with the block's
  name (a rack, a pallet); `point` makes it a point as `blocks_as_points` does (a door,
  [ADR-0022](0022-procedural-models-and-openings.md)); `drop` leaves it out.
  `blocks_as_points` stays: it applies to references no rule names.
- **`crop`**: two corners of a rectangle, or a polygon, in the drawing's own coordinates
  and units, so the same part of the drawing stays in however the drawing is placed.
  Shapes are clipped to it; a block reference whose extents lie outside is skipped
  before it is exploded.
- **`merge: true`** joins the lines of a layer that share an end, to the millimetre, into
  polylines; a chain that closes becomes a polygon, as a closed polyline does.
- **`simplify: <m>`** removes vertices within that distance (Douglas–Peucker), keeping
  polygons valid.
- **`min_size: <m>`** drops lines and polygons that fit in a square of that side. Points
  are kept.

They apply in this order: while walking the model space and its blocks, `skip_hidden`,
`layers` and `blocks`; then curves are flattened (1 cm, as before) and `crop` clips; the
drawing is placed on the site (`units`, `offset`, `rotation`); then `merge`, `simplify`
and `min_size`, in metres. The build report counts, per floor, what each of them left
out.

**What a drawing holds is told before any build.** An analysis of a draft's DXF or DWG
file lists its layers (state in CAD, colour, entities by type, extents), its blocks
(name, references, size), its units and extents, and estimates the primitives and scene
size a choice of fields above would give. It runs in a worker thread, one at a time, and
is kept by the file's hash. The import assistant built on it writes these fields, with
`skip_hidden: true`, into the draft's manifest.

## Consequences

- Hidden layers are imported unless a source asks otherwise. A manifest written by hand
  has to say `skip_hidden: true`; the assistant does.
- Rebuilding a published version after an upgrade gives the scene it had: published
  scenes are cached by pipeline and rebuilt when the pipeline changes, so leaving hidden
  layers out by default would have removed shapes, and the zones and views using them,
  from maps nobody touched.
- Analysing a large DXF costs what reading it costs: ezdxf takes about ten times the
  file's size in memory, so analyses run one at a time, within the upload limit
  (`FLOORMESH_MAX_UPLOAD_MB`).
- The site's north, which the assistant also sets, is a separate decision.

## Alternatives considered

- **Saving a reduced DXF** instead of keeping rules: simpler to build, but the original
  is lost and nobody can tell what was left out, or change it.
- **Hidden layers left out by default**, with a field to bring them back: closer to what
  CAD shows, but an upgrade would change published maps (above).
- **More layer rules with `ignore`**: they run after every block is exploded and every
  curve flattened, apply to the whole map rather than one drawing, and cannot tell a
  block from its lines.
- **Crop in site coordinates**: it would move over the drawing whenever its placement
  changes.
- **Guessing racks, forklifts and furniture from their geometry**: as in ADR-0008,
  explicit rules rather than clever ones.

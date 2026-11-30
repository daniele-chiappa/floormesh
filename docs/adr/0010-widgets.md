# 0010. Widgets: packages, part-based meshes, server-side resolution

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Entities of the same kind must look alike across clients, change their look
with their state (fault, low battery) and with events (entering a danger
zone), and stay cheap to draw by the hundreds. Alternative clients must not
reimplement the rules ([ADR-0001](0001-renderer-agnostic-scene.md)).

## Decision

- **Self-contained packages** (`widget.yaml` + icon, optional model, templates,
  badges), validated in full when the server starts. The most specific `match`
  wins; a built-in `generic` widget draws the rest.
- **Parts as data.** Up to 16 parts per widget. Icons are SVG whose shapes carry
  `data-part`. The server triangulates them into flat meshes with vertex colours
  and a custom `_PART` glTF attribute. Models use the same two attributes, and
  procedural fallbacks write them too. A part is recoloured by one palette
  entry, so instanced drawing stays one draw call however many entities differ.
  Every declared part must exist in the icon and in the model.
- **Resolution on the server.** States (entity conditions) and events (bus
  events with a duration or a clearing event) are partial overrides, merged
  base → view override → states by priority → events by age. The server
  evaluates conditions and bindings, tracks event occurrences and their expiry,
  and sends the result with each entity.
- **Clearing defaults.** `until_cleared` ends on `zone.exited` of the same zone
  (for `zone.entered`), on `connector.restored` of the same source (for
  `connector.lost`), or on the rule's `until`. Connector events apply to every
  entity of their source.
- **YAML 1.2 booleans.** Configuration is read with only `true`/`false` as
  booleans, so a widget's `on:` key is not turned into `True`.
- **Public assets, served safely.** Widgets hold no site data and share-link
  visitors need them. Templates are served as `text/plain` and SVGs with a
  sandboxing CSP and `nosniff`. Clients sanitize rendered templates.

## Alternatives considered

- **Resolving states in the client.** Each client would need the expression
  language and the event bookkeeping, and could disagree with the server.
- **Textures or separate meshes per part.** More draw calls, and a different
  mechanism for 2D icons than for 3D models.
- **Rasterized icons.** Blurry at high zoom, and not recolourable per part.

## Consequences

- The resolved state is part of the WebSocket delta (step 11), and expiring
  events are reported through `drain_changed()`, so clients hear about them
  without polling.
- Icon support is deliberately small: filled shapes only (no strokes, text or
  gradients).
- Bindings on the procedural fallbacks have no nodes to move; real models name
  their nodes.

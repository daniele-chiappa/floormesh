# 0018. Widgets in the database, with versions; packages on disk are system widgets

- **Status:** accepted
- **Date:** 2026-09-27

## Context

Widgets are packages on disk (`widget.yaml`, an SVG icon with `data-part`
shapes, an optional `.glb` model, templates, badges), checked when the server
starts (ADR-0010). Defining or changing one means writing files on the server
and restarting it. The people who run a site should be able to create and
change widgets from the web client, see them in every state and event before
anyone else does, and publish them without a restart, with versions,
permissions and the same strict checks as packages on disk.

## Decision

- **Widgets in the database, versioned like maps.** `widgets` (one row per
  widget id, pointing at its published version), `widget_versions` (the
  definition as JSON, with a status: `draft`, `published` or `archived`; at
  most one draft per widget; a revision for `If-Match`) and `widget_files`
  (the icon, model, templates and badges of a version, stored by content in
  the asset storage, like map sources).
- **Packages on disk are system widgets.** The built-in ones and those of the
  configured directories stay read only. They can be cloned into the
  database; a published widget of the database with the id of a system
  widget replaces it, and deleting it brings the system widget back.
- **One loader, one set of checks.** A version is built into a
  `WidgetPackage` by the same code as a directory on disk: definition, files,
  parts used by the icon and by the model, sizes, template encoding. SVG files
  are parsed with `defusedxml` and refused if they contain scripts, event
  handlers or external references. A draft that does not build cannot be
  published.
- **A permission.** `widgets:manage` is a team permission for the whole
  workspace (widgets are not per map or view); instance administrators have
  it too, since widgets hold no personal or site data.
- **Publishing reloads.** The registry is rebuilt with the new package; the
  widget engine realigns the active events of the entities it draws, and the
  WebSocket tells clients (`widgets`, an additive message of protocol v1) to
  reload the library and redraw, without reconnecting. Drafts never reach the
  runtime: the studio previews them through their own endpoint.

## Alternatives considered

- **Writing packages to the widget directory.** No versions, no drafts, no
  rollback, and a writable directory in the server's image.
- **Git as the store.** Versions for free, but a dependency on a repository
  per installation, and no transactional publish with the rest of the state.
- **Widgets per map.** Widgets describe kinds of things; the same cart widget
  serves every site of a workspace. Views already choose which entities they
  show.

## Consequences

- The registry is no longer fixed at startup: code that keeps a
  `WidgetPackage` (fixtures of maps, thumbnails) must look it up again after
  a `widgets` message.
- Maps that use a widget as a fixture depend on it: the studio shows where a
  widget is used before it is deleted, and deleting a widget used by a
  published map is refused.
- The contract of widget definitions gains fields in later iterations (link
  widgets, state severities, relations: iteration 7) without migrations,
  since definitions are stored as JSON and validated by the same model.

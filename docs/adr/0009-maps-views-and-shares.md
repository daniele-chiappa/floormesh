# 0009. Maps, views and share links

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Editors must be able to change a map without disturbing the people watching
it, and to go back if something is wrong. Several views look at the same map.
Public views reach anonymous visitors, so what they expose must be deliberate.
The entity model gives a position a `floor`, but no site.

## Decision

- **One draft, published versions, archived versions.** A map has at most one
  draft. It starts as a copy of the published version, and publishing archives
  the previous one, so any archived version can be published again. Views, the
  zone engine and share links only ever use published versions.
- **Floor ids and zone ids are unique across the published maps of a
  workspace.** Publishing refuses a clash. An entity's `floor` therefore
  identifies its map, and zone ids in views and events are unambiguous, without
  adding a site to every position.
- **Readable URLs.** Maps and views are addressed by their slug
  (`/api/maps/demo-plant/floors/A1/scene.json`, `/v/logistics-agv`). A map's
  manifest always carries the map's slug as its `site`.
- **Content-addressed source files.** Uploads are stored under their SHA-256,
  and versions reference them, so a new draft copies no bytes. Builds run in a
  worker thread and are cached by source hash; the published version's hash is
  kept, so scenes are served from the cache.
- **404 for what you cannot see.** A map or view the caller cannot read answers
  404, like Gitea, so its existence does not leak. With read access but not
  enough for the action, the answer is 403.
- **Optimistic locking for views.** Views carry a revision, exposed as an
  `ETag`; `If-Match` refuses to overwrite a concurrent change (412).
- **Public views protect people by default.** A public view shows people
  `hidden` (default) or `aggregated`. Anything else needs an instance
  administrator and an explicit confirmation flag (spec §10.5).
- **Share links** exist only for public views and require `admin` access to
  create or revoke. The token is 256 random bits, returned once and stored as a
  SHA-256. Optional expiry, optional Argon2-hashed password (with failures
  throttled per link), and an embed flag. A link is dead once expired or
  revoked, or when its view stops being public. Revocation notifies listeners
  so that open connections can be closed. Visitors get the view's layout, never
  its filters.

## Alternatives considered

- **Several drafts per map** (branches). More flexible, but it needs merge
  rules. One draft is what the spec asks for.
- **Site-qualified floors in positions** (`demo-plant/A1`). Every connector
  would have to know the site; uniqueness at publish time costs nothing at
  runtime.
- **Share links on non-public views.** Two ways to reach the public from one
  view blur what "private" means.
- **Visible filters for share visitors.** Filters can reveal what is being
  watched (tags, attribute conditions); visitors need only the layout.

## Consequences

- Two maps cannot both have a floor `A1`. Sites choose distinct floor ids,
  which the documentation and the error message explain.
- The WebSocket subscription (step 11) resolves a view (or a share link),
  applies its filters and privacy, and closes connections of revoked links
  through the listener.
- Scenes whose cache is lost are rebuilt on demand from the stored source
  files.

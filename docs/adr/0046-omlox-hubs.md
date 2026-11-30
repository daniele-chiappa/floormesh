# 0046. omlox hubs: locations over the hub's WebSocket, WGS 84 by a georeference, fences as an attribute

- **Status:** accepted
- **Date:** 2026-10-06

## Context

The first version of the connectors (spec §7) fixed only the translation of an omlox
`Location` in the local frame. A real hub needs the transport (its WebSocket API, with
its authentication and reconnection), the names and types of its trackables, locations
in geographic coordinates (outdoor yards located by GNSS, hubs set up in WGS 84), and its
fences.

## Decision

- **Transport**: the hub's WebSocket API, `/v2/ws/socket`, subscribing to
  `location_updates` (and `fence_events` when asked), with the access token in each
  subscription's `params.access_token` and as a bearer on the handshake and the REST API.
  An `error` from the hub, or the connection closing, ends the instance's run: the
  connector supervisor starts it again, waiting longer each time, and `connector.lost`
  tells.
- **Trackables**: read from `/v2/trackables` at start and every `trackables_every`
  (5 minutes): the entity's `name`, and its kind from a property (`kind_property`) when
  it names one. A hub that cannot give them still gives locations.
- **Frames**: `local` coordinates are taken as the site's. WGS 84 (`EPSG:4326`) is
  placed by a `georeference` of the instance: the point of the earth at given site
  coordinates and the bearing of the site's x axis, on the plane tangent to the WGS 84
  ellipsoid there (east and north at that point, through earth-centred coordinates:
  under a centimetre off within a few kilometres). A geographic `course` becomes the
  heading. Other CRS are refused, location by location.
- **Fences**: the hub's fence entries and exits keep, on the trackable's entity, the
  attribute `omlox_fences` (the fences it is in). They are not FloorMesh zones: zones
  come from the maps, with their types, dwell times and permissions; widgets and alarm
  rules can read the attribute.

## Alternatives considered

- **`pyproj` for any CRS.** A large dependency for what a site needs: one geographic
  frame, near one point. A projected CRS can be added the same way if a hub needs it.
- **Fences as zone events.** Two sources of `zone.entered` for the same entity, with
  zones FloorMesh does not draw, would confuse views, history and alarms.
- **The hub's GeoJSON topic** (`location_updates:geojson`). Same data, less of it
  (no provider, no accuracy).

## Consequences

- `omlox` is a connector type (entry point), with a **Test connection** that reads the
  trackables, and the `token` held as a reference like every other secret.
- `websockets` becomes a direct dependency of the backend (it was one of uvicorn's).
- A hub in the local frame must have its zones placed as the site is; one per site
  frame per instance.

## Amendment (2026-10-06)

The first version placed WGS 84 points on a sphere of the earth's mean radius, not on
the ellipsoid: at 45° of latitude, distances came out 0.28% short towards the east and
0.06% long towards the north, 28 cm off at 100 m from the georeference and 2.7 m at a
kilometre. Points now go through earth-centred coordinates onto the plane tangent to
the ellipsoid, and the tests compare them with the length of a degree from the WGS 84
series, not with the same formula.

# 0035. Embedding in other sites: trusted origins, framed views, a message protocol, web components

- **Status:** accepted
- **Date:** 2026-10-02

## Context

In an intranet, FloorMesh lives inside other pages: a portal shows the logistics
map next to its own tables, and a department's page shows the alarms of its
benches or the state of one device. Those pages are the intranet's, on its own
origin (`https://intranet.example.com`), not FloorMesh's
(`https://floormesh.example.com`). They hold the person's access token
([ADR-0034](0034-external-json-web-tokens.md)), not a FloorMesh session.

Today only share links embed: `/s/<token>?embed=1` in a frame, from any origin
(`FLOORMESH_EMBED_ORIGINS`), read-only, without alarms, with people hidden. Every
other client page refuses to be framed (`frame-ancestors 'self'`). The API
answers no CORS preflight. The WebSocket takes the session cookie only from the
backend's own origin or one of `FLOORMESH_ALLOWED_ORIGINS`.

What has to hold:

- **Only the origins FloorMesh was told to trust** frame its pages, call its API
  with the person's cookie, or open a live view with it. Any other site gets
  nothing, as now.
- What the person sees embedded is what they see in FloorMesh itself: their
  permissions, their views, live.
- The host page and the embedded view work together (select an entity, follow
  it, hear about a click), without the host reading the view's insides.
- Small things stay small: the state of one device must not cost a 3D engine.

## Decision

- **One list of trusted origins**: `FLOORMESH_ALLOWED_ORIGINS` (exact origins,
  comma-separated) plus `FLOORMESH_PUBLIC_URL`, as `Settings.trusted_origins`
  already has them. The same list now governs:
  - **CORS** on `/api` and `/graphql`. The answer echoes the request's origin
    when it is trusted, never `*`, with credentials, the methods the API has,
    and the headers it reads (`Authorization`, `Content-Type`, `If-Match`,
    `X-FloorMesh-Request`). It exposes `ETag` and `Retry-After`, and says
    `Vary: Origin`. A preflight from any other origin gets no CORS headers, so
    the browser refuses. The CSRF header stays required on cookie requests:
    trusted pages may send it, others cannot.
  - **`frame-ancestors`** of the web client's pages: `'self'` and the trusted
    origins. Share pages keep `FLOORMESH_EMBED_ORIGINS` (default `*`).
  - **The WebSocket's `Origin`**, for a session cookie only. A bearer token is
    no ambient credential, so the origin does not matter for it, as
    `contracts/ws-protocol.md` says (the code was made to agree).
- **A signed-in view in a frame**: `/v/<slug>?embed=1` shows the view without the
  app's frame, as the person may see it.
  - Without a session, the page tells the host (`floormesh:auth-required`).
  - The host answers with the person's token (`floormesh:token`), which the
    page exchanges for a session bound to it (ADR-0034).
  - Before that session ends, the page asks for a newer token
    (`floormesh:token-expiring`).
- **A message protocol** between the host and the framed view, over
  `postMessage`, versioned (`{type: "floormesh:…", v: 1, …}`) and specified in
  `contracts/embed-protocol.md`, with JSON schemas in the contracts.
  - The host commands: `select`, `follow`, `highlight` (an entity, with a
    colour and a duration, or a place), `open-window`, `fit`.
  - The view tells: `ready`, `pick`, `selection`, `alarm`, `auth-required`,
    `token-expiring`, `error`. It says `ready` once its entities are in, so the
    host's first commands find them; a command it cannot do gets an `error`
    back (`bad_message`, `not_found`).
  - The messages are pydantic models like the WebSocket's (`EmbedFromHost`,
    `EmbedFromView`), so their schema and TypeScript types are generated.
  - The view takes messages only from its parent, and only when that parent's
    origin is trusted. It sends them to that origin, never to `*`.
- **Subscribing to a few entities**: the WebSocket's `subscribe` takes an
  optional `entities` list. Snapshots and deltas then carry only those, with
  the view's filters, privacy and permissions as before. This is an addition
  to protocol 1, so older clients see no difference.
- **Web components served by the backend**: `/embed/v1/floormesh.js`, one ES
  module built from the web client's own code (`vite.embed.config.ts`),
  without Vue or Three.js. The major version of the protocol is in the path.
  Any page may load it (CORS `*`: a module script from another origin needs
  it); what the components show needs a session.
  - `FloorMesh.configure({ server, token })` sets them up. With `token`, they
    exchange the person's token for a session; without it, they use the
    session cookie. Either way the cookie needs the same site.
  - `<floormesh-map>` frames the view (`/v/<slug>?embed=1`) and speaks the
    protocol for the page: it hands the frame the token, turns its attributes
    and methods into commands and the frame's messages into DOM events. The
    engine (about 1 MB) loads in the frame only, when there is a map.
  - `<floormesh-entity>`, `<floormesh-alarms>` and later `<floormesh-card>` stay
    light (about 20 kB gzipped together) and subscribe to only what they show.
  - They use shadow DOM, and CSS custom properties let the intranet's page
    restyle them. [docs/embedding.md](../embedding.md) is their guide.

## Alternatives considered

- **A separate list for each of CORS, frames and the WebSocket.** Three lists
  to keep in step, for one fact: which sites FloorMesh trusts.
- **Renaming the list `FLOORMESH_TRUSTED_ORIGINS`.** It would say better what
  the list now does. But the name would need an alias, and the settings read
  from `_FILE` by field name, so it would change every deployment for no
  behaviour. The documentation says what the list governs instead.
- **`Access-Control-Allow-Origin: *`.** Browsers refuse it with credentials,
  and it would let any site read what a person may read.
- **A token in the frame's URL** (`?token=…`). It ends up in logs, in
  `Referer` headers and in the browser's history, and it outlives the page.
  `postMessage` keeps it in memory.
- **A `filter` command** (show only some entities). A view already has its
  filters and layer rules, set by whoever made it, and the host can pick
  another view. Filtering on the host's side needs a vocabulary of its own
  (kinds, attributes, places) that layer rules would then have to agree with.
  It can come later as an addition to version 1, once an intranet needs it.
- **Only frames, or only web components.** Frames isolate FloorMesh from the
  host and need nothing built, but they are boxes. Components fit the host's
  layout and can be small. The intranet needs both.
- **The map's engine in the page**, `<floormesh-map>` mounting the map in its
  shadow root. A map is a box anyway, and the map is much of the application:
  windows, panels, the timeline, the session. In a shadow root, Vue's custom
  elements get the styles of their `.ce.vue` components only, so dozens of them
  would change for it. The map also listens on the window (keys) and notifies
  the person, which a host page would then share, and a fault of FloorMesh's
  would break the page. A frame keeps all that apart for the same cost of
  loading the engine only when a map is shown.
- **Cookies with `SameSite=None`** for embedding across sites. Browsers are
  phasing out third-party cookies. Across sites, a token on the WebSocket (a
  first `auth` message) is the way, and it can come later.

## Consequences

- An intranet on the same site (`intranet.example.com` and
  `floormesh.example.com`) embeds views and components with the person's own
  access. Across sites, embedding works only with share links until a token
  reaches the WebSocket.
- Trusting an origin trusts its pages with the person's FloorMesh session:
  only origins under the same administration belong in the list. A
  cross-site scripting hole on a trusted origin is one on FloorMesh.
- The embed protocol and the components are a public interface, versioned like
  the WebSocket's: a change that breaks hosts makes `/embed/v2/`.
- Many embedded components mean many live sessions: the per-view tick matters
  more.

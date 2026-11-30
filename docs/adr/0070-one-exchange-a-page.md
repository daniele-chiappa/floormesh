# 0070. One exchange of the token a page

- **Status:** accepted
- **Date:** 2026-11-17

## Context

An intranet page that embeds FloorMesh gives the web components the person's access token
(`FloorMesh.configure({ token })`, ADR-0035), which FloorMesh takes once: each token's
`jti` is exchanged for a session one time only, until its `exp` (ADR-0034), so that a token
read off a page or a log is worth one session at most.

A page that showed a map and light components together exchanged the same token twice.
The light components (`connection.ts`) exchanged it for their session. The map's frame
asked for a token at start (`floormesh:auth-required`), even with the browser signed in
already, and `<floormesh-map>` handed it the same one, which the frame exchanged again.
The second exchange was refused (`the token was exchanged already`), and the frame told
the page `floormesh:error` `token_refused`. Its view was open all the same, on the cookie
the first exchange had set, but the page heard of a failure, and which of the two messages
it heard last depended on which came first. The example intranet showed "FloorMesh: token
refused" over a live map now and then, in its tests too.

FloorMesh embedded works on one site only: its session is a cookie with `SameSite=Lax`,
which browsers send only within a site (docs/embedding.md). The frame, at FloorMesh's
origin under a page of the same site, has the same cookie as the components' requests.
The session the components got is the frame's already.

## Decision

**A page signs in once, and its map uses that session.**

- `<floormesh-map>` answers the frame's `floormesh:auth-required` (and
  `floormesh:token-expiring`) by signing the page in through the components' connection:
  the token exchanged once a page, whichever asks first, and renewed in time as before.
  It then tells the frame **`floormesh:session`** (a host message of protocol 1, no
  fields): the page signed in, use its session.
- The frame, told so, reads its session (`GET /api/auth/me`, with its cookie) and opens
  the view; it sets no timer of its own, since the page renews the session. When no
  session reaches it (FloorMesh on another site, cookies refused), it says
  `floormesh:error` with the code **`not_signed_in`** and why.
- A frame used without the components, by a page that speaks the protocol itself, is
  handed the token as before (`floormesh:token`) and exchanges it.
- The server does not change: one exchange a token stays the rule.

## Alternatives considered

- **A one-time code**: the components ask the server for a code bound to their session,
  hand it to the frame, and the frame trades it for a session of its own. On the same site
  that session is the same cookie: more API and a secret on the move, for nothing.
- **A second exchange let through** for a browser that holds the token's session already:
  an exception to the rule, in the server, for what the page can do by itself.
- **The frame does not ask when the browser is signed in**: it would no longer renew a
  session from the host's newer tokens when it is the only one on the page.

## Consequences

- A page with a map and light components exchanges the token once; the map no longer
  reports a refusal it did not have. A page with only a map exchanges it once too, through
  the element.
- The element and the frame come from the same server (`/embed/v1/floormesh.js` and the
  view), so a frame always knows `floormesh:session` when its element sends it. A host that
  speaks the protocol by itself and sends the token keeps working unchanged.
- A cross-site embedding, unsupported, now fails with `not_signed_in`, which says so, where
  the frame's own exchange had set a cookie the browser would not send back.

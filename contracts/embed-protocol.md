# FloorMesh embedding protocol, version 1

How a page of another site (the **host**) and a FloorMesh view framed in it talk
([ADR-0035](../docs/adr/0035-embedding-in-other-sites.md)). The view is
`/v/<slug>?embed=1` in an `<iframe>`, and they exchange messages with
`window.postMessage`.

Every message is a JSON-like object with a `type` that starts with
`floormesh:` and the protocol's version `v: 1`. A message with another version
is ignored.

## Who may talk

- The host's origin must be one FloorMesh trusts: `FLOORMESH_ALLOWED_ORIGINS`
  (or `FLOORMESH_PUBLIC_URL`). Only those origins may frame its pages.
- The view takes messages from its parent window only, from that origin only,
  and sends its own to that origin only, never to `*`.
- The host should check `event.origin` against FloorMesh's origin, and
  `event.source` against the frame's `contentWindow`.

## Signing in with the host's token

The host holds the person's access token from the intranet's identity service
(an issuer FloorMesh trusts, [ADR-0034](../docs/adr/0034-external-json-web-tokens.md)).
The view exchanges it for a FloorMesh session bound to the token. FloorMesh and
the host must be on the same site, for example `floormesh.example.com` and
`intranet.example.com`, for that session's cookie to reach the frame.

```
host                                          view (in the frame)
  │                                             │  loads; no session
  │◀──────────────────── floormesh:auth-required│
  │── floormesh:token { token } ───────────────▶│  POST /api/auth/token-exchange
  │◀────────────────────── floormesh:ready      │  the view is open
  │                  ...                        │
  │◀──── floormesh:token-expiring { expires_at }│  2 minutes before the session ends
  │── floormesh:token { token } ───────────────▶│  a newer token: the same session, longer
```

A view whose browser already has a session opens at once and still asks for a
token, so that its session is renewed with the host's.

A host that signed in to FloorMesh itself, as the web components do
([embedding.md](../docs/embedding.md), [ADR-0070](../docs/adr/0070-one-exchange-a-page.md)),
answers with `floormesh:session` instead: the view uses that session, the same
cookie on the same site, and the host renews it. A token is exchanged once, so the
view must not be handed one the host exchanged already.

```
host (signed in already)                      view (in the frame)
  │◀──────────────────── floormesh:auth-required│
  │── floormesh:session ───────────────────────▶│  GET /api/auth/me: the host's session
  │◀────────────────────── floormesh:ready      │  the view is open
```

When that session does not reach the view (FloorMesh on another site), it says
`floormesh:error` with the code `not_signed_in`.

## Commands and events

Once the view says `floormesh:ready`, the host may send it commands, and the view
tells the host what happens on the map. Their schemas are `EmbedFromHost` and
`EmbedFromView` in [floormesh.schema.json](floormesh.schema.json), and the
TypeScript types of the same names are in `frontend/src/generated/contracts.ts`.
Fields with a default may be left out.

A command the view cannot do gets a `floormesh:error` back: `bad_message` for a
message of version 1 that is not right (an unknown `type`, a field missing or
wrong), `not_found` for an entity, a floor, a template or a storage location the
view does not have, `search_failed` for a search the server could not answer,
`locked` for walls the view keeps as they are.

### From the host

| `type`                  | Fields | Meaning |
| ----------------------- | ------ | ------- |
| `floormesh:token`       | `token` (the access token) | Sign in, or renew the session, with this token |
| `floormesh:session`     | — | The host signed in to FloorMesh itself and keeps its session: use it, do not ask for a token |
| `floormesh:select`      | `entity` (`null`: none), `open` (default `true`) | Select an entity and centre the map on it; `open` also opens its popup, when its widget has one |
| `floormesh:follow`      | `entity` (`null`: stop) | Keep the map centred on an entity as it moves, across floors |
| `floormesh:highlight`   | `entity`, `place` (`{id, floor}`) or `locations` (1 to 500 `{code, map, floor}`, `map` and `floor` optional), `duration_ms` (default 5000, at most 600000), `color` (`#rrggbb`, optional) | Ring an entity for a while, frame a place (a zone) on its floor, or ring storage locations: those of the first one's floor (its own, or the one that has its code), until the next click or highlight |
| `floormesh:fit`         | — | Show the whole floor (and stop following) |
| `floormesh:walls`       | `mode` (`high`, `cut` or `low`) | Draw the walls in 3D whole, cut down where the camera looks into a building, or all down to their plinth, until who looks picks otherwise; refused (`locked`) when the view keeps its own ([views.md](../docs/views.md#view-definition)) |
| `floormesh:open-window` | `tool` (`alarms`, `places`, `rollcall`, `search`) or `entity` with `template` (default `popup`) | Open a tool panel, or an entity's window with one of its widget's templates |
| `floormesh:search`      | `query` (1 to 64 characters), `show` (default `true`) | Search the view as its Search panel does ([views.md](../docs/views.md#search)); the answer comes as `floormesh:search-results`. With `show`, the map shows what it found: the location whose code is the query, else the locations found, else those holding the first article, else the first entity |

### From the view

| `type`                     | Fields                 | When |
| -------------------------- | ---------------------- | ---- |
| `floormesh:auth-required`  | —                      | At start, and when the session ends (a newer token is needed) |
| `floormesh:token-expiring` | `expires_at` (ISO 8601) | Two minutes before the session from the last token ends |
| `floormesh:ready`          | `view` (its slug)      | The view is open and its entities are in: it takes commands |
| `floormesh:pick`           | `entity`, `link` (either may be `null`) | The person clicked the map: an entity, else a link, else nothing |
| `floormesh:selection`      | `entity` (`null`: none) | The entity selected changed (by a click or a command) |
| `floormesh:alarm`          | `alarm` (an `AlarmOccurrence`, as on the WebSocket) | An alarm of the view was raised, or raised again |
| `floormesh:search-results` | `results` (`SearchResults`, as `GET /api/views/{view}/search` gives them) | The answer to a `floormesh:search` |
| `floormesh:error`          | `code`, `message`      | Something failed: `token_refused`, `not_signed_in`, `bad_message`, `not_found`, `search_failed`, `locked` |

`floormesh:alarm` tells of the alarms the view shows, as the WebSocket does
([ws-protocol.md](ws-protocol.md#alarms)); an embedded view has no alarm panel
of its own unless the host opens it (`open-window` with `tool: "alarms"`).

## Example

```html
<iframe id="map" src="https://floormesh.example.com/v/logistics-agv?embed=1"></iframe>
<script type="module">
  const FLOORMESH = 'https://floormesh.example.com'
  const frame = document.getElementById('map')
  window.addEventListener('message', async (event) => {
    if (event.origin !== FLOORMESH || event.source !== frame.contentWindow) return
    const message = event.data
    if (message.type === 'floormesh:auth-required' || message.type === 'floormesh:token-expiring') {
      const token = await myIdentityService.accessToken() // the intranet's own
      frame.contentWindow.postMessage({ type: 'floormesh:token', v: 1, token }, FLOORMESH)
    } else if (message.type === 'floormesh:pick' && message.entity) {
      showDetails(message.entity) // the intranet's own panel
    }
  })

  // A row of the intranet's table shows its forklift on the map.
  function locate(forklift) {
    frame.contentWindow.postMessage(
      { type: 'floormesh:highlight', v: 1, entity: forklift, color: '#e5534b' },
      FLOORMESH,
    )
  }
</script>
```

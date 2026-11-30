# Embedding FloorMesh in other sites

An intranet's pages can show FloorMesh: a live map, the window of one device, a
card, the alarms of a view. People see what they see in FloorMesh itself, with their own
permissions ([ADR-0035](adr/0035-embedding-in-other-sites.md)). There are two
ways:

- the **web components**, `<floormesh-map>`, `<floormesh-entity>`,
  `<floormesh-card>`, `<floormesh-alarms>` and `<floormesh-search>`, from one script;
- the **frame** of a view and its message protocol, used directly
  ([contracts/embed-protocol.md](../contracts/embed-protocol.md)).

## What it needs

- **The same site.** FloorMesh and the intranet are under one registrable
  domain, such as `floormesh.example.com` and `intranet.example.com`. The
  session is FloorMesh's cookie, and browsers send it only within a site.
- **Trust.** FloorMesh is told which origins may embed it:
  `FLOORMESH_ALLOWED_ORIGINS=https://intranet.example.com` (exact origins,
  comma-separated; [deploy.md](deploy.md)). Only their pages may frame
  FloorMesh, call its API with the session and open live views with it. Trust
  only origins under the same administration: a script injected into one of
  their pages could act as the person in FloorMesh.
- **A way to sign in.** Either the person already has a FloorMesh session in
  this browser, or the intranet hands FloorMesh the access token from its
  identity service. FloorMesh must trust that service's tokens
  (`FLOORMESH_JWT_ISSUERS`, [ADR-0034](adr/0034-external-json-web-tokens.md)).
- **The intranet page's own policy.** If the page has a Content-Security-Policy,
  it must allow FloorMesh's origin in `script-src`, `connect-src` (with
  `wss://` for the WebSocket) and `frame-src`.

## The web components

```html
<floormesh-map view="logistics-agv" style="height: 600px"></floormesh-map>
<floormesh-entity view="logistics-agv" entity="agv-03"></floormesh-entity>
<floormesh-card view="production" card="card-1"></floormesh-card>
<floormesh-alarms view="control-room"></floormesh-alarms>
<floormesh-search view="logistics-agv"></floormesh-search>

<script type="module">
  import { FloorMesh } from 'https://floormesh.example.com/embed/v1/floormesh.js'

  FloorMesh.configure({ token: () => intranet.accessToken() })
</script>
```

`/embed/v1/floormesh.js` is one ES module of about 20 kB gzipped, without Vue
or Three.js. The `v1` in its path is the major version of the embedding
protocol: a change that breaks pages comes as `/embed/v2/`. Any page may load
the script, but what the components show needs a session.

### `FloorMesh.configure(options)`

| Option   | Meaning |
| -------- | ------- |
| `server` | FloorMesh's address, such as `https://floormesh.example.com`. By default, the one the script comes from. |
| `token`  | A function that gives the person's access token, as a string or a promise of one. The components call it when they need a session, and again two minutes before that session ends. Without it, they use the session the browser has. |

Configuring again connects the components again, with the new options.

### `<floormesh-map>`

A view in a frame: the whole map, with its windows and panels, as in FloorMesh.
Its engine (about 1 MB) loads in the frame only, isolated from the page. When
the frame asks to sign in, the element signs the page in with the token, once for
all the page's components, and tells the frame to use that session
([ADR-0070](adr/0070-one-exchange-a-page.md)); it turns the page's commands and
the map's events into the protocol's messages.

| Attribute | Meaning |
| --------- | ------- |
| `view`    | The view's slug |
| `select`  | An entity to select, the map centred on it and its popup open |
| `follow`  | An entity to keep the map centred on as it moves, from floor to floor (in 3D the camera climbs with it) |
| `walls`   | `high`, `cut` or `low`: how walls are drawn in 3D, unless the view keeps its own |

| Method | Does |
| ------ | ---- |
| `select(entity, open = true)` | Selects an entity (`null`: none), and opens its popup unless `open` is `false` |
| `follow(entity)` | Follows an entity across floors (`null`: stops) |
| `highlight({ entity } \| { place: { id, floor } } \| { locations: [{ code, map, floor }] }, { durationMs, color })` | Rings an entity for a while (5 seconds by default, in a `#rrggbb` colour), frames a place, or rings storage locations (by code; `map` and `floor` when known) until the next click |
| `fit()` | Shows the whole floor, and stops following |
| `setWalls(mode)` | Draws the walls in 3D whole (`high`), cut down where the camera looks into a building (`cut`) or all down (`low`); a view that keeps its walls answers `floormesh-error` with `locked` |
| `openWindow({ tool } \| { entity, template })` | Opens the `alarms`, `places`, `rollcall` or `search` panel, or an entity's window with one of its widget's templates (`popup` by default) |
| `search(query, { show })` | Searches the view as its Search panel does ([views.md](views.md#search)); `floormesh-search-results` tells what it found, and unless `show` is `false` the map shows it: the location whose code is the query, else the locations found, else those holding the first article, else the first entity |

Commands given before the view is ready wait for it. The element is 480 pixels
high unless the page says otherwise.

Its events carry the protocol's message as `detail`:

| Event | When |
| ----- | ---- |
| `floormesh-ready` | The view is open and takes commands |
| `floormesh-pick` | The person clicked the map: `entity`, else `link`, else neither |
| `floormesh-selection` | The selected entity changed (`entity`, or `null`) |
| `floormesh-alarm` | An alarm of the view was raised (`alarm`) |
| `floormesh-search-results` | The answer to `search` (`results`) |
| `floormesh-error` | A command failed, the token was refused (`token_refused`), or the page's session does not reach the view (`not_signed_in`: FloorMesh on another site) (`code`, `message`) |
| `floormesh-auth-required`, `floormesh-token-expiring` | The view asks to sign in; the element answers by itself when `token` is configured |

### `<floormesh-entity>`

One entity of a view, live, as its widget's template shows it. It subscribes to
that entity only, so it gets nothing else of the view
([ws-protocol.md](../contracts/ws-protocol.md#a-few-entities)).

| Attribute  | Meaning |
| ---------- | ------- |
| `view`     | The view's slug |
| `entity`   | The entity's id, as the view shows it (anonymized people go by their pseudonym) |
| `template` | Which of its widget's templates: `popup` by default, or `tooltip`, or another |

`floormesh-update` tells of each change: `detail.entity` is the entity as the
view shows it, or `null` when the view does not show it now.

### `<floormesh-card>`

A card of a view ([cards.md](cards.md)), live: its title, its content over the
values FloorMesh works out, and its buttons for people with `entities:operate`
on the view. It subscribes to the card and to the entities its buttons act on,
nothing else.

| Attribute | Meaning |
| --------- | ------- |
| `view`    | The view's slug |
| `card`    | The card's id |

A button runs as in FloorMesh: its confirmation is asked, the outcome is shown
under the buttons. One whose action asks for fields, or is not possible now, is
disabled: such actions are run in FloorMesh. Events: `floormesh-update`
(`detail.card`, or `null` when the view does not show it now) and
`floormesh-action` (`detail` `{entity, action, outcome}`, or `{entity, action,
error}`). `--floormesh-accent` and `--floormesh-danger` colour its buttons'
styles; `::part(title)` and `::part(buttons)` are its title and its buttons.

### `<floormesh-alarms>`

The open alarms of a view, live, the most urgent first. Its only attribute is
`view`. When the person picks one, `floormesh-alarm-select` carries it as
`detail.alarm`. The list is for reading: acknowledging and shelving stay in
FloorMesh.

### `<floormesh-search>`

A search box for a view, without its map: what the view's `search` offers
([views.md](views.md#search)), the codes of its storage locations, the articles they
hold, the entities it shows, with the person's rights. It asks as the person types and
lists what it found: locations, articles (each with the locations holding it, and
**Show all**), what is on the map. What the person picks shows on the
`<floormesh-map>` next to it: a location or an article's locations are rung, an entity
is selected.

| Attribute     | Meaning |
| ------------- | ------- |
| `view`        | The view's slug |
| `map`         | The id of the `<floormesh-map>` to show hits on; by default the page's first one of the same view |
| `placeholder` | The box's hint |

`search(query)` looks for something at once. Events: `floormesh-search-results`
(`detail.results`, each answer) and `floormesh-search-select` (`detail.hits`, what
the person picked). `::part(input)` is the box, `::part(results)` the list.

### Their look

The components draw in shadow roots, so the page's styles do not reach inside,
except through these custom properties:

| Property | Default |
| -------- | ------- |
| `--floormesh-font` | `14px/1.4 system-ui, sans-serif` |
| `--floormesh-color`, `--floormesh-muted` | `#1f2328`, `#656d76` |
| `--floormesh-background`, `--floormesh-border` | `#ffffff`, `#d0d7de` |
| `--floormesh-radius` | `6px` |
| `--floormesh-urgent`, `--floormesh-high`, `--floormesh-medium`, `--floormesh-low` | the alarm priorities' colours |

`::part(frame)` is the map's frame, and `::part(body)` the box of the others.
The map inside the frame keeps FloorMesh's own look.

### Their language

A component speaks the language of the nearest `lang`: its own attribute, a
container's, or the page's `<html lang>`. FloorMesh speaks English and Italian; for
any other language, and without a `lang`, the components speak English. Times and
numbers follow the same language. A component whose `lang` changes speaks the new one
at once.

```html
<html lang="it">
  …
  <floormesh-alarms view="control-room"></floormesh-alarms>   <!-- Italian -->
  <floormesh-alarms view="control-room" lang="en"></floormesh-alarms>
```

`<floormesh-map>` passes its language to its frame (`?embed=1&lang=it`): the view
speaks it there, over the language the person chose in FloorMesh, without changing
that choice. What comes from data (widgets' labels, alarm titles, the server's messages)
is as it is written.

## The frame alone

A page can frame a view without the script:
`<iframe src="https://floormesh.example.com/v/logistics-agv?embed=1">`. It then
answers the view's messages itself, as
[contracts/embed-protocol.md](../contracts/embed-protocol.md) describes. The
JSON schemas of the messages are `EmbedFromHost` and `EmbedFromView` in
[contracts/floormesh.schema.json](../contracts/floormesh.schema.json).

## The example intranet

[examples/intranet](../examples/intranet) is a page that signs the person in
with an identity service and embeds the components: a fleet table that selects,
highlights and follows vehicles on the map, a vehicle's window that follows the
clicks on the map, a view's alarms and, when the address names one, a card.

In development, `scripts/dev-jwt.sh` starts the token service, which serves the
page at `http://<FLOORMESH_DEV_HOST>:8190/`, and FloorMesh then trusts that
origin. Sign in as `jwt-operator`, password `floormesh`. The components come
from the Vite server, which builds `/embed/v1/floormesh.js` from its sources, and
which frames as FloorMesh does in production: its pages only by themselves and
the trusted origins, share links by `FLOORMESH_EMBED_ORIGINS` too.
Query parameters choose `floormesh` (its address), the `map` and `alarms` views,
the `entity`, and a `card` with its `card-view` (`production` by default).

## Limits

- **Across sites** (another registrable domain), the cookie does not reach
  FloorMesh, so the components cannot sign in. That needs a token sent on the
  WebSocket itself, which can come later. Share links
  (`/s/<token>?embed=1`) work from any site, read-only.
- **Each component opens its own WebSocket.** Components that name the same
  entities share one feed on the server, but every connection counts towards
  the per-user limit (`FLOORMESH_WS_MAX_CONNECTIONS_PER_USER`, 20 by default).
  A page with many cards may need it raised.

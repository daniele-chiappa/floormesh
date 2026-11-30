# GraphQL

`POST /graphql` answers read-only queries: configuration, maps, views, the
entities a view shows now, and position history for replay. There are no
mutations (changes go through REST) and no subscriptions (live updates go
through the [WebSocket](../contracts/ws-protocol.md)). The schema is published
in [`contracts/floormesh.graphql`](../contracts/floormesh.graphql)
([ADR-0013](adr/0013-read-only-graphql.md)).

## Requests

```sh
curl -s http://localhost:8000/graphql \
  -H 'content-type: application/json' -H 'X-FloorMesh-Request: 1' \
  -b 'floormesh_session=…' \
  -d '{"query": "{ me { username } views { slug title } }"}'
```

- Queries use `POST` with a JSON body. Queries over `GET` are refused.
- The API asks for the `X-FloorMesh-Request` header (CSRF protection) on every
  `POST`, `PUT`, `PATCH` and `DELETE` without a bearer token. GraphQL queries
  are `POST`, so they need it with the session cookie, or with no credential.
- The session cookie authenticates, or an [API token](api-tokens.md) as
  `Authorization: Bearer fmt_…` (which needs no `X-FloorMesh-Request`). Without
  either, only `me` (null),
  `authConfig`, `widgets` and `share` answer. Everything else is
  `UNAUTHENTICATED`.
- `GET /graphql` in a browser opens GraphiQL, unless `FLOORMESH_GRAPHQL_IDE=false`.
  Add the header `{"X-FloorMesh-Request": "1"}` in its headers pane.

## What you can ask

```graphql
query Wallboard($since: DateTime!) {
  view(slug: "logistics-agv") {
    title
    spec # the definition, as JSON
    live {
      floors
      persons # hidden | anonymized | aggregated | full, for you
      entities {
        id
        kind
        status
        attributes
        tags
        widget
        metrics # derived by the server over time (ADR-0026)
        alarm # its open alarms (ADR-0027)
        presence # offline for its silence, expected or not (ADR-0037)
        values # a card's values (ADR-0038)
        position {
          x
          y
          floor
          tsSource
        }
      }
      personCounts {
        floor
        zone
        count
      }
    }
    history(since: $since, entityIds: ["agv-02"]) {
      truncated
      trails {
        entityId
        kind
        points {
          ts
          x
          y
          floor
        }
      }
    }
  }
}
```

| Field                                                      | Needs              | Content                                                                                                                                                                                    |
| ---------------------------------------------------------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `me`, `authConfig`                                         | —                  | The signed-in user (or null), the login form's settings                                                                                                                                    |
| `widgets`                                                  | —                  | Widget packages, as `GET /api/widgets`                                                                                                                                                     |
| `connectors`                                               | signed in          | Connector health                                                                                                                                                                           |
| `maps`, `map(slug)`, `Map.scene(floor)`                    | `read`             | Maps and their published scenes                                                                                                                                                            |
| `views`, `view(slug)`                                      | `read`             | Views and their definition                                                                                                                                                                 |
| `View.live`, `View.history`                                | `read` on the view | Entities and trails through the view (below)                                                                                                                                               |
| `View.replayFrame(at)`, `View.events(since, until, types)` | `read` on the view | The view as it was, and its events then (JSON, as [REST](views.md#replays))                                                                                                                |
| `View.heatmap(floor, since, until, metric, cell)`          | `read` on the view | A heatmap of one of its floors (JSON, as [REST](views.md#heatmaps))                                                                                                                        |
| `View.analysis(since, until)`                              | `read` on the view | Stays in zones, roaming, doors and gates, alarms (JSON, as [REST](views.md#analyses))                                                                                                      |
| `View.places`                                              | `read` on the view | The tree of its places, with what it shows in each (JSON, as [REST](views.md#places))                                                                                                      |
| `View.canMove`                                             | `read` on the view | Whether you may place and move entities by hand in it (`entities:move`)                                                                                                                    |
| `View.alarms`, `View.alarm(id)`                            | `read` on the view | Its open alarms and whether you may acknowledge and shelve them; one alarm with its journal (JSON, as [REST](alarms.md#api))                                                               |
| `alarmRules`                                               | signed in          | The alarm rules (JSON, as `GET /api/alarm-rules`)                                                                                                                                          |
| `share(token, password)`                                   | a live share link  | Its view's camera, layers and default windows (`layout`), `live` and `places`; `history`, `replayFrame`, `events`, `heatmap` and `analysis` when the view says `replay`; never its filters |

A map or view you cannot read is `null`, exactly like an unknown one.

## Live entities and history

`live` is the WebSocket snapshot, computed by the same code: the view's
floors and filters, people hidden, pseudonymized, counted or shown according
to the view and to your `persons:full` permission, entities without their
`source`, and the `widget` resolved by the server.

`history(since, until, entityIds)` returns trails of the entities the view
shows now. For the view **as it was**, filters evaluated on the data of then,
ask `replayFrame(at)` and `events(since, until, types)`: the same answers as
the REST replay ([views.md](views.md#replays)). `history` shows:

- the entities the view shows **now**, under the same ids (`entityIds` takes
  those ids);
- only their samples on the view's floors, and, when the view filters by zone,
  only the samples inside those zones;
- trails of people only when the view shows them as they are (`full`, for
  you): none for people it hides, pseudonymizes or counts.

A replay covers at most 24 hours and returns at most 20 000 points. Beyond
that, `truncated` is true: ask for a shorter range. `until` defaults to now.
Like every look at the past, `history` keeps the replays' pace (120 requests a
minute, `RATE_LIMITED` beyond), a share link's only where the view is replayed
through its links, and a view showing people as they are writes it to the audit
log (`view.replay`, `what: history`).

## Errors and limits

| `extensions.code`   | Meaning                                                                           |
| ------------------- | --------------------------------------------------------------------------------- |
| `UNAUTHENTICATED`   | Sign in first                                                                     |
| `NOT_FOUND`         | Unknown view or dead share link                                                   |
| `PASSWORD_REQUIRED` | The share link needs its (correct) password                                       |
| `BAD_USER_INPUT`    | For example, a replay range over 24 hours                                         |
| `FORBIDDEN`         | A share link asking for the past of a view that is not replayed through its links |
| `RATE_LIMITED`      | Too many replays in a minute                                                      |
| `UNAVAILABLE`       | Views need a database                                                             |

Anything unexpected answers `Unexpected error.` without details. The server
logs the details. Queries are limited to 8 levels of nesting, 15 aliases and
2000 tokens.

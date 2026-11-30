# Contracts

Machine-readable contracts shared by the backend and every client
([ADR-0003](../docs/adr/0003-contract-generation.md)).

| File                    | Content                                                             |
| ----------------------- | ------------------------------------------------------------------- |
| `floormesh.schema.json` | JSON Schema 2020-12 bundle of every contract model, in `$defs`      |
| `ws-protocol.md`        | WebSocket protocol, version 1: live view subscriptions on `/ws`    |
| `embed-protocol.md`     | Embedding protocol, version 1: a framed view and its host page over `postMessage` |
| `agent-protocol.md`     | Agent protocol, version 1: a map's editor or a live view, the backend and the `agent` service |
| `floormesh.graphql`     | GraphQL schema (SDL) of the read-only `/graphql` endpoint          |
| `documents.schema.json` | Documents people write (view definitions, site manifests), in validation mode: what the backend accepts |
| `presets.json`          | What shapes are drawn as in the editor and by agents: a layer, a generator, first properties |
| `connector-fields.json` | Each connector type FloorMesh ships, its direction and the names of its config's fields (nested ones too), and all those names: what clients label a connector's form with |
| `editing/`              | Test vectors of the editor's operations, which its engine and the server's `floormesh.editing` both pass |

`floormesh.schema.json`, `documents.schema.json`, `presets.json`, `connector-fields.json` and `floormesh.graphql` are **generated** from the backend
(Pydantic models and the Strawberry schema), which are the source of truth. Do not edit it by hand. After changing a contract
model, regenerate the bundle and the frontend types from the repository root:

```sh
docker compose run --rm tools scripts/generate-contracts.sh
```

Reference a definition from another schema or tool as
`floormesh.schema.json#/$defs/<Name>`, for example `#/$defs/Entity` or
`#/$defs/FloorScene`. Coordinates follow
[ADR-0002](../docs/adr/0002-coordinate-system-and-units.md): meters, z-up,
radians, UTC timestamps.

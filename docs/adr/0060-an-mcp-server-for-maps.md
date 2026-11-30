# 0060. An MCP server for maps: in the backend, at `/mcp`, with the API's tokens

- **Status:** accepted
- **Date:** 2026-10-20

## Context

Agents are asked to read a site's maps and to make them: to trace a CAD plan into walls,
racks and zones, to say where a rack or a forklift is, to check a draft before someone
publishes it. They may be Claude Code, an application built on an agent SDK or a
customer's own. They speak the Model Context Protocol (MCP). What they need is in
FloorMesh's API, but as HTTP resources rather than a few tools a model can choose from,
and with results sized for a browser rather than for a model's context. Some of what the
editor does (converting a drawing's lines, series, rows of racks) exists only in its
TypeScript engine.

The protocol's 2026-07-28 revision made its core stateless: each request carries its
version and the client's capabilities, with no handshake and no session. That suits a
server reached with tokens, as FloorMesh's API is.

## Decision

**An MCP server inside the backend, at `/mcp`**, in the same process, built with the
official Python SDK (`mcp` 2.x). Its tools call the services that the REST routes call
(`MapService` and the others), never the API over HTTP. Permissions, audit, limits and
errors are therefore the API's by construction, and there is one thing to deploy.

**Streamable HTTP without sessions.**
- Requests of 2026-07-28 are answered one by one.
- Clients of earlier revisions (2024-11-05 to 2025-11-25) are served by the SDK's
  stateless transport, without `Mcp-Session-Id`.
- Answers are JSON, or server-sent events when a call reports its progress.

**The caller is a bearer.**
- `Authorization: Bearer` with an API token ([ADR-0031](0031-api-tokens.md)), or with an
  external issuer's JWT ([ADR-0034](0034-external-json-web-tokens.md)), as on the API and
  with the same permissions. A token on one map sees and changes that map only, and a
  read token changes nothing.
- The session cookie does not count on `/mcp` (401). If a browser's cookie opened the
  endpoint, a page elsewhere could make the browser call it.
- A request with an `Origin` that is not a trusted origin is refused (403), against DNS
  rebinding, as the specification requires. The trusted origins are
  `FLOORMESH_ALLOWED_ORIGINS` and the public URL's. Programs send no `Origin`.
- There is no CORS on `/mcp`.
- OAuth, which claude.ai's connectors need, is left for later.

**Tools.**
- **Names** are `snake_case`, a verb and what it acts on (`list_maps`,
  `find_elements`, `convert_drawing`). Maps are named by slug, floors by id, and elements
  by their id in the sketch or the scene.
- **Units** are the contracts' ([ADR-0002](0002-coordinate-system-and-units.md)): the
  site's metres, and radians counter-clockwise.
- **Results** are structured, with an output schema for each tool. The SDK also gives
  them as text, for clients that read only that.
- **Errors**:
  - A failure the caller can act on (not found, forbidden, invalid, a stale `expect`)
    is a tool error (`isError`), with the API's message, so the model reads it and tries
    another way.
  - Anything else is masked as `Error executing tool …`, and its traceback stays on the
    server.
  - Protocol errors are for faults of the protocol.
- **Size**: a result's text stays under 50 KB.
  - Lists come in pages of at most 200 items, with an opaque cursor.
  - Large things are summarised, with counts by kind and layer, and other tools look
    closer.
- **Annotations**: tools that only read are `readOnlyHint`, and those that discard or
  publish are `destructiveHint`.
- **Writes** change a map's draft only, never its published version.
  - A write may give the draft's ETag as `expect`. If the draft has changed since, the
    write is refused and the answer gives the current ETag.
  - Publishing through MCP is off unless the instance turns it on.
  - Deleting maps, rolling back and changing visibility are not exposed.

**Traces and limits.**
- Each tool call is a line in the server's log: the tool, the account, how long it took
  and its outcome.
- The changes a call makes are in the audit log with the token's account, as through the
  API, and with `via: mcp` and the tool.
- An account makes at most `FLOORMESH_MCP_CALLS_A_MINUTE` calls in a minute (120 by
  default). Past that, a call is a tool error that says to wait.
- `FLOORMESH_MCP_ENABLED=false` turns the server off.

**What a map holds is data.** The names of layers, blocks and elements, texts and
properties come from customers' drawings and from people. Results carry them in data
fields, never in the text that explains a result, and the server's instructions tell the
model so.

## Alternatives considered

- **A separate server calling the REST API**: a second thing to deploy, and a second
  place where permissions are understood, with every tool two hops away.
- **Tools generated from the OpenAPI document**: one tool for each of two hundred
  endpoints, shaped for HTTP clients rather than for a model, and nothing for what only
  the editor does.
- **A local stdio server**: each agent's machine would run FloorMesh's code and hold the
  database's or the API's credentials. Customers' agents reach a server.
- **The session cookie as well as tokens**: CSRF and DNS rebinding, on an endpoint that
  changes maps.

## Consequences

- `mcp` and its dependencies (MIT, BSD and Apache-2.0) ship in the image, and so does
  Pillow (MIT-CMU), which draws floors as images.
- An image of a floor shows a model the plan itself. `FLOORMESH_MCP_RENDER=false` keeps
  every plan of an instance from reaching a model as a picture.
- The SDK configures the root logger when that logger has no handler. `create_server`
  keeps it from doing so, and `logs.configure` keeps the SDK's per-request lines to
  warnings.
- Claude Code 2.1 speaks 2026-07-28 to the server, with the token in `--header`: it sends
  `server/discover`, then `tools/list`, and keeps `subscriptions/listen` open while it
  runs.
- The editor's operations that tools need are ported to Python (`floormesh.editing`),
  with test vectors that both languages pass (`contracts/editing/`). The presets and the
  default layer rules are defined in Python and written to `contracts/presets.json`.
- A floor's sketch and what its drawings hide change in one transaction
  (`POST …/draft/floors/{floor}/edit`), which the editor uses too; a draft can be thrown
  away (`DELETE …/draft`).
- An editor follows the draft it is open on over the WebSocket: an agent's change loads
  again at once, or stops the editor's saving, as at a conflict, when it has unsaved
  changes.

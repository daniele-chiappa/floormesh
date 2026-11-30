# API tokens

Machines use FloorMesh with **API tokens**: an MES reading where the AGVs are, a
script acknowledging alarms, a display client, an agent tracing a map. Each token acts as a service account
of its own, with the access it was given and nothing else
([ADR-0031](adr/0031-api-tokens.md)).

## Making one

Instance administrators make tokens on the **Tokens** page (in the header), or with
the API:

```sh
curl -s https://floormesh.example.com/api/tokens \
  -H 'content-type: application/json' -H 'X-FloorMesh-Request: 1' \
  -b 'floormesh_session=…' \
  -d '{"name": "MES", "access": "read",
       "resources": [{"type": "view", "id": "<the view id>"}],
       "expires_at": "2027-09-29T00:00:00Z"}'
```

| Field          | Meaning                                                                         |
| -------------- | ------------------------------------------------------------------------------- |
| `name`         | Who uses it; its service account is `token-<name>`                              |
| `access`       | `read`, or `write` (edit maps and views)                                        |
| `includes_all` | Every map and view; else only `resources`, a list of `{"type", "id"}`           |
| `permissions`  | As a team's: `persons:full`, `alarms:ack`, `entities:move`, …; not `maps:create` nor `views:create`. `connectors:push` lets it push to the `webhook-in` instances that name its account ([connectors.md](connectors.md#webhook-in-inbound)) |
| `expires_at`   | When it stops working; `null`: until it is revoked                              |

The answer holds the token's description (`token`: its id, name, `prefix`, service
account, …) and the token itself in `secret`, `fmt_…`, **this once**: only its hash is
kept. A token sees what it was given only: what is shared with the workspace is not
shared with a service account.

## Using one

Send it as `Authorization: Bearer fmt_…`. No `X-FloorMesh-Request` header is needed
with it.

```sh
# REST
curl -s https://floormesh.example.com/api/views -H 'Authorization: Bearer fmt_…'

# GraphQL
curl -s https://floormesh.example.com/graphql -H 'Authorization: Bearer fmt_…' \
  -H 'content-type: application/json' -d '{"query": "{ views { slug title } }"}'
```

```python
# The WebSocket (https://websockets.readthedocs.io)
import asyncio, json, websockets


async def main():
    async with websockets.connect(
        "wss://floormesh.example.com/ws",
        additional_headers={"Authorization": "Bearer fmt_…"},
    ) as ws:
        await ws.send(json.dumps({"type": "subscribe", "view": "logistics-agv"}))
        async for message in ws:
            print(json.loads(message)["type"])


asyncio.run(main())
```

What it does is audited under its service account.

## For agents

Agents (Claude Code, an application on an agent SDK, a customer's own) use a token
through the MCP server at `/mcp` ([mcp.md](mcp.md)), with the same access as here. Give
each agent a token of its own, as small as its work:

- **tracing or editing a map**: `write` on that map alone, expiring when the work is
  done; it changes the map's draft, never what views show (publishing stays with people
  unless the instance says otherwise);
- **answering questions**: `read` on the views or maps it answers on;
- never `includes_all` for an agent working on one site's plan, and never a token in a
  file that goes into git (`.mcp.json` can read it from the environment instead).

Its changes are audited under its service account, with `via: mcp` and the tool.

## Revoking one

**Revoke** on the Tokens page, or `DELETE /api/tokens/<id>`: the token stops
working for good, and its service account is deactivated (its name stays in the
audit log). Its live subscriptions end at once.

# HTTP integrations

An integration is another system's HTTP endpoint that FloorMesh calls: a test
bench's API, a warehouse system, a device's status page
([ADR-0036](adr/0036-http-integrations.md)). FloorMesh calls it from the server,
with the secrets the server keeps, and only the hosts it names.

People with the team permission `integrations:manage` (administrators have it)
write and try integrations on the **Integrations** page, or through
`/api/integrations`. Widgets' [actions](widgets.md#actions) and
[probes](widgets.md#probes), cards, and views' search of articles
([views.md](views.md#search)) then call them by id.

## A definition

```yaml
id: bench-analysis
title: Ask a bench for a detailed analysis
method: POST
url: https://bench-api.example.com/benches/{entity.attributes.bench}/analyses
headers:
  Authorization: Bearer {secrets.token}
secrets:
  token: env:BENCH_API_TOKEN
params:
  - id: depth
    label: Depth
    example: 2
body:
  depth: "{depth}"
allowed_hosts: [bench-api.example.com]
timeout: 10
results:
  state: $.state
  first_error: $.errors[0].code
```

| Field | Meaning |
| ----- | ------- |
| `id`, `title` | Its name, as calls use it, and what it is |
| `method` | `GET` (default), `POST`, `PUT`, `PATCH` or `DELETE` |
| `url` | A template. Each value put into it is percent-encoded, `/`, `?`, `#`, `@` and `&` included: a value cannot add a host, a path or a query. A placeholder of the URL without a value refuses the call |
| `headers` | Templates too; a value with a line break refuses the call |
| `body` | For `POST`, `PUT` and `PATCH`: JSON whose strings are templates. A string that is exactly one placeholder keeps its value's type (`"{depth}"` stays a number); in a longer text, a missing value reads as nothing |
| `secrets` | Where to read each secret: `env:NAME` (the server's environment) or `file:/run/secrets/name` (a Docker or Kubernetes secret). Never the value: a definition with a literal is refused |
| `params` | The values a call passes: `id` (`{id}` in the templates), `label`, `required` (true by default), `example` (for trying it) |
| `allowed_hosts` | The only hosts it may reach, redirects included: `host`, or `host:port` for that port only. A host written in `url` as it is must be one of them when the integration is saved; one from a parameter is checked at each call. Required |
| `timeout` | Seconds for the whole call: 5 by default, 30 at most |
| `max_response` | Bytes of the answer at most: 262144 by default, 4 MB at most; a longer answer fails the call |
| `cache_ttl` | Seconds a 2xx answer is reused for the same request: 0 (never) by default, an hour at most |
| `rate_limit` | Calls a minute at most, for everyone together: 60 by default |
| `results` | Values taken from a JSON answer with JSONPath (RFC 9535, the first match) |

The templates read:

- `{name}`: a parameter's value;
- `{entity.…}`: the entity the call is about, as FloorMesh has it (`entity.id`,
  `entity.attributes.host`, `entity.status`, `entity.tags.0`);
- `{secrets.name}`: a secret, read when the call is made.

`{{` and `}}` are literal braces.

## What a call gives

| Field | Meaning |
| ----- | ------- |
| `outcome` | `ok` (a 2xx answer), `failed` (another status, an answer too long, no connection), `timed_out` (no answer within `timeout`), `refused` (not sent: a host it may not reach, a parameter missing, the rate limit, a secret that cannot be read), `cached` (the same request's answer, a moment ago) |
| `status` | The HTTP status, when there was an answer |
| `values` | The `results`, `null` for a path that matched nothing |
| `error` | Why it failed or was refused; never a secret |
| `duration_ms` | How long it took |

Redirects are followed by hand, at most three, and only to allowed hosts: a
redirect elsewhere fails the call.

## Trying

The page's **Try it** calls the definition as written, saved or not, with the
parameters' sample values and, for `{entity.…}`, an entity's id. It shows the
outcome, the values and the answer (its first 16 KB), and never uses the cache.

## The log

Each integration keeps its last 200 calls, from the server's start: when, who
(a username, or the feature that called it), the method, scheme, host and path,
the outcome, the status, the duration and the error. Never the query nor the
body, and the secrets' values are taken out. The server's log has every call too
(`integration call`).

## The API

| Endpoint | What it does |
| -------- | ------------ |
| `GET /api/integrations` | The integrations, with their revisions |
| `POST /api/integrations` | Add one (JSON, or YAML with a YAML content type) |
| `POST /api/integrations/check` | Whether a definition could be saved, and what stops it |
| `POST /api/integrations/try` | `{definition, values, entity}`: call a definition not saved yet |
| `GET /api/integrations/{id}` | One; its revision is the `ETag` |
| `GET /api/integrations/{id}/yaml` | Its definition as YAML |
| `PUT /api/integrations/{id}` | Change it, with `If-Match` |
| `DELETE /api/integrations/{id}` | Remove it, with `If-Match` |
| `POST /api/integrations/{id}/try` | `{values, entity}`: call it with sample values |
| `GET /api/integrations/{id}/log` | Its calls since the server started |

Everything needs `integrations:manage`. Every change is audited
(`integration.create`, `.update`, `.delete`) with the definition, which holds no
secret.

# Operations

Watching a running FloorMesh: its metrics for Prometheus, its logs, and what to
be told about. Installing and updating it is [deploy.md](deploy.md).

## Metrics

`GET /metrics` answers in Prometheus's text format. It needs a token of its
own, `FLOORMESH_METRICS_TOKEN` (the production compose makes one:
`secrets/metrics_token`), sent as `Authorization: Bearer <token>`; without one
there is no `/metrics`, unless `FLOORMESH_METRICS_PUBLIC=true` (the development
stack), for a server nothing untrusted reaches.

```yaml
# prometheus.yml
scrape_configs:
  - job_name: floormesh
    scheme: https
    static_configs: [{ targets: [floormesh.example.com] }]
    authorization: { credentials_file: /etc/prometheus/floormesh_token }
```

| Metric                                              | Labels                          | What                                                        |
| --------------------------------------------------- | ------------------------------- | ----------------------------------------------------------- |
| `floormesh_build_info`                              | `version`                       | 1: the version running                                      |
| `floormesh_ready`                                   |                                 | 1 once every part of the backend has started (as `/ready`)  |
| `floormesh_connector_up`                            | `connector`, `type`, `direction` | 1 while the connector is connected                          |
| `floormesh_connector_state`                         | `connector`, `state`            | 1 for its state: `starting`, `connected`, `stale`, `error`, `stopped` |
| `floormesh_connector_messages_total`                | `connector`                     | Messages handled                                            |
| `floormesh_connector_rejected_total`                | `connector`                     | Inbound: patches refused; outbound: events not delivered    |
| `floormesh_connector_dropped_total`                 | `connector`                     | Lost for not keeping up: events out, messages in            |
| `floormesh_connector_last_message_timestamp_seconds` | `connector`                    | When it last handled a message                              |
| `floormesh_entities`                                | `source`                        | Live entities                                               |
| `floormesh_bus_queue_depth`                         | `subscriber`                    | Events waiting for a part of the backend                    |
| `floormesh_bus_dropped_total`                       | `subscriber`                    | Events a lagging part lost                                  |
| `floormesh_live_sessions`                           | `view`                          | Open live subscriptions (share links with their view)       |
| `floormesh_tick_seconds`                            | `loop`                          | Histogram: one round of `live` (100 ms), `metrics`, `alarms`, `notifications` |
| `floormesh_history_pending`                         | `kind`                          | History in memory, not written yet: `positions`, `states`, `events` |
| `floormesh_alarm_notifications_undelivered`         |                                 | Alarm notifications neither delivered nor given up          |
| `floormesh_map_job_seconds`                         | `kind`                          | Histogram: heavy work on maps' drawings, `analysis`, `estimate`, `floor` (the editor's), or a whole version's build by its status (`draft`, `published`, `archived`) |
| `process_*`, `python_*`                             |                                 | Memory, CPU, open files; the interpreter                    |

Disabled connectors are not listed: stopping one on purpose is no loss.

## Alerts and the dashboard

[`deploy/observability/`](../deploy/observability/) has examples to start from:

| File                                     | What                                                              |
| ---------------------------------------- | ----------------------------------------------------------------- |
| `prometheus/floormesh.rules.yml`         | Alerting rules (below)                                            |
| `prometheus/prometheus.yml`              | The scrape configuration, with the token                         |
| `grafana/dashboards/floormesh.json`      | The **FloorMesh** dashboard: readiness, connectors down, live sessions, entities, alarm notifications waiting, uptime; ingest and refusals by connector; tick durations by loop; live sessions by view; entities by source; the bus; history not written yet; memory and CPU; the connectors' table |
| `compose.yaml`                           | Prometheus (:9091) and Grafana (:3301) with both, to try them     |

| Alert                                  | When                                                             |
| -------------------------------------- | ---------------------------------------------------------------- |
| `FloorMeshDown`                        | `/metrics` not scraped for 2 minutes                             |
| `FloorMeshNotReady`                    | Up, not ready for 5 minutes (a part it needs does not work)      |
| `FloorMeshConnectorDown`               | A connector not connected for a minute: its entities are offline |
| `FloorMeshConnectorRefusingMessages`   | More than one message a second refused, for 10 minutes          |
| `FloorMeshConnectorLosingMessages`     | A connector lost messages or events in the last 5 minutes        |
| `FloorMeshSubscriberLagging`           | A part of the backend lost events in the last 5 minutes          |
| `FloorMeshNearCapacity`                | Load over 80% of the capacity measured at start, for 5 minutes   |
| `FloorMeshOverloaded`                  | Over its capacity (messages coalesce, or the loop 250 ms late), for 2 minutes |
| `FloorMeshLiveTickSlow`                | The live tick's 95th percentile over its 100 ms, for 10 minutes  |
| `FloorMeshAlarmNotificationsStuck`     | Alarm notifications waiting for 15 minutes: a channel is down    |
| `FloorMeshHistoryBacklog`              | More than 50,000 history records not written, for 10 minutes     |

To try them next to the production compose:

```sh
cd deploy/observability
cp ../production/secrets/metrics_token prometheus/floormesh_token
docker compose up -d          # it joins the network floormesh_default
```

The dashboard takes its Prometheus as a variable, so it imports into a Grafana
of your own (**Dashboards → New → Import**). The rules are checked by
`promtool check rules`.

## Logs

The server writes its log to its standard error, one line per event: JSON
objects in production (`FLOORMESH_LOG_FORMAT=json`, the production image's
default), lines for people otherwise (`console`). `FLOORMESH_LOG_LEVEL` is
`info` by default (`debug`, `info`, `warning`, `error`).

```json
{"event": "request", "method": "GET", "path": "/api/views", "status": 200, "ms": 4.2,
 "request_id": "9f1c2a7b0d3e4f51", "level": "info", "timestamp": "2026-09-29T08:00:00.1Z"}
```

- Every request gets an id: the `X-Request-ID` it came with (a proxy's), when
  it is 1–64 letters, digits, `.`, `_`, `:` or `-`, a new one otherwise. Every
  line written while it is served has it as `request_id`, and so does the
  response's `X-Request-ID`: what someone reports points at the lines.
- Each request ends with one `request` line: method, path, status and
  milliseconds (`/health`, `/ready` and `/metrics`, asked every few seconds, at
  `debug`). uvicorn's own lines come out in the same format.
- Connectors write their instance's id as `connector`.
- Each heavy job on a map's drawings ends with one `map job` line: its `kind` (as
  `floormesh_map_job_seconds` has it), `outcome` (`done`, `failed`), `seconds`, the
  map, and its `phases` in seconds: `import.read`, `import.walk`, `generate`,
  `scene`, `store` and the others. Phases nest (`import.read` is part of `import`),
  so they do not add up.

## The System page

**System** (in the header, for instance administrators) shows the version
running and since when, whether each part works (as `/ready`: the runtime, the
database, the schema's revision, the assets' storage), how many entities, live
views and connectors by state there are, and the last 200 warnings and errors
of the log with their request's id (`GET /api/system`), refreshed every five
seconds. The log of a single connector is on the Connectors page.

## Capacity

One backend is one process ([ADR-0005](adr/0005-ingestion-semantics.md)). When
it starts, before the connectors bring any load, it measures for about a second
what it can carry on this machine ([ADR-0033](adr/0033-capacity-measured-at-start.md)):
how much of a core it gets, what a message and an update sent to a live view
cost, and so about how many messages a second it can ingest, and how many
entity updates a second it can send to live views, using 70% of a core. The
figures are in its log at start (`capacity measured`), on the System page and
in `/metrics`:

| Metric                                           |                                                           |
| ------------------------------------------------ | --------------------------------------------------------- |
| `floormesh_capacity_messages_per_second`         | Messages it can ingest a second, with no live view        |
| `floormesh_capacity_view_updates_per_second`     | Entity updates its live views can work out a second (each view once) |
| `floormesh_capacity_session_updates_per_second`  | Entity updates it can send to live windows a second       |
| `floormesh_capacity_cpu_available`               | The share of a core it got while measuring                |

They are estimates: plan with them (a site ingesting 400 messages a second on a
server that says 1,000 has room for live views), and watch the load. Next to
them the System page says what the server carries now, refreshed every five
seconds:

- the messages its inbound connectors handle a second, and the entity updates it
  hands to live views a second (the last 30 s);
- what these cost at the costs measured at start, as a share of its capacity
  (`floormesh_load_ratio`, 1 is the capacity);
- the share of a core it uses;
- how late its event loop runs what is due (`floormesh_event_loop_lag_seconds`,
  a histogram): the first sign of more work than time, whatever the estimate says.

It is **near** its capacity past 80% of it, or with the loop 100 ms late at the
95th percentile over the last minute. It is **over** (`floormesh_overloaded`)
while MQTT messages coalesce, ingestion not keeping up, or the loop runs more
than 250 ms late at the 95th percentile, over the last 10 s (a late loop counts
after the first minute: starting is busy work, and every client reconnects then):
then new live views wait (next section). The page also says how far it could go at the current mix:
the messages a second it could take on besides, each feeding the views and
windows it feeds now, or the windows, seeing what the open ones see. Less than
0.9 of a core available means other work on the machine takes the CPU from
FloorMesh: the figures say what it gets now, not what it would get alone.
`FLOORMESH_CAPACITY_CHECK=false` turns the measure off.

Past its capacity the server protects its users rather than queue for minutes:

- **MQTT messages coalesce.** Once an inbound connector has 1,000 messages
  waiting, a message on a topic already waiting replaces it, where it stands: the
  positions shown stay recent. Counted in `floormesh_connector_coalesced_total`,
  and told once a minute in the connector's log.
- **New live views wait** while ingestion does not keep up (messages coalesce):
  they are refused with `server_busy`, and the web client tries again, backing
  off, with **busy** where it says **live**. Views already open go on. A late
  loop alone refuses no one: other work on the machine can make it late, and
  refusing the server's users would relieve nothing.
- `FLOORMESH_WS_MAX_SESSIONS` caps the live views open at once, for a site that
  wants a fixed limit (0, the default, sets none).
- `FLOORMESH_WS_COMPRESSION=false` sends live messages uncompressed. Browsers
  always ask for compression (permessage-deflate), and each session compresses
  every message for itself: with 100 sessions it is a fifth of the backend's
  time. Turn it off where the bytes cost less than the CPU, wall screens on the
  plant's network; keep it where views travel over the internet. The capacity
  measured at start counts it either way.

How far the load bench goes, and what is being done about it, is in
[performance.md](performance.md). When it falls
behind, `floormesh_connector_dropped_total` grows for inbound MQTT connectors
(their client discards what it cannot queue, and the connector's log says so
once a minute): the example alerts `FloorMeshConnectorLosingMessages` and
`FloorMeshSubscriberLagging` tell.

# Messages

An entity's **messages** are what is said about it, kept in its journal: a test
bench's error, a note an operator posted, what an integration answered to an
action. Each is an `entity.message` event:

| Field | Meaning |
| ----- | ------- |
| `entity_id` | The entity it is about |
| `severity` | `info`, `warning`, `error` or `critical` |
| `code` | The device's own code for it (`E12`), when it has one |
| `text` | What it says, 500 characters at most |
| `source` | Who said it: a connector's id, `api:<username>`, `action:<id>` |
| `data` | Details, as the source gave them (4 KB of JSON at most) |

People never have messages: a view never shows them as themselves.

## Where they come from

- **A device, through MQTT.** A `mqtt-generic` subscription may say that its
  messages also carry one ([connectors.md](connectors.md)):

  ```yaml
  subscriptions:
    - topic: "floormesh/demo-plant/entities/{kind}/{id}"
      mapping: { id: "{id}", kind: "{kind}", status: $.status }
      message:
        text: $.message
        severity: { path: $.severity, default: info }
        code: $.code
  ```

  A payload without a `message` tells nothing; a severity that is none of the four
  refuses it (the connector's health says why). A connector speaks only of its own
  entities.
- **The simulator.** An AGV's scheduled fault says why it stops, once, as it starts
  (`code` and `text` of the fault: `E12`, *Drive overcurrent: stopped* by default).
- **People and machines, through the API.**
  `POST /api/views/{view}/entities/{id}/messages` with
  `{"text": "...", "severity": "warning", "code": "W1", "data": {...}}`, by people
  or [API tokens](api-tokens.md) with `entities:operate` on the view. 120 a minute
  at most per user.
- **An action that calls an integration.** Its `post` makes one from the answer
  ([widgets.md](widgets.md#actions)), from `action:<id>`.
- **A probe.** An integration called when something happens to the entity, its answer
  posted from `probe:<id>` ([widgets.md](widgets.md#probes)).

## The journal

The history keeps messages like its other events
([history.md](history.md)), so an entity's journal goes back as far as the
history does. The entity's window lists its messages, the newest first, read again
every ten seconds while it is open, and older ones on demand; an entity that never
had one shows nothing. In a replay, the window lists those said until the instant
replayed, and follows it as the replay plays.

`GET /api/views/{view}/entities/{id}/messages?limit=50&before=<ts>` gives them, the
newest first: `{"messages": [...], "more": true}` when older ones are left (ask
again `before` the oldest). Anyone the view shows the entity to may read it; 1,000
at most a read.

## Alarms on messages

An event rule watches them ([alarms.md](alarms.md)):

```yaml
id: device-error
title: A device reported an error
priority: medium
scope: event
on: entity.message
when: "event.severity in ['error', 'critical']"
clear_after: 5m
message: "{id}: {event.text}"
```

The demo has this rule: `agv-03`'s faults raise it every two minutes.

# 0072. The agent in a live view

- **Status:** accepted
- **Date:** 2026-11-18

## Context

The map editor has an agent ([ADR-0071](0071-an-agent-in-the-map-editor.md)): a chat that
runs Claude Code through the Claude Agent SDK in a service of its own, with FloorMesh's MCP
server as its only tool and a delegated token that is the person's access on one map.

Live views are what people at work watch: a shift leader, the logistics office, safety.
Their questions are plain ("where is AGV 3?", "why has line B stopped?", "who is still
inside?") and the answers are spread over the view's entities, alarms, events and places,
which today people put together by hand: filters, windows, the events list, analyses. The
MCP server already reads a view as its watchers see it (`view_now`, `view_alarms`,
`route`), with the view's filters and privacy; it cannot read its events or places, nor
show anything on someone's map.

A view also shows people. Where they are, and under which name, is data about persons: on
its way to a model it leaves the instance.

## Decision

**The same agent in live views, read only: a tab of the view's side panel, "Agent", whose
conversations are on the view, with a delegated token that reads the view as anyone who
opens it sees it, and tools to read the view's events and places and to show things on the
asker's map.**

### Conversations on a view

- **One protocol**: the editor's messages on `/api/views/{slug}/agent`
  ([contracts/agent-protocol.md](../../contracts/agent-protocol.md)): open, say, stop; the
  conversation, the agent's text, its tool calls, the turn's end. A message carries what
  the view shows (`ViewContext`: the floor, the entity whose popup is open, those in kept
  windows, the part in view, the instant a replay shows) and no drawings. There is no
  Undo: there is no draft.
- **A conversation is on a map or on a view**, one of the two; a person's conversations on
  a view are theirs, kept 30 days, apart from those on maps. Turns, budget and sessions
  have the same limits as in the editor (`FLOORMESH_AGENT_*`); one turn at a time a
  conversation, and nobody's view is locked meanwhile.
- **On a replay**, the agent answers about now, and the panel says so; the instant the
  replay shows goes with the message, for the agent to look up its events.
- **Times**: a message carries the browser's time zone, and the backend adds the time;
  the agent tells times as the view shows them.
- **Asked to act** ("acknowledge this alarm", "send AGV 3 to the dock"), the agent says it
  cannot, and where in the view the person does it, and shows them.

### What the agent sees

- The delegated token of a view conversation gives `read` on the view and on its maps,
  never more, whatever the person may do there. It is worked out again at every call, and
  counts on `/mcp` only.
- **People as anyone who opens the view sees them**: hidden, as pseudonyms, or as counts a
  zone, never by name, even when the person who asks holds `persons:full`. Names do not go
  to the model.
- **Off where it should be**: a view says `agent: false` in its spec, and an instance sets
  `FLOORMESH_AGENT_VIEWS=false`; it is on wherever the editor's agent is, otherwise.
- Only people signed in have the panel: share links have no session, and the backend
  refuses them. Views framed in another page (`?embed=1`) do not offer it either, though
  their visitor may be signed in through the intranet's token: the page leaves the panel
  out, the backend would answer a session from either.

### Tools

Read only, through the MCP server, for any agent that may read the view:

- `view_events`: the view's recent events (status changes, alarms, zones entered and
  left), by entity, kind and time, from the history, with the view's privacy;
- `view_places`: the view's places (benches, departments, zones), with their status,
  pieces and the people there, as the view shows them.

And for the agent in a view alone:

- `show_on_view`: entities and places highlighted, storage locations ringed, framed once,
  on the map of the person the agent talks with, and nowhere else. They stay until the
  next message, until the note's × or until the page closes; each turn keeps what it
  showed last, for "Show again".

## Alternatives considered

- **An agent of its own for views**: a second service, a second protocol. The same one
  serves both; what changes is what a conversation is on, and what its token reads.
- **The person's own view of people for the agent**: more useful for a roll call, but the
  names of people reach the model; a view that shows names keeps them in FloorMesh.
- **Answers without tools** (one model call with the view's state in the prompt): no
  history, no paging through a large site, and no way to show what it means.
- **The agent acting in a view** (commands to vehicles, acknowledging alarms, calling a roll
  call): those need the person's confirmation at each step; left for later.

## Consequences

- People who watch a view can ask about it in words, and see the answer on the map.
- The MCP server gains two read tools useful to any agent, and one that only the agent in
  a view may call.
- A view's people never reach the model by name; the setting and the spec turn the agent
  off where even that is too much.
- Prompt injection through the data (devices' messages, entities' names, alarms' texts)
  reaches at worst what the agent says and shows: it can change nothing.

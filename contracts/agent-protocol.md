# FloorMesh agent protocol, version 1

How a map's editor talks with the agent ([ADR-0071](../docs/adr/0071-an-agent-in-the-map-editor.md)),
how a live view does ([ADR-0072](../docs/adr/0072-the-agent-in-a-live-view.md)), and how
the backend talks with the `agent` service that runs it. The models are
`floormesh.agent.protocol`; their JSON Schemas are in `floormesh.schema.json`
(`AgentFromEditor`, `AgentToEditor`, `AgentFromView`, `AgentToView`, `AgentFromBackend`,
`AgentFromService`) and their TypeScript types in `@floormesh/contracts`.

Every message is a JSON object with a `type` and the protocol's version `v: 1`. Unknown
fields are refused.

## The editor and the backend

The WebSocket is `/api/maps/{slug}/agent`. It is signed in by the session cookie, its
`Origin` must be a trusted origin, and the person must be able to edit the map. Messages
from the editor are 64 KiB at most. `GET /api/maps/{slug}/agent` (`AgentStatus`) tells
whether the agent is on, its limits, and the person's conversations on the map, the
latest first.

```
editor                                        backend
  ── open {conversation | null} ─────────────▶
  ◀──────────────────────────── conversation ─   (its turns so far, limits, undoable)
  ── say {text, context, attachments} ───────▶   (the editor saved its changes first)
  ◀─────────────────────────── turn_started ──   (the editor stays read-only)
  ◀── text · tool · tool_result · text … ─────   (the draft's revisions come on /ws)
  ◀──────────────────────────── turn_ended ───   (how, estimated cost, undoable)
  ── undo ───────────────────────────────────▶
  ◀──────────────────────────────── undone ───
```

### From the editor

| `type` | Fields | Meaning |
| --- | --- | --- |
| `open` | `conversation`: an id, or `null` for a new one | Open one of the person's conversations on this map |
| `say` | `text` (1–20,000 characters), `context`, `attachments` | Start a turn |
| `stop` | | Stop the turn under way: it ends `stopped` |
| `undo` | | Put the draft back as it was before the last turn |

`context` is what the person has in front of them: `floor` (the floor shown), `selection`
(the selected elements' `id` and `kind`, 200 at most) with `selected` (how many in all),
and `view_box` (the part shown, in the site's metres). `attachments` are drawings the
editor uploaded to the draft with the message, 10 at most: their `path` in the map's
files and the `floor` they were dropped on.

### From the backend

| `type` | Fields | Meaning |
| --- | --- | --- |
| `conversation` | `id`, `map` (or `view`), `status` (`idle`, `working`, `ended`), `turns`, `cost_usd`, `limits`, `undoable` | The conversation opened, with its turns so far |
| `turn_started` | `turn`, `at`, `said` | A turn started, with what the person said |
| `text` | `turn`, `delta` | A piece of the agent's text, as it writes it |
| `tool` | `turn`, `call`, `name`, `summary` | The agent calls one of the MCP server's tools |
| `tool_result` | `turn`, `call`, `ok`, `summary` | That call's result, in a line |
| `turn_ended` | `turn`, `status`, `cost_usd`, `message`, `undoable` | The turn ended |
| `undone` | `turn`, `etag` | The draft is back as it was before that turn |
| `error` | `code`, `message` | Something could not be done |

A turn's `status` is `done`, `stopped` (by the person), `max_turns` or `max_budget` (a
limit was reached: `message` says which) or `error`. `cost_usd` is what the agent
estimates the turn cost: it is no bill. `limits` gives the `model`, `max_turns` (tool
calls and answers a message may take) and `max_budget_usd` (what the conversation may
cost).

The draft's revisions do not come on this WebSocket: the editor follows the draft on
`/ws` as it does for anyone's changes ([ws-protocol.md](ws-protocol.md)).

### Conversations

A conversation is its person's alone. `open` with `null` starts a new one, which ends the
person's others on the map: an `ended` conversation is shown again, not continued. A turn
belongs to the backend: it goes on when its editor closes, every editor showing the
conversation is told what the agent does, and opening the conversation again shows the
turn so far. One turn at a time works on a map's draft.

### Undo

When a turn begins, the backend keeps the draft as it is: its manifest and its files by
their hash, which are never deleted. `undo` puts it back, as a revision of the person's
own from the editor (the audit log names the conversation and the turn), which editors
following the draft receive as any change. Only the last turn is taken back, once; it
stays in the conversation marked `undone`. Undo is refused (`not_undoable`) when the
draft changed after the turn, so that nothing done since is lost, and when the turn
published the map, rolled it back or threw its draft away. `turn_ended` says whether
Undo may take the turn back, and `conversation` which turn it would (`undoable`), while
the draft is as the turn left it.

The backend opens the conversation's session in the agent service for its first message,
and lets it go once no editor has shown the conversation for a while, or to make room for
another (the idlest first), revoking its token; the next message resumes it.

### Errors

| `code` | Closes the connection | When |
| --- | --- | --- |
| `bad_request` | yes | A message that is no message of this protocol |
| `unsupported_protocol` | yes | Another `v` |
| `unauthenticated` | yes | No session |
| `forbidden_origin` | yes | An `Origin` FloorMesh does not trust |
| `forbidden` | yes | The person may not edit this map, or the conversation is not theirs |
| `not_found` | yes | No such map, or no such conversation on it |
| `busy` | no | A turn is under way on this conversation, or on this draft in another one; or, opening a new conversation, in the person's current one |
| `too_many_conversations` | yes | The person, or the instance, has as many sessions at work as allowed |
| `limit` | no | The conversation's budget is spent |
| `not_undoable` | no | Nothing to undo; the turn was taken back already, published the map, rolled it back or threw its draft away; or the draft changed since |
| `agent_unavailable` | yes | The agent is off, or its service cannot be reached |
| `shutdown` | yes | The server is stopping |

Closing, the backend uses the close code of the HTTP status of the same meaning: 4400,
4401, 4403, 4404, 4429 and 4503; 1001 when it stops.

## A live view and the backend

A live view talks with the agent on `/api/views/{slug}/agent`, with a session cookie (share
links have none, and are refused), in the same messages ([ADR-0072](../docs/adr/0072-the-agent-in-a-live-view.md)).
Its token only reads: what the agent proposes to do, the backend carries out once the
person says yes ([ADR-0073](../docs/adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)).
A person's conversations on a view are theirs and apart from those on maps; `conversation`
names the `view`, and `undoable` is always `null`.

From the view: `open` and `stop` as from the editor, `say` with `text` and a `context`,
without attachments, and `decide`; no `undo`. The `context` is what the view shows:

| Field | Meaning |
| --- | --- |
| `floor` | The floor shown |
| `selected` | The entity whose popup is open |
| `windows` | The entities in kept windows, 20 at most |
| `view_box` | The part of the floor in view, in the site's metres; `null` in 3D |
| `replay_at` | The instant a replay shows; `null` live. The agent's tools read now |
| `time_zone` | The browser's time zone (`Europe/Rome`): the agent tells times in it |

The backend adds the time to each message. A view with `agent: false` in its definition,
or an instance with `FLOORMESH_AGENT_VIEWS=false`, refuses the connection
(`agent_unavailable`); `GET /api/views/{slug}/agent` says whether the agent is on there,
with the person's conversations on the view, to anyone who may read it.

From the backend, the editor's events, but `undone`, and two more:

| `type` | Fields | Meaning |
| --- | --- | --- |
| `show` | `turn`, `shown` | The agent shows something on the person's map (`show_on_view`) |
| `proposal` | `turn`, `proposal` | What the agent proposes to do (`propose_action`), sent again at each change of its status |

`shown` has the `floor`, `entities` (50 at most), `places` (zones, as the embedding
protocol's `{id, floor}`), `locations` (storage locations as `{code, map, floor}`, 500 at
most) and a `note`, a line the map shows by them; something at least. The view highlights
them and frames them once; they stay until the next message, until the person dismisses
them, or until the page closes. A
turn's record keeps what it showed last (`shown`), for the view's "Show again".

### Proposals

A `proposal` is an action the agent proposes and the person decides on, one at a time:

| Field | Meaning |
| --- | --- |
| `id` | The proposal's id: what `decide` names |
| `action` | What it does, by `kind`: `alarm` (`alarm`, `do`: `acknowledge` with a `note`, `silence`, `shelve` for a `duration` of a day at most, `unshelve`), `entity_action` (`entity`, `action`, `fields`, as the widget declares them), `stop_reason` (`entity`, `stop`, `reason`), `assignment` (`do`: `assign` a `person` to a `target` for a `shift` on a `date` or from `start` to `end`; `end` an `assignment`) |
| `text` | What it does, in words, written by FloorMesh from `action` |
| `phrase` | `text` as a `key` and its `params`, for the page to write it in the person's language (ADR-0074): `alarm.acknowledge`, `alarm.silence`, `alarm.shelve` (with `minutes`), `alarm.unshelve` (`title`, `subject`, `note`); `entity.action` (`action`, `entity`, `values`, `confirm`); `stop.reason` (`entity`, `began_at`, `reason`); `assign.shift`, `assign.span`, `assign.open` and `unassign.…` (`person`, `target`, `shift` and `date`, or `start_at` and `end_at`). Times are ISO 8601 in UTC |
| `why` | The agent's line on why |
| `shown` | What it acts on, as `show` has it |
| `status` | `waiting`; then `done`, `refused` (carried out, refused by the service), `declined` (the person said no), `stopped` (the turn was stopped) or `expired` (no answer in time) |
| `until` | When it stops waiting: `FLOORMESH_AGENT_PROPOSAL_WAIT` after it was made, 2 minutes unless the instance says otherwise |
| `outcome` | What came of it, or why it was refused |
| `outcome_phrase` | A done `outcome` as a `key` and its `params`: `done.acknowledged`, `done.acknowledgedClosed`, `done.silenced`, `done.shelved` (`until_at`), `done.shelvedNow`, `done.unshelved`, `done.done`, `done.accepted`, `done.reasonGiven` (`reason`), `done.assigned`, `done.unassigned`. A refusal's `outcome` is the service's words, as they are |
| `at` | When it was made |

The backend checks a proposal before it is sent, with the person's permissions and the
state of now; one the person could not carry out never reaches the page. While it waits,
the view answers with `{"type": "decide", "proposal": "<id>", "yes": true}` (or `false`);
yes carries it out as proposed, as the person, through the service the view's own controls
use. The first answer counts, from any of the conversation's pages, and all of them get
the proposal again as it ends; an answer that comes too late (after another, after it
expired or was stopped, after a restart) gets the proposal back as it is, alone. A
`decide` naming a proposal the conversation never had closes the connection
(`bad_request`). Stop, and a turn that ends, stop the proposal that waits. A page that
opens the conversation while one waits finds it in the turn under way. A turn's record
keeps its `proposals`, each with how it ended; one left waiting by a restart reads as
`stopped`. With `agent_actions: false` on the view or `FLOORMESH_AGENT_ACTIONS=false` the
agent proposes nothing.

## The backend and the agent service

One WebSocket a conversation, from the backend to the service on the internal network,
signed with the shared secret (`Authorization: Bearer`, `FLOORMESH_AGENT_SECRET`).

| From | `type` | Fields | Meaning |
| --- | --- | --- | --- |
| backend | `start` | `conversation`, `resume`, `system_prompt`, `mcp_url`, `mcp_token`, `model`, `effort`, `max_turns`, `max_budget_usd` | Open the conversation's session, or resume it (`resume`: the session `ready` gave) |
| backend | `say` | `turn`, `text` | A turn: the person's words with the editor's context and attachments written out |
| backend | `stop` | | Stop the turn under way |
| backend | `end` | | The conversation is over |
| service | `ready` | `session_id`, `tools`, `model` | The session is open; `tools` lists the tools of FloorMesh's MCP server the agent has |
| service | `text`, `tool`, `tool_result`, `turn_ended`, `error` | as above | What the agent does |

`mcp_token` is the conversation's delegated token, on `/mcp` only: the person's access on
the map only, or read on the view and its maps the person reads. The service checks that the agent has no other tool than FloorMesh's MCP
server's when the session opens, and again with the list Claude Code reports at a turn's
start; a session with others is not run (`agent_unavailable`). The backend refuses one
whose `tools` are not all FloorMesh's.

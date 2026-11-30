# The agent

FloorMesh's **Agent** lets people ask in words. In the map editor, those who edit a map ask
for it: "trace this plan's walls", "three rows of racks here", "add a floor above"; the
editor shows each change as the agent makes it
([ADR-0071](adr/0071-an-agent-in-the-map-editor.md)). In a live view, those who watch it
ask about what it shows: "where is AGV 3?", "why has line B stopped?", "what is offline
on this floor?"; the agent reads the view and shows on the map what it speaks of
([ADR-0072](adr/0072-the-agent-in-a-live-view.md)), and proposes what they ask it to do,
which FloorMesh carries out as them once they say yes
([ADR-0073](adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)).

The agent runs Claude Code through the Claude Agent SDK, in a service of its own, with
FloorMesh's MCP server ([mcp.md](mcp.md)) as its only tool; it acts as the person who asks,
on that map or that view alone.

## Asking for the map

In the map editor, **Agent** in the toolbar opens the panel on the right (when the
instance runs the agent). Write what you want and send it (`Ctrl+Enter`): the editor saves
your changes first, then the agent works on the draft. Its text comes as it writes it,
each tool call in a line under it (what it asked and what came of it, ✓ or ✗), and the
map changes as it goes, what each step touched outlined. Meanwhile the draft is
read-only for everyone editing it. **Stop** ends the turn; **Undo the last turn** puts the
draft back as it was before it. Each turn shows what the agent estimates it cost, and the
panel what the conversation has cost of its budget.

Each message carries what the editor shows: the floor, what is selected (200 elements at
most, by id and kind) and the part in view, so that "these racks" and "here" mean what
you see. Drawings dropped on the panel, or chosen with **Attach** (DXF, DWG, SVG,
GeoJSON; 10 a message), go to the draft's `drawings/` folder with the message, without
changing any floor: the agent looks at them and uses them as asked. They are your upload,
made before the turn: Undo leaves them.

A map with no floor yet has **Ask the agent** in its page's Floors section: the same panel,
so that the agent starts the map from nothing (its floors, then what stands on them). Its
floors appear on the page as it makes them; open one in the editor and the conversation
goes on there.

The panel goes on with your latest conversation on the map; **New conversation** starts
another, and the list keeps your earlier ones, to read again, for 30 days. A turn goes
on if you close the editor: open it again to see how it ended.

## Asking about a live view

In a live view, **Agent** by the view's title opens the **Agent** tab of the side panel,
the cursor in the message (when the instance runs the agent, for people signed in with
their account; not in views framed in another page, nor through share links). Anyone who
may read the view may ask. The agent answers from what the view shows now (each entity's
place, status, alarm, attributes and metrics: a bench's phase, order and pieces), what happened
in it (its events, and an entity's status over the day: since when it has stopped), its
places (departments, lines, benches, who is there, the shift and its break) and its maps
(where things are, and the way on foot).

What it speaks of shows on the map: a violet ring around each entity, which follows it,
a band around each zone, storage locations ringed, all framed once, and its note in a bar
over the map. They stay until your next message, or until the bar's ×; each answer that
showed something has **Show again**.

Ask it to do something you may do in the view ("take this alarm in charge", "mark the cart
as loaded", "give this stop the reason Material"), and it proposes it: a card in its answer
says, in FloorMesh's words, what it does, the agent's reason apart, and how long it waits
(2 minutes); the map shows what it acts on, and the **Agent** tab comes up if another was
open. **Do it** carries it out as you, with your permissions of that moment; **No** leaves
everything as it is. The card then says how it ended: done, refused (and why), declined,
stopped or no answer in time. The first answer counts, from any page of yours showing the
conversation.

Each message carries what the view shows: the floor, the entity whose popup is open and
those in kept windows, the part in view, and your time zone, so that the agent tells
times as the view shows them; the backend adds the time. In a replay, the panel says that
the agent answers about the view now: its tools read the present, and the message says
which instant the replay shows, for it to look up what happened then.

There is no Undo and nothing to attach: the agent in a view changes nothing itself. What
you ask it to do it proposes, as below; what it does not propose (moving things, an
evacuation), or anything in a view whose actions are off, it says where in the view you do,
and shows it. Your conversations on a view are yours, kept 30 days, apart from those on
maps.

## What it may do

In a map's editor:

- Whatever the person may do on the map, but delete it: read it, change its draft,
  publish it (unless `FLOORMESH_AGENT_PUBLISH=false`), throw the draft away. Through a
  **delegated token** made for the conversation, the person's access on that map alone,
  capped at `write`, good on `/mcp` only, worked out again at every call; it lasts a
  session of the agent, 12 hours at most, and ends with the conversation.
- Nothing else: Claude Code's own tools (shell, files, the web, subagents) are taken away,
  and no settings, memory or instructions are read from the service's disk. The service
  checks the agent's tools when a session opens, and again when Claude Code lists them at
  a turn's start, and runs no session with more.
- Its changes are audited as the person's, with `via: agent`, the conversation and the
  tool.

In a live view:

- Read the view and those of its maps the person may read, through a delegated token
  capped at `read`, with no permission: whatever the person may do there, the agent
  changes nothing itself, and sees people as anyone who opens the view does (hidden, by
  pseudonyms or as counts), never by name through `persons:full`. Names do not go to the
  model. A view whose people are shown by name to everyone (a public view, as its
  administrator confirmed) shows them so to the agent too.
- Show things on the map of the person it talks with (`show_on_view`), and nowhere else.
- Propose what the person asked it to do, one action at a time (`propose_action`,
  [ADR-0073](adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)): take an
  alarm in charge, silence, shelve or unshelve it; one of the actions an entity's widget
  offers them; a reason for a stop that has none; an assignment, or its end. FloorMesh
  checks it with the person's permissions first, writes what it does in its own words, and
  carries it out as the person once they say yes, within 2 minutes; on no, nothing happens. `view_actions`
  tells the agent what the person may do; `find_people` gives it the registry's people as
  references (`who-…`), never their names. Moving or making things, evacuations and roll
  calls are not proposed.
- A view says `agent: false` in its definition (**Signed-in viewers can ask the agent
  about it** in the view editor) to keep its data from the agent; an instance sets
  `FLOORMESH_AGENT_VIEWS=false`. Turned off while a conversation is open, the agent stops
  at its next call.
- A view says `agent_actions: false` (**The agent may propose actions, carried out once the
  person says yes** in the view editor) so that the agent only reads there; an instance sets
  `FLOORMESH_AGENT_ACTIONS=false`. The view's agent status says which (`actions`).

## The service

The `agent` service is built from [`agent/`](../agent) in the repository. **FloorMesh
publishes no image of it**: Claude Code is Anthropic's, under its terms, and whoever runs
it agrees to them and brings their own credentials.

```sh
docker build -t floormesh-agent agent/
```

It listens on port 8100 for FloorMesh's backend only (one WebSocket a conversation,
[contracts/agent-protocol.md](../contracts/agent-protocol.md)): keep it on the internal
network, with no port published.

| Setting | Meaning |
| --- | --- |
| `FLOORMESH_AGENT_SECRET` | Shared with the backend, which alone may open conversations (required) |
| `FLOORMESH_AGENT_SESSIONS` | Conversations open at once, at most (default 4); about 1 GiB of memory each |
| `FLOORMESH_AGENT_HOME` | Claude Code's configuration and the sessions' transcripts (`/var/lib/floormesh-agent`): a volume, so that conversations resume after a restart |
| `FLOORMESH_AGENT_SCRIPT` | Play this script instead of running Claude Code: tests only |

Its credentials are Claude Code's own:

- an Anthropic API key, `ANTHROPIC_API_KEY`, of an account whose terms cover the people
  who will use the agent;
- or a cloud provider: `CLAUDE_CODE_USE_BEDROCK=1` with AWS credentials,
  `CLAUDE_CODE_USE_VERTEX=1` with Google Cloud's, `CLAUDE_CODE_USE_FOUNDRY=1` with
  Azure's.

A personal Claude subscription (`CLAUDE_CODE_OAUTH_TOKEN`) is for a developer's own use
of their own instance only: Anthropic's terms do not let one person's plan serve other
people's requests.

Run it as the image does, as a non-root user, and harden the container: no capabilities,
no new privileges, a read-only filesystem with `/tmp` in memory and the home a volume,
memory and CPU limits. The development stack's `agent` service shows how
(`deploy/docker-compose.yml`).

## In FloorMesh

FloorMesh's backend opens the conversations: it needs the MCP server
(`FLOORMESH_MCP_ENABLED`, on by default) and these settings.

| Setting | Default | Meaning |
| --- | --- | --- |
| `FLOORMESH_AGENT_URL` | | The service, as the backend reaches it (`http://agent:8100`): the agent is off without it |
| `FLOORMESH_AGENT_SECRET` | | The service's `FLOORMESH_AGENT_SECRET` |
| `FLOORMESH_AGENT_MCP_URL` | `http://backend:8000/mcp` | FloorMesh's MCP server, as the service reaches it |
| `FLOORMESH_AGENT_MODEL` | `claude-opus-5-5` | The model |
| `FLOORMESH_AGENT_EFFORT` | `medium` | How hard it thinks: `low`, `medium`, `high`, `xhigh`, `max` |
| `FLOORMESH_AGENT_MAX_TURNS` | `40` | Tool calls and answers one message may take |
| `FLOORMESH_AGENT_MAX_BUDGET_USD` | `5` | What a conversation may cost, as the agent estimates it: then a new one is needed |
| `FLOORMESH_AGENT_MAX_CONVERSATIONS` | `4` | Sessions open in the service at once: as many as it holds |
| `FLOORMESH_AGENT_PER_PERSON` | `1` | Sessions open at once for each person |
| `FLOORMESH_AGENT_IDLE` | `30m` | How long a session stays open once no editor or view shows its conversation |
| `FLOORMESH_AGENT_TURN_TIMEOUT` | `30m` | How long a turn may take before it is stopped |
| `FLOORMESH_AGENT_HISTORY` | `720h` | How long conversations are kept after their last message (30 days) |
| `FLOORMESH_AGENT_PUBLISH` | `true` | `false` so that the agent never publishes |
| `FLOORMESH_AGENT_VIEWS` | `true` | `false` so that the agent is in map editors only, and no live view's data reaches it ([ADR-0072](adr/0072-the-agent-in-a-live-view.md)) |
| `FLOORMESH_AGENT_ACTIONS` | `true` | `false` so that the agent in a live view only reads: it proposes no action ([ADR-0073](adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md)) |
| `FLOORMESH_AGENT_PROPOSAL_WAIT` | `2m` | How long an action the agent proposes waits for the person's yes or no |

**Undo** puts the draft back as it was before the last turn, while nothing else changed
it since; it cannot take back a turn that published the map, rolled it back or threw its
draft away (`FLOORMESH_AGENT_PUBLISH=false` keeps the agent from publishing).

A person's conversations are theirs alone, on a map or on a view; the panel lists them, the
latest first. A new conversation ends the one before, which can still be read. A turn goes
on when its page closes, and the conversation shows it when opened again. A session is
let go once no page has shown its conversation for `FLOORMESH_AGENT_IDLE`, or to make
room for another (the idlest first): its token is revoked, and the next message resumes
it. Sessions in views and in editors share the same limits. One turn at a time works on a
map's draft; a view's turns lock nothing. Costs are the agent's estimates, shown with each
turn: they are no bill.

## In development

```sh
docker compose --profile agent up -d agent      # with CLAUDE_CODE_OAUTH_TOKEN in deploy/.env;
                                                # the development backend is set to reach it
docker compose --profile agent build agent      # after changing agent/
```

The service's own checks run in `scripts/check.sh` (ruff, mypy, pytest, in a virtual
environment of its own). Its tests play scripts against a FloorMesh of their own, and never
call the model.

### Without a model

With `FLOORMESH_AGENT_SCRIPT` the service plays a YAML script instead of running Claude
Code: the same protocol, FloorMesh's MCP tools called for real with the conversation's
delegated token, nothing spent. A turn with `when` plays for each message that holds its
label (`[racks]`); the others play in order, one for each message no label picks. `{map}`
in what a step says or in its arguments is the conversation's map, and `{view}` its view in
a live view:

```yaml
turns:
  - when: "[racks]"
    steps:
      - say: "A rack by the north wall,"
      - call: edit_features
        arguments: { map: "{map}", floor: G, add: [{ preset: racks, geometry: {...} }] }
      - pause: 0.3            # seconds, cut short by Stop
      - wait_for_stop: true   # until Stop; the turn ends `stopped`
```

The acceptance suite's script is `frontend/e2e/fixtures/agent.yaml`, which the service
mounts at `/etc/floormesh-agent/e2e.yaml`; CI's e2e job plays it, and so does a
developer's stack for `e2e/i23-agent.spec.ts`, `e2e/i24-view-agent.spec.ts` and
`e2e/i25-view-agent-acts.spec.ts` (after
`docker compose --profile agent build agent`, when the service's code changed):

```sh
FLOORMESH_AGENT_SCRIPT=/etc/floormesh-agent/e2e.yaml docker compose --profile agent up -d --no-deps agent
```

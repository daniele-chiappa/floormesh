# 0073. The agent acts in a live view, once the person says yes

- **Status:** accepted
- **Date:** 2026-11-20

## Context

In a live view the agent reads what the view shows, what happened in it and its places, and
shows on the asker's map what it speaks of ([ADR-0072](0072-the-agent-in-a-live-view.md)).
It changes nothing: its delegated token reads the view, with no team permission. Asked to
act ("take this alarm in charge", "stop AGV 3"), it says where in the view the person does
it, and shows it.

What people do in a view goes through a handful of services, each behind a team
permission: alarms (`alarms:ack`, `alarms:shelve`), the actions an entity's widget declares
(`entities:operate`: a bench's start, a vehicle's stop, a siren's test), a stop's reason
(`entities:operate`), assignments (`assignments:edit`), and others (moving entities, cables,
an evacuation). None of them is an MCP tool.

ADR-0072 rests on a guarantee: text written into the view's data (a device's message, an
entity's name, an alarm's text) can at worst change what the agent says and shows. An
agent that acts must keep it.

## Decision

**The agent proposes one action at a time; the person sees what it does and says yes or
no; on yes the backend carries out that very proposal, as the person, through the services
and checks a person's own action goes through. The agent's token still only reads.**

### A proposal

- **One tool**, `propose_action`, for FloorMesh's agent in a live view only (as
  `show_on_view`). An action is one of four kinds:
  - `alarm`: take it in charge (with a note), silence its sirens, shelve it (a day at most)
    or take it back from the shelf;
  - `entity_action`: one of the actions the entity's widget declares, with its fields;
  - `stop_reason`: a reason for a stop that has none;
  - `assignment`: someone assigned to an entity or a place, or an assignment ended.
  Moving or making entities, cables, and evacuations and roll calls are not proposed: the
  agent points to where the person does them.
- **Checked at once**, with the person's permissions and the state of now: the permission
  of the kind, the action offered now (a widget action's `when`) and its fields, the alarm
  open and in a state it applies to, the stop without a reason. What the person could not
  do is refused before they see it, and the agent is told why.
- **What the person sees**: a card in the Agent tab. Its text is FloorMesh's, written from
  the structured action ("Take the alarm of wb-a2 in charge, with the note …"); the
  agent's own line, `why`, comes apart and as the agent's. What the action acts on is
  highlighted on the map. **Do it** and **No**, and how long it waits: 2 minutes. The card
  cannot change the proposal; to change it, the person says no and asks again.
- **On yes** the backend checks again (things may have changed) and carries it out through
  the same service as the panel would, with the person's permissions of that moment, under
  the audit's `via: agent`, with the conversation and the proposal. What came of it goes
  back to the agent as the tool's result, and to every page of the conversation.
- **On no, on Stop, or when nobody answers in time**, nothing happens; the agent is told
  which. One proposal waits at a time in a conversation (the tool waits for the answer),
  and the first answer counts: other pages see it decided. A page that opens the
  conversation while a proposal waits sees it.

### The protocol

- The view gets `proposal` (an `AgentProposal`: its id, the action, the text, `why`, what
  it shows, `status`, `until`, `outcome`), sent again at each change of status: `waiting`,
  then `done`, `refused` (on yes, when the service refused: the reason in `outcome`),
  `declined`, `stopped` or `expired`.
- The view sends `decide` with the proposal's id and `yes`. Too late, the backend sends the
  proposal back as it is.
- A turn's record keeps its proposals with how they ended, as it keeps what it showed.

### Switches and the audit

- Proposals are on wherever the agent is. A view turns them off with `agent_actions: false`
  (a checkbox in the view editor), an instance with `FLOORMESH_AGENT_ACTIONS=false`: the
  agent then only reads, as before.
- Actions the agent proposed are audited as the person's, `via: agent`. A stop's reason and
  an assignment, which had no audit entry by any way, get one.

## Alternatives considered

- **The person's permissions in the agent's token**, each write tool waiting for a yes:
  the token could write, and the guarantee of ADR-0072 would rest on every tool remembering
  to ask.
- **The page carries the action out**, with the API a person's click uses: two ways for the
  same action, and a page that could change the fields on the way.
- **Trust for a conversation** (one yes for what follows): one misread sentence, and the
  agent acts alone.
- **Several actions under one yes**: fewer clicks, but a yes to a list is read less
  carefully than a yes to one thing.

## Consequences

- People ask the agent to do what they would do in the view, and do it with one click,
  where they asked.
- The agent's token still reads only; text in the data can at worst make the agent
  propose something, which a person with the permission must accept, reading FloorMesh's
  own words for it.
- A turn may wait for the person, up to 2 minutes for each proposal, within its limits.
- The MCP server gains a tool that only the agent in a view may call, and that waits; the
  agent service's MCP client must allow a call that long.

## Amendment (2026-11-25)

FloorMesh's words for a proposal, and for what came of it, reach the page in the person's
language (ADR-0074): beside `text` and `outcome`, which stay English for the agent and the
API, a proposal carries `phrase` and, once done, `outcome_phrase`, a key and the values the
sentence names, which the page writes in its language. A refusal stays the service's words.
The English names the action as the interface does: an alarm is acknowledged, no longer
taken in charge.

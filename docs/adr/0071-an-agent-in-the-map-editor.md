# 0071. An agent in the map editor

- **Status:** accepted
- **Date:** 2026-11-17

## Context

FloorMesh serves the Model Context Protocol at `/mcp` ([ADR-0060](0060-an-mcp-server-for-maps.md)):
an agent reads a site's maps and changes a map's draft, one revision and one audit entry a
call, and an editor open on the draft loads each change. The agent, though, lives outside
FloorMesh: Claude Code in someone's terminal, or a program of the customer's, with an API
token an administrator made by hand for it.

People who edit a map should be able to ask for it in the editor ("trace this plan's
walls", "three rows of racks here"), and watch the map change as the agent works. That
needs an agent FloorMesh runs, a way for it to act as the person who asks and no more, and
a chat in the editor.

Claude Code is packaged as a library, the Claude Agent SDK: a Python package that brings
Claude Code's own binary, holds a conversation open, streams what the model writes and
calls, stops a turn, and resumes a session. Its terms bear on how FloorMesh may use it:

- the Python package is MIT, but the binary it runs is Anthropic's, under its Commercial
  Terms; running it in a product means agreeing to them and running it unmodified;
- each end user authenticates with credentials of their own: an organization's API key
  for its own authorized users is fine, a personal Pro or Max plan routing other people's
  requests is not, nor is offering claude.ai's sign-in;
- "Claude Code" may not be part of a product's name; a product may say that it runs
  Claude Code.

## Decision

**A chat panel in the map editor, "Agent", backed by an `agent` service that runs Claude
Code through the Claude Agent SDK, with FloorMesh's MCP server as its only tool.**

### Three hops

- **Editor ↔ backend**: a WebSocket of the map, `/api/maps/{slug}/agent`, apart from the
  one that follows the draft. The session cookie signs it in and its `Origin` must be
  trusted, as on `/ws`. The editor opens a conversation, says something (with what it shows
  and what is selected, and the drawings it uploaded), stops a turn or undoes it; the
  backend sends the conversation and what the agent does
  ([contracts/agent-protocol.md](../../contracts/agent-protocol.md)).
- **Backend ↔ service**: one WebSocket a conversation, to a service on the internal
  network only, authenticated with a shared secret. The backend starts the conversation
  with the system prompt, the MCP endpoint, a delegated token and the limits, passes on
  what is said and stops a turn. The service translates the SDK's messages into
  FloorMesh's own events: a piece of text, a tool called (its name and a summary), its
  result (ok or not, a summary), a turn ended (how, at what estimated cost). Neither the
  backend nor the browser sees the SDK's types; a tool call's whole arguments and result
  never reach the browser.
- **Service ↔ backend's `/mcp`**: with the delegated token, as any MCP client.

### The agent acts as the person, on that map only

For each conversation the backend makes a **delegated token** (`fma_…`): the person's
access, narrowed to the map open in the editor and capped at `write`. The agent may do on
that map whatever the person may, but delete it: it edits the draft, publishes it, throws
it away and rolls the map back as they may; it never manages the map (deletion,
visibility, collaborators) nor creates maps. The token counts on `/mcp` only, never on the
REST API; its access is worked out again at every call, so a person taken out of a team
loses the agent at its next call; it lasts a session of the agent, 12 hours at most, and
is revoked when the conversation ends or no editor has been connected for 30 minutes. The
audit log says the person, through the agent (`via: agent`, the conversation, the tool).
It is not an API token: it is not listed on the Tokens page, and people who may not make
tokens get one all the same, for their own work.

### What the agent may do

- Only FloorMesh's MCP server's tools: Claude Code's own (Bash, files, the web, subagents)
  are taken away, no settings, memory or `CLAUDE.md` are read from the service's disk, and
  the session's tool list is checked when it opens.
- What the person may do on the map, but delete it. It publishes as they may, unless
  `FLOORMESH_AGENT_PUBLISH` is off (`FLOORMESH_MCP_PUBLISH` is for other agents), and
  checks the draft first; the MCP server gains tools for what people do on a map's page
  and agents could not: rolling back, renaming, taking a drawing away.
- No approval each call: the safety is the draft itself, **Stop**, and **Undo**, which
  puts the draft back as it was before the turn (a snapshot of its manifest and files,
  which are stored by their hash and never deleted). A turn that published or rolled the
  map back cannot be undone so; the chat says it.
- During a turn the editor saves first, then stays read-only and shows every revision the
  agent makes, the elements it touched highlighted.
- Limits from the instance's settings: the model (`claude-opus-5-5`, effort `medium`),
  turns a message may take, what a conversation may cost as the agent estimates it, and
  conversations under way, per person and in all. The chat shows each turn's estimated
  cost, which is no bill.

### Deployment

- The service's Dockerfile is in the repository; whoever installs FloorMesh builds its
  image, with their own credentials: an Anthropic API key, or Amazon Bedrock, Google
  Vertex or Microsoft Foundry. FloorMesh's release publishes no image with Claude Code in
  it, and its own image keeps only licences that go with Apache-2.0.
- The agent is off unless `FLOORMESH_AGENT_URL` names the service.
- The service runs as a non-root user, with no capabilities, a read-only filesystem but
  for its sessions' volume, and memory and CPU limits; it reaches the model's endpoint and
  FloorMesh, nothing else it needs.
- In CI and in tests the same service runs **scripted**: no model, the same protocol, MCP
  calls from a file, so that the editor's side is tested without spending anything.

## Alternatives considered

- **Claude Code's headless CLI** (`claude -p` with JSON streams): the documentation keeps
  it for languages without an SDK, and does not document its input stream.
- **Managed Agents**, Anthropic running the loop and the sandbox: FloorMesh's MCP server
  is on the internal network, and the service is wanted in-house.
- **A loop of our own on the Messages API**: it would not be Claude Code, which is what is
  asked for, and would redo its context management.
- **A service account's API token a conversation**: the audit would not say who asked,
  and only administrators make tokens.
- **Approving each change**: a traced plan takes dozens of calls; the draft, Stop and Undo
  keep it safe.
- **The SDK's messages passed through**: the browser would follow the SDK's types, which
  change often.

## Consequences

- People who edit a map can have it built by asking, and see each change as it is made.
- A new kind of credential, the delegated token, alongside API tokens and issuers' JWTs.
- A service to build and run, with its own image, credentials and costs, which FloorMesh
  does not provide; documented in `docs/agent.md`.
- The agent's tools are the MCP server's: what it cannot do there, it cannot do here.
- Prompt injection through a drawing's texts reaches, at worst, one map as far as the
  person may change it: its draft, which Undo takes back, or what its views show if the
  agent publishes, which an instance can rule out (`FLOORMESH_AGENT_PUBLISH`).

## Implementation notes (2026-11-18)

What building it added to the decision, or made precise (`docs/agent.md` has the rest):

- **Where a person asks**: in the map editor's panel, and on the map's page while its
  draft has no floor, so that the agent can start a map from nothing; the conversation
  goes on in the editor of the floors it makes.
- **What a message carries**: the floor shown, the selection (200 elements at most) and
  the part in view, as data after the person's words; drawings attached to it go to the
  draft's `drawings/` folder, uploaded by the editor before the turn: they are the
  person's, and Undo leaves them.
- **Floors and maps through MCP**: `edit_floors`, `update_map`, `rollback_map` (as
  publishing goes) and `delete_file` (a drawing no floor draws), so that a map can be made
  from nothing; the agent never deletes a map.
- **Seen as it happens**: each `draft` message says what the revision touched and whose
  agent is at work. The editor loads the elements first, one revision at a time, and
  outlines what changed at once (in about 0.2 s), the floor built again after; revisions
  that come close together are each outlined.
- **Tested without a model**: the service plays a YAML script whose turns a label in the
  message picks, calling the MCP tools for real with the delegated token; the acceptance
  suite and CI run it so, and never call a model.

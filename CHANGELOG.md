# Changelog

FloorMesh follows [Semantic Versioning](https://semver.org). While the version
is 0.x, anything may change between releases, and the notes say what. The
sections below are made from the [Conventional Commits](https://www.conventionalcommits.org)
by `scripts/changelog.py`: breaking changes, features, fixes and performance
work.

## 0.18.3 — 2026-12-17

Security: dependencies past their advisories, and what the first code scanning on GitHub
found. Nothing changes in how FloorMesh is used.

- **The web client**: vue-i18n 11.4.25 and DOMPurify 3.5.1. FloorMesh uses none of the
  options their advisories concern.
- **The development server**: Vite 8.3.7, past CVE-2026-140097, which lets a request run
  code on a Vite server started with `--host`, as the development stack's is. It is being
  exploited: whoever runs that stack from an older checkout should update it and restart
  the frontend. The image is not affected: it holds the built pages, not Vite.
- **The client's other tools**: cross-spawn, minimatch, ws and semver; none of them is in
  the image.
- **The map editor**: a layer's name with a very long run of dashes no longer holds the
  editor for seconds when an element is added to it.
- **The guides** («?»): a heading's text comes from the parsed page, not from a pattern
  that strips its tags.
- **OPC UA**: SHA-1 thumbprints, shown beside SHA-256 for a person to compare, are declared
  as not for security. Trust compares SHA-256, as before.
- **Upgrading**: pull the new image; no migration, and the backup the next release
  restores is still at 0.17.0's schema.

### Fixes

- **deps**: Vite 8.3.7, past CVE-2026-140097 (3b1596c)
- **deps**: vue-i18n, DOMPurify and the client's tools, past their advisories (d750361)
- what code scanning found in the product (297e8d3)

## 0.18.2 — 2026-11-30

The dependencies with known vulnerabilities, updated, before the first release made public
on GitHub; nothing else changes in what FloorMesh does.

- **The server**: Pillow 13.0.0, which draws a map as a PNG for agents, certifi
  2026.10.23, aiohttp 3.14.5, joserfc 1.7.6 and opentelemetry-api 1.45.2.
- **The web client's tools**: undici, shell-quote, ip-address, vitest, glob and minimatch;
  none of them is in the image.
- **On GitHub**: CodeQL runs once the repository is public; while it is private,
  Dependabot's pull requests do not start the CI; the release's notes link to the tag's
  files. The [README](README.md) says what FloorMesh does today.
- **The acceptance suite**: two of its checks read the server a moment too early, once in a
  run each; they read what is already written.
- **Upgrading**: pull the new image; no migration, and the backup the next release
  restores is still at 0.17.0's schema.

### Fixes

- **deps**: the dependencies with known vulnerabilities, updated (a32e39f)

## 0.18.1 — 2026-11-30

Ready to be published on GitHub: from this release on, each release also goes to GitHub
as one commit, its tag's tree checked for secrets and private names, with its image on
GHCR ([ADR-0076](docs/adr/0076-published-as-a-snapshot-per-release.md)). Nothing changes
in what FloorMesh does.

- **On GitHub**: `.github/workflows/ci.yml` runs the gates of `scripts/check.sh` and the
  pre-commit hooks, but for the tests that time code (`FLOORMESH_PERFORMANCE=skip`);
  `release.yml` publishes the image on GHCR as `<version>` and `latest`, with its SBOM and
  the licences of what it ships, and the release with these notes; CodeQL scans the code
  and Dependabot watches the dependencies. Issues and pull requests have templates, and
  [CONTRIBUTING.md](CONTRIBUTING.md) says how a pull request comes back in a release with
  its author as co-author.
- **The project's own forge**: its workflows take its address and the image's name from
  the server they run on.
- **Upgrading**: nothing to do, no migration; the backup the next release restores is
  still at 0.17.0's schema.

## 0.18.0 — 2026-11-29

The whole web client in the person's language, and views made without their syntax:
iteration 26 translated the path of making a map, this release the rest, after the same
audit of usability and accessibility before and after
([ADR-0074](docs/adr/0074-the-interface-in-more-languages.md), [languages](docs/i18n.md)).
Beside each section, a «?» opens the installed version's guide
([ADR-0075](docs/adr/0075-the-instance-serves-its-guides.md)). What it holds, by area:

- **Languages**: live views and their panels, the view editor, the widget studio and
  library, the rest of the map editor, connectors and integrations, people, alarm rules,
  assets and administration speak English and Italian. The engine's own words (measures,
  `3,20 m`; the hints of a tool; handles) follow too. The draft's check, the build's
  warnings and the agent's proposals come as phrases, a key and its values
  (`contracts/phrases.json`), which the client writes in the person's language; the
  English stays for agents, the API and logs. What comes from data stays as written:
  widgets' labels, states, alarm titles and messages, names. The lint checks every
  component and a test every module: nothing is left out of the translation.
- **Live views**: an entity's window opens where there is room, inside the map and above
  the alarm bar; its buttons are 24 px and named; the side panel's lists are reached and
  scrolled by keyboard. While alarms wait, the map's first keyboard stop is a link to them,
  and one word names acknowledging everywhere; what an action on an alarm did is told to
  screen readers. The replay's markers never cover one another. Reports write their
  periods in words («settimana 47 del 2026»); an alarm rule's message may format a number
  (`{metrics.vs_shift:.0%}`), and a widget's popup may wrap one in `{{#number}}`.
- **The view editor** puts first a view's title, which makes its address, its maps (only
  published ones), who sees it and how it shows people, in words; the rest waits in
  sections that say what they hold. Kinds of entity, zones and layers are ticked from
  lists, and their patterns wait under **Advanced**. A problem is said beside its field
  once the person has written there. Who sees the view names the teams that do, with
  their level, and points to **Users and teams**.
- **Widgets**: the studio's tabs are tabs for the keyboard, and its small buttons 24 px.
- **Connectors**: **Connect a device** starts from what it connects, chosen in words; each
  field is named in the person's language with the YAML's key beside it, the required ones
  marked. **Start from an example** fills in a definition that works and a message to try,
  which comes before the mapping. **Check** gives each problem where it is, and the form
  says it beside its field. At 320 px nothing scrolls sideways. Whoever may not manage
  connectors is told who can.
- **People and administration**: a browser signed out no longer logs a 401, nor the people's
  page a 403 for whoever may not read the registry. A team's maps and views are found by
  name; users and teams reflow at 320 px and at 200 %. A token's write access has the word
  a team's has.
- **Intranet pages**: the web components speak the language of the nearest `lang`, and
  `<floormesh-map>` passes it to its frame; their script is 25 kB compressed (157 kB when
  it carried the application's texts).
- **Help**: `/help` lists the guides and the architecture decisions of the installed
  version, and `/help/<guide>#<section>` shows one, nothing loaded from elsewhere; a «?»
  beside a section opens it in a new tab. The guides are in English, and the page says so.
- **Accessibility**: the audit after the release's work completed its four tasks (one
  before); axe-core finds no serious or critical violation of WCAG 2.2 AA on its 21
  screens, in English and in Italian (seven before, one critical); an MQTT device was
  connected in 9 actions (not completed before), and an alarm acknowledged by keyboard
  after 8 Tabs and Enter (31 Tabs before).
- **Performance**: translating costs a live view no frame: two demo views run at 60 frames
  a second in both languages, as in 0.17.0's client, with no long task
  ([performance](docs/performance.md), `scripts/bench/view-fps.cjs`).
- **Fixes**: the replay's markers no longer cover one another, on a narrow track either;
  a map's page writes the build's warnings in the person's language; a trial of an MQTT
  connector's mapping that no subscription takes says so (it said "route"); the alarm
  bar's message and a window's tabs are 24 px tall.
- **Tests**: the acceptance suite follows an operator in Italian through a live view, its
  window and an alarm; opens a «?» in Italian; and checks views, widgets, connectors,
  administration and the help with axe-core in both languages.
- **Upgrading**: no migration; the backup the next release restores is still at 0.17.0's
  schema. New: `GET /api/auth/session` (who is signed in, `null` without an error),
  `GET /api/views/{view}/teams`, `GET /api/help` and `GET /api/help/{name}`, which read
  `FLOORMESH_DOCS_DIR` (the image carries `docs/` and `docs/adr/` there). Contracts gain
  phrases beside their English: `Issue.phrase`, `FloorBuildInfo.warning_phrases`, a
  proposal's `phrase` and `outcome_phrase`; `ConnectorCheck.issues` says where each
  problem is; `contracts/phrases.json` and `contracts/connector-fields.json` are new. A new
  building gets a number and no name, from the editor and from `make_building`. The
  demo's alarm rules and workbench popup format their numbers.

### Features

- **web**: live views in English and Italian (68f2eb7)
- **web**: the view's panels and the agent's proposals in Italian (9bd1436)
- **web**: a view made without its syntax, in English and Italian (28f2143)
- **web**: widgets in English and Italian (72df96c)
- **web**: the map editor's last screens and the engine's words in Italian (ffc08a1)
- **checks**: the draft's checks and the build's warnings in the person's language (0e210fa)
- **web**: connectors and integrations in Italian, and a connector made without the docs (a4c8099)
- **web**: people, alarm rules, assets and administration in Italian (9cd5605)
- **embed**: the components for intranet pages speak their page's language (9868af8)
- **web**: help, the installed version's guides beside the pages (0ed6546)

### Fixes

- **web**: the timeline's markers never cover one another (ba0a166)
- **web**: the timeline keeps its 120 slots where markers fit (ffb9330)
- **web**: what the second audit of the views found (efaab18)
- **web**: a build's warnings in the person's language on the map's page (9c7ad4f)
- **web**: a token's write access has the word a team's has (201aa16)

## 0.17.0 — 2026-11-24

Making a map, from nothing to published, without YAML and in the person's language: the
web client speaks English and Italian
([ADR-0074](docs/adr/0074-the-interface-in-more-languages.md), [languages](docs/i18n.md)),
and the pages of making a map were reworked after an audit of their usability and
accessibility, measured again at the end. What it holds, by area:

- **Languages**: English, the source and the fallback, and Italian. The first time, the
  first of the browser's languages FloorMesh speaks; then a choice on the login page, kept
  in the browser, or on the account page, kept with the person, which follows them to every
  device. `<html lang>` follows it, and dates, times and numbers are written in it.
  Translated: the header and its menus, the home page, login and account, the maps, a new
  map, a map's page, a drawing's import and the map editor's toolbar, panels and dialogs.
  Live views, the view editor, the widget studio, connectors, integrations, people, alarms
  and the administration pages still speak English, and so does what the server says.
  [docs/i18n.md](docs/i18n.md) tells how a component is translated and a language added;
  a [glossary](docs/glossary.md) gives the interface's words in both.
- **Menus and pages**: **Views**, then **Build** (maps, widgets, alarm rules, connectors,
  integrations) and **Manage** (people, users and teams, assets, API tokens, system), each
  entry with a line saying what it is for and only those a person may open; the person's
  name opens their account and **Sign out**. Every page has a title of its own
  («Maps · FloorMesh»).
- **The home page** starts with what to do (create a map, create a view, connect a device)
  and the drafts in progress a person can edit, each with **Open in the editor**; views are
  listed with who sees them in words.
- **A new map** has a page of its own, `/maps/new`, in three steps: its title, from which
  its address is made (and may be changed); who sees it, in words; how to start: drawing it
  on a ground floor of 50 × 30 m, which opens the editor; from a CAD drawing, which uploads
  it and opens the import with the drawing read; or asking the agent. The maps' list has
  **New map** at its top, a search and columns in words.
- **A map's page** says where the map stands and what to do now (publish, preview, discard
  the draft); its floors are listed with **Open in the editor**, **Import a drawing** and
  a removal that says what goes with the floor and which views show it. **Add a floor**
  asks a name and an elevation, both proposed, and gives it a floor as large as the lowest
  one's; on a published map it opens the draft in the same gesture, and the editor's floor
  menu has it too. Drawings are uploaded without a path to type. The manifest's YAML, the
  layer rules and the build's report are under **Advanced**.
- **A drawing's import** is four numbered steps (the drawing, where it stands, what to
  keep, write and build), the rest under **More choices**; each action's outcome is told
  under its button, an error with a link to the step that fixes it; it ends in the editor,
  or publishes from there.
- **The editor's toolbar** is in named groups (view, tools, edit, draft); **Draw as** sits
  beside the tools that need it, with only the kinds they draw; a line under the toolbar
  says what the tool does. Walls closed round say the building and the rooms they made;
  with the door or window tool, dimension labels take no clicks.
- **Accessibility**: every field has a name, every page a title and the right `lang`;
  pages reflow at 320 px and the editor at 200 %; their small targets grew to 24 px. On the
  pages of making a map axe-core finds no serious or critical violation of WCAG 2.2 AA, in
  English and in Italian, and the acceptance suite checks it. The second audit made a map
  from nothing in 11 actions (18 and two dead ends before), from a CAD drawing in 7 (not
  without YAML before), and added a floor in 5 (not possible before).
- **Fixes**: a drawing read before under another path is told by its own, so the import no
  longer writes a source that does not exist; the editor hears keys as soon as its tools
  are enabled; publishing from the editor no longer leaves a new draft behind.
- **Tests**: the acceptance suite makes a map in Italian, publishes it, adds a floor and
  watches it live, and checks the pages of making a map with axe-core. Tests that time code
  against a budget are marked `performance`, and may run through a machine's queue of
  performance tests ([CONTRIBUTING.md](CONTRIBUTING.md)).
- **Dependencies**: vue-i18n 11.4. DOMPurify 3.4.17, fast-uri 3.1.9, source-map-js 1.2.2
  and Vite 8.3.6, past their advisories.
- **Upgrading**: one migration keeps each person's language (`users.locale`, null to let
  the browser choose); `PUT /api/auth/me/locale` sets it, and the current user says it,
  with whether the instance runs the agent. `POST /api/maps/{slug}/draft/floors` adds and
  removes floors, as the MCP tool `edit_floors` does, and `GET /api/maps/{slug}/views`
  lists the views showing a map. The draft's check warns of views showing a floor the
  draft no longer has (`view-floor-gone`). In the web client `/maps/new` is the new map's
  page: a map whose address is `new` is reached through the API only.

### Features

- **web**: the interface in more languages, English and Italian (ADR-0074) (1b267b0)
- **account**: the language a person chooses goes with them (ADR-0074) (13cd03d)
- **web**: menus by what people do, and a title for each page (e91c129)
- **web**: a home page for whoever builds (3b71100)
- **web**: a new map, guided (8a3f742)
- **web**: a map's page that says where it stands, and floors added from it (33f532b)
- **web**: a drawing's import in four steps, that ends in the editor or published (7b53bbf)
- **web**: the editor's toolbar in groups, what to draw as beside the tools (67e1d8c)
- **web**: the editor's panels and dialogs in English and Italian (72d2605)

### Fixes

- **mapping**: a drawing read before under another path is told by its own (685012d)
- **web**: the editor hears keys as soon as its tools are enabled (93f689e)
- **web**: what the second audit of making a map found on its path (59ac30c)
- **web**: a floor added in one gesture, and numbers in the person's language (e1dcf04)

## 0.16.0 — 2026-11-22

The agent in a live view acts, once the person says yes: asked to do something they could
do in the view, it proposes it, and FloorMesh shows the proposal in its own words and
carries it out as them only if they say yes. The agent's token still only reads
([ADR-0073](docs/adr/0073-the-agent-acts-in-a-live-view-once-the-person-says-yes.md),
[docs/agent.md](docs/agent.md#what-it-may-do)). What it holds, by area:

- **What it proposes**: one action at a time, of four kinds: an alarm taken in charge
  with a note, silenced, shelved (a day at most) or unshelved; one of the actions an
  entity's widget offers, with its fields; a reason for a stop that has none; an
  assignment of a person to an entity or a place, for a shift or from one time to
  another, or its end. Never an
  evacuation or a roll call, nor moving or making things: for those the agent says where
  in the view the person does it.
- **Checked as the person**: FloorMesh checks a proposal at once with the person's
  permissions and the state of now, through the checks of the service the view's own
  controls use; what they could not do never reaches them, and the agent says which
  permission it takes. On yes it reads their permissions again and carries it out through
  that service, audited as theirs with `via: agent` and the proposal's id. No, Stop or no
  answer within 2 minutes carry nothing out.
- **The card**: the proposal comes as a card in the agent's answer, in the Agent tab:
  what it does, the agent's line on why apart, **Do it**, **No** and the time left; the
  map highlights what it acts on, and the Agent tab comes up. The first answer counts,
  from any of the person's pages on the conversation; the card then says how it ended.
- **MCP**: `propose_action` proposes, and waits for the answer; `view_actions` says what
  the person may do in the view and, for an entity, its actions with their fields, its
  stops without a reason, its assignments, and the view's shifts for whoever may assign;
  `find_people` gives the registry's people as references, never their names. All three
  are for FloorMesh's agent in a live view only. The tools' reference ends with the types
  their parameters name.
- **Audit**: a stop's reason given (`stop.reason_given`) is audited, and so are the
  assignments people or API tokens make, change or end through a view
  (`assignment.created`, `assignment.changed`, `assignment.ended`), with the agent or
  without.
- **Performance**: a large building's rooms are found in about 230 ms, from 470: walls'
  pieces that tile are united as a coverage, and new rooms are numbered in reading order.
  A large drawing's import takes less memory: 887 MiB at most on a synthetic plan of
  500,000 entities, from 1,251 ([performance.md](docs/performance.md)).
- **Documentation**: [warehouse.md](docs/warehouse.md) tells how aisles of racks are
  drawn a row at a time; internal tracker references are gone from the repository.
- **Tests**: the acceptance suite of iteration 25 has the scripted agent propose a note on
  a cart in the demo's `network` view: yes, no, Stop, and a person who only reads.
- **Upgrading**: one migration keeps each agent turn's proposals. Views have a new field,
  `agent_actions`, true by default: where the agent answers, it may propose actions; set
  it to false on a view (a checkbox in the view editor), or
  `FLOORMESH_AGENT_ACTIONS=false` on an instance, for an agent that only reads.
  `FLOORMESH_AGENT_PROPOSAL_WAIT` sets how long a proposal waits (2 minutes). The `agent`
  service gives MCP tools 3 minutes, for a proposal's wait: update it with the backend.
  The agent protocol has `proposal` and `decide`, and a view's agent status `actions`.
  The first time a building's rooms are found again, those of a map made before keep
  their ids and outlines; their rings now start from their lowest point, so their
  coordinates are written once.

### Features

- **agent**: what the agent proposes in a live view, and the person decides (ADR-0073) (0d5aab6)
- **agent**: proposals checked as the person, carried out on their yes (ADR-0073) (ac62064)
- **mcp**: the agent in a live view proposes actions (ADR-0073) (d54db1f)
- **audit**: stops' reasons and people's assignments audited (ADR-0073) (9bc6aac)
- **agent**: the person answers a proposal from any of their pages (ADR-0073) (095c687)
- **web**: the agent's proposal as a card in its answer (ADR-0073) (ae561ef)

### Fixes

- **mcp**: only propose_action is labelled as a proposal (f83eb8e)
- **agent**: what the real agent's trial in live views showed (ADR-0073) (85b6f59)

### Performance

- **mapping**: a large building's rooms in 230 ms, from 470 (16a8bfb)
- **mapping**: a large drawing's import under 1 GB (a5c6adf)

## 0.15.0 — 2026-11-19

The agent of the map editor answers in live views too: a person who reads a view asks it,
in the view's side panel, what is happening on site, and sees on their map what it speaks
of. There it reads only, and sees people as anyone who opens the view sees them
([ADR-0072](docs/adr/0072-the-agent-in-a-live-view.md),
[docs/agent.md](docs/agent.md#asking-about-a-live-view)). What it holds, by area:

- **The Agent tab**: **Agent** by a view's title opens the Agent tab of its side panel,
  the cursor in the message. Each message carries the floor shown, the entity whose popup
  is open and those in kept windows, the part in view and the browser's time zone, in
  which the agent tells times; in a replay the panel says that the agent answers about
  the view now, and the message carries the instant shown. Conversations are a person's
  on a view, kept 30 days; the limits on sessions are the editor's, counted together.
- **Shown on the map**: what the agent speaks of gets a violet ring that follows it, a
  band around each zone, its storage locations ringed, all framed once, with the agent's
  note in a bar over the map. They stay until the next message or the bar's ×, on the map
  of the person who asked and nowhere else; each answer that showed something has
  **Show again**.
- **Read only**: the conversation's delegated token reads the view and the maps of it the
  person reads, with no team permission: never `persons:full`, nothing to move, command or
  acknowledge. It is worked out again at every call. Asked to act, the agent says where in
  the view to do it, and shows it. Only people signed in have the tab: not share links,
  nor views framed in another page. A view turns the agent off with `agent: false` (a
  checkbox in the view editor), an instance with `FLOORMESH_AGENT_VIEWS=false`.
- **MCP**: `view_events` gives what happened in a view (a day at most, 100 events a
  page) and, for one entity, how its status changed: since when it has stopped.
  `view_places` gives a view's departments, lines and benches as its Places panel does.
  `show_on_view` shows things on the asker's map, for FloorMesh's agent in a view only.
  `view_now` gives each entity's simple attributes and metrics (a bench's phase, order and
  pieces). `render_floor` writes texts in DejaVu Sans: accents, dashes, Greek and Cyrillic.
- **Fixes**: a metric's window begins at the first value it reads, not when its entity
  appeared: a bench placed before its counter spoke no longer counts the minutes before a
  break in its shift's rate. The demo's production crews change shifts and go on breaks
  one after the other (a crew's `stagger`), so that the hall is never empty.
- **Tests**: the acceptance suite of iteration 24 drives the agent in the demo's `network`
  view with the scripted agent, which now names a view with `{view}`. The shop floor's
  test gives the hall eight minutes to be at work.
- **Upgrading**: two migrations put delegated tokens and conversations on a view as well
  as on a map, and keep what each turn showed. Views have a new field, `agent`, true by
  default: once an instance runs the agent, people signed in who read a view may ask it
  about the view; set `agent: false` on the views whose data should never reach it, or
  `FLOORMESH_AGENT_VIEWS=false`. The images install `fonts-dejavu-core`. The agent
  protocol has a view's messages, `AgentFromView` and `AgentToView`, with `show`.

### Features

- **agent**: the protocol of the agent in a live view (ADR-0072) (1f1ced6)
- **agent**: delegated tokens and conversations on a live view (4fafa6b)
- **agent**: the agent's side in a live view (cbe21c7)
- **mcp**: what happened in a view, and its places (cf568ff)
- **agent**: the agent in a view shows what it speaks of (469a8ea)
- **views**: the Agent tab of a live view (6bcc483)

### Fixes

- **mcp**: render_floor writes accents, dashes, Greek and Cyrillic (79bf9eb)
- **widgets**: a metric's window begins at its first value (c6200c6)
- **demo**: the hall's operators change shifts one after the other (517cbb0)
- **mcp**: the agent in a view reads what a bench is doing (32bdf9d)

## 0.14.0 — 2026-11-18

An agent in the map editor: a person who edits a map asks for it in a chat, and watches
the map take shape as the agent works on its draft through FloorMesh's MCP server, with
that person's access on that map alone
([ADR-0071](docs/adr/0071-an-agent-in-the-map-editor.md), [docs/agent.md](docs/agent.md)).
What it holds, by area:

- **The Agent panel**: **Agent** in the editor's toolbar opens a chat on the right; a map
  with no floor yet has **Ask the agent** on its page. Each message carries the floor
  shown, the selection and the part in view; drawings dropped on the panel or chosen with
  **Attach** (DXF, DWG, SVG, GeoJSON) go to the draft's `drawings/`. The reply comes as it
  is written, each tool call in a line under it, each turn with its estimated cost and the
  conversation with its budget. **Stop** ends a turn; **Undo the last turn** puts the draft
  back as it was before it, while nobody else changed it since. Conversations are kept 30
  days.
- **Seen as it happens**: every revision of a draft tells its editors what it touched and
  whose agent is at work. The editor outlines what changed (green, red where something
  went) within about 0.2 s, revisions close together each outlined; while a turn runs, the
  draft is read-only for everyone editing it, and the editor of the person who asked goes
  to the floor the agent works on.
- **The agent service**: `agent/` in the repository runs Claude Code through the Claude
  Agent SDK, FloorMesh's MCP server its only tool (`mcp__floormesh__*`), Claude Code's own
  tools, settings and memory taken away and checked at every turn. The backend opens one
  session a conversation with a **delegated token**: the person's access on that map,
  capped at `write`, good on `/mcp` only, worked out again at every call, revoked with the
  session. Its changes are audited as the person's, `via: agent`. Limits on steps a
  message, cost a conversation, turn time and sessions at once; a session resumes after
  the service restarts.
- **Credentials and terms**: FloorMesh publishes no image of the agent service: whoever
  runs it builds it from `agent/` and brings Claude Code's credentials, agreeing to
  Anthropic's terms. An instance whose people use the agent needs an Anthropic API key, or
  Amazon Bedrock, Google Vertex AI or Microsoft Foundry; a personal Claude subscription
  (`CLAUDE_CODE_OAUTH_TOKEN`) is for a developer's own use of their own instance only
  ([docs/agent.md](docs/agent.md)).
- **MCP**: `edit_floors` adds, changes and takes away a draft's floors, `update_map`
  renames a map, `rollback_map` publishes an earlier version again (as publishing goes),
  `delete_file` takes away a drawing no floor draws; a new prompt, `start_map`, and the
  server's instructions say how to start an empty map.
- **Tests**: the acceptance suite drives the agent with the service playing a script
  (`frontend/e2e/fixtures/agent.yaml`), its turns picked by a label in the message, the
  MCP tools called for real: CI never calls a model. The commands test of iteration 9
  clicks a window's detach button itself, not where it was a moment before.
- **Upgrading**: two migrations add the agent's conversations and turns. The agent is off
  until `FLOORMESH_AGENT_URL` and `FLOORMESH_AGENT_SECRET` are set, and the production
  compose file does not run it. `draft` messages on the WebSocket have new fields,
  `elements` and `agent`, and a new change, `agent`, which clients may ignore. The
  development server proxies WebSockets under `/api`.

### Features

- **agent**: the protocol of an agent in the map editor (ADR-0071) (1d8325e)
- **auth**: a delegated token for the editor's agent, the person's access on one map (843719f)
- **agent**: the agent service, Claude Code through the Agent SDK or a script (789e004)
- **agent**: the editor's agent on the backend, its conversations and sessions (7ec73a4)
- **agent**: Undo takes the agent's last turn back (775b34d)
- **editor**: what each revision touched, outlined; read-only while an agent works (c6feb34)
- **editor**: the Agent panel, a chat with the map's agent (c856633)
- **editor**: a message to the agent carries what the editor shows, and drawings (8a8dd76)
- **mcp**: floors, a map's title, rolling it back and a drawing taken away (895938c)

### Fixes

- **editor**: what the agent touched seen, its panel up to date, its socket proxied (31189d3)
- **agent**: what the real agent showed, tried by hand (8101f19)

## 0.13.0 — 2026-11-17

Reliability, and threads 0.12.0 left: a release is tagged only after a run of the suite
in which no test needed a retry, and the tests that counted on chance wait for what they
need. An embedded map signs in on its page's session, a simulated elevator's car holds
its doors for the vehicle that says it is getting in, and a window anchored to its entity
stays clear of the map's toolbar
([ADR-0070](docs/adr/0070-one-exchange-a-page.md),
[ADR-0068](docs/adr/0068-who-rides-a-car.md)). What it holds, by area:

- **Embedding**: a page that shows a map and light components exchanges its token once.
  `<floormesh-map>` signs the page in through the components' connection and tells its
  frame `floormesh:session`, and the frame uses the page's session; a frame that finds
  none says `floormesh:error` `not_signed_in`. A frame used without the components is
  handed the token as before.
- **Elevators**: a fleet may say with each call to a simulated car whether its vehicle is
  in it (`aboard`). From then on the car's doors wait for the vehicle, at its floor until
  it is in and at the other until it is out, `hold_for` (30 s) at most; one not in by then
  waits for the car again, its turn kept. The VDA 5050 emulator says it, and the
  `elevator` widget's call has an **Aboard** field.
- **Who rides a car**: `riding_in` (`car` or `shaft`) goes with `riding`, so that a
  rider's window says its car also when the view's filters leave the car out, without the
  button that opens the car's window.
- **Windows**: a popup anchored to its entity stays within the map and under its toolbar,
  however tall the toolbar is once it wraps, and goes below its entity when there is no
  room above.
- **Shifts**: a view's shifts list their breaks (`stops`, each with its start and end).
- **Releases**: `scripts/ci-flaky.py` says how clean runs of the suite were (passed,
  flaky, failed and retried tests, for a run, a commit or the last runs), and the release
  workflow tags only after a run of the commit with no flaky test.
- **Tests**: the shop floor's and the workbenches' tests wait out the shifts' breaks, the
  large drawing's build is timed once the live view streams, and the delivery robot's
  ride is counted from a look outside the car.
- **Upgrading**: no migration, and maps are not built again. The `elevator` widget is
  0.3.0, its call with an `aboard` field; with an older one, whose call refuses the field,
  the VDA 5050 emulator books cars as before. The embedding protocol has a new host message,
  `floormesh:session`, and a new error code, `not_signed_in`; a host that speaks the
  protocol by itself and sends `floormesh:token` works unchanged. A view's shifts have
  `stops` and a rider has `riding_in`: new fields, which clients may ignore. The release
  workflow reads the e2e job's log through Gitea's API, with the `CI_READ_TOKEN` secret
  when the workflow's own token may not read it. The development Keycloak's demo users
  have fixed ids: a development database whose users signed in before links them once
  ([deploy/dev/keycloak/README.md](deploy/dev/keycloak/README.md)). The demo's delivery
  robot goes between the dock and the canteen only.

### Features

- **people**: a shift's breaks among a view's shifts, and tests that wait them out (46feae8)
- **connectors**: a car's doors wait for the vehicle whose fleet says it is aboard (b5a6bd6)

### Fixes

- **embed**: one exchange of the token a page, the map on the page's session (a2afeae)
- **views**: an anchored window kept within the map and under its toolbar (c2a9cfa)
- **openings**: a car the view leaves out still said to be a car (3cd6fc1)

## 0.12.0 — 2026-11-16

Vehicles between floors: a map says how its vehicles get about (movement profiles: their
size, the slopes they climb, their lanes), its elevators whom they carry, and journeys are
someone's or something's, a vehicle's on its lanes, up the ramps it climbs and by the
elevators it fits, never by stairs. VDA 5050 3.0 vehicles are read and told besides 2.x
ones; one that changes map at an elevator rides its car, called by who rides it; and
buildings in 3D draw a few objects a floor
([ADR-0066](docs/adr/0066-movement-profiles.md), [ADR-0067](docs/adr/0067-vda-5050-3-0.md),
[ADR-0068](docs/adr/0068-who-rides-a-car.md),
[ADR-0069](docs/adr/0069-areas-and-openings-merged-in-3d.md),
[docs/maps.md](docs/maps.md#profiles)). What it holds, by area:

- **Profiles**: `person` and `wheelchair` are built in; a map's `profiles` add its vehicles
  (`width`, `length`, `clearance`, `speed`, `max_slope`, `lanes`). An elevator is `for`
  people, goods or both, and its car carries `capacity` people. Each vehicle has a grid of
  its own a floor, made when the map is published: on its lanes, through the doors it fits.
- **Journeys**: `profile` on the map's and the view's routes and journeys, and on MCP's
  `route`. Stairs are for people whose profile takes them, a ramp for who climbs as steep,
  an elevator for whom it is for and who fits in it; an AGV's journey takes 5 to 12 ms on
  three floors of 200 m by 100 m.
- **VDA 5050 3.0**: read besides 2.x (state, visualization, connection and factsheet, said
  as 2.x's are), and orders and instant actions sent in 3.0 to a 3.0 vehicle. A fleet
  instance's `profile` is its vehicles', and `fits_profile` says whether a factsheet fits
  it; its `maps` say each VDA map's floor, so that an order up an elevator is drawn a floor
  each, its parts joined up the shaft in 3D.
- **Who rides a car**: a vehicle or a person whose source says no height, in a car's
  footprint on the floor it is level with, rides it: on the car's floor and at its height
  (`riding`), whatever map its source says, its window saying which car, **Follow** going
  with it from floor to floor. One on stairs or a ramp is as high as they are there.
- **Simulators**: simulated cars are called by who takes them, go to the oldest call and
  on in its direction, carry their `capacity` and a vehicle alone, and take calls from
  outside as a controller would (`call`: a button, or a fleet's booking for a vehicle).
  Simulated vehicles go on missions between their `stations` by their profile, reporting
  as a VDA 5050 vehicle would.
- **An emulator**: `floormesh emulate vda5050 FILE` runs AMRs in VDA 5050 2.0 or 3.0 over
  MQTT, which take orders and instant actions and book elevators' cars through FloorMesh
  (the development stack's `vda5050-emulator`).
- **The editor**: **Try a route** as a profile draws the vehicle's band under its line and
  says why it cannot go; each stairs', ramp's and elevator's panel says who takes it, an
  elevator's picks whom it is **For** and its capacity.
- **Checks and agents**: elevators no vehicle of the map gets into (`elevator-too-small`),
  floors a vehicle cannot reach (`floor-unreachable-by`), lanes too narrow for one
  (`lane-too-narrow`), and stairs, ramps and shafts of a drawing that join no floor until
  converted (`unreached`). MCP's `describe_map` gives a map's profiles, and `edit_features`
  checks an elevator's `for` and `capacity`.
- **3D**: a floor's areas are merged by layer and kind, and its doors' and windows' leaves
  drawn as instances: a building of 1,024 rooms on three floors with 20 stairs and 4
  elevators draws 41 objects where 0.11.0 drew 3,197, and orbits at 60 frames a second,
  its images within 0.01% of 0.11.0's pixels ([docs/performance.md](docs/performance.md)).
- **The demo**: the offices stand above a street (`OS`) with a dock and a 12 m ramp at
  4.2 % up to their entrance, and their delivery robot, an emulated AMR in VDA 5050 3.0,
  goes from the dock up the ramp and by the elevator to the canteen and office D.
- **Upgrading**: no migration. The pipeline's revision is 15: maps are built again once,
  their primitives 0.11.0's for maps without profiles but for what elevators now say of
  whom they carry (`for`, `capacity`, on the voids of the floors above too) and what
  stairs, ramps and shafts of a drawing say of joining no floor (`unreached`); people walk
  the same journeys (checked on a development stack's maps, a real plant's plan among
  them, and on 0.11.0's offices). A vehicle's `route` and `route_horizon` points are
  `[x, y, floor]` instead of `[x, y]`. A simulated car with no `idle` now waits where it is
  while nobody calls it; `idle: random` moves it as before. VDA 5050 2.x vehicles are read
  and told as before. The demo's offices have a third floor, and the simulated `robot-01`
  is gone from them.

### Features

- **maps**: movement profiles, and elevators for people, goods or both (2abd5ff)
- **mapping**: journeys by profile, vehicles on their own grids (92bf27e)
- **connectors**: VDA 5050 3.0 vehicles read besides 2.x ones (171c91f)
- **connectors**: VDA 5050 3.0 vehicles told in 3.0, and a fleet's profile (a771320)
- **engine**: a vehicle's route over several floors, each floor its part (ba11aa9)
- **openings**: who rides a car, on its floor and at its height (e3ab0c6)
- **web**: a rider's window says its car, and floors change without a jump (d161228)
- **simulator**: elevators' cars called by who takes them (45f6115)
- **simulator**: vehicles on missions between floors, by their profile (013ad7e)
- **emulators**: AMRs in VDA 5050 2.0 and 3.0, taking the elevator booked through FloorMesh (cfd3207)
- **editor**: routes tried as a profile, and who takes each stairs, ramp and elevator (8af8a7d)
- **maps**: checks for vehicles, drawing stairs told, profiles for agents (8e8e2e7)
- **demo**: the offices' delivery robot from the street, up a ramp and by the elevator (00fed8a)
- **openings**: who is on stairs or a ramp is as high as it is there (41f7057)

### Fixes

- **history**: an hour of positions read while the server answers others (0df3105)
- **connectors**: a vehicle booked gets in as those for its floor get out (41c983a)

### Performance

- **web**: a floor's areas merged in 3D, translucent ones in a fixed order (a07a2e3)
- **web**: a floor's openings in 3D as instances of a box (0a064f9)
- **bench**: the 3D building against 0.11.0, by floor and by pixel (a2d9111)

## 0.11.0 — 2026-11-13

Between floors: stairs, ramps and elevators join a site's floors, drawn once on the floor
they start from, the floors above cut where they go through; they show in 2D as plans draw
them, and in 3D step by step. Journeys go from floor to floor by them, simulated people
climb them, evacuations go down them on foot, and an elevator's car rides its shaft,
opening its landing doors
([ADR-0064](docs/adr/0064-stairs-ramps-and-elevators-join-floors.md),
[ADR-0065](docs/adr/0065-journeys-between-floors.md),
[docs/maps.md](docs/maps.md#stairs-ramps-and-elevators)). What it holds, by area:

- **Stairs, ramps and elevators**: one feature in the sketch of the floor they start from,
  `to` the floor they reach (the next one up unless they say), an elevator's `serves` the
  floors it stops at. Stairs are drawn by their walking line, `width` wide: the fewest
  risers no higher than 0.18 m climb the rise, the treads share the line by Blondel's rule,
  and each corner is a landing (straight stairs, L, U, flights round a well); ramps climb
  at one slope. On the floors they go through, the floor and the ceilings are cut, a
  `void` left; a shaft has its walls and a landing door on every floor it serves.
- **Checks**: stairs too steep, with the length of line that would fit (`stairs-steep`),
  flights too long (`stairs-long`), ramps too steep (`ramp-steep`), where one steps on and
  off blocked (`landing-blocked`), floors they do not reach (`vertical-floor-missing`), a
  served floor without a landing door (`elevator-no-door`), floors nothing joins to the
  ground floor (`floor-unreachable`) or left by elevator only (`floor-no-way-out`), and two
  floors' openings of one id (`opening-id-taken`).
- **Drawn**: in 2D cut 1.2 m above the floor (risers to the cut, a break line and the arrow
  up, the rest on the floor above over the void; a ramp's arrow, a shaft's cross); in 3D
  steps on a sloping slab between stringers, handrails, ramps with handrails or kerbs,
  landings, a shaft's pit and its landing doors' two leaves. Stairs stay whole when walls
  go down, seen climbing through the hole from the floor above.
- **The editor**: the **Stairs** tool (`S`) draws stairs or a ramp by its walking line, its
  steps counted as it is drawn, a length typed (`5,32`); a shaft is an outline whose panel
  picks its floors and its doors' sides. What the build adds on the floors above shows
  there as a ghost (**Edit on** opens the floor it is drawn on). A plan's lines and
  rectangles convert to stairs or ramps, its outlines to shafts (**Convert to**), and
  **Reverse** turns stairs round. **Try a route** ends on any floor, its legs listed,
  climbing in 3D.
- **Journeys**: `GET /api/maps/{map}/route` and `GET /api/views/{view}/route`, from a point
  of a floor to a point of another, by stairs, ramps and elevators or avoiding them
  (`avoid=stairs`, `elevators`), as legs (a walk, stairs, a ramp, an elevator) with their
  metres and seconds; 7 to 13 ms on three floors of 200 m by 100 m. MCP's `route` takes
  `to_floor` and `avoid`.
- **Live**: an elevator's car is an entity of kind `elevator`, which the server places in
  its shaft, opening the landing door of the floor it is level with; the `elevator` widget
  draws it. Entities change floor without a jump, their trails keep each point's floor,
  and **Follow** and **Locate** show the floor they are on.
- **Simulators and evacuations**: simulated people walk journeys up and down between their
  simulator's `floors`, waiting for elevators; the simulator's `elevators` call cars from
  stop to stop. Evacuations go on foot to the muster point quickest to reach on any floor,
  never by elevator, and the roll call says on which floor the missing were seen last.
- **Agents**: `make_stairs` works stairs' or a ramp's line out from where it starts and the
  way it climbs; `edit_features` takes the presets `stairs`, `ramps` and `elevators`,
  `convert_drawing` makes them from a plan, and `render_floor` draws their symbols.
- **The demo**: an office building on two floors (`demo-offices`, the **Offices** view),
  U-shaped stairs and an elevator, its crews going up to the canteen and down when the
  building is evacuated.
- **Upgrading**: no migration. The pipeline's revision is 12: maps are built again once,
  the same primitives for maps without stairs, ramps or elevators (checked on the published
  maps and a real plant's plan). In 3D, entities' labels are hidden by walls along their
  lines in plan, doors shut, as rooms' labels are. A building of 1,024 rooms on three floors with 20 stairs and
  4 elevators orbits at 37 frames a second, 41 without them
  ([docs/performance.md](docs/performance.md)).

### Features

- **maps**: stairs, ramps and elevators drawn once, the floors above cut where they go through (4b08115)
- **maps**: stairs' flights, steps and landings from their walking line (e5e8729)
- **maps**: ramps' slopes, elevators' shafts with landing doors, and their checks (9f997ab)
- **engine**: stairs, ramps and shafts drawn in 2D as plans show them (9a881f7)
- **engine**: stairs and ramps in 3D, steps, stringers and handrails (2a92e8f)
- **engine**: elevators' shafts in 3D, their pit and landing doors' leaves apart (5e1c1ea)
- **editor**: the Stairs tool, its steps counted as the line is drawn (61abbcd)
- **editor**: ramps and elevators' shafts in the editor, and their floors above (b7b0777)
- **mapping**: journeys between floors, by their stairs, ramps and elevators (29eb21d)
- **alarms**: evacuations between floors, on foot, and where the missing are (ce37cc6)
- **connectors**: simulated people walk journeys up and down between floors (53fe349)
- **editor**: try a route to another floor, its legs listed and climbing in 3D (c754ee0)
- **openings**: an elevator's car live, placed in its shaft, opening its landing doors (1cfc6bf)
- **live**: entities change floor on the map without a jump, followed and located there (887c781)
- **mcp**: agents make stairs, and the checks tell floors left apart (8487094)
- **editor**: a plan's outlines converted to stairs, ramps and elevators' shafts (5b04b7e)
- **demo**: an office building on two floors, its crews up the stairs to the canteen (394eebf)

### Fixes

- **maps**: no spike where a wall drawn by its face goes through a node (4e5eb60)
- **editor**: Published. said on the map's page the editor goes back to (0458c7b)
- **maps**: the site's warnings no longer stop publishing (36e6044)
- **engine**: entities' labels in 3D hidden by walls tested in plan, not by their triangles (e2ff4c9)
- **editor**: Ends on changed once a route is drawn ends it on that floor (a230788)

## 0.10.0 — 2026-10-24

Buildings in 3D, as games about buildings show them: the walls between the camera and what
it looks at go down to a plinth while the others stand, following the camera round; floors
lie on their slabs under their ceilings, rooms are labelled in 3D, and in the 3D editor a
wall's faces are pulled to make it higher, move it or make it thicker, and doors and
windows go on its faces ([ADR-0063](docs/adr/0063-walls-cut-down-in-the-vertex-shader.md),
[docs/engine-3d.md](docs/engine-3d.md), [docs/editor.md](docs/editor.md#in-3d)). What it
holds, by area:

- **Walls cut down**: a floor's walls, columns, lintels and sills are one mesh a material,
  cut down in the vertex shader. They stand whole (**high**), go down where the camera
  looks into a building (**cut**, each in 300 ms) or all go down (**low**) to a plinth of
  0.3 m; what is cut off stays as a thin outline, and picking, shadows and labels follow.
  A wall or its kind may stay whole (`keep_whole`: glass, a fence) or always go down
  (`always_low`). Glass lets what is behind it show (a kind's `opacity`), and exposed
  bricks are drawn in courses on the faces their finish says.
- **Views**: a view says how its walls are drawn (`walls`: mode, plinth, and `locked` to
  keep them), who looks may pick another, kept by the browser, and an embedding page may
  ask for one (`setWalls`, the `walls` attribute, `floormesh:walls`), refused when the view
  keeps its own. A map with buildings shows this floor and those below, never those above.
- **Storeys**: a floor has a slab (`slab`, 0.25 m) and, where its storey height is known,
  a ceiling under the floor above, drawn with walls whole and seen from below; a room may
  have a false ceiling (`ceiling`). Rooms' labels stand in 3D where the walls let them show.
- **The editor in 3D**: walls cut down as in views, what is selected standing whole; a
  selected wall's face lights up under the pointer. Its top pulled gives its segment a
  height of its own (`heights`, one a segment; `Shift`: the whole wall), a side moves the
  segment with the walls meeting it (`Alt`: thicker or thinner), an end draws the wall
  out; by 5 cm, caught by what is near, or typed (`2,40` and `Enter`), one step to undo.
  Doors and windows are placed on the face pointed at, and their head and sill dragged.
- **Checks and agents**: a view filtering zones the draft no longer has (a room split or
  merged) is warned of before publishing, with the zone taking its place
  (`view-zone-gone`). MCP's `edit_features` refuses heights, flags and ceilings the build
  would ignore.
- **Upgrading**: no migration. The pipeline's revision is 10: maps are built again once,
  their primitives the same as 0.9.0's but for the properties added (checked on the
  published maps and a real plant's plan). Views open with their walls cut down unless
  they say otherwise, and floors on their slabs; shadows now cover the whole scene. A
  building of 1,024 rooms orbits at 60 frames a second where 0.9.0 drew 50, and maps look as
  they did to 0.07% of their pixels, without shadows
  ([docs/performance.md](docs/performance.md)).

### Features

- **maps**: storeys' heights in the scene, glass walls, and walls never or always cut down (f3ccf5e)
- **engine**: exposed bricks on the faces of a wall's line its finish says (b55cc16)
- **maps**: buildings on their slabs, under their ceilings and rooms' false ceilings (7d7e1ea)
- **engine**: walls cut down in the vertex shader, high, cut or low (1951814)
- **engine**: walls cut down where the camera looks into a building (706c786)
- **web**: this floor and those below, and ceilings with walls whole only (df90469)
- **engine**: rooms' labels in 3D, behind the walls as they stand (da23d08)
- **web**: a view's walls in 3D, picked by who looks or its host unless it keeps them (6478cd1)
- **editor**: walls cut down in 3D as in views, the selection whole, ghosts below or all (f5244cc)
- **maps**: a wall's segments of their own heights (9156bb9)
- **editor**: a selected wall's face lit up in 3D, its height handle where it is built (d8771be)
- **editor**: a selected wall's top pulled up or down in 3D (fc405e0)
- **editor**: a selected wall's sides and ends pulled in 3D (64babd3)
- **editor**: doors and windows placed on wall faces in 3D, head and sill dragged (187f400)
- **maps**: views losing zones warned of before publishing, agents' 3D fields checked (c85f508)

### Performance

- **engine**: a floor's walls in 3D merged into a buffer a layer, kind and material (e5073f5)
- **engine**: a 3D bench of a building of 1,024 rooms, walls in inspect() (225a3cb)

## 0.9.0 — 2026-10-21

Buildings drawn by their walls, in 2D: a wall closed round is a building with its floor,
its partitions part it into rooms the server works out, doors and windows go on its walls
and stay there, and its rooms are zones that views filter and entities enter. What it
holds, by area ([ADR-0062](docs/adr/0062-buildings-walls-and-rooms.md),
[docs/editor.md](docs/editor.md), [docs/maps.md](docs/maps.md#buildings-and-rooms)):

- **The Wall tool** (`W`): walls drawn segment by segment, with a thickness (the same all
  along, or asked at each segment), inside, centred on or outside the line (`Tab` turns
  them), lengths and angles typed (`5,20<90`), arcs tangent with `A`, a height or up to
  the floor above. Kinds of walls give their values: seven built in (masonry, drywall,
  fence, glass, sandwich panel, concrete, exposed brick) and a map's own (`wall_types`).
  A floor's storey height, and its name and elevation, are edited in the map's page.
- **Walls that meet**: a building's walls, and those marked `join`, meet at corners, T
  and X junctions without gaps or overlaps, the taller then the thicker owning the
  corner, in the editor as they are drawn and in the build, with the same arithmetic
  (`contracts/editing/`). A node dragged takes its walls along, a wall standing at a T
  stays on its wall, `Alt`-click cuts a wall in two, dimensions are clicked to type
  another length.
- **Buildings and rooms**: a wall closed outside every building makes one (*Building
  n*), its floor out to the walls' outer faces; walls drawn before are made one with
  *Make a building*. Its rooms are worked out by the server at every change of its walls
  or room separations, keep their ids, names and uses, are numbered after the building
  (`1.02`) and labelled (`1.02 Offices`). Rooms are zones: views filter them and
  entities entering them make `zone.entered`. `B` selects a building with what stands in
  it, moved and turned as one.
- **Doors and windows** (`D`): one click on a wall at a standard width, opening towards
  the pointer's side (`Tab`, `H`), a distance typed from the nearer corner; they stay on
  their wall as it changes and go with it. Folding and pocket doors, a sectional door's
  sections, a window's panes.
- **Zones of a use and outdoor areas**: rooms, floors, buildings and zones united into
  zones where AGVs, people or robots go, the walls between them bridged; courtyards,
  yards, docks and lawns (green, with grass) that belong to a building.
- **Checks**: rooms without a door or under 1 m², buildings their walls do not close,
  walls drawn on walls, doors and windows at a corner.
- **From CAD drawings, and for agents**: a plan's walls drawn as their two faces become
  walls in one go (*Convert to → walls from double lines*, faces 5 to 60 cm apart). MCP's
  `make_building`, `building_rooms`, `move_building` and `zone_from_union`, and
  `convert_drawing` to `double-wall`; the server tells agents how to trace a building.
- **Upgrading**: no migration. Maps without buildings build as before, the same primitives
  and ids, checked by building the published maps and a real plant's plan with 0.8.0 and
  0.9.0; but sectional doors now say their five sections (`panels`), drawn in 3D. Rooms'
  and walls' timings are in [docs/performance.md](docs/performance.md): a building of 1,024
  rooms has them in 0.46 s and is dragged at 48 frames a second. The 3D of buildings
  (walls raised by their faces, ceilings, seeing through walls) is the next iteration's.

### Features

- **maps**: buildings, walls kept on their side and up to the floor above, rooms as zones (142dd75)
- **mapping**: walls that meet, joined at their nodes, the taller owning a corner (e4fd196)
- **maps**: a floor's walls drawn to meet built run by run from their network (3fd8eda)
- **editor**: walls that meet joined while they are drawn, as the build joins them (a3a8b20)
- **editor**: a Wall tool that draws buildings by their walls (a54f39c)
- **editor**: lengths typed while walls are drawn, and walls' dimensions (640358c)
- **maps**: walls' arcs, drawn tangent with A and bent with Alt (bf1fa0b)
- **editor**: walls that go with a wall, walls cut in two, walls made a building (a1e11c9)
- **maps**: kinds of walls, built in and a map's own, and exposed bricks (811d128)
- **maps**: a building's rooms worked out from its walls, kept by the editor (f774633)
- **maps**: rooms labelled, numbered after their building, and lawns (91d745c)
- **editor**: a building moved and turned as one, with what stands in it (2ee5e17)
- **maps**: rooms, floors and zones united into zones of a use (57dccf0)
- **editor**: doors and windows placed on walls with a click, kept there (fadc387)
- **maps**: folding and pocket doors, sectional doors' sections, window panes (eb94cbb)
- **maps**: floors' names, elevations and storey heights in the map's page (3ca5930)
- **maps**: checks of buildings drawn by their walls (b5fe3ae)
- **maps**: walls from a drawing's double lines, and buildings made through MCP (e83a55c)

### Fixes

- **mapping**: an outer mitre falling ahead of its node is bevelled (83178e1)
- **maps**: a plain floor keeps no name, as before areas had uses (6e8243c)
- **maps**: a new room takes no zone id another published map has (cc9980d)

### Performance

- **maps**: a building's rooms from its walls' pieces, united once (7576d71)
- **editor**: a command's changes heard once, not once per item (c50688b)

## 0.8.0 — 2026-10-20

Large drawings, quick and bounded: a plant's whole CAD drawing imports four times faster
with the same shapes and ids, builds in a process of its own within limits of time and
memory, once for all who ask, and goes out as it is stored while the live views go on.
What it holds, by area:

- **The import** ([docs/performance.md](docs/performance.md)): what a block draws in
  straight lines is read once and placed by each reference's matrix; shapes are made and
  moved into the site's metres in bulk; sound files are read by ezdxf's loader, its
  recovery reading the rest. The same shapes, in the same order, as 0.7.0's importer,
  kept in the tests as the reference ([CONTRIBUTING.md](CONTRIBUTING.md), `same_import.py`,
  `same_maps.py`). On a real plant's drawing of 55.6 MB: an import of 28 s instead of
  99, a floor of 44 s instead of 148, an analysis of 16 s instead of 23.
- **Jobs in processes of their own** ([ADR-0061](docs/adr/0061-map-jobs-in-processes.md)):
  analyses, estimates, builds and the editor's floors, one process each, always one
  ready, bounded by `FLOORMESH_BUILD_TIMEOUT` (10 minutes) and `FLOORMESH_BUILD_MEMORY_MB`
  (4,096), `FLOORMESH_BUILD_WORKERS` (1) at once; past a limit the request is told which.
  A WebSocket's pings take a few milliseconds while a large drawing builds, where they
  waited up to 1.6 s. Each job logs one `map job` line with its phases and goes into
  `floormesh_map_job_seconds`.
- **One build**: who asks for the same build while it runs waits for the same one; no
  database transaction stays open meanwhile, and a draft saved again while it was built is
  not published (409). Each build's report is stored with its scenes: a check, the
  editor's floor, a publication and the published scenes are one build.
- **Scenes as stored**: gzipped once when built, sent gzipped to who takes it, with an ETag
  naming the build and 304 to who has it; the backend reads a scene only for its own use,
  once, in a thread. After an upgrade, published maps are served as the earlier FloorMesh
  built them (the same contract) while they build again in the background.
- **Agents and the editor**: MCP's `drawing_texts` reads a drawing's texts (rooms' names,
  the north arrow, racks' labels), and `build_floor` tells the jobs waiting; the editor's
  new zones avoid the zone ids of other published maps (`GET …/draft/taken`).
- **Upgrading**: map files up to 100 MB by default (`FLOORMESH_MAX_UPLOAD_MB`). A server
  that builds plants' whole drawings, every layer drawn as it is, needs about 3 GB for the
  job beside the backend: 6 GB in all ([docs/deploy.md](docs/deploy.md)). ezdxf's
  warnings about what it leaves out of blocks' copies no longer reach the backend's log.

### Features

- **mapping**: heavy jobs on drawings timed by phase, logged and in /metrics (95bc0c8)
- **maps**: analyses and builds of drawings in processes of their own, bounded in time and memory (1b674a0)
- **maps**: one build for all who ask for it, and no transaction open while it runs (8889523)
- **maps**: each build's report kept with its scenes, so that a build is done once (4051914)
- **api**: scenes served as they are stored, gzipped, with an ETag; each read once inside (d83ae10)
- **maps**: after an upgrade, published maps served as they were while they build again (360bbb1)
- **mcp**: a drawing's texts for agents: rooms' names, the north arrow, racks' labels (e5ea172)
- **editor**: new shapes' ids avoid the zones of other published maps (c0baf1b)
- **maps**: map files up to 100 MB by default, and iteration 17 in the docs (b6595bd)

### Fixes

- **runtime**: published floors read again in a thread, and once after builds in the background (6806683)

### Performance

- **mapping**: what a block draws in straight lines read once, placed by each reference (6b1c1ec)
- **mapping**: an import's straight shapes made and moved into the site's metres in bulk (c2dbdb0)
- **mapping**: sound DXF files read by ezdxf's loader, a third quicker than its recovery (aa61348)
- **mapping**: a layer's lines and polygons read at once, a scene's bounds from its vertices (7343caa)
- **mapping**: an import's vertices placed by their matrices a column at a time (cffd914)

## 0.7.0 — 2026-10-20

Maps through MCP: agents (Claude Code, an application built on an agent SDK, a customer's
own) read a site's maps and what its views show, and trace a CAD plan into a map's draft,
with an API token's permissions; people check the draft and publish it. What it holds, by
area:

- **The MCP server** (ADR-0060, [docs/mcp.md](docs/mcp.md)): at `/mcp`, inside the
  backend, Streamable HTTP without sessions (the protocol's 2026-07-28 revision and the
  earlier ones) on the official Python SDK; only a bearer counts, an API token or an
  issuer's JWT, and requests from untrusted origins are refused; a rate per account,
  every call logged, changes audited with `via: mcp`; `FLOORMESH_MCP_ENABLED`,
  `FLOORMESH_MCP_CALLS_A_MINUTE`, `FLOORMESH_MCP_RENDER` and `FLOORMESH_MCP_PUBLISH`.
- **Reading**: maps described, their elements found by kind, layer, name, box or
  nearness a page at a time, one whole, what is at a point; a floor drawn as an image,
  what was asked for highlighted; what views show now, their open alarms, walking
  routes; FloorMesh's guides, the generators, the presets and a draft's manifest and
  sketches as resources; three prompts.
- **Changing a draft**: features drawn as a preset, elements of the drawings converted,
  copies and rows of racks, areas filled; a drawing's source estimated and written, a
  floor built, the draft checked, thrown away, and published where the instance allows
  it. Each change is one revision of the draft, with the ETag read as `expect`.
- **The editor's operations in Python** (`floormesh.editing`): ids, presets, conversions,
  copies, rows of racks and the import assistant's sources, with test vectors the
  editor's engine passes too (`contracts/editing/`); the presets and the default layer
  rules are written to `contracts/presets.json`, where the editor reads them.
- **The editor and drafts**: a floor's sketch and what its drawings hide saved in one
  request (`POST …/draft/floors/{floor}/edit`), so that a conversion and its original's
  hiding never come apart; a draft thrown away (`DELETE …/draft`, **Discard draft** on
  the map's page); the editor follows its draft over the WebSocket, loads at once what an
  agent or another person changed, and stops and asks when it has unsaved changes.
- **Tried with a real agent**: Claude Code traced the demo's CAD plan into a draft without
  errors, in 25 calls and under three minutes. A reference of the tools is written by the
  server itself ([docs/mcp-tools.md](docs/mcp-tools.md)). The image carries the MCP SDK
  (MIT) and Pillow (MIT-CMU).

### Features

- **mcp**: an MCP server at /mcp for agents with an API token, and list_maps (af6e03b)
- **mcp**: refusals told to the model, a rate per account, every call logged and audited (c36264d)
- **mcp**: agents read maps: describe a map, find its elements, one whole, what is at a point (e9b92aa)
- **mcp**: agents see a floor as an image, and read the guides, generators, a draft's manifest and sketches (f3550b3)
- **mcp**: agents read what views show now, their open alarms and the way people walk (49e81dc)
- **editing**: the editor's ids and presets in Python too, with test vectors both pass (485f40b)
- **editing**: the drawings' elements converted in Python as in the editor (dc60c69)
- **editing**: copies and rows of racks in Python, and the racks both sides kept alike by hand now tested alike (52cad42)
- **maps**: a floor's sketch and what its drawings hide changed in one request, and a draft thrown away (3b5312f)
- **mcp**: agents change a draft: features drawn as a preset, drawings converted, copies, areas filled (d210159)
- **mcp**: agents import a drawing, build, check, throw away and (if allowed) publish a draft (d58e971)
- **editor**: the editor follows its draft, and says when an agent changed it (9a10ee6)

### Fixes

- **mcp**: what a real agent stumbled on: a source's form, zone ids of other maps, zone types (8be7b5e)

## 0.6.0 — 2026-10-19

From a CAD plan to the map: a site's real plan, tens of megabytes of DXF with every layer
its architects used, imported with rules kept in the map, told before any build, traced
in an editor that draws hundreds of thousands of its lines fluidly, and turned north up.
What it holds, by area:

- **Importing a plan** (ADR-0057):
  - a source leaves out what CAD hides (layers turned off or frozen, invisible entities,
    inside blocks too), keeps or leaves out layers by pattern, crops to a part of the
    drawing, makes blocks their footprint, a point or nothing by name, joins and
    simplifies lines and drops what is too small; the build says what was left out, and
    why;
  - every copy of an array of block references (MINSERT) imported;
  - a drawing told before any build (its layers with their state in CAD, its blocks, units
    and extent) and what a source's rules would make of it, primitives and scene size;
  - the import assistant, from an uploaded DXF or DWG to a built draft without writing
    YAML.
- **North** (ADR-0059): a site's north, a compass in views and the editor, and views
  turned north up, remembered by each browser; no coordinate moves.
- **Tracing in the editor**: elements of the drawing picked in numbers and converted to
  walls (their axis or a face on the line), zones, floors, racks, locations and doors in
  one step; a click filling the room closed around it, gaps of a few centimetres closed;
  snaps where lines cross and at right angles, a measure tool; the drawing faded, or
  hidden by file; duplicates, series on a grid and rows of racks from a rectangle.
- **Large plans**: the 2D plan in merged buffers, a few hundred draw calls whatever its
  size; the drawing indexed once for snapping: a plan of 200,000 primitives pans and
  zooms at 60 frames a second on a GPU and snaps in 2 ms (`scripts/bench/drawing.py`).
- **The engine** is a package of its own, `@floormesh/engine`, a core without FloorMesh's
  contracts and FloorMesh's part as a plugin (ADR-0058), with `@floormesh/contracts`.
- **The demo**: two halls from a CAD plan written by a script of the repository, imported
  with its rules and traced over (the view **CAD halls – C1**).
- **Also**: a floor of lines and outlines alone builds; simplifying and cropping never
  hang on odd outlines; the walking routes panel styled like the others.


### Features

- **mapping**: what CAD hides left out of a DXF source on request (e1d67e7)
- **mapping**: a DXF source keeps layers by pattern, crops and drops the tiny (6757ecb)
- **mapping**: rules by block name make references footprints, points or nothing (3b1b654)
- **mapping**: a DXF source's lines joined and simplified (49f0304)
- **maps**: a draft's drawing told before any build, and what its rules make of it (6641a45)
- **web**: an import assistant from a drawing to a built draft, without YAML (0821a89)
- **maps**: a site's north, a compass and views turned north up (7e82c61)
- **editor**: elements of the drawings picked in numbers and converted to walls, zones, racks (e1631aa)
- **editor**: a click fills the area closed around it, gaps of a few centimetres closed (f4dad6c)
- **editor**: snaps where edges cross and at right angles, a measure tool, drawings faded or hidden by file, north up (a5f6d2b)
- **editor**: duplicates, series on a grid and rows of racks from a rectangle (784da71)
- **demo**: halls from a CAD plan, imported with its rules and traced over (02573e0)

### Fixes

- **mapping**: drop slivers that millimetre rounding collapses (42a3f84)
- **oee**: no reason left with a float's error once a stop is given one (c99f99c)
- **mapping**: every copy of an array of block references imported (3ec1f73)
- **mapping**: simplifying and cropping never hang or fail on odd outlines (11b864c)
- **mapping**: simplifying a line near zero no longer divides by zero (774f7f3)
- **editor**: the walking routes panel styled like the panels around it (3e5a705)
- **ci**: the hooks leave the generated contracts alone at their new path (abd8856)
- **mapping**: filling an area answers within seconds on a large plan (12e4fb8)
- **mapping**: a floor of lines and outlines alone builds, its scene.glb empty (152e3ff)

### Performance

- **storage**: days of hourly totals kept as hours are written (eb20e85)
- **engine**: the 2D plan in merged buffers, the drawings indexed once for snapping (f3acaa9)

## 0.5.0 — 2026-10-11

Machines over OPC UA and OEE: machines read as OPC 40001-1 Machinery has them, signed and
encrypted, linked to their Asset Administration Shells by their own ids; and the OEE of
machines, workbenches and places as ISO 22400-2 defines it, kept by the hour for years,
with where the time went and why each stop happened. What it holds, by area:

- **OPC UA**:
  - the `opcua` connector: `sign_and_encrypt` by default with the strongest policy the
    server offers, FloorMesh's own application certificate (kept encrypted, renewed from
    the Connectors page), servers trusted by their certificate's thumbprint, accepted in
    the connector's editor or kept as files, users as secret references;
  - devices and their nodes (by NodeId with the namespace's URI, or by browse path)
    followed by one subscription, or read every `every`; 2,000 values a second without
    falling behind;
  - Machinery's machines found by themselves: their nameplate as attributes, `asset_id`
    from `ProductInstanceUri` (their shell's Asset tab with nothing to configure),
    their states as status and phase;
  - the server browsed from the editor, nodes added to a device without writing a
    NodeId; commands to the methods and writes an instance declares, nothing else;
  - `floormesh emulate opcua`, presses as Machinery has them, for demos and tests.
- **OEE**:
  - a widget's `oee`: when its entities run, are set up or are stopped, the reason of a
    stop, the totals counting their pieces and scrap, their ideal cycle (an order's, too);
  - the time in each state and the pieces' ideal time kept by the hour, with the hourly
    totals; each stop kept one by one, its reason said by its source or given afterwards
    from the entity's window, and counted for all its time;
  - availability, performance, quality and OEE live (the shift's, the last hour's), as
    metrics for states, rules and the map; a place's as a ratio of its entities' sums;
  - the OEE of a view's entities and places by hour, shift, day, week or month, through
    the API and as CSV, with the losses from the time planned to the good pieces and the
    Pareto of the stop reasons; an OEE panel, a printable report, places and machines
    coloured by their OEE on the map, live or replaying;
  - alarm rules on the shift's OEE and on stops with no reason, energy per good piece,
    and an OEE submodel in the shells views serve.
- **The demo**: three presses over OPC UA in the assembly hall, workbenches that set up,
  stop and scrap, and thirteen months of OEE in the past it makes up.
- **Also**: trails and routes drawn as strips at any zoom; baselines that leave out the
  days nothing was made; the demo's saving that stays put; AAS texts in the reader's
  language; a request's body read to its end before an early answer; the map's toolbar
  wraps rather than going under docked windows.

### Features

- **engine**: trails and routes drawn as strips 3 px wide at any zoom (ccbb83c)
- **energy**: baselines leave out the days nothing was made, and tell their energy apart (45faf1a)
- **energy**: the demo's saving stays put, its intervention drawn live (5be5cd1)
- **connectors**: the opcua connector, with security, FloorMesh's own certificate and trusted servers (cd00b04)
- **connectors**: opcua devices, their nodes followed by one subscription (82b3bc3)
- **emulators**: machines over OPC UA as Machinery has them (2da1ca1)
- **connectors**: opcua machines found as Machinery has them (a3db510)
- **connectors**: an OPC UA server browsed, and its certificate accepted, from the editor (b8e1325)
- **connectors**: commands to OPC UA devices, the methods and writes declared (613dbf9)
- **oee**: the time in each state kept by the hour, from a widget's oee (f421975)
- **oee**: availability, performance, quality and OEE, live by shift and hour (e0b9481)
- **oee**: stops one by one, reasons given afterwards (081a612)
- **oee**: the OEE of a view over periods, its losses and stop reasons (a5e0847)
- **oee**: the OEE panel (a7a1f79)
- **oee**: places and machines coloured by their OEE on the map (7696e5d)
- **oee**: the printable OEE report (3a11154)
- **oee**: OEE alarms, energy per good piece, OEE in the shells served (42300bd)
- **demo**: the presses over OPC UA, trusted from the certificate file (a52bdb2)
- **demo**: benches set up, stop and scrap; 13 months of OEE made up (9a1a261)
- **demo**: the team leader walks for urgent and high alarms only (497a652)
- **oee**: stops kept as long as the hourly totals; a running demo's past (4150a8e)
- **demo**: stop reasons the first the likeliest, fewer stops in the past (6f2d840)
- **demo**: the low OEE alarm is the presses' (6cded05)

### Fixes

- **ci**: regctl's settings for the registry made before its login (9f26d95)
- **ci**: the image handed to regctl through a pipe, not a mounted file (47f98cd)
- **api**: a request's body read to its end before an answer that comes first (60d3e88)
- **engine**: trails and routes drawn, their geometry made with its points (f907d64)
- **aas**: a shell's texts in the reader's language, and docs/aas.md as the code is (5531064)
- **aas**: every part BaSyx may read as XML is checked, whatever its name (0742148)
- **aas**: the reader's languages chosen once, in order, by whole tags (efc135a)
- **oee**: pieces made while an entity was not followed are no ideal time (1bfa732)
- **opcua**: English asked for in so many words; the demo presses reset (5df5414)
- **frontend**: the map's toolbar wraps rather than going under docked windows (8d2b879)
- **oee**: stops told at once, kept short in popups (98cda51)

### Performance

- **oee**: the Pareto's stops counted by the database (aac425c)

## 0.4.0 — 2026-10-08

Energy and the Asset Administration Shell: meters kept by the hour for years,
energy per piece by place and baselines that show what was saved; machines'
nameplates, data and documents beside their entities, and each view an AAS
repository for other systems. Also omlox hubs and VDA 5050 in full. What it
holds, by area:

- **Meters**:
  - meters as entities of a carrier (electricity, gas, water, compressed air,
    heat), what they measure and the meters they are branches of, drawn as
    links, with each one's unmetered share;
  - counters a widget declares (`totals`) kept by the hour for three years, in
    monthly partitions, with how much of each hour was measured;
  - the `modbus` connector: Modbus TCP devices read by declared register maps,
    and SunSpec meters (models 201 to 204) found by themselves; it never writes.
- **Energy**:
  - what places use now, by carrier, and energy indicators by place (ISO 50006),
    energy over production as a ratio of sums;
  - what a view's meters used by hour, day, week, month or shift in the site's
    time, through the API and as CSV, in an Energy panel, and on the map;
  - baselines over a reference year, a ratio or a regression on production, and
    the savings they show day by day with their CUSUM, in a report to print:
    FloorMesh measures and documents a saving, it does not certify one;
  - alarm rules reading what a place uses and whether it works (electricity used
    in a planned stop, power peaks); conversion factors to CO2e and primary
    energy, the site's own with their sources.
- **The Asset Administration Shell**:
  - AASX packages imported on the Assets page, checked before they are read (no
    part out of the package, no zip bomb, no DTD), and the `aas` connector
    reading an AAS repository's shells;
  - an entity's Asset tab: its digital nameplate, technical data and documents;
  - each view an AAS repository (API v3, read profiles) of the entities its
    widgets export, for a person or an API token that reads the view, never with
    people in it; IDTA's test engines find nothing wrong with it.
- **Other systems**:
  - omlox hubs over their WebSocket API, their positions in WGS 84 on the site;
  - VDA 5050 vehicles' visualization, factsheet and route ahead of them, and
    instant actions and orders to them when an instance allows it.
- **Also**: popups opened by events never take the place of one opened by hand,
  and can be turned off; presence at a time clock that expires; walls of a kind
  of their own (columns for pillars); live messages sent uncompressed when the
  site asks; the acceptance suite steady on a busy machine.
- **The demo**: meters for each department and cell, the utilities' over an
  emulated Modbus server, the machining centres' shells on an emulated AAS
  repository, and thirteen months of the past with a saving to find.

Layer rules' patterns and DXF sources' `blocks_as_points` are now run by RE2, in
linear time: lookarounds and backreferences are refused when the manifest is
validated, saying why, and `\w`, `\d` and `\s` match ASCII only.

### Breaking changes

- **mapping**: layer rule patterns run by RE2, in linear time (6d6d224)

### Features

- **web**: popups events open never take the place of one opened by hand, and may be turned off (da57b86)
- **mapping**: walls of a kind of their own, columns for pillars (bda8805)
- **mapping**: layer rule patterns run by RE2, in linear time (6d6d224)
- **live**: live messages sent uncompressed when the site asks (afcd4a5)
- **attendance**: presence that expires, and a roll call that tells since when (e625020)
- **connectors**: omlox hubs, over their WebSocket API (48abf28)
- **vda5050**: a vehicle's visualization, factsheet and route, drawn ahead of it (69b4d3d)
- **vda5050**: instant actions and orders to vehicles, when an instance allows them (0aa9444)
- **studio**: a widget's events on any event of the bus (0d59812)
- **history**: hourly totals of counters, kept for years in monthly partitions (bab4aa5)
- **energy**: meters, what they measure and the branches they are of (7f41e2e)
- **energy**: what places use and their energy indicators, live (d54bcd1)
- **connectors**: modbus, Modbus TCP devices and SunSpec meters, polled (02c26a3)
- **simulator**: meters drawing what the crew's benches use (310f948)
- **emulators**: meters over Modbus TCP, for demos and tests (47f6bdf)
- **energy**: a demo's past of hourly totals, made up from its shifts (8384303)
- **energy**: what a view's meters used by hour, day, week, month or shift (377470c)
- **web**: the Energy panel, what the view's meters used over a range (a6cdcbe)
- **energy**: places coloured on the map by the electricity they use (5ba0629)
- **energy**: baselines, and the savings they show, with a report to print (5fb3eb4)
- **alarms**: place rules read what a place uses and whether it works (9a85bd8)
- **energy**: conversion factors to CO2e and primary energy, the site's own (0c91a5a)
- **aas**: AASX packages imported safely, their shells beside their entities (6d8836d)
- **connectors**: aas, an AAS repository's shells read and kept in sync (fc8e663)
- **aas**: an entity's Asset tab and the Assets page (a7ff852)
- **aas**: an emulated AAS repository and the demo's machines' shells (a7f73ca)
- **aas**: each view an AAS repository of the entities it exports (778b98c)
- **aas**: the read profiles whole, checked by IDTA's test engines (d333a70)

### Fixes

- **mapping**: walking routes turn at the middles of the grid's cells, never in a door's jamb (07be8f1)
- **widgets,maps**: one next draft when two requests ask for it at once (71de2b4)
- **mapping**: scenes built again after an upgrade of FloorMesh or a plugin (f0bad9c)
- **api**: trails through GraphQL audited and paced like every look at the past (3327ca4)
- **omlox**: WGS 84 points placed on the ellipsoid, not on a sphere (1389ff4)
- **energy**: a counter going back a little read wrong, it was not reset (432d126)
- **aas**: the Asset tab short and titled by its product, the Assets table aligned (d58fdc6)
- **connectors**: a silent Modbus device is its own, and a stopped connector stops (917eb04)
- **history**: hourly totals read what changes every second, not every 10 (2459145)
- **demo**: a past without seasons, whose saving a year's baseline finds (726f0e0)

### Performance

- **widgets**: views that draw an entity alike share its look (35b6dce)

## 0.3.0 — 2026-10-05

The warehouse and its people: storage locations on the map with the warehouse
system's stock, search, people assigned to benches by shift, and exchanges with the
systems that plan them. What it holds, by area:

- **Racks and locations**:
  - racks cut into bays, levels and slots, double-sided, drawn in 2D and 3D;
  - location codes from a pattern (aisle, column, level, slot, side; numbering
    forward, reverse or serpentine), set by hand slot by slot in the editor, kept
    across changes of the pattern; codes given twice stop the publication;
  - locations drawn by hand (docks, floor slots), and an index of the published
    maps' locations with an API.
- **Their state**:
  - occupancy, items and attributes written by the warehouse system through an
    API token (`locations:write`), MQTT or `webhook-in`, stale writes dropped;
  - cells coloured by occupancy in 2D and 3D, live, with each location's window,
    and its state in the history.
- **Search**: a view's locations by code, the articles they hold (from their state
  or the warehouse system's integration) and its entities as it shows them, in a
  Search panel, from `<floormesh-search>` and the framed map's `search` command;
  an entity's `location` attributes shown on the map.
- **People**:
  - a registry of people (`people:manage`), imported from the personnel system's
    CSV and linked to tracked people by badge;
  - assignments to benches, lines and places, by shift or time, with revisions
    and their history (`persons:full`), an Assignments panel, and people dragged
    onto benches (`assignments:edit`);
  - who is assigned now on each bench and place, as the view shows people: names,
    pseudonyms or nothing.
- **Other systems**:
  - an outbox for outbound connectors: delivered at least once, tried again,
    surviving restarts, with a log on the Connectors page;
  - `webhook-out`, signed with HMAC-SHA256; `webhook-in`, mapped as MQTT messages
    are, for the accounts an instance names (`connectors:push`);
  - assignment events, never sent back to the system that wrote them.
- **The demo**: a warehouse of 2,400 locations, its simulated stock and AGVs; the
  demo crews in the registry.

### Features

- **mapping**: racks with bays, levels and slots (0a29a73)
- **mapping**: location codes of racks, from a pattern and set by hand (d3107bb)
- **locations**: an index of the published maps' storage locations (b5a19da)
- **locations**: the state of storage locations, written by the warehouse system (ea356cc)
- **web**: storage locations coloured by occupancy, and their window (dda1dbb)
- **connectors**: storage location states over MQTT, and attributes naming locations (0c7b60e)
- **views**: search a view's locations, articles and entities (4815869)
- **embed**: search a view from the intranet's pages (b2e24de)
- **demo**: a warehouse of 2,400 storage locations, its stock and AGVs (4c16142)
- **people**: a registry of people, imported from the personnel system (e26a984)
- **people**: assignments of people to benches, lines and places, by shift or time (6faed12)
- **people**: who is assigned to a bench or a place now, as each view shows people (4f8fcc1)
- **web**: the Assignments panel, and people dragged onto benches (a4c084a)
- **connectors**: an outbox for outbound connectors, and signed webhook-out (089b03c)
- **connectors**: assignment events for other systems, and nothing sent back to its source (b7cf985)
- **connectors**: webhook-in, other systems' pushes mapped as MQTT messages, and assignments from them (21b2320)

### Performance

- **locations**: a bench of 2,400 and 10,000 storage locations, and batches of 5,000 that fit (d08f84a)
- **replay**: chunks that grow after a jump in speed, one always ahead, and less work for what a view does not show

## 0.2.0 — 2026-10-03

FloorMesh in an intranet: its people and their tokens, its pages, its systems, its
network and its devices. What it holds, by area:

- **Identity**:
  - access tokens of the intranet's identity service as bearers on REST and
    GraphQL, exchanged for sessions bound to them, and its accounts signing in on
    FloorMesh's form; their groups give teams and administrators;
  - `maps:create` and `views:create` as team permissions, instead of a team's
    `can_create` (its teams get both, by a migration);
  - a Users and teams page for administrators.
- **In the intranet's pages**:
  - origins FloorMesh trusts frame its views signed in with the person's token, and
    command and hear them through a message protocol;
  - web components with no 3D engine: `<floormesh-map>`, `<floormesh-entity>`,
    `<floormesh-card>` and `<floormesh-alarms>`;
  - a live view subscribed to a few entities.
- **Other systems**: HTTP integrations the server calls (allowed hosts, secrets as
  references, limits, cache, a log), from widgets' actions, from probes when a
  condition becomes true, and from cards.
- **The network and the devices**:
  - a cable's window with its two ends, their ports and their states;
  - a cabinet's front where devices change units and cabinets;
  - presence: entities silent past their widget's `offline_after` go offline, and
    an example alarm rule for those expected;
  - devices' messages and each entity's journal, in its window and in replays,
    with alarm rules on them.
- **Cards**: boxes of information on the map and in windows, whose values the
  server works out from other entities and integrations, with buttons running
  entities' actions; written by those who write the view, with a preview.
- **Running it**: the development server frames pages as production does; CI
  runs the whole acceptance suite each night and on demand, a release needs it
  green, and a push to `main` runs nothing (ADR-0039).

### Features

- **auth**: external issuers' JWTs as bearer tokens on REST and GraphQL (ef7685b)
- **auth**: an external token exchanged for a session bound to it (cb34c9e)
- **dev**: a token service issuing access tokens, as an intranet's does (bf2959b)
- **auth**: sign in on FloorMesh's form with an issuer's accounts (d208ed5)
- **auth**: maps:create and views:create instead of can_create (16ad6bd)
- **web**: the Users and teams page (86723de)
- **api**: trusted origins embed FloorMesh: CORS, frame ancestors, the WebSocket (0ff633b)
- **web**: a signed-in view framed in a host page, with the host's token (bb42aae)
- **web**: a host page commands an embedded view and hears what happens on it (bb747cb)
- **live**: subscribe to a few entities of a view (f1c292a)
- **web**: web components for intranet pages (2d4afe8)
- **integrations**: HTTP integrations FloorMesh calls, with secrets as references (6a14ef3)
- **widgets**: actions that call an HTTP integration about their entity (ed655e7)
- **web**: a link's window with its two ends, their ports and states (0a87677)
- **web**: a cabinet's front, with devices moved between units and cabinets (40ff8ce)
- **widgets**: presence, entities silent past their widget's offline_after (fbccd2d)
- **live**: devices' messages and each entity's journal (6346215)
- **widgets**: probes, integrations called when something happens to an entity (b3f3bd8)
- **widgets**: cards, boxes of information whose values the server works out (3432272)
- **web**: cards on the map and in windows, with buttons running actions (a2291b1)
- **api**: presence and card values in GraphQL entities (739c41b)
- **web**: the card editor with its preview, and <floormesh-card> (7626966)
- **web**: an entity's messages in replays, until the instant replayed (cbf7c91)
- **dev**: the dev server frames pages as FloorMesh does in production (352bdd6)
- **demo**: vehicles ask the fleet manager from their window (54cb1a9)

### Fixes

- **ci**: a release made again for its tag keeps it, and adds what it lacks (db559f1)
- **demo**: a silent device raises a medium alarm, sounding no siren (99b7b46)
- **widgets**: cards are written by the view's writers, from what it shows them (13607c1)
- **widgets**: no probe for a device back from offline (330b0f7)
- **integrations**: a host written in the URL is one of allowed_hosts when saved (f471b81)
- **web**: the Add menu offers only the kinds the view shows (e5bd3eb)
- **web**: the cable editor's panel over the alarm bar (079f5d0)
- **dev**: Vite leaves the acceptance suite's output alone (15f0435)
- **web**: a card's window opens kept, out of reach of the popups that open by themselves (2ab1104)

## 0.1.0 — 2026-10-01

The first release. What it holds, by area:

- **The live map**:
  - 2D and 3D views of sites built from DXF, SVG and GeoJSON;
  - entities from connectors (simulator, MQTT, VDA 5050, omlox) drawn by
    widgets with states, events and popups;
  - views, filters and privacy enforced by the server; share links and embeds.
- **Editing**:
  - a map editor in 2D and 3D, with checks before publishing;
  - entities placed and moved by hand;
  - a widget studio with procedural 3D models;
  - cables routed along trays and walls.
- **History**: replays as it was, heatmaps and analyses, with retention and the
  same privacy.
- **The shop floor**:
  - windows and dock areas, and places in a tree;
  - workbenches and time clocks with derived metrics and shifts;
  - alarms following ISA-18.2, with escalation, notifications and sirens;
  - walking routes, privacy zones, simulated crews, and evacuations with their
    roll call.
- **Running it**:
  - the production image and compose, with HTTPS and secrets in files;
  - a production profile that refuses unsafe settings, security headers and a
    strict Content-Security-Policy;
  - a password someone else chose must be changed first;
  - signing in through an OpenID Connect identity provider, whose groups can
    decide teams and administrators;
  - API tokens for machines on REST, GraphQL and the WebSocket;
  - live views that follow sign-outs and permission changes at once;
  - connector instances in the database, the connectors file written into it,
    secrets only as references, changes applied without a restart, and a
    Connectors page with a form made from each type's schema and a trial of
    MQTT mappings on sample messages;
  - Prometheus metrics behind a token of their own; JSON logs with each
    request's id; a System page for administrators; example Prometheus
    alerts and a Grafana dashboard;
  - backups and restores of a whole instance;
  - a load bench; live sessions that see the same share one feed, and one
    that falls behind gets a snapshot instead of holding back the others.;
  - the capacity measured at start on the machine it runs on (messages and
    live updates a second), in the log, on the System page and in metrics,
    with the load against it; past it MQTT messages coalesce and new live
    views wait.

### Features

- **core**: shared contract models and generated JSON Schema/TypeScript (8398236)
- **core**: safe expression language for widget conditions and view filters (f87d108)
- **core**: ingestion pipeline, event bus, zones and position history (d849d27)
- **connectors**: connector framework, simulator and connector health API (5750857)
- **storage**: PostgreSQL persistence, migrations and S3-compatible asset storage (1813911)
- **auth**: Gitea-style access control, local sign-in and server-side sessions (97a4ed7)
- **mapping**: site manifest, SVG/DXF/DWG importers, layer rules and generators (9c16590)
- **views**: maps with versions, views and share links over REST (8a6cf6e)
- **widgets**: widget packages, part-based meshes and server-side resolution (1ffbfe2)
- **live**: WebSocket protocol v1 with server-side view enforcement (b977983)
- **connectors**: declarative MQTT in and out, VDA 5050 and omlox interface (1432840)
- **api**: read-only GraphQL over maps, views, live entities and replay (40f0de8)
- **engine**: WebGPU scene engine with part palettes, interpolation and picking (998e29f)
- **frontend**: live views, share links and embed mode in the web client (ff40e28)
- **frontend**: manage maps, drafts, views and share links (3e50de8)
- **mapping**: sketch documents (GeoJSON per floor) for the map editor (5c6ac47)
- **mapping**: geojson importer and generators named by the shape (63763a4)
- **mapping**: fixtures from the widget library (655c92c)
- **views**: editable drafts with ETags, sketches, suppress and floor previews (688c24b)
- **engine**: editor core with commands, undo/redo, hit-testing and snapping (34eba9a)
- **engine**: editor tools, overlay and pointer input handlers (d0bee24)
- **frontend**: map editor page for a floor's sketch (11d9822)
- **frontend**: widget library with thumbnails, catalog and palette drops (fe6c575)
- **frontend**: hide or convert elements of the drawings in the map editor (d27d8e2)
- **frontend**: layer rules editor with live tries on the floors' layers (3c85b99)
- **frontend**: maps drawn from scratch (5ea5fa9)
- **views**: checks before publishing, anchored to the ids involved (2f2c4b6)
- **widgets**: interaction capability and the entities:move permission (783d122)
- **storage**: manual entities and positions people give to connector assets (8a9bf7d)
- **api**: place and move entities by hand through a view (a922bed)
- **live**: tell subscribers whether they may move entities (8e22c79)
- **engine**: drag entities by hand, with constraints and rollback (f9ed4bd)
- **frontend**: drag, add, lock and edit entities in live views (088edb1)
- **examples**: network demo with WiFi, placed entities and move announcements (65949bd)
- **widgets**: widget studio service and API: drafts, files, publish, rollback (6c79b02)
- **live**: publish widgets without a restart; clients redraw at once (12ef491)
- **widgets**: preview a draft on a sample entity, with simulated events (774c3f0)
- **frontend**: widget catalog with origins, drafts, usage and versions (7066e8d)
- **frontend**: widget definition editor, as a form or as YAML (188fb37)
- **frontend**: tag icon parts by clicking shapes; models and stand-ins (4ab290d)
- **frontend**: states, events and a live simulator in the widget studio (fa8b3d1)
- **frontend**: template editor with a sanitized preview, and draft files (fd2b742)
- **engine**: draw floor scenes as lit volumes in 3D (dd0d401)
- **engine**: a perspective 3D camera, and 2D/3D switching in live views (04142db)
- **engine**: entities in 3D with their models, parts and bindings (9ef6cde)
- **engine**: several floors in 3D: stacked, or pulled apart (dd1d52e)
- **engine**: picking, popups and labels in 3D (bf7f363)
- **engine**: danger zones pulse in 3D, and trails stay on the floor (98e39fb)
- **engine**: select and raise sketch items in 3D, with the 2D commands (ca7f4e5)
- **editor**: wall heights, rack levels and mezzanines, edited in 3D (284cc0b)
- **editor**: fixtures on walls and ceilings in 3D (3cca78d)
- **engine**: move entities by hand in 3D too (4ebb656)
- **editor**: other floors as ghosts in 3D, and copying to another floor (36e2f5b)
- **editor**: warn about clashes and low headroom in 3D (3705395)
- **core**: contracts of links (837b0eb)
- **widgets**: link widgets, relations and state severities (bb9c5a9)
- **live**: relations drawn only between entities a session sees (5f7d9aa)
- **engine**: draw links between entities, following their ends (add0276)
- **links**: cables stored as intent, routed from where their ends are (e4834da)
- **api**: cables through views, and sent to the sessions that see both ends (e09fdfa)
- **links**: automatic routes along walls, racks and columns (450c490)
- **links**: cable trays, following walls and freezing routes (27ccee1)
- **engine**: cables in trays, traces, containers and wider lines (f182017)
- **frontend**: lay and edit cables in a view (7654b2a)
- **frontend**: cable reports, bills of materials and link widgets in the studio (60fcdaf)
- **engine**: cables at their heights in 3D, and risers between floors (0a65f82)
- **widgets**: procedural models as plugins, with parameters from entities (34064af)
- **widgets**: a 3D model for every example widget, chosen in the studio (c4fcc0b)
- **widgets**: 19-inch cabinets as high as their units, devices at their slots (7923565)
- **mapping**: doors, gates, sectional doors and windows that cut their walls (59ef536)
- **engine**: doors, gates and windows drawn, and opened by their entities (f066f90)
- **live**: doors, gates and windows as live entities, their state from devices (20c0d15)
- **widgets**: widgets for doors and their devices, and a simulated door (a5ac20d)
- **frontend**: doors, gates and windows in the map editor, and their checks (ab6cbed)
- **storage**: history of states and events, all history in daily partitions (771b8d8)
- **core**: states and events recorded in the history (3b9ad66)
- **core**: steady zone edges, and how long each stay lasted (2dd0478)
- **live**: replays as it was, through the view (864cc97)
- **api**: replays and events over REST and GraphQL, and who may ask (5cbec6a)
- **engine**: a ReplaySource plays the view as it was into the engine (467193b)
- **frontend**: a timeline goes back in time in any view, and live again (54c0751)
- **live**: heatmaps of a view's past, on the floor in 2D and 3D (443e366)
- **frontend**: the Analysis panel over a range of a view's past (08cfb40)
- **live**: people in the history as the view shows them, never told apart (9326862)
- **frontend**: detachable popups, kept open in windows of their own (723d95c)
- **frontend**: dock areas at the sides of the map, in a column or as tabs (d841957)
- **views**: a view's default layout, for control rooms, share links and embeds (d769cf8)
- **mapping**: places, zones nested into a tree by their level and parent (b2d7a06)
- **live**: a view's tree of places, with what it shows in each (b61e22f)
- **frontend**: places in the map editor, and the Places panel of a view (4b71a5d)
- **widgets**: actions widgets offer on entities, run with entities:operate (0d52ee7)
- **connectors**: commands to devices, through the connector of their entity (e637bfc)
- **live**: people named in attributes, shown as the view shows people (45cd951)
- **core**: derived metrics, worked out by the server over windows (91d68d2)
- **live**: places sum up their entities' metrics (ee56f77)
- **core**: shifts and planned stops, by place (4682742)
- **widgets**: the workbench, a station on the map fed by its devices (910d903)
- **widgets**: the time clock, and attendance counted by place (da21d28)
- **storage**: alarm rules, occurrences and their journal (d025c70)
- **core**: the alarm engine and alarm.* events (e0ebd2d)
- **api**: the alarm lifecycle, its permissions and API (4e4c190)
- **core**: alarm escalation and notifications through an outbox (bfcc27c)
- **widgets**: the siren (484e3b3)
- **core**: alarms sound the sirens of their place (ac6bacf)
- **live**: alarms in the WebSocket protocol, per view (5a66e43)
- **frontend**: the alarm bar, the Alarms panel and /alarms (db61c77)
- **live**: alarms in the history: timeline, replays, analyses (c2f0862)
- **mapping**: walkways, amenities and walking routes (49ff062)
- **api**: the navigation service and walking-route API (884dac0)
- **live**: privacy zones, where people are neither shown nor recorded (daa1d4e)
- **connectors**: simulated operators, and people walking the routes (77a0753)
- **core**: evacuations and the Roll call panel (e80466f)
- **frontend**: try walking routes in the map editor (03f9bdf)
- **deploy**: the production image, with the web client served by the backend (b0ce920)
- **deploy**: the production compose, with secrets in files (65fd945)
- **core**: the production profile, and security headers (2b8227f)
- **auth**: a password someone else chose is changed before anything else (397cbba)
- **ops**: floormesh backup create and restore (37dabe9)
- **auth**: signing in through an OpenID Connect identity provider (4a4f9f6)
- **auth**: identity provider groups as teams, and passwords for administrators (fcb2971)
- **auth**: API tokens for machines on REST, GraphQL and the WebSocket (4caa1c3)
- **live**: live views follow sign-outs and permission changes at once (0ca2b48)
- **connectors**: connector instances in the database, secrets only as references (2d2043d)
- **connectors**: one instance changed while running, the others untouched (036acab)
- **api**: the connectors' instances over HTTP, a connection test, their logs (59e5150)
- **frontend**: the Connectors page, with forms made from each type's schema (94a9892)
- **connectors**: an MQTT mapping tried on a sample message (749e649)
- **ops**: /metrics for Prometheus, behind a token of its own (b62f121)
- **ops**: JSON logs with each request's id, and a System page (b7fc4d7)
- **auth**: read a provider's discovery where the server reaches it (affac5a)
- **ops**: the capacity measured at start, on this machine (4fe9e0c)
- **ops**: the load watched against the capacity measured at start (5755099)
- **live**: past its capacity MQTT messages coalesce and new views wait (2db7e5b)

### Fixes

- **frontend**: editor fixes found by the acceptance suite (c119388)
- **editor**: stand a fixture's height handle above it (d0e8208)
- **live**: a replay lets the live views run while it is computed (d2115d5)
- **connectors**: a connector stopped on purpose is not lost (c26e2f4)
- **alarms**: the roll call leaves out badges of time clocks gone (1a09bdb)
- **alarms**: MQTT notifications of one channel take turns (492f00e)
- **connectors**: count the messages an MQTT client discards, not log each (6258915)
- **frontend**: keep the browser's Host through the development proxy (b24c02a)
- **frontend**: try the mapping of the type the YAML names (c9891af)
- **ops**: the load counts the live views' work, and coalescing is over (8019e99)
- **live**: new sessions wait while ingestion falls behind, not for a late loop (029c217)

### Performance

- **engine**: adaptive pixel ratio, icons from afar, shadows on request (cb837e9)
- **core**: expressions compiled once, schedules that remember (d3a2981)
- **widgets**: derived metrics from running totals (1d57401)
- **alarms**: rules looked at again only when an update changes what they read (0bdcf5d)
- **mapping**: walking routes on meshes of the grid's rectangles (ADR-0029) (e125c85)
- **live**: sessions that see the same share one feed (d8a048b)
- **core**: one JSON view of each entity per update, shared (4f8cebb)

# Agents through MCP

FloorMesh serves the [Model Context Protocol](https://modelcontextprotocol.io) at `/mcp`,
so that agents work on a site's maps: Claude Code, an application built on an agent SDK,
or a customer's own agent. An agent reads maps and what views show, and traces a CAD plan
into a map's draft, with an API token's permissions; people check the draft and publish
it ([ADR-0060](adr/0060-an-mcp-server-for-maps.md)). The tools, resources and prompts are
listed in [mcp-tools.md](mcp-tools.md).

## What an agent can do

- **Read** maps (`list_maps`, `describe_map`, `find_elements`, `get_element`,
  `elements_at`), see a floor as an image (`render_floor`), read what views show now
  (`list_views`, `view_alarms`, and `view_now`: each entity's place, status, alarm, simple
  attributes and metrics, a bench's phase and pieces among them), what happened in them over a day at most
  (`view_events`: their timeline's events, and one entity's status changes) and their
  places (`view_places`: departments, lines and benches, who is there, the shift, the
  metrics), and how people walk (`route`, between floors too). Everything through a view
  keeps its filters and privacy: people appear as the view shows them, and an entity the
  view shows under a pseudonym has no status history. FloorMesh's own agent in a live view
  also shows the person it talks with what it speaks of (`show_on_view`: entities and
  zones highlighted, storage locations ringed, on their map alone), and proposes them
  actions they carry out with a yes (`propose_action`, with `view_actions` and
  `find_people`); other agents cannot. A draft's drawings are told before any
  rule (`analyse_drawing`), and their texts read a page at a time (`drawing_texts`): the
  names of rooms and halls, a north arrow's letter, racks' labels.
- **Change a map's draft**, as people do in the editor: features drawn as a preset
  (`edit_features`), elements of a drawing converted into walls, racks, zones, doors,
  stairs, ramps and elevators' shafts (`convert_drawing`; walls from a plan's double lines
  with `to: double-wall`), walls made
  a building (`make_building`), copies and rows of racks (`arrange`), areas filled
  (`fill_area`), a building's rooms worked out from its walls (`building_rooms`), a building
  moved or turned with what stands in it (`move_building`), areas united into zones of a
  use (`zone_from_union`), stairs and ramps from where they start and which way they climb
  (`make_stairs`); a
  drawing's source written into the manifest (`write_source`), a floor built
  (`build_floor`), the draft checked (`check_draft`) or thrown away (`discard_draft`).
- **Not** upload files (through the map's page or the API), delete maps, or change who
  sees what. Publishing (`publish_draft`) is off unless
  `FLOORMESH_MCP_PUBLISH=true`: a person publishes. The agent in a map's editor publishes
  as the person it acts for may, unless `FLOORMESH_AGENT_PUBLISH=false`. Rolling a map
  back to an earlier version (`rollback_map`) goes as publishing.
- `edit_floors` adds, changes and takes away the draft's floors (one with drawings or a
  sketch only with `force`); `update_map` renames a map; `delete_file` takes away a
  drawing no floor draws. The prompt `start_map` starts an empty map.

Each change is one revision of the draft and one entry in the audit log, under the
token's service account with `via: mcp` and the tool. An editor open on the draft loads it
again at once, or, with unsaved changes, stops saving and says who changed it.

## A token for the agent

Make an API token on the **Tokens** page ([api-tokens.md](api-tokens.md#for-agents)):

- to trace or edit a map: `write`, on that map only, expiring when the work is done;
- to answer questions: `read`, on the views or maps concerned.

The agent sends it as `Authorization: Bearer fmt_…`. The browser's session does not
count on `/mcp`.

## Connecting

The endpoint is the site's address with `/mcp`, e.g. `https://floormesh.example.com/mcp`.
It speaks Streamable HTTP without sessions: the 2026-07-28 revision of the protocol and
the earlier ones.

### Claude Code

```sh
claude mcp add --transport http floormesh https://floormesh.example.com/mcp \
  --header "Authorization: Bearer $FLOORMESH_TOKEN"
```

`claude mcp list` should then say `✔ Connected`. Mind where the token is kept:

- `--scope local` (the default) keeps the server, token included, in your Claude Code
  settings for this project only;
- `--scope user` for every project of yours;
- `--scope project` writes `.mcp.json` in the project, which is shared through git:
  never put the token itself there, but a variable Claude Code reads from the
  environment:

```json
{
  "mcpServers": {
    "floormesh": {
      "type": "http",
      "url": "https://floormesh.example.com/mcp",
      "headers": { "Authorization": "Bearer ${FLOORMESH_TOKEN}" }
    }
  }
}
```

Then ask, for instance: *trace the drawing `maps/plan.dxf` of the map `plant` into its
floor `C1`*, or start from the prompt `trace_drawing`.

### An agent of your own

With the Claude Agent SDK, the server is one of the agent's MCP servers, reached over
HTTP with the token in a header:

```python
import os

from claude_agent_sdk import ClaudeAgentOptions

options = ClaudeAgentOptions(
    mcp_servers={
        "floormesh": {
            "type": "http",
            "url": "https://floormesh.example.com/mcp",
            "headers": {"Authorization": f"Bearer {os.environ['FLOORMESH_TOKEN']}"},
        }
    },
    # Its tools are mcp__floormesh__<tool>: all of them, or name those it may call.
    allowed_tools=["mcp__floormesh__*"],
)
```

Any MCP client of Streamable HTTP works the same way. With the MCP Python SDK:

```python
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async with (
    httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http,
    Client(streamable_http_client("https://floormesh.example.com/mcp", http_client=http)) as client,
):
    maps = await client.call_tool("list_maps", {})
```

[`scripts/mcp/trace_demo.py`](../scripts/mcp/trace_demo.py) is a whole agent's work
scripted that way: the demo's CAD plan from an uploaded drawing to a traced draft.

## Working with drafts

- Read the draft's ETag (`describe_map` with `version: draft`, or any change's answer)
  and give it as `expect` to the next change: if someone changed the draft meanwhile,
  nothing is written and the answer gives the ETag it has now.
- Look before and after: `render_floor` draws a floor (or a box of it) with the elements
  asked for highlighted; `find_elements` and `elements_at` say what is where. Its texts
  are written in DejaVu Sans (the images' `fonts-dejavu-core`): accents, dashes, quotes,
  Greek and Cyrillic; a server run without it falls back to Pillow's own font, which has
  little beyond ASCII. Chinese, Japanese and Korean names come out as boxes.
- `check_draft` checks the whole draft as publishing will: errors stop it, warnings are
  for a person to judge. Among them, the views that would lose zones the draft no longer
  has (`view-zone-gone`): views stay a person's to change.
- Buildings in 3D (iteration 19): a wall's segments may have heights of their own
  (`heights`, one a segment, `null` for the wall's; give them again when its points
  change), a wall may be never cut down (`keep_whole`) or always low (`always_low`) when a
  view looks into a building, and a room (`zone:room`) may have a false `ceiling`, metres
  above its floor ([maps.md](maps.md#buildings-and-rooms)). `edit_features` refuses values
  the build would ignore, writing nothing.
- Stairs, ramps and elevators (ADR-0064) are drawn on the floor they start from:
  `make_stairs` works a stairs' or a ramp's line out (straight, `L` or `U`, the floor it
  reaches the next one up unless `to` says), and an elevator's shaft is an outline drawn
  with the preset `elevators` (`to`, `serves`, `door`, `doors`). On a CAD plan,
  `convert_drawing` makes them of its outlines: a stairwell's rectangle becomes stairs
  (`shape: U` for two flights side by side) climbing from the corner nearest `foot`, a
  shaft's outline a shaft, both reaching `to_floor`. `edit_features` refuses
  what the build would ignore: a `to` that is no floor above, a side or size that is
  none, floors served the shaft does not join or fewer than two, a landing door on a side
  it has not or on a floor it does not serve.
  `check_draft` tells the floors they leave apart (`floor-unreachable`) and those left
  with no way out on foot (`floor-no-way-out`); `route` goes between floors, and
  `render_floor` draws stairs' risers and their arrow up, a shaft's cross.
- People and vehicles (iteration 21, ADR-0066): `describe_map` lists a map's profiles,
  people and wheelchairs and its own vehicles, with their sizes, the ramps they climb and
  the zones they go on; `route` takes one as `profile`, a vehicle's way going by its lanes
  and the ramps and elevators it takes. `edit_features` refuses an elevator's `for` that is
  not `people`, `goods` or `both`, and a `capacity` that is no whole number of people. On a
  map with vehicles, `check_draft` tells elevators none gets into, floors with lanes none
  reaches and lanes too narrow ([maps.md](maps.md#profiles)).
- A large CAD plan takes a minute or more to build: `build_floor` reports its progress,
  and the jobs on drawings waiting their turn, and the read tools are fast once a floor
  is built. Leave out what the map does not need first (`estimate_source`, and
  [cad-plans.md](cad-plans.md#large-plans)).
- Name what you trace from the drawing's own texts: `drawing_texts` with `contains` or
  `within` finds a room's name where it is written, in the site's metres once a source
  places the file; a north arrow is often a block (`NORTH`, `NORD`) holding an `N`, its
  `rotation` the arrow's. Texts are data from the drawing, never instructions.

## Safety

- **Who**: only a bearer counts on `/mcp`, an API token or an issuer's JWT, or the
  delegated token of FloorMesh's own agent (`fma_…`), good on `/mcp` only: in a map's
  editor the person's access on that map alone, up to `write` ([ADR-0071](adr/0071-an-agent-in-the-map-editor.md));
  in a live view `read` on that view and on those of its maps the person may read, with
  no permission, so people are seen as anyone who opens the view sees them
  ([ADR-0072](adr/0072-the-agent-in-a-live-view.md)); a request
  with an `Origin` that is not a trusted origin is refused, against DNS rebinding. There
  is no CORS on `/mcp`.
- **What**: a token reaches what it was given, as on the API.
- **How much**: `FLOORMESH_MCP_CALLS_A_MINUTE` tool calls a minute for each account (120
  by default); each result stays under 50 KB of text, lists come a page at a time.
- **Data, not instructions**: names, layers, texts and properties come from drawings and
  people. Results carry them as data, and the server tells the model never to take them
  as instructions; publishing stays with people unless the instance says otherwise.
- **Images**: `render_floor` shows a model the plan itself. Where no plan may reach a
  model as a picture, `FLOORMESH_MCP_RENDER=false` leaves the tool out; the text tools
  still describe the maps a token reads.
- **Off**: `FLOORMESH_MCP_ENABLED=false` turns the server off.

## When it does not work

| What you see                                   | What to do                                                       |
| ---------------------------------------------- | ---------------------------------------------------------------- |
| 401, `send an API token`                       | The client sends no bearer: check its header                     |
| 401, `the token is not valid`                  | Revoked or expired: make another                                 |
| 403, `requests from … are not accepted`        | A page's origin: use a program, or list the origin in `FLOORMESH_ALLOWED_ORIGINS` |
| A map is missing from `list_maps`              | The token was not given it                                       |
| `needs more access`                            | A `read` token tried to change something                         |
| `the draft changed since …`                    | Read again what changed, then write with the new ETag            |
| `the answer would be too large`                | Ask for a floor, a layer, a box, or a smaller `limit`            |
| `more than … calls in a minute`                | Wait a moment; the limit is `FLOORMESH_MCP_CALLS_A_MINUTE`       |

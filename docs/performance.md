# Performance

What one FloorMesh backend can carry, measured with the load bench
(`scripts/bench/run.py`), and what is being done about what it cannot. The
backend is one process ([ADR-0005](adr/0005-ingestion-semantics.md)); these
numbers say how far that goes.

## The load bench

The bench sets up, on the backend under test, an MQTT connector (`bench`),
views (`bench-1`...) and API tokens for its live sessions; it publishes
entities at the rates asked (each message carries the time it was sent), keeps
live sessions open on the views, and measures for a while:

- the live tick's 50th and 95th percentiles, from `/metrics`;
- the time from an MQTT message to a live session, over every update received;
- what the backend ingested and refused, its CPU and memory, and what it lost.

Everything it made is removed at the end.

```sh
# The backend under test lets 100 sessions start in a minute, and serves /metrics:
FLOORMESH_WS_SUBSCRIBE_RATE=500 docker compose up -d backend   # the development stack
docker compose run --rm -T tools \
  bash -c 'cd backend && uv run python ../scripts/bench/run.py --out ../bench.json'
```

| Option                            | Default                  |                                          |
| --------------------------------- | ------------------------ | ---------------------------------------- |
| `--slow`, `--slow-hz`             | 2000 at 2 Hz             | Entities and their rate                  |
| `--fast`, `--fast-hz`             | 200 at 10 Hz             |                                          |
| `--sessions`, `--views`           | 100 on 5                 | Live sessions, round robin on the views  |
| `--warmup`, `--duration`          | 15 s, 60 s               | Before measuring, and how long           |
| `--url`, `--mqtt`, `--backend-mqtt` | `http://backend:8000`, `mosquitto` | The backend, the broker (and as the backend reaches it) |
| `--metrics-token`                 | none                     | When `/metrics` needs one                |

The load is criterion 11 of iteration 10: 2000 entities at 2 Hz and 200 at 10
Hz (6000 messages a second) with 100 live sessions on 5 views; the goal is a
live tick under 100 ms and an update from MQTT to a session under 500 ms, both
at the 95th percentile.

## The storage locations bench

`scripts/bench/locations.py` measures, on the backend under test, a warehouse of
2,400 and one of 10,000 storage locations ([ADR-0040](adr/0040-storage-locations.md)):
double-sided pallet racks of ten bays, six levels and two slots a side (240 locations a
row). For each size it publishes the map, opens a view showing its locations, writes
every location's state with an API token (`locations:write`), 5,000 a request, then a
hundred locations one at a time, and measures:

- the draft's build, the publication, the published scene (raw and gzipped) and how
  long it takes to serve;
- a live view's snapshot, before the locations have a state and once they all have one;
- each batch, and the time until the live view has every state; the same batch again;
- from one location's write to the live view's message;
- the backend's memory before and after.

Everything it made is removed at the end (`--keep` leaves it, to look at in a browser).

```sh
docker compose run --rm -T tools bash -c \
  'cd backend && uv run python ../scripts/bench/locations.py --out ../bench-locations.json'
```

| Option      | Default        |                                            |
| ----------- | -------------- | ------------------------------------------ |
| `--sizes`   | `2400,10000`   | Locations, rounded up to whole rows        |
| `--singles` | 100            | Locations written one at a time, measured  |
| `--keep`    | off            | Leave the maps, views and states           |
| `--url`     | `http://backend:8000` | The backend under test              |

## The OPC UA bench

`scripts/bench/opcua.py` measures what an `opcua` instance
([ADR-0054](adr/0054-opc-ua-in.md)) costs to follow a busy server. A server of its own
process (asyncua's) serves `--machines` machines of `--values` variables, and writes
every variable every second: the time it wrote it. An instance in the bench's process
subscribes to them all, with the connector's defaults (sampled and sent every second),
without security or, with `--secure`, signed and encrypted. After a warm-up it measures,
for `--seconds`: the changes received against those written, the patches, the time from
a write to its patch (the clocks are the same machine's), and the process's CPU time.

```sh
docker compose run --rm -T tools bash -c \
  'cd backend && uv run python ../scripts/bench/opcua.py --secure --out ../bench-opcua.json'
```

| Option       | Default |                                     |
| ------------ | ------- | ----------------------------------- |
| `--machines` | 100     | Machines, each a device             |
| `--values`   | 20      | Variables a machine                 |
| `--seconds`  | 60      | Measured, after `--warmup` (10)     |
| `--secure`   | off     | `sign_and_encrypt`, `Basic256Sha256` |

## The large drawing bench

`scripts/bench/drawing.py` writes a synthetic warehouse plan of 200,000 entities, the
same at every run: a hall and its partitions, 39,800 racks (each a block of an outline
and two pallets, inserted as CAD plans do) and floor markings in short lines. On the
backend under test it makes a map whose floor is that plan drawn as it is (`passthrough`
on every layer, [ADR-0057](adr/0057-real-drawings.md)), and measures the analysis, the
estimate, the draft's build and the floor built for the editor, with the scene's size.
`--keep` leaves the map for `scripts/bench/drawing-browser.cjs`, which opens it in the
map editor of a development build (which hands its engine and editor to benches) and
measures:

- the first draw: the floor's scene fetched again, parsed, built and on the screen;
- the frame rate, and frame times, while panning and while zooming over the whole plan;
- snapping: the first snap, which indexes the drawings, then 500 snaps at random points
  of the plan, zoomed in to trace (20 px/m) and out to see all of it.

```sh
docker compose run --rm -T tools bash -c \
  'cd backend && uv run python ../scripts/bench/drawing.py --keep --out ../bench-drawing.json'
# WebGPU needs a secure context: a browser server with a GPU on the same host opens
# the application as http://localhost:5173, the default --app.
docker compose run --rm -T tools bash -c 'cd frontend && NODE_PATH=node_modules \
  node ../scripts/bench/drawing-browser.cjs --browser ws://<host>:<port>/ --out ../bench-drawing-browser.json'
```

| Option (`drawing.py`)  | Default   |                                   |
| ---------------------- | --------- | --------------------------------- |
| `--entities`           | 200,000   | In the plan, its blocks exploded  |
| `--file`               | none      | Measure this DXF instead of the plan: only numbers are printed, never a layer's name |
| `--units`              | `m`       | The drawing's units; with `--file`, the file's own |
| `--local`              | off       | In this process, with no backend: each job's phases and the memory it took; the import alone in a process of its own, its memory at most |
| `--live`               | off       | Ping a WebSocket ten times a second meanwhile: how long the backend's event loop waited on each step |
| `--keep`               | off       | Leave the map for the browser     |
| `--dxf`                | none      | Also write the plan to this file  |

| Option (`drawing-browser.cjs`) | Default                         |                               |
| ------------------------------ | ------------------------------- | ----------------------------- |
| `--browser`                    | `PW_TEST_CONNECT_WS_ENDPOINT`   | The Playwright browser server |
| `--app`                        | `http://localhost:5173`         | The application, as it sees it |
| `--seconds`, `--snaps`         | 3, 500                          | Moving the camera; snaps timed |

## The buildings bench

`scripts/bench/buildings.py` times, in one process with no backend, what the server does
for a building drawn by its walls ([ADR-0062](adr/0062-buildings-walls-and-rooms.md)): a
grid of 32 × 32 rooms of 3 m, 10 cm partitions inside a 30 cm outer wall, about 2,100
wall runs. It measures the walls joined as the floor's network joins them, the rooms
worked out the first time and again (their ids kept), the rooms' labels, the building
moved and turned, and the walls a synthetic plan's double lines make (the same grid drawn
as its walls' faces). Each figure is the best of three runs.

```sh
docker compose run --rm -T tools bash -c 'cd backend && uv run python ../scripts/bench/buildings.py'
```

`scripts/bench/buildings-3d.cjs` is its 3D half (iteration 19): the same building with its
rooms, published and seen in a view in 3D with its walls cut down where the camera looks
in, then in the map editor in 3D. The camera orbits it once in 10 s, moved every frame: it
measures frames per second and frame times, the objects drawn (about the draw calls, by
the kind of what they draw), and, on a second orbit, how long cutting the walls down again
takes (`inspect().walls`); the objects are counted by floor too (`by_floor`). With
`--before` it compares the building with another build of the client: its frames and
objects there, every floor shown in both, and the pixels that differ from one camera, with
shadows and without (iteration 21). With `--maps`, it also orbits published maps in a view
in 3D, their walls whole and no entity, and compares them likewise (screenshots stay in
memory). An earlier release's client runs from a worktree on
a second port; the bench runs inside that container, since a container started while a
browser on the host's network loads pages makes it fail with `ERR_NETWORK_CHANGED`.
With `--floors 3` the building stands on three floors, 4 m apart, every floor shown in the
view; with `--verticals` too, 20 stairs join them and 4 elevators go from the ground floor
to the top (`--stairs`, `--elevators`; iteration 20):

```sh
git worktree add --detach .bench-0110 v0.11.0
docker compose run --rm -T tools bash -c 'cd /workspace/.bench-0110/frontend && npm ci'
docker compose run -d --rm --name floormesh-bench-0110 -p 5174:5174 \
  -e FLOORMESH_BACKEND_URL=http://backend:8000 tools \
  bash -c 'cd /workspace/.bench-0110/frontend && exec npx vite --host 0.0.0.0 --port 5174'
docker exec floormesh-bench-0110 bash -c 'cd /workspace/frontend && NODE_PATH=node_modules \
  node ../scripts/bench/buildings-3d.cjs --browser ws://<gpu host>:4002/ \
  --floors 3 --verticals --maps demo-plant --before http://localhost:5174'
docker stop floormesh-bench-0110 && git worktree remove --force .bench-0110
```

## The live view bench

`scripts/bench/view-fps.cjs` watches a demo view live (`--view`, `production`), its side
panel's list and an entity's window open, for `--seconds` (20) in each language
(`--locales`, `en-US,it-IT`), `--rounds` times (3), the languages taking turns: the
browser's frames (`requestAnimationFrame`), the engine's, and the main thread's long tasks
(over 50 ms), where rendering the panels' texts again would show. With `--before` it
measures another build of the client too, say the last release's, served from a worktree
on a second port as for the buildings bench above. It runs inside a running container and
through the performance queue (label `fps-i18n-view`):

```sh
git worktree add --detach .bench-0170 v0.17.0
docker compose run --rm -T tools bash -c 'cd /workspace/.bench-0170/frontend && npm ci'
docker compose run -d --rm --name floormesh-bench-0170 -p 5174:5174 \
  -e FLOORMESH_BACKEND_URL=http://backend:8000 tools \
  bash -c 'cd /workspace/.bench-0170/frontend && exec npx vite --host 0.0.0.0 --port 5174'
PERF_SLOT_PROJECT=floormesh perf-slot run --label fps-i18n-view -- \
  docker exec floormesh-bench-0170 bash -c 'cd /workspace/frontend && NODE_PATH=node_modules \
  node ../scripts/bench/view-fps.cjs --browser ws://<gpu host>:4002/ --before http://localhost:5174'
docker stop floormesh-bench-0170 && git worktree remove --force .bench-0170
```

## Measures

### 2026-11-28: the live view in two languages (iteration 27)

The interface speaks Italian throughout since iteration 27: its texts are looked up at each
rendering. The live view bench, on the GPU browser, the client of 0.17.0 (before: the live
view in English only) and today's, in English and in Italian, 3 rounds of 20 s each:

| View       | Client, language | Frames/s | Frame p95 | Frames over 33 ms | Engine frames/s | Long tasks |
| ---------- | ---------------- | -------- | --------- | ----------------- | --------------- | ---------- |
| production | 0.17.0, en       | 60.0     | 16.8 ms   | 0                 | 60.1            | 0          |
| production | today, en        | 60.0     | 16.7 ms   | 0                 | 60.1            | 0          |
| production | today, it        | 60.0     | 16.8 ms   | 0                 | 60.0            | 0          |
| lab-all    | 0.17.0, en       | 60.0     | 16.8 ms   | 0                 | 60.0            | 0          |
| lab-all    | today, en        | 60.0     | 16.7 ms   | 0                 | 60.1            | 0          |
| lab-all    | today, it        | 60.0     | 16.7 ms   | 0                 | 60.0            | 0          |

Every frame on time, in both clients and both languages: translating costs the live view
no frame, nor a task long enough to delay one. The views are light for this machine's GPU
(frames at the display's 60 a second); a heavier one would show a cost first in the long
tasks. The queue keeps apart from the machine's other work only the containers a test
starts itself: this bench ran in a container already running, through the shared GPU
browser, so beside the rest of the machine. At 60 frames a second and no long task that
does not change the comparison; to measure a view below 60, the test should start the
browser and the bench in containers of its own.

### 2026-11-21: a large drawing's import under 1 GB (iteration 25)

The import alone, in a process of its own (`drawing.py --local`, its `import`), in the
development container, on synthetic plans; a real plant's drawing is not measured here. The plan of 500,000 entities (37.5 MB,
1.9 million vertices) took about as much as the real plant's drawing did after iteration 17
(1.27 GiB).

| Synthetic plan                     | Memory at most: before → after | Time: before → after |
| ---------------------------------- | ------------------------------ | -------------------- |
| 200,000 entities (14.9 MB)         | 546 → 407 MiB                  | 7.4 s → 7.4 s        |
| 500,000 entities (37.5 MB)         | 1,251 → 887 MiB                | 18.9 s → 19.5 s      |
| 800,000 entities (60.1 MB)         | 1,943 → 1,347 MiB              | 29.6 s → 30.5 s      |

- **The drawing as read goes before the shapes are made.** It was kept until the import
  returned, beside every shape made from it: on the plan of 800,000 entities, reading took
  the process to 904 MiB and walking the drawing to 1,190; the shapes were made on top. Its
  entities hold one another, so the cycle collector frees them (`gc.collect()`, part of the
  0.6 s more), the walk's last entity too.
- **Paths are made where they go.** The site's transform (scale, rotation, offset) was
  applied to the geometries once made, which made each a second time; it is applied to the
  vertices first now, with the same operations, so the same floats.
- **Lines and polygons are made 50,000 paths at a time**: their vertices copied, and a
  polygon's ring made before the polygon, for those paths only.
- The shapes are the same, byte for byte, with and without a rotation and an offset
  (`tests/mapping/test_import_reference.py`, and the synthetic plan imported by the code
  before and after).

### 2026-11-21: a large building's rooms under 300 ms (iteration 25)

The buildings bench (`buildings.py`, each figure the best of three runs, the bench run
three times, in the development container): the building of 1,024 rooms and 2,112 wall
runs.

| On the server                          | Before     | After      |
| -------------------------------------- | ---------- | ---------- |
| The rooms, the first time              | 471 ms     | 227–236 ms |
| The rooms again, their 1,024 ids kept  | 515 ms     | 254–268 ms |
| The walls joined as the floor's network | 448 ms    | 418–435 ms |

- **The walls' pieces united as a coverage.** Joined by the floor's network, the pieces
  of the walls tile edge to edge, without overlapping: `coverage_union_all` unites them
  in 16 ms, where `union_all` took 156. Whether they do is checked first
  (`coverage_is_valid`, 15 ms); walls drawn on one another are united the slow way, and
  give the same rooms.
- **Each node's corners worked out once**, for all the runs that meet there, where each
  run's two ends worked them out again: 76,000 corners became about 13,000. A ring that
  turns left at each point and goes round once is simple without trying its edges two by
  two: 95% of them here.
- **The rooms matched with the old ones at once**: the nine thousand pairs of a space and
  an old room near it intersected in one call, and the rooms' geometries made together
  (simplified in one call, rounded as before).
- The joined walls of the build (`overlaps=True`) still cut the overlaps of walls drawn on
  one another, run by run: they did not change.
- New rooms are numbered in reading order now, from the top of the plan down and then
  from left to right: the order the geometry gave them depended on how the walls were
  united. And each room's ring starts from its lowest point, so that a room that did not
  change keeps its coordinates whichever union made it.

### 2026-11-15: iteration 21's code, before its release

`buildings-3d.cjs --floors 3 [--verticals] --maps demo-offices`, on the same browser with
a GPU, once iteration 21 is done: the vehicles between floors, the ramp and the street the
offices' delivery robot comes from change nothing the 3D bench measures. The pixels are
those compared with 0.11.0 below, the engine unchanged since.

| The building on three floors  | Without verticals  | With 20 stairs and 4 elevators |
| ----------------------------- | ------------------ | ------------------------------ |
| Objects drawn in a view       | 15 (5 a floor)     | 41 (12 to 14 a floor)          |
| In a view, frames a second    | 60.0 (p95 18.3 ms) | 60.0 (p95 18.6 ms)             |
| Walls cut down where it looks | 60.0 (p95 18.4 ms) | 60.0 (p95 18.1 ms)             |
| In the editor (its floor)     | 5 objects, 60.1    | 12 objects, 60.0               |

demo-offices, now on three floors with the street and its ramp, draws 27 objects at 60
frames a second.

### 2026-11-14: the 3D bench against 0.11.0 (iteration 21)

`buildings-3d.cjs --floors 3 [--verticals] --before` against 0.11.0's client, on the same
browser with a GPU: the building of 1,024 rooms on three floors, every floor shown, without
stairs and elevators and with 20 stairs and 4 elevators; then published maps, their walls
whole. A floor's areas are merged and its openings instanced
([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)). The camera orbits once in 10 s;
the pixels are counted from one camera in both clients, of 1,019,363:

| The building on three floors       | Without verticals, 0.11.0 → now | With 20 stairs and 4 elevators, 0.11.0 → now |
| ---------------------------------- | ------------------------------- | -------------------------------------------- |
| Objects drawn in a view            | 3,084 → 15 (1,028 → 5 a floor)  | 3,197 → 41 (1,062 to 1,068 → 12 to 14 a floor) |
| In a view, frames a second         | 28.4 → 60.0 (p95 40.1 → 18.7 ms) | 25.6 → 60.0 (p95 45.9 → 18.5 ms)            |
| Walls cut down where it looks      | 60.1 (p95 18.6 ms)              | 60.1 (p95 18.3 ms)                           |
| In the editor (its floor)          | 5 objects, 60.0                 | 12 objects, 60.0                             |
| Pixels that differ, without shadows / with | 9 / 8                   | 7 / 6                                        |

| Map                       | Objects, 0.11.0 → now | Frames a second | Pixels that differ, without shadows / with |
| ------------------------- | --------------------- | --------------- | ------------------------------------------ |
| demo-plant                | 62 → 44               | 60 and 60       | 4 / 4                                      |
| demo-offices (stairs, an elevator, doors and windows) | 72 → 26 | 60 and 60 | 1 / 1                                  |
| A real plant's plan       | 14 → 5                | 60 and 60       | 73 / 71 (0.01%)                            |

- The building orbits at the display's rate, its walls whole or cut down, with fewer than
  150 objects: iteration 20's criterion 11, reached. 0.11.0's client was measured here with
  the current one's page open in the same browser: alone, on 2026-10-26, it drew 41.3 and
  37.4 frames a second.
- The images are 0.11.0's within 0.01% of the pixels at most, with shadows and without,
  well within the 0.1% asked; the building gave the same counts on two runs. Overlapping
  translucent zones, now drawn in a fixed order, made no difference worth the name here.

### 2026-11-14: a floor's areas merged, its openings instanced (iteration 21)

`buildings-3d.cjs --floors 3 --verticals`, on the same browser with a GPU: the building of
1,024 rooms on three floors with 20 stairs and 4 elevators, its areas merged a layer and
kind, then its openings drawn as instances of a box too
([ADR-0069](adr/0069-areas-and-openings-merged-in-3d.md)). The camera orbits it once in
10 s:

| The building on three floors, 20 stairs, 4 elevators | 0.11.0                           | Areas merged                     | Openings instanced too           |
| ---------------------------------------------------- | -------------------------------- | -------------------------------- | -------------------------------- |
| Objects drawn in a view                              | 3,197                            | 98, 60 of them the 12 landing doors | 41                            |
| In a view, frames a second                           | 37.4 (median 26.6 ms, p95 29.5 ms) | 60.0 (median 16.7 ms, p95 18.5 ms, at most 21.6 ms) | 60.0 (p95 18.5 ms, at most 20.9 ms) |
| Walls cut down where it looks                        | 36.1                             | 60.0 (p95 18.2 ms)               | 60.1 (p95 18.3 ms)               |
| In the editor (its floor)                            | 60.1 (1,060 objects)             | 60.1 (31 objects)                | 60.0 (12 objects)                |

- The 3,072 rooms' outlines are a set of line segments a floor; the voids, pits and
  ceilings are merged with them. The building orbits at the display's rate.
- The 12 landing doors, five objects each, are one instanced mesh a floor: of the 41 objects
  left, the walls' meshes and their lintels are 18, the floors' slabs 6.

### 2026-11-13: an hour of positions read while the server answers others

The development stack after days of its simulators: the view `logistics-agv`, 64 entities
with events in an hour, 6,600 of their events and 80,000 of their positions in it. Opening a
replay asks for the hour's events for its timeline, and playing it at 60× for chunks of 120 s,
240 s and 480 s of the past, each while the one before plays. The hour's positions were read
as ORM objects and then validated again, all at once: the server answered nobody for up to
1.7 s at a time. They are now read as columns, 2,000 at a time from a server-side
cursor, and built as they were written, without validating them again:

| An hour of a fleet                                   | Before        | After         |
| ---------------------------------------------------- | ------------- | ------------- |
| Its positions read                                   | 1.8 to 2.0 s  | 1.3 s         |
| The longest the server answers nobody meanwhile      | 1.6 to 1.7 s  | 0.2 to 0.4 s  |
| Its events for the timeline (`…/events`)             | 4.2 to 4.4 s  | 2.9 to 3.1 s  |
| A chunk of 120 s asked meanwhile (0.6 to 1 s alone)  | 4.3 s         | 2.1 s         |
| The past a page shows in 6 s at 60× (about 6 min)    | 2:18 to 3:09  | 4:19 to 5:00  |

The hour's events still take about 3 s of the server's time, shared with the chunks: the
positions they need are those at their own instants, 6,600 rather than 80,000, which the
database could find by its index on an entity and a time.

### 2026-10-26: between floors (iteration 20)

`buildings-3d.cjs --floors 3`, on the same browser with a GPU as iteration 19's: the
building of 1,024 rooms and 2,112 wall runs on three floors, every floor shown, without
stairs and elevators and then with 20 stairs and 4 elevators (`--verticals`). The camera
orbits it once in 10 s:

| The building on three floors     | Without                          | With 20 stairs and 4 elevators   |
| -------------------------------- | -------------------------------- | -------------------------------- |
| Objects drawn in a view          | 3,084 (3,072 rooms, 3 wall meshes) | 3,197: 60 for the 12 landing doors, 28 voids, 12 shafts' walls more; the stairs' 4 meshes |
| In a view, frames a second       | 41.3 (median 24.1 ms, p95 26.6 ms, at most 33 ms) | 37.4 (median 26.6 ms, p95 29.5 ms, at most 34.6 ms) |
| Walls cut down where it looks    | 40.1                             | 36.1                             |
| In the editor (its floor)        | 60.1 (1,028 objects)             | 60.1 (1,060 objects)             |

- Three floors of 1,024 rooms are 3,072 objects, one a room: the view draws 41 frames a
  second without stairs or elevators. Merging rooms as the walls are is left for later.
- Stairs and ramps cost hardly anything: a floor's are merged by layer, kind and material,
  4 meshes for 20 stairs. A shaft's landing doors, its walls and the voids are objects of
  their own, about 38 more a floor: 2.5 ms a frame at this size.
- Before this measure, a view with the elevators dropped to 18.8 frames a second, with a
  frame of 138 ms five times a second. The landing doors are entities, with labels, and a
  label's check against the walls was a ray against every triangle of a floor's walls (one
  mesh as wide as the floor: its bounds leave none out), 9 ms a label on three floors; it
  is now the walls' lines in plan, as for rooms' labels ([engine-3d.md](engine-3d.md)).
  On the same walls with 4 elevators and no rooms the view went from 35.8 frames a second
  (p95 130 ms) to 60.1 (p95 17.4 ms), the checks of an orbit from 3.9 s to 14 ms.

The map published in 20.5 s with its stairs and elevators (19.7 s without). A journey across
three floors of 200 m by 100 m with rows of racks, 20 stairs and 4 elevators, takes 7 to
13 ms (`test_a_journey_across_three_large_floors_takes_under_50_ms`, the best of three, a
thread's time; [ADR-0065](adr/0065-journeys-between-floors.md)).

### 2026-10-23: buildings in 3D (iteration 19)

`buildings-3d.cjs` on a browser with a GPU (an AMD Radeon iGPU, WebGPU, 1600 × 900, frames
capped at 60 by the display's sync), against 0.9.0's client from a worktree on the same
backend and browser. The building of 1,024 rooms and 2,112 wall runs, the camera orbiting
it once in 10 s, its walls cut down where it looks in:

| The building                       | 0.9.0                          | 0.10.0                     |
| ---------------------------------- | ------------------------------ | -------------------------- |
| Objects drawn                      | 3,138 (2,112 walls, 1,024 rooms) | 1,028 (1 wall mesh and its outline, 1,024 rooms) |
| In a view, frames a second         | 50.4 (median 19.2 ms, p95 24.4 ms) | 60.0 (median 16.6 ms, p95 18.9 ms) |
| In the editor, frames a second     |                                | 60.0 (median 16.8 ms, p95 19.9 ms) |
| Cutting the walls down again       |                                | 95 cuts an orbit: median 0.2 ms, p95 0.6 ms, at most 1.0 ms |
| Runs down at once                  |                                | up to 280                  |

The map published in 7.1 s, and its view drew it in 1.2 s. Two published maps in a view in
3D, their walls whole, no entity, the same camera:

| Map                                    | Objects, 0.9.0 → 0.10.0 | Frames a second | Pixels that differ, without shadows | With shadows |
| -------------------------------------- | ----------------------- | --------------- | ----------------------------------- | ------------ |
| demo-plant (17 wall runs)              | 77 → 62 (4 wall meshes) | 60 and 60       | 747 of 1,019,363 (0.07%)            | 8.3%         |
| A real plant's plan (4 wall runs)      | 16 → 14                 | 60 and 60       | 73 (0.01%)                          | 0.8%         |

- The walls of a floor are one mesh a layer, kind and material, and the cut is the vertex
  shader's: 2,112 walls that were as many objects are one, and the building orbits at the
  display's rate where 0.9.0 drew 50 frames a second without cutting anything down.
- The rooms are an object each: 1,024 of the 1,028 objects drawn. They cost no frame at
  this size; merging them as the walls are is left for later.
- The pixels that differ with shadows are the shadows' box, fitted to the scene since
  0.10.0 (it was ±5 m round the site's origin, so shadows hardly showed on real maps).
  Without them the maps look as they did: the few pixels left change from run to run (10 to
  747 on demo-plant).

### 2026-10-21: buildings drawn by their walls (iteration 18)

The buildings bench (`buildings.py`, best of three runs, in the development container) and
its browser half (`buildings-browser.cjs`, on a browser with a GPU: an AMD Radeon iGPU,
WebGPU, 1600 × 900). A building of 1,024 rooms, 2,112 wall runs.

| On the server                                  | Before | After step 19 |
| ---------------------------------------------- | ------ | ------------- |
| The walls joined as the floor's network        | 418 ms | 417–426 ms    |
| The rooms, the first time                      | 1.0 s  | 456–464 ms    |
| The rooms again, their 1,024 ids kept          | 1.1 s  | 488–501 ms    |
| The rooms' labels (the zones generator)        |        | 149–154 ms    |
| The building moved and turned (1,088 features) |        | 14–15 ms      |
| Double lines, 132 lines of the grid's faces    |        | 8 ms (66 walls) |

| In the editor, frames a second       | Before       | After step 19            |
| ------------------------------------ | ------------ | ------------------------ |
| Idle                                 | 60           | 60                       |
| Dragging the building, 64 items      | 55           | 59.7 (p95 frame 16.8 ms) |
| Dragging it with its rooms, 1,088    | 2.5          | 47.8 (median 16.7 ms, p95 33.4 ms) |
| The rooms back after the drag        | 1.0–1.5 s    | 1.0 s                    |

- The rooms took twice as long as they do now: each wall's runs were united, then all of
  them again, and the overlaps of walls drawn on one another were cut first. Now the
  pieces are united once, the building's own walls first (`resolve(…, overlaps=False)`).
  The rooms still take 0.46 s for this building, more than the 300 ms aimed at: most of it
  is the walls' network (`resolve`), the same as the build's.
- In the editor a command told of each item it changed, one by one, and each told the
  editor to refresh its selection, overlay and preview: a drag of 1,088 items refreshed
  1,088 times at every pointer move. The document now batches a command into one change.
  What is left at each move is the preview of the floor, about 24 ms with the room labels,
  and the frame.
- The editor joins the walls itself as they move: 11 ms for these 2,112 runs.
- A real plant's plan, its two wall layers of 10,071 elements, 627 × 597 m: walls from its
  double lines in 1.3 s, 1,878 walls, 3,710 m of them. Stretches under 20 cm are left out
  (`MIN_RUN`): with 5 cm, 3,117 walls and 3,897 m, in 4.7 s; the 1,239 walls more are
  frames and jambs, 5% of the length.

### 2026-10-20: a large drawing's time after iteration 17

The same benches as the measures before them (next section), at the end of iteration 17:
the import reads blocks once and makes its shapes in bulk, generation reads a layer at
once, jobs run in processes of their own, builds are done once and scenes go out as stored
([ADR-0061](adr/0061-map-jobs-in-processes.md)). The shapes, the primitives and their ids
are the same as before (`tests/mapping/test_import_reference.py`; `scripts/bench/same_import.py`
on the real plant's drawing: no difference).

| `--local`, one process          | Synthetic plan: before → after | A real plant's drawing: before → after |
| ------------------------------- | ------------------------------ | -------------------------------------- |
| Analysis                        | 12.3 s → 9.8 s                 | 22.8 s → 15.5 s                        |
| Import                          | 32.2 s → 7.3 s                 | 99.3 s → 27.6 s                        |
| Generating the primitives       | 13.8 s → 3.3 s                 | 36.9 s → 13.2 s                        |
| The scene                       | 3.2 s → 0.5 s                  | 10.9 s → 2.5 s                         |
| The floor, in all               | 49.3 s → 11.3 s                | 147.6 s → 43.7 s                       |
| Memory at most, the floor       | 853 → 841 MiB                  | 2,978 → 2,865 MiB                      |
| Memory at most, the import only |                                | 1.1 → 1.27 GiB (with its lighter rules: 2.2 → 1.74 GiB) |

| On the development stack (`--live`) | Before          | After          | Ping p95, worst: before → after   |
| ----------------------------------- | --------------- | -------------- | --------------------------------- |
| Analysis                            | 17.7 s          | 9.2 s          | 203 ms, 1.3 s → 2.4 ms, 3 ms       |
| Estimate                            | 60.3 s          | 12.5 s         | 465 ms, 1.6 s → 3.6 ms, 26 ms      |
| The draft's build                   | 60.1 s          | 13.8 s         | 127 ms, 1.6 s → 3.2 ms, 66 ms      |
| The floor for the editor            | 60.0 s          | 0.3 s          | 472 ms, 1.5 s → 2.4 ms, 2 ms       |
| The draft's scene                   | 4.1 s, 55.1 MB  | 0.1 s, 3.2 MB  | 2.8 s, 2.8 s → 1.4 ms, 1.4 ms      |

- The floor for the editor comes from the draft's build, done once; the scene goes out as
  stored, gzipped when it was built.
- The backend's memory: 1,275 MiB before the run, 1,449 MiB after, 55 MB of it the floor
  kept for the editor; the jobs' memory goes back to the system with their processes.
- The import alone takes more memory than before at its peak (1.27 GiB against 1.1): its
  shapes, made at once, live beside the drawing's read entities, which shapely's own memory
  cannot reuse. It runs in a job's process, which gives it back.
- **After an upgrade** (a new pipeline revision on the development stack, nine published
  maps, one of them the synthetic plan, 200,000 primitives): the backend was ready 12 s
  after it started, the zones loaded from the earlier builds in 0.1 s, the synthetic plan's
  scene answered in 0.25 s from the earlier build, and the nine maps were built again in the
  background, the last 41 s after the start.

### 2026-10-20: where a large drawing's time goes (iteration 17, before)

The drawing bench by phases (`--local`, one thread in the `tools` container of the development machine),
on its synthetic plan (14.9 MB, 200,000 entities, 159,200 of them in 39,800 references
to one block) and on the drawing of a real plant (55.6 MB, 65,036 entities in the model
space and 810,745 more once its 4,661 block references are exploded), imported with no
rule, every layer drawn as it is:

| Phase                         | Synthetic plan | A real plant's drawing |
| ----------------------------- | -------------- | ---------------------- |
| Analysis: reading, measuring  | 8.4 s, 3.9 s   | 17.6 s, 5.2 s          |
| Import: reading               | 8.4 s          | 17.5 s                 |
| Import: walking the drawing   | 23.9 s         | 81.7 s                 |
| Generating the primitives     | 13.8 s         | 36.9 s                 |
| The scene                     | 3.2 s          | 10.9 s                 |
| The floor, in all             | 49.3 s         | 147.6 s                |
| Memory at most                | 853 MiB        | 2,978 MiB              |
| The scene: primitives, JSON   | 200,000; 55.1 MB | 854,484; 264.4 MB    |
| Its JSON written, read again  | 0.8 s, 3.2 s   | 3.3 s, 16.1 s          |

On the development stack (`--live`), a WebSocket pinging the backend ten times a second
meanwhile:

| Step on the synthetic plan  | Took   | Ping p50, p95, worst  |
| --------------------------- | ------ | --------------------- |
| Analysis                    | 17.7 s | 41 ms, 203 ms, 1.3 s  |
| Estimate                    | 60.3 s | 11 ms, 465 ms, 1.6 s  |
| The draft's build           | 60.1 s | 4 ms, 127 ms, 1.6 s   |
| The floor for the editor    | 60.0 s; 1.0 s again | 11 ms, 472 ms, 1.5 s |
| The draft's scene (55.1 MB, sent uncompressed) | 4.1 s | 923 ms, 2.8 s, 2.8 s |

- Walking the drawing is most of an import: for each block reference ezdxf copies and
  transforms what its block draws, then each entity is made a path, flattened and made a
  shape, one at a time. On the plant's drawing 93 % of what is drawn is inside blocks.
- A job in a worker thread holds Python's lock for most of its time: live messages wait
  for it, up to 1.6 s.
- Serving a stored scene reads and validates its JSON, and FastAPI writes it again, on
  the event loop: every live view waits seconds while a scene goes out.
- The backend's memory stays where builds took it: 2,271 MiB before the run, after the
  morning's benches, 2,441 MiB after.

### 2026-10-19: a CAD plan of 200,000 entities

Iteration 15's criterion 10, with the two benches on the development machine (16
cores; the backend in a container of 8 CPUs). The plan: 14.9 MB of DXF, 200,000
primitives once built.

| The backend                          |                                               |
| ------------------------------------ | --------------------------------------------- |
| Analysis (what the file holds)       | 18.4 s                                        |
| Estimate (what the rules make of it) | 70.2 s                                        |
| The draft's build                    | 77.2 s                                        |
| The floor for the editor             | 76.7 s; 1.25 s once built (kept in memory)    |
| The scene                            | 55.1 MB, 3.2 MB gzipped                       |
| Memory                               | 1,253 MiB before, 1,737 MiB after             |

| In the map editor                     | With a GPU (WebGPU)   | Without (WebGL2 on the CPU) |
| ------------------------------------- | --------------------- | --------------------------- |
| Ready, from opening it                | 3.9 s                 | 13.0 s                      |
| The scene's bytes: parsed, built, drawn | 231 + 228 + 84 ms   | 262 + 278 + 56 ms           |
| Panning: frames a second, p95 frame   | 60, 18.5 ms           | 1.4, 812 ms                 |
| Zooming: frames a second, p95 frame   | 60, 19.0 ms           | 1.4, 867 ms                 |
| Indexing the drawings, at the first snap | 836 ms             | 974 ms                      |
| A snap zoomed in: p50, p95, worst     | 0.2, 2.0, 5.7 ms      | 0.2, 2.8, 7.4 ms            |
| A snap zoomed out: p50, p95, worst    | 0.5, 0.7, 6.1 ms      | 0.6, 0.8, 11.1 ms           |

- The criterion holds with a GPU: 60 frames a second (the screen's) while panning and
  zooming over the whole plan, the first draw in 0.54 s once the bytes are there, and
  snaps far under the 16 ms of a frame. The plan is a few hundred draw calls: one mesh
  and one set of line segments per layer, kind and material (iteration 15, step 13).
- Without a GPU, SwiftShader rasterises the whole plan on the CPU at about one frame a
  second: the shared browser of the acceptance tests says nothing of a frame rate. Its
  first draw and its snaps are as quick as with a GPU, and those are what the
  acceptance tests check there (under 3 s and 16 ms).
- Fetching the scene took 1.6 s from the same host and 6.6 s across the network: 55 MB,
  as the development stack serves it. In production the reverse proxy compresses
  responses (`encode zstd gzip`): 3.2 MB.
- On the backend each of the estimate, the build and the floor for the editor imports
  and builds the plan on its own, a minute and more each: an improvement noted for later.

### 2026-10-11: days kept for reports over months

The demo of the development stack after its 13 months were made up (13 entities that
produce, about 710,000 hourly rows), with the days kept in `daily_totals`
([ADR-0056](adr/0056-daily-totals.md)), against adding the hours up at each request,
as before. Typical times of the API, under the stack's own load:

| Report over 13 months | Hours added up | Days kept |
| --------------------- | -------------- | --------- |
| OEE by month          | 0.62–0.94 s    | 0.08 s    |
| OEE by week           |                | 0.10 s    |
| OEE by day            | 0.71 s         | 0.36 s    |
| Energy by month       |                | 0.05 s    |
| Energy by day         | 0.75 s         | 0.38 s    |

- The database's part: 423 ms to add the hours up by day, 34 ms to read the days.
  Weeks and months add their days up in the database too, so those reports read a row
  per period; by day, what is left is mostly turning 47,000 rows into the report.
- Making the days from every hour kept, on a server's first start: 0.9 s (a month in
  about 55 ms).
- Writing: the demo's backfill of 60 days (105,000 hourly rows, as CI makes it) takes
  14.9 to 15.8 s with the days remade, 14.2 s without.

### 2026-10-11: OPC UA, 2,000 values a second

Iteration 14's criterion 8, with `scripts/bench/opcua.py` and its defaults on the
development machine (16 cores): 100 machines of 20 variables, every one written
every second, for 60 seconds.

| Security                          | Received        | Patches | Write to patch: median, p95, worst | CPU    |
| --------------------------------- | --------------- | ------- | ---------------------------------- | ------ |
| `none`                            | 120,000 of 120,000 | 6,000 | 865, 920, 974 ms                 | 2.5 %  |
| `sign_and_encrypt Basic256Sha256` | 120,000 of 120,000 | 6,000 | 594, 652, 743 ms                 | 2.8 %  |

Every change came, gathered into one patch a machine a second; the delay is the server's
sampling and publishing, a second each, and depends on when the writes fall between
them. Ready (connected, 2,000 nodes found and subscribed to) in 1.1 to 1.2 s. Encryption
costs little: the CPU is a few hundredths of a core either way.


### 2026-10-07: 500 meters, and a year of a place

Iteration 13's criteria ([ADR-0048](adr/0048-energy.md)), measured by two tests of the
suite on the development machine (4 shared CPUs, load 2.5):

- `tests/energy/test_performance.py`: 500 electricity meters in 10 departments, each
  read every 10 seconds (50 readings a second), for 20 simulated minutes, with the
  example meter's metrics (15-minute and 1-minute power, the hour's and the shift's
  energy) and its hourly total. In the process's CPU time, after two minutes:

  | Tick                                      | p95     | Budget  |
  | ----------------------------------------- | ------- | ------- |
  | Metrics (every 2 s)                       | 44 ms   | 120 ms  |
  | Hourly totals (every 10 s)                | 18 ms   | 120 ms  |
  | A minute's rows written (500), at most    | 5 ms    | 120 ms  |

  The budget is iteration 9's for the metrics tick (100 ms, 200 workbenches) and a
  fifth more.
- `tests/api/test_energy_year.py`: a year of hourly totals of four meters and a
  workbench of one place in PostgreSQL (43,920 rows), then
  `GET /api/views/{view}/energy?by=day` over 365 days, with the place's energy and
  its energy per piece: **87 ms** at best, 291 ms at worst, of 3 (under a second
  asked). Days are added up by the database (`date_trunc` in the site's time zone).

Iteration 14's OEE ([ADR-0055](adr/0055-oee.md)), on the same machine:

- `tests/api/test_oee_year.py`: 13 months of hourly OEE totals of three workbenches of
  one place in two shifts a day, in PostgreSQL (114,048 rows), then
  `GET /api/views/{view}/oee?subject=<place>` over 396 days: by day **155 ms** at best,
  170 ms at worst; by month 138 ms at best, 151 ms at worst, of 3 (under a second asked,
  as for energy). Days are added up by the database, as for energy; the ratios of each
  period are worked out from its sums.
- The development stack's demo after its 13 months were made up: 13 entities that produce
  (about 710,000 hourly rows in the range), by month **0.94 s**, by day 1.0 to 1.3 s,
  9 s the first time after a restart. The database's sums by day alone take 422 ms: they
  add up every hourly row at each request, which grows with the entities: days are now
  kept as hours are written (see 2026-10-11 above). The stops are counted by
  the database (33 ms); read one by one, the 213,000 of the demo's past took 17.8 s.

### 2026-10-06: looks shared by the views that draw alike

Each view's feed resolved the widget of every entity it showed changing: five views
showing the same entities worked out the same look five times (the profile of
2026-09-29 put it at a tenth of the backend's time). Looks are now kept for the
entity they were resolved for, with the overrides and the events under way, and
handed to the other feeds that ask for the very same.

- Five feeds resolving 4,000 updates of 200 AGVs: **84 µs** an update for the
  five, against 340 µs (one look worked out and four found, against five).
- The bench as below (a tenth of criterion 11, 100 sessions on 5 views, live
  messages compressed): backend CPU 0.87 against 0.96, loop lag p95 92 ms against
  182, 656 messages coalesced against 2,647, MQTT to session p50 / p95 1.1 / 1.8 s
  against 1.5 / 2.4 s, and one more session accepted.

The capacity measured at start now gives a look's cost (`look_us`) apart from an
update's JSON in a view (`update_us`), and the load counts the looks actually
worked out: views that share them cost what they cost.

### 2026-10-06: live messages uncompressed

The development stack on the same machine, the bench at a tenth of criterion 11
(200 entities at 2 Hz and 20 at 10 Hz) with 100 live sessions on 5 views, 40 s,
the backend's live messages compressed as browsers ask (permessage-deflate) and
then not (`FLOORMESH_WS_COMPRESSION=false`):

| Live messages   | Ingested/s | Backend CPU | Loop lag p95 | Load ratio | Coalesced | MQTT → session p50 / p95 | One more session |
| --------------- | ---------- | ----------- | ------------ | ---------- | --------- | ------------------------ | ---------------- |
| compressed      | 527        | 0.96        | 182 ms       | 1.16       | 2,647     | 1.5 s / 2.4 s            | `server_busy`    |
| uncompressed    | 532        | 0.78        | 75 ms        | 0.79       | 0         | 0.8 s / 1.3 s            | accepted         |

Without compression the backend does the same work with a fifth less CPU, is
within its capacity again, and an update reaches a session in half the time.
The capacity measured at start counts a session's update as its frame
compressed and written (6.3 µs here) or only written (1.0 µs).

### 2026-10-04: storage locations

On the development LXC (2 shared vCPUs), the development backend (uvicorn with
`--reload`) running the demo, the bench on the same machine; two runs, the second
shown (the first differed only by a cold start of the build). Commit `21b2320`, with
the fix below.

| Locations                          | 2,400            | 10,080             |
| ---------------------------------- | ---------------- | ------------------ |
| Draft build, publication           | 126 ms, 0.9 s    | 187 ms, 1.7 s      |
| Published scene: raw, gzip, served | 37 KB, 6 KB, 17 ms | 156 KB, 24 KB, 22 ms |
| Live snapshot with every state     | 0.58 MB, 24 ms   | 2.5 MB, 62 ms      |
| States in batches (5,000 a request) | 0.74 s          | 1.5 s + 1.9 s + 0.4 s = 3.8 s |
| … until the live view has them all | 0.82 s (1 message) | 3.8 s (3 messages, 2.5 MB) |
| The same batch again (no change)   | 59 ms            | 130 ms (5,000)     |
| One location, write → live view, p50 / p95 / max | 103 / 108 / 129 ms | 104 / 108 / 224 ms |
| Backend memory before → after      | 941 → 941 MiB    | 941 → 945 MiB      |

In the shared browser, which draws in software, the view showed its locations about
5 s (2,400) and 6 s (10,080) after it was opened, page and scene loading included, and
switching to 3D drew every slot (10,080 boxes) in about 3 s.

- **The scene does not grow with the slots.** A structured rack is one primitive with
  its structure and codes: 10,080 locations are 156 KB of scene, 24 KB gzipped, built
  in under 200 ms. The locations' index is built from it in memory.
- **A batch costs about 0.3 ms a location**: the upsert, the event and the history's
  row for each location. A warehouse system's 5,000 states take about 1.5–1.9 s, and
  reach live views within a few milliseconds of their request.
- **One location reaches live views in about 100 ms**: the live tick's period.
- **A live view of a warehouse is heavy to open, not to keep**: its snapshot carries
  every state (2.5 MB of JSON for 10,080, compressed on the WebSocket), the changes
  after it only what changed.
- **What the bench found**: a batch of 5,000 states failed. Its upsert was one
  statement of 35,000 arguments, past what asyncpg takes (32,767); it now writes
  4,000 rows a statement, and a test writes 5,000 states at once.


### 2026-09-29: the first measure

On the development LXC: 2 shared vCPUs, the development backend (uvicorn with
`--reload`) with the demo running (its simulators and MQTT connectors, about
300 messages a second of their own), the bench on the same machine. Commit
`2f7ff54`.

| Load                                      | Published/s | Ingested/s | Live ticks/s | Tick p95 | MQTT → session p50 / p95 | Backend CPU | RSS     |
| ----------------------------------------- | ----------- | ---------- | ------------ | -------- | ------------------------ | ----------- | ------- |
| 2000 @ 2 Hz + 200 @ 10 Hz, 100 sessions   | 4326        | 47         | 0.7          | 1 ms     | 46 s / 70 s              | 0.79        | 1.6 GiB |
| the same, no session                      | 4557        | 724        | 9.4          | 1 ms     | —                        | 0.68        | 1.6 GiB |
| 200 @ 2 Hz + 20 @ 10 Hz, 100 sessions     | 608         | 73         | 1.6          | 1 ms     | — / 26 s                 | 0.93        | 1.6 GiB |
| 200 @ 2 Hz + 20 @ 10 Hz, 10 sessions      | 605         | 603        | 4.3          | 1 ms     | 420 ms / 698 ms          | 0.92        | 0.8 GiB |

The goal is far: the backend falls behind, and the messages it has not handled
yet wait in memory (the latency is how long they waited).

What the numbers say:

1. **Every session works out every change for itself.** With 100 sessions the
   backend ingests a tenth of what it ingests with 10. At each tick, each
   session filters each entity that changed, applies its view's privacy,
   resolves its widget and serializes its own message: the cost is sessions ×
   changes, though sessions on the same view with the same privacy compute the
   same thing. The tick itself stays short (1 ms): it only tells the sessions,
   which do the work in their own tasks, on the same event loop. Next: sessions
   of a view with the same privacy share that work and the serialized message
   (DL2).
2. **Ingesting one message costs about 1.4 ms** of a core without any session
   (724 a second at 0.68 of a core, next to the demo's own load): mapping the
   MQTT message, the entity's update, zones, widget states and events, history.
   Next: one context for the expressions of an update, shared by widgets, views,
   rules and metrics, instead of each building its own (DL3), and a
   profile of the rest.
3. **An overloaded backend falls behind**: the messages it cannot handle yet
   wait in the MQTT client's queue. (Corrected after the profile below: that
   queue holds 10,000 messages per connector, and the client discards the ones
   that come after; those kept wait up to 10,000 / the ingested rate seconds,
   which is the latency measured.) For entities updated several times a second
   only their last position matters: keeping only the latest message of each
   entity when the backend falls behind is noted as an improvement.

The live tick's 95th percentile is under 100 ms everywhere, but it measures the
wrong thing while the sessions do the work outside it: the latency from MQTT to
a session is the number to look at.

### 2026-09-29: shared feeds

The same machine and demo, 30 s measures, after sessions that see the same
thing (the same view and revision, privacy and abilities) share one feed: the
feed works out each change once and serializes each message once, and its
sessions only send the text (DL2).

| Load                                      | Published/s | Ingested/s | Live ticks/s | Tick p95 | MQTT → session p50 / p95 | Backend CPU | RSS     |
| ----------------------------------------- | ----------- | ---------- | ------------ | -------- | ------------------------ | ----------- | ------- |
| 2000 @ 2 Hz + 200 @ 10 Hz, 100 sessions   | 1358        | 340        | 5.3          | 1 ms     | 19 s / 28 s              | 0.76        | 0.8 GiB |
| the same, no session                      | 4913        | 744        | 9.5          | 1 ms     | —                        | 0.69        | 0.8 GiB |
| 200 @ 2 Hz + 20 @ 10 Hz, 100 sessions     | 609         | 517        | 4.5          | 1 ms     | 3.8 s / 7.0 s            | 0.81        | 0.8 GiB |

With 100 sessions the backend now ingests seven times what it did (340 against
47 a second at full load, 517 against 73 at a tenth of it): the sessions cost
about as much as five feeds, not as a hundred sessions. It is still short of
the goal: at full load the ingestion ceiling (about 740 a second on this
machine, point 2 above) is what holds it back, and with 100 sessions the feeds
and the sending of their messages take a third of it. Next: DL3 and a profile
of ingestion.

A session that cannot keep up (a slow network) no longer holds back the
others: past 64 messages waiting for it, they are dropped and it is sent a
snapshot instead.

### 2026-09-29: one view of each entity, and a profile

The same machine and demo. An entity's JSON view is now made once per update
and shared by widgets, views, alarm rules, metrics and connectors, instead of
each making its own (DL3); an outbound MQTT connector no longer makes views for
the events none of its publications is for.

| Load                                      | Published/s | Ingested/s | Live ticks/s | Tick p95 | MQTT → session p50 / p95 | Backend CPU | RSS     |
| ----------------------------------------- | ----------- | ---------- | ------------ | -------- | ------------------------ | ----------- | ------- |
| 2000 @ 2 Hz + 200 @ 10 Hz, 100 sessions   | 1701        | 327        | 5.5          | 1 ms     | 22 s / 32 s              | 0.74        | 0.9 GiB |
| the same, no session                      | 4928        | 747        | 9.4          | 1 ms     | —                        | 0.73        | 0.9 GiB |
| 200 @ 2 Hz + 20 @ 10 Hz, 100 sessions     | 631         | 504        | 4.9          | 1 ms     | 4.3 s / 7.6 s            | 0.81        | 0.9 GiB |

The same as before, within what varies from one run to the next. The backend
never gets a whole core here: the bench (0.8 of a core), the database, the
broker and the demo share the two vCPUs with it, so a saving of a few percent
does not show. Where the backend's time goes does show it. A profile
([py-spy](https://github.com/benfred/py-spy), sampling the backend under the
bench), before DL3 but for its last row:

| Where the backend's time goes                          | 100 sessions | No session |
| ------------------------------------------------------ | ------------ | ---------- |
| Sending to sessions: permessage-deflate compression    | 16%          | —          |
| Feeds: what changed, widgets resolved (widgets alone)  | 19% (10%)    | —          |
| Ingestion: mapping, the entity, zones, the bus         | 14%          | 36%        |
| — of which zones (a point and a tree query)            | 3%           | 9%         |
| — of which JSONPath in mappings                        | 1%           | 4%         |
| The MQTT client (paho)                                 | 8%           | 20%        |
| — of which a warning for each message it discards      | —            | 8%         |
| The event loop                                         | 8%           | 9%         |
| Metrics reading the history back, at start             | 8%           | 9%         |
| JSON views of entities and events (DL3): before, after | 6%, 3%       | 7%, 4%     |

What it says, in order of what it would give:

1. **Compressing each message for each session** (permessage-deflate, which
   browsers ask for) costs more than working the changes out. A setting to turn
   it off, for wall screens on the plant's network, is noted as an improvement.
2. **The same entity is resolved once per feed**: feeds of different views with
   the same widget overrides could share the look they resolve.
3. **The MQTT client writes a warning for every message it discards** when its
   queue is full, 121,000 lines in a minute of this bench: they are now counted
   (`floormesh_connector_dropped`) and told of once a minute instead.
   The same load without sessions is then ingested at 1030 messages a second,
   against 747.
4. **Ingestion**: the zones of a position are found with a new shapely point and
   a query of the zones' tree; plain paths in mappings (`$.x`) go through a
   JSONPath engine.

**Criterion 11 of iteration 10** (6000 messages a second with 100 sessions,
under 500 ms at the 95th percentile) is far from one process: ingestion alone
costs about 0.7 ms of a core per message here (747 a second, plus the demo's
300, at 0.73 of a core), so 6000 a second need about four cores of it. It is to
be measured on the runner, which may be faster per core, but not four times:
reaching it means several processes ingesting, which ADR-0005 left
out until the bench showed it was needed, or a lower target.

### 2026-09-30: capacity measured at start

Iteration 10's criterion 11 (6000 messages a second with 100 sessions) asks
for about four cores of ingestion, against one process
([ADR-0005](adr/0005-ingestion-semantics.md)). The decision was to work within
one: the server measures at start what it carries on its machine, tells it, and
protects itself past it ([ADR-0033](adr/0033-capacity-measured-at-start.md)).

The measure puts synthetic messages through the real mapping, ingestion and
zones, and synthetic updates through the real widgets and uvicorn's compression,
on private copies. A message costs more for real than the measure goes through
(the bus's subscribers, the history's records, the MQTT client); a live view's
work is measured as it is. Worked out on this machine with the bench and the demo
running:

| Run (40 s)                                 | Ingested/s | Updates to sessions/s | Backend CPU |
| ------------------------------------------ | ---------- | --------------------- | ----------- |
| the demo alone                             | —          | —                     | 0.06        |
| 200 @ 2 Hz + 20 @ 10 Hz, no session        | 600        | —                     | 0.39        |
| 200 @ 2 Hz + 20 @ 10 Hz, 20 sessions       | 600        | 10,579                | 0.73        |
| 200 @ 2 Hz + 20 @ 10 Hz, 100 sessions      | 482        | 40,160                | 0.77        |

- A message costs (0.39 − 0.06) / 600 = **555 µs** of a core. The measure gives
  about 300, so `INGEST_FACTOR` is 1.8.
- The bench's 5 views each show every entity, so each message is an update each
  view works out (U), and one for each session showing it (S). With 20 sessions,
  3,000 U + 10,579 S = 0.73 − 0.06 − 600 × 555 µs; with 100, 2,410 U + 40,160 S =
  0.77 − 0.06 − 482 × 555 µs. So U is **93 µs** and S **5.4 µs**, what the measure
  gives as it is (about 100 and 6): no factor for them.
- The first try had one cost for both, 11 µs an update received, fitted with 100
  sessions. With 20 it said half of what the server spent: fewer sessions share
  each view's work.

To work the factor out again after a change to the pipeline, run the same loads
and do the same sums. The measure is in the server's log at start
(`capacity measured`, the message's cost with the factor applied).

On this machine the measure says, at start, **1,100 to 1,500 messages a second**
with no live view, about **7,000 updates a second** worked out by the views, or
about **110,000 updates a second** sent to sessions, using 70% of a core. It varies
from one start to the next with the other work on the machine, and
`cpu_available` says how much of a core it got.

### 2026-09-30: criterion 11, as ADR-0033 puts it

The server measures its capacity at start, and says it (above). Under it, updates
should reach sessions within 500 ms at the 95th percentile; past it, the alerts
should fire, what is kept stay recent, and new sessions wait. The same machine
and demo, the capacity measured at 1,430 messages a second (all of a core), 60 s
each, the bench on the machine too:

| Load                                    | Ingested/s | Load (System page) | Over | MQTT → session p50 / p95 | Coalesced | One more session |
| --------------------------------------- | ---------- | ------------------ | ---- | ------------------------ | --------- | ---------------- |
| 200 @ 2 Hz + 20 @ 10 Hz, 20 sessions    | 596        | 99%, near          | no   | 144 ms / **364 ms**      | 0         | taken            |
| 200 @ 2 Hz + 20 @ 10 Hz, 100 sessions   | 476        | 103%, over         | yes  | 1.9 s / 2.9 s            | 8,458     | **server_busy**  |
| 2000 @ 2 Hz + 200 @ 10 Hz, 100 sessions | 379        | 98%, over          | yes  | 3.8 s / 7.3 s            | 42,702    | **server_busy**  |

- **Under its capacity it is on time.** At 99% of it (0.72 of a core used, of 0.70
  it may), 364 ms at the 95th percentile. The page said room for 11 more messages
  a second, or 3 more windows.
- **Past it, it says so and protects itself.** `floormesh_overloaded` is 1, and
  `FloorMeshOverloaded` fires after 2 minutes. New sessions are refused with
  `server_busy` and try again later.
- **What is kept stays recent.** Messages coalesce, and the latency stops at a few
  seconds, where it grew without end: 2.9 s instead of 7.6 s with 100 sessions at
  a tenth of the load, 7.3 s instead of 32 s at full load. The loop's lag stays
  near 200 ms meanwhile, which is why coalescing, not the lag alone, says the
  server is over.
- Past its capacity the load says a little less than the CPU used (98% at full
  load for 0.80 of a core): the MQTT client reads the messages that coalesce away,
  about 700 a second there, which the model does not count.

A faster machine moves these numbers, not their shape: its measure at start says
how far it goes.

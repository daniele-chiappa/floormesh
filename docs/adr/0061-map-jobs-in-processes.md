# 0061. Heavy map jobs in processes of their own, bounded in time and memory

- **Status:** accepted
- **Date:** 2026-10-20

## Context

Analysing, estimating and building a map from a plant's whole CAD drawing takes a minute
and gigabytes (a 55.6 MB DXF: 147 s and 3 GB before iteration 17). The backend ran these
jobs in worker threads ([ADR-0008](0008-map-pipeline.md)). A thread cannot be stopped nor
kept within a memory limit, the memory it took stays with the backend's process, and while
it runs it holds Python's lock against the event loop that serves every live view: on the
development stack a WebSocket waited up to 1.6 s for its answers while a large drawing
was built. A job that went wrong on a customer's drawing could hold the backend until it
was restarted.

## Decision

**Each heavy job runs in a process of its own, used once** (`floormesh.mapping.jobs`):
an analysis, an estimate, a whole version's build, a floor built for the editor.

- The process is started with `spawn` and sets its bounds before anything heavy is
  imported (`floormesh.mapping.worker`): an address-space limit, and numpy's maths
  libraries on one thread, whose threads would reserve memory the limit counts.
- **One is always ready.** The backend starts one when it starts, and the next as a job
  begins, so that a job does not wait for Python and FloorMesh's plugins to load; a job's
  time counts from when its process says it is ready.
- **Limits.** `FLOORMESH_BUILD_TIMEOUT` (10 minutes): past it the process is killed, and
  the request that asked for the job is answered with an error saying so.
  `FLOORMESH_BUILD_MEMORY_MB` (4,096): past it the job fails with `MemoryError`, told the
  same way; a process the kernel kills is told as such. `FLOORMESH_BUILD_WORKERS` (1): the
  jobs that run at once, the others waiting their turn. Either way the backend goes on, and
  the memory a job took goes back to the system with its process.
- **What crosses is bytes and small things.** A build gives back each floor's scene as the
  JSON it is stored as (and its glTF), with what the backend reads of it without the scene:
  zones, primitives by kind, what `scene_issues` and `code_issues` find, the report. The
  backend stores and serves the bytes; it parses a scene only where it needs its
  primitives (filling an area, an agent's queries), in a thread, once.
- Errors cross as they are where they can (`SiteBuildError`, `SourceImportError`), as a
  `JobError` that tells them otherwise. The phases a job timed come back with it, for its
  log line and `floormesh_map_job_seconds`.
- `FLOORMESH_BUILD_WORKERS=0` runs jobs in the backend's own process, in a thread,
  unbounded, as before: the test suite does, but for the tests of the processes.
- The plugins a process builds with are those installed: it discovers its importers and
  generators as the backend does. A pipeline handed to `MapService` in code is used only
  in the backend's own process.

## Alternatives considered

- **Threads with a way to stop them.** ezdxf's and GEOS's calls cannot be interrupted,
  and memory would still stay with the backend.
- **A pool of long-lived processes** (`ProcessPoolExecutor`). A task that runs past its
  time cannot be killed without breaking the pool, and memory fragmented by one large
  build would stay with its process for the next.
- **A queue in another service** (Celery, RQ on Redis): another thing to install and run,
  for a backend that runs alone; an executor inside it is enough.
- **Rust for the hot spots** ([ADR-0058](0058-an-engine-of-our-own.md)): iteration 17 made
  the import and the generation four times faster in Python, in bulk, with the same shapes;
  bounds and the event loop's freedom need processes either way.

## Consequences

- A job costs a process's start, hidden by the one kept ready, and its input crossing a
  pipe (the drawing's bytes); a scene comes back as JSON, which the backend no longer
  parses to store it.
- A server that builds plants' whole drawings, every layer drawn as it is, needs about
  3 GB for the job beside the backend: `docs/deploy.md` says so. With rules that leave out
  what is not needed, far less.
- `spawn` imports the backend's main module in each process: it must keep its start
  behind `if __name__ == "__main__"`, as uvicorn's and FloorMesh's commands do.
- Each build's report is stored with its scenes, so that a build is done once; after an
  upgrade, whose new pipeline misses every stored build, published maps are served from
  what the earlier FloorMesh built (the store keeps it under its own pipeline's key,
  found by listing the build's keys, no column added) while they build again in the
  background, through the same queue.
- Supersedes [ADR-0008](0008-map-pipeline.md)'s worker threads for builds.
